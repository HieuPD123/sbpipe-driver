#define _GNU_SOURCE
#include "test.h"

#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#define IO_DEADLINE 2.0

enum operation { READ_OP, WRITE_OP, POLL_OP };

struct worker {
	pthread_t thread;
	atomic_int tid;
	atomic_bool done;
	enum operation operation;
	int fd;
	short events;
	short revents;
	size_t size;
	unsigned char bytes[RECORD_SIZE + 1];
	ssize_t result;
	int error;
};

int open_device(const char *path, int flags)
{
	int fd = open(path, flags | O_CLOEXEC);

	CHECK(fd >= 0, "open %s", path);
	return fd;
}

void close_device(int fd)
{
	CHECK(close(fd) == 0, "close fd %d", fd);
}

static void nap(void)
{
	const struct timespec delay = { .tv_nsec = 5000000 };

	nanosleep(&delay, NULL);
}

static void *io_worker(void *argument)
{
	struct worker *work = argument;
	struct pollfd pfd = { .fd = work->fd, .events = work->events };

	atomic_store(&work->tid, (int)syscall(SYS_gettid));
	switch (work->operation) {
	case READ_OP:
		work->result = read(work->fd, work->bytes, work->size);
		break;
	case WRITE_OP:
		work->result = write(work->fd, work->bytes, work->size);
		break;
	case POLL_OP:
		work->result = poll(&pfd, 1, 5000);
		work->revents = pfd.revents;
		break;
	}
	work->error = errno;
	atomic_store(&work->done, 1);
	return NULL;
}

static void start_worker(struct worker *work)
{
	atomic_init(&work->tid, 0);
	atomic_init(&work->done, 0);
	CHECK(pthread_create(&work->thread, NULL, io_worker, work) == 0,
	      "pthread_create");
}

static int finished(struct worker *work, double seconds)
{
	double deadline = now_seconds() + seconds;

	while (!atomic_load(&work->done) && now_seconds() < deadline)
		nap();
	return atomic_load(&work->done);
}

/* Wait for an actual syscall sleep, rather than guessing from a fixed delay. */
static void await_blocked(struct worker *work)
{
	double deadline = now_seconds() + IO_DEADLINE;
	long expected = work->operation == READ_OP ? SYS_read :
		work->operation == WRITE_OP ? SYS_write : SYS_poll;

	do {
		int tid = atomic_load(&work->tid);

		CHECK(!atomic_load(&work->done), "operation returned before blocking");
		if (tid) {
			char path[96], line[256];
			FILE *status;
			long number;
			unsigned long first_arg;

			snprintf(path, sizeof(path), "/proc/self/task/%d/syscall", tid);
			status = fopen(path, "r");
			if (status) {
				int matched = fgets(line, sizeof(line), status) &&
					sscanf(line, "%ld %lx", &number, &first_arg) == 2 &&
					number == expected &&
					(work->operation == POLL_OP || first_arg == (unsigned)work->fd);

				fclose(status);
				if (matched)
					return;
			}
		}
		nap();
	} while (now_seconds() < deadline);
	CHECK(0, "worker did not sleep in syscall %ld", expected);
}

static void join_worker(struct worker *work)
{
	CHECK(finished(work, IO_DEADLINE), "worker did not finish after wakeup");
	CHECK(pthread_join(work->thread, NULL) == 0, "pthread_join");
}

static void ignore_usr1(int sig)
{
	(void)sig;
}

static void interrupt_worker(struct worker *work)
{
	CHECK(pthread_kill(work->thread, SIGUSR1) == 0, "pthread_kill");
	join_worker(work);
	CHECK(work->result == -1 && work->error == EINTR,
	      "expected EINTR, got result=%zd errno=%d", work->result, work->error);
}

