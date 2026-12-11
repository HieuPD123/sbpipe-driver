#define _GNU_SOURCE
#include "test.h"

#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

#define WRITERS 4
#define READERS 4
#define MIN_SECONDS 60
#define MAX_SEQUENCE (UINT64_C(1) << 28)

struct record {
	uint64_t writer;
	uint64_t seq;
	unsigned char payload[RECORD_SIZE - 2 * sizeof(uint64_t)];
};

_Static_assert(sizeof(struct record) == RECORD_SIZE, "stress record must be 64 bytes");

struct seen {
	unsigned char *bitmap;
	size_t bytes;
	uint64_t count, max_seq;
};

struct run {
	pthread_barrier_t start;
	pthread_mutex_t seen_lock;
	double deadline;
	struct seen seen[WRITERS];
};

struct participant {
	struct run *run;
	int fd;
	uint64_t id, count;
};

static void barrier(struct run *run)
{
	int ret = pthread_barrier_wait(&run->start);
	CHECK(ret == 0 || ret == PTHREAD_BARRIER_SERIAL_THREAD, "pthread_barrier_wait: %d", ret);
}

static void encode(struct record *record, uint64_t writer, uint64_t seq)
{
	uint64_t value = (writer + 1) * UINT64_C(0x9e3779b97f4a7c15) ^ seq;

	record->writer = writer;
	record->seq = seq;
	for (size_t i = 0; i < sizeof(record->payload); ++i) {
		value ^= value << 13;
		value ^= value >> 7;
		value ^= value << 17;
		record->payload[i] = (unsigned char)value;
	}
}

static void verify(struct run *run, const struct record *record)
{
	struct record expected;
	struct seen *seen;
	size_t index;
	unsigned char mask;

	CHECK(record->writer < WRITERS && record->seq < MAX_SEQUENCE,
	      "malformed record writer=%" PRIu64 " seq=%" PRIu64, record->writer, record->seq);
	encode(&expected, record->writer, record->seq);
	CHECK(!memcmp(record, &expected, sizeof(expected)),
	      "mixed or corrupt record writer=%" PRIu64 " seq=%" PRIu64, record->writer, record->seq);
	seen = &run->seen[record->writer];
	index = (size_t)(record->seq / 8);
	mask = (unsigned char)(1U << (record->seq % 8));
	CHECK(pthread_mutex_lock(&run->seen_lock) == 0, "seen mutex lock");
	if (index >= seen->bytes) {
		size_t size = seen->bytes ? seen->bytes * 2 : 1024;
		while (index >= size)
			size *= 2;
		unsigned char *grown = realloc(seen->bitmap, size);
		CHECK(grown != NULL, "grow record bitmap");
		memset(grown + seen->bytes, 0, size - seen->bytes);
		seen->bitmap = grown;
		seen->bytes = size;
	}
	CHECK(!(seen->bitmap[index] & mask), "duplicate writer=%" PRIu64 " seq=%" PRIu64,
	      record->writer, record->seq);
	seen->bitmap[index] |= mask;
	if (record->seq > seen->max_seq)
		seen->max_seq = record->seq;
	++seen->count;
	CHECK(pthread_mutex_unlock(&run->seen_lock) == 0, "seen mutex unlock");
}

static void *writer(void *argument)
{
	struct participant *part = argument;
	struct record record;

	barrier(part->run);
	while (now_seconds() < part->run->deadline) {
		CHECK(part->count < MAX_SEQUENCE, "test sequence limit exceeded");
		encode(&record, part->id, part->count);
		ssize_t n = write(part->fd, &record, sizeof(record));
		CHECK(n == sizeof(record), "atomic write writer=%" PRIu64 " returned %zd", part->id, n);
		++part->count;
	}
	close_device(part->fd);
	return NULL;
}

static void *reader(void *argument)
{
	struct participant *part = argument;
	struct record record;

	barrier(part->run);
	for (;;) {
		ssize_t n = read(part->fd, &record, sizeof(record));
		if (!n)
			break;
		CHECK(n == sizeof(record), "stress reader returned %zd bytes", n);
		verify(part->run, &record);
		++part->count;
	}
	close_device(part->fd);
	return NULL;
}

void stress(void)
{
	struct run run = { .seen_lock = PTHREAD_MUTEX_INITIALIZER };
	struct participant writes[WRITERS], reads[READERS];
	pthread_t writer_threads[WRITERS], reader_threads[READERS];
	double begin;
	uint64_t total = 0, read_total = 0;

	CHECK(pthread_barrier_init(&run.start, NULL, WRITERS + READERS + 1) == 0, "barrier init");
	for (size_t i = 0; i < WRITERS; ++i) {
		writes[i] = (struct participant){ .run = &run, .fd = open_device(DEV0, O_WRONLY), .id = i };
		CHECK(pthread_create(&writer_threads[i], NULL, writer, &writes[i]) == 0, "writer thread");
	}
	for (size_t i = 0; i < READERS; ++i) {
		reads[i] = (struct participant){ .run = &run, .fd = open_device(DEV0, O_RDONLY), .id = i };
		CHECK(pthread_create(&reader_threads[i], NULL, reader, &reads[i]) == 0, "reader thread");
	}
	begin = now_seconds();
	run.deadline = begin + MIN_SECONDS;
	barrier(&run);
	for (size_t i = 0; i < WRITERS; ++i)
		CHECK(pthread_join(writer_threads[i], NULL) == 0, "join writer");
	for (size_t i = 0; i < READERS; ++i) {
		CHECK(pthread_join(reader_threads[i], NULL) == 0, "join reader");
		CHECK(reads[i].count > 0, "reader %zu received no records", i);
		read_total += reads[i].count;
		printf("reader %zu: %" PRIu64 " records\n", i, reads[i].count);
	}
	for (size_t i = 0; i < WRITERS; ++i) {
		struct seen *seen = &run.seen[i];
		CHECK(writes[i].count && seen->count == writes[i].count && seen->max_seq == writes[i].count - 1,
		      "lost or unexpected records for writer %zu: wrote=%" PRIu64 " saw=%" PRIu64 " max=%" PRIu64,
		      i, writes[i].count, seen->count, seen->max_seq);
		total += seen->count;
		printf("writer %zu: %" PRIu64 " records verified\n", i, seen->count);
		free(seen->bitmap);
	}
	CHECK(total == read_total, "total records differ");
	CHECK(pthread_barrier_destroy(&run.start) == 0, "barrier destroy");
	CHECK(pthread_mutex_destroy(&run.seen_lock) == 0, "seen mutex destroy");
	printf("4 writers / 4 readers, %.3f s, %" PRIu64 " records, %" PRIu64 " bytes exactly once\n",
	       now_seconds() - begin, total, total * RECORD_SIZE);
}
