#ifndef SBPIPE_TEST_H
#define SBPIPE_TEST_H

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define DEV0 "/dev/sbpipe0"
#define DEV1 "/dev/sbpipe1"
#define TEST_CAPACITY 256
#define RECORD_SIZE 64

#define CHECK(condition, ...) do { \
	if (!(condition)) { \
		int saved_errno = errno; \
		fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); \
		fprintf(stderr, __VA_ARGS__); \
		fprintf(stderr, " (errno=%d)\n", saved_errno); \
		exit(EXIT_FAILURE); \
	} \
} while (0)

static inline double now_seconds(void)
{
	struct timespec ts;

	CHECK(clock_gettime(CLOCK_MONOTONIC, &ts) == 0, "clock_gettime");
	return ts.tv_sec + ts.tv_nsec / 1e9;
}

int open_device(const char *path, int flags);
void close_device(int fd);
void stress(void);

#endif