static void fifo(void)
{
	unsigned char data[2 * TEST_CAPACITY], got[2 * TEST_CAPACITY];
	int fd = open_device(DEV0, O_RDWR);

	for (size_t i = 0; i < sizeof(data); ++i)
		data[i] = (unsigned char)(i * 31 + i / TEST_CAPACITY);
	CHECK(lseek(fd, 0, SEEK_SET) == -1 && errno == ESPIPE, "lseek must return ESPIPE");
	CHECK(read(fd, got, 0) == 0 && write(fd, data, 0) == 0, "zero-length I/O");
	CHECK(write(fd, data, TEST_CAPACITY - 7) == TEST_CAPACITY - 7, "initial fill");
	CHECK(read(fd, got, 13) == 13 && !memcmp(got, data, 13), "initial FIFO read");
	CHECK(write(fd, data + TEST_CAPACITY - 7, 65) == 20, "large write must use 20 free bytes");
	CHECK(read(fd, got, sizeof(got)) == TEST_CAPACITY, "read must stop at available bytes");
	CHECK(!memcmp(got, data + 13, TEST_CAPACITY), "FIFO contents across wrap");
	close_device(fd);
}

static void independent(void)
{
	int a = open_device(DEV0, O_RDWR), b = open_device(DEV1, O_RDONLY | O_NONBLOCK);
	int bw = open_device(DEV1, O_WRONLY);
	unsigned char data[TEST_CAPACITY] = { 17 }, got;

	CHECK(write(a, data, sizeof(data)) == sizeof(data), "fill device 0");
	CHECK(read(b, &got, 1) == -1 && errno == EAGAIN, "device 1 must be empty");
	close_device(bw);
	CHECK(read(b, &got, 1) == 0, "device 0 writer must not prevent device 1 EOF");
	bw = open_device(DEV1, O_WRONLY | O_NONBLOCK);
	CHECK(write(bw, "b", 1) == 1, "full device 0 must not block device 1");
	CHECK(read(b, &got, 1) == 1 && got == 'b', "device 1 data");
	CHECK(read(a, data, sizeof(data)) == sizeof(data) && data[0] == 17 && data[1] == 0,
	      "device 0 data after device 1 I/O");
	close_device(bw);
	close_device(b);
	close_device(a);
}

static void eof(void)
{
	int read_fd = open_device(DEV0, O_RDONLY);
	int write_fd = open_device(DEV0, O_WRONLY);
	int second_fd = open_device(DEV0, O_RDWR);
	int duplicate = dup(second_fd);
	struct worker reader = { .operation = READ_OP, .fd = read_fd, .size = 1 };
	char byte;

	CHECK(duplicate >= 0, "dup writer descriptor");
	start_worker(&reader);
	await_blocked(&reader);
	close_device(write_fd);
	close_device(second_fd);
	CHECK(!finished(&reader, 0.10), "EOF while the duplicated writer is open");
	close_device(duplicate);
	join_worker(&reader);
	CHECK(reader.result == 0, "last writer close must wake reader to EOF");
	write_fd = open_device(DEV0, O_WRONLY);
	CHECK(write(write_fd, "z", 1) == 1, "write before close");
	close_device(write_fd);
	CHECK(read(read_fd, &byte, 1) == 1 && byte == 'z', "data remains after writer close");
	CHECK(read(read_fd, &byte, 1) == 0, "reader reaches EOF after draining");
	close_device(read_fd);
}

static void blocking_read(void)
{
	int rfd = open_device(DEV0, O_RDONLY), wfd = open_device(DEV0, O_WRONLY);
	struct worker reader = { .operation = READ_OP, .fd = rfd, .size = 1 };
	struct worker writer = { .operation = WRITE_OP, .fd = wfd, .size = 1, .bytes = { 42 } };

	start_worker(&reader);
	await_blocked(&reader);
	start_worker(&writer);
	if (!finished(&writer, IO_DEADLINE)) {
		await_blocked(&writer);
		interrupt_worker(&reader);
		join_worker(&writer);
		CHECK(writer.result == 1, "writer must finish after signal releases the reader");
		close_device(wfd);
		close_device(rfd);
		fprintf(stderr, "B04_FAIL: writer blocked until the reader received SIGUSR1\n");
		exit(EXIT_FAILURE);
	}
	join_worker(&writer);
	join_worker(&reader);
	CHECK(writer.result == 1 && reader.result == 1 && reader.bytes[0] == 42,
	      "blocked reader must receive the byte from writer");
	close_device(wfd);
	close_device(rfd);
}

