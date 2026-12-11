ifneq ($(KERNELRELEASE),)
obj-m := sbpipe.o
else
KDIR ?= /lib/modules/$(shell uname -r)/build
CC ?= cc
KCC ?= x86_64-linux-gnu-gcc

.PHONY: all module fault test-bin clean
all: module test-bin

module:
	$(MAKE) -C "$(KDIR)" M="$(CURDIR)" CC="$(KCC)" W=1 modules

fault:
	$(MAKE) -C "$(KDIR)" M="$(CURDIR)/tests/fault" CC="$(KCC)" W=1 modules

test-bin: tests/sbpipe_test

tests/sbpipe_test: tests/sbpipe_test.c tests/stress.c tests/test.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -O2 -g -Wall -Wextra -Wpedantic -Werror \
		-pthread tests/sbpipe_test.c tests/stress.c $(LDFLAGS) -o $@

clean:
	$(MAKE) -C "$(KDIR)" M="$(CURDIR)" clean
	$(MAKE) -C "$(KDIR)" M="$(CURDIR)/tests/fault" clean
	$(RM) tests/sbpipe_test
endif