static void blocking_write(void)
{
	int fd = open_device(DEV0, O_RDWR);
	unsigned char fill[TEST_CAPACITY] = { 0 }, got[TEST_CAPACITY];
	struct worker writer = { .operation = WRITE_OP, .fd = fd, .size = RECORD_SIZE };

	memset(writer.bytes, 0x41, sizeof(writer.bytes));
	CHECK(write(fd, fill, sizeof(fill)) == sizeof(fill), "fill the ring");
	start_worker(&writer);
	await_blocked(&writer);
	CHECK(read(fd, got, RECORD_SIZE - 1) == RECORD_SIZE - 1, "free 63 bytes");
	CHECK(!finished(&writer, 0.10), "64-byte write finished with 63 free bytes");
	CHECK(read(fd, got, 1) == 1 && got[0] == 0, "free the 64th byte");
	join_worker(&writer);
	CHECK(writer.result == RECORD_SIZE, "blocked small write must commit all 64 bytes");
	CHECK(read(fd, got, sizeof(got)) == sizeof(got), "read old bytes and appended record");
	CHECK(!memcmp(got, fill, sizeof(fill) - RECORD_SIZE), "check original prefix");
	CHECK(!memcmp(got + sizeof(got) - RECORD_SIZE, writer.bytes, RECORD_SIZE), "check record");
	CHECK(write(fd, fill, sizeof(fill)) == sizeof(fill), "fill the ring again");
	writer.size = RECORD_SIZE + 1;
	start_worker(&writer);
	await_blocked(&writer);
	CHECK(read(fd, got, 1) == 1, "free a single byte for large write");
	join_worker(&writer);
	CHECK(writer.result == 1, "large blocking write must return one byte");
	CHECK(read(fd, got, sizeof(got)) == sizeof(got) && got[sizeof(got) - 1] == 0x41,
	      "short write appended exactly one byte");
	close_device(fd);
}

static void nonblock(void)
{
	int fd = open_device(DEV0, O_RDWR | O_NONBLOCK);
	unsigned char data[TEST_CAPACITY] = { 0 };

	CHECK(read(fd, data, 1) == -1 && errno == EAGAIN, "empty ring with writer; EAGAIN");
	CHECK(write(fd, data, sizeof(data)) == sizeof(data), "fill ring");
	CHECK(write(fd, data, 1) == -1 && errno == EAGAIN, "full ring; EAGAIN");
	CHECK(write(fd, data, 65) == -1 && errno == EAGAIN, "full ring and large write; EAGAIN");
	CHECK(read(fd, data, 63) == 63, "make 63 bytes free");
	CHECK(write(fd, data, 64) == -1 && errno == EAGAIN, "atomic write must not fit");
	CHECK(write(fd, data, 65) == 63, "large write must use all 63 free bytes");
	CHECK(read(fd, data, sizeof(data)) == sizeof(data), "drain ring");
	close_device(fd);
	fd = open_device(DEV0, O_RDONLY | O_NONBLOCK);
	CHECK(read(fd, data, 1) == 0, "empty and no writer; EOF even with nonblock");
	close_device(fd);
}

static void signals(void)
{
	int fd = open_device(DEV0, O_RDWR);
	unsigned char data[TEST_CAPACITY] = { 0 };
	struct worker reader = { .operation = READ_OP, .fd = fd, .size = 1 };
	struct worker writer = { .operation = WRITE_OP, .fd = fd, .size = 1 };

	start_worker(&reader);
	await_blocked(&reader);
	interrupt_worker(&reader);
	CHECK(write(fd, data, sizeof(data)) == sizeof(data), "fill ring for interrupted write");
	start_worker(&writer);
	await_blocked(&writer);
	interrupt_worker(&writer);
	CHECK(read(fd, data, sizeof(data)) == sizeof(data), "drain after signal");
	close_device(fd);
}

static void efault(void)
{
	int fd = open_device(DEV0, O_RDWR | O_NONBLOCK);
	long page = sysconf(_SC_PAGESIZE);
	unsigned char input[16], got[32];
	unsigned char *pages, *boundary;

	CHECK(page >= 16, "page size");
	pages = mmap(NULL, 2 * (size_t)page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	CHECK(pages != MAP_FAILED, "mmap");
	CHECK(mprotect(pages + page, (size_t)page, PROT_NONE) == 0, "mprotect");
	boundary = pages + page - 8;
	memset(boundary, 0xcd, 8);
	memset(input, 0x31, sizeof(input));
	CHECK(write(fd, input, sizeof(input)) == sizeof(input), "seed known FIFO data");
	CHECK(write(fd, pages + page, 1) == -1 && errno == EFAULT, "fully invalid write");
	CHECK(read(fd, pages + page, 1) == -1 && errno == EFAULT, "fully invalid read");
	CHECK(write(fd, boundary, sizeof(input)) == -1 && errno == EFAULT, "partly invalid write");
	CHECK(read(fd, boundary, sizeof(input)) == -1 && errno == EFAULT, "partly invalid read");
	CHECK(read(fd, got, sizeof(got)) == sizeof(input) && !memcmp(got, input, sizeof(input)),
	      "fault must not append data or consume the known FIFO contents");
	CHECK(read(fd, got, 1) == -1 && errno == EAGAIN, "FIFO must be empty after drain");
	CHECK(munmap(pages, 2 * (size_t)page) == 0, "munmap");
	close_device(fd);
}

static void poll_events(void)
{
	int fd = open_device(DEV0, O_RDWR);
	struct pollfd pfd = { .fd = fd, .events = POLLIN | POLLOUT };
	struct worker wait_read = { .operation = POLL_OP, .fd = fd, .events = POLLIN };
	struct worker wait_write = { .operation = POLL_OP, .fd = fd, .events = POLLOUT };
	unsigned char bytes[TEST_CAPACITY] = { 0 };

	CHECK(poll(&pfd, 1, 0) == 1 && pfd.revents == POLLOUT, "empty ring readiness");
	start_worker(&wait_read);
	await_blocked(&wait_read);
	CHECK(write(fd, bytes, sizeof(bytes)) == sizeof(bytes), "fill ring");
	join_worker(&wait_read);
	CHECK(wait_read.result == 1 && wait_read.revents == POLLIN, "poll reader wakeup");
	CHECK(poll(&pfd, 1, 0) == 1 && pfd.revents == POLLIN, "full ring readiness");
	start_worker(&wait_write);
	await_blocked(&wait_write);
	CHECK(read(fd, bytes, 1) == 1, "free one byte");
	join_worker(&wait_write);
	CHECK(wait_write.result == 1 && wait_write.revents == POLLOUT, "poll writer wakeup");
	CHECK(poll(&pfd, 1, 0) == 1 && pfd.revents == (POLLIN | POLLOUT), "partially full readiness");
	CHECK(read(fd, bytes, sizeof(bytes)) == sizeof(bytes) - 1, "drain ring");
	close_device(fd);
}

static void cross_process(void)
{
	unsigned char got[2];
	int rfd = open_device(DEV0, O_RDONLY), wfd = open_device(DEV0, O_WRONLY);
	int status;
	pid_t child = fork();

	CHECK(child >= 0, "fork writer");
	if (child == 0) {
		close_device(rfd);
		close_device(wfd);
		wfd = open_device(DEV0, O_WRONLY);
		CHECK(write(wfd, "xy", 2) == 2, "child independently opens and writes");
		close_device(wfd);
		_exit(0);
	}
	CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0,
	      "child completes write");
	close_device(wfd);
	CHECK(read(rfd, got, sizeof(got)) == sizeof(got) && !memcmp(got, "xy", 2), "read child data");
	CHECK(read(rfd, got, sizeof(got)) == 0, "EOF after the writers in both processes close");
	close_device(rfd);
}

static const struct {
	const char *id;
	void (*test)(void);
} cases[] = {
	{ "B01", fifo }, { "B02", independent }, { "B03", eof },
	{ "B04", blocking_read }, { "B05", blocking_write }, { "B06", nonblock },
	{ "B07", signals }, { "B08", efault }, { "B09", poll_events },
	{ "B11", cross_process }, { "S01", stress },
};

int main(int argc, char **argv)
{
	struct sigaction action = { .sa_handler = ignore_usr1 };

	CHECK(argc == 2, "usage: %s TEST_ID", argv[0]);
	CHECK(sigemptyset(&action.sa_mask) == 0 && sigaction(SIGUSR1, &action, NULL) == 0,
	      "install SIGUSR1 handler without SA_RESTART");
	for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
		if (!strcmp(argv[1], cases[i].id)) {
			cases[i].test();
			printf("PASS %s\n", argv[1]);
			return EXIT_SUCCESS;
		}
	}
	CHECK(0, "unknown case %s", argv[1]);
}
