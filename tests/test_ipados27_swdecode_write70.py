# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the bounded writer with in-memory clocks, writes and waits."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SW = Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27"

HARNESS = r"""
#define _DARWIN_C_SOURCE
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>

enum { FD = 170, MS = 1000000 };
static char input[4096], output[4096];
static size_t total, done, chunk, pause_at;
static unsigned used, calls, polls;
static int first, second, result;
static short events;
static uint64_t now, deadline, send_cost, poll_cost;

static uint64_t fake_clock(clockid_t id) {
    assert(id == CLOCK_MONOTONIC_RAW);
    return now;
}
static ssize_t fake_send(int fd, const void *p, size_t size, int flags) {
    assert(fd == FD && flags == (MSG_NOSIGNAL | MSG_DONTWAIT));
    assert(now && now < deadline && p == input + done && size == total - done && size);
    assert(++calls <= total + 2);
    now += send_cost;
    if (done == pause_at && first) {
        int event = first;
        first = second;
        second = 0;
        errno = event > 0 ? event : EAGAIN;  // stale errno on a zero write
        return event > 0 ? -1 : 0;
    }
    if (size > chunk) size = chunk;
    if (first && pause_at > done && size > pause_at - done) size = pause_at - done;
    memcpy(output + done, p, size);
    done += size;
    return (ssize_t)size;
}
static int fake_poll(struct pollfd *p, nfds_t count, int ms) {
    assert(used == 1 && ++polls == 1 && count == 1 && ms == 1);
    assert(now < deadline && deadline - now > MS);
    assert(p->fd == FD && p->events == POLLOUT && !p->revents);
    p->revents = events;
    if (result < 0) errno = EINTR;
    now += poll_cost;
    return result;
}
#define send fake_send
#define poll fake_poll
#define clock_gettime_nsec_np fake_clock
#include "LocalWrite70.h"

static void setup(size_t length, size_t at, int condition) {
    memset(output, 0, sizeof output);
    total = length;
    chunk = sizeof input;
    pause_at = at;
    first = condition;
    second = 0;
    polls = calls = done = used = 0;
    result = 1;
    events = POLLOUT;
    now = 10ULL * 1000 * MS;
    deadline = now + 4 * MS;
    poll_cost = MS;
    send_cost = 0;
}
static void run(int success, unsigned consumed, unsigned waits, size_t written) {
    assert(sw_write70(FD, input, total, deadline, &used) == success);
    assert(used == consumed && polls == waits && done == written);
    assert(!memcmp(input, output, done));
}
int main(void) {
    for (unsigned i = 0; i < sizeof input; ++i) input[i] = (char)(i * 13 + 17);
    setup(4096, 0, 0);
    chunk = 1;
    run(1, 0, 0, 4096);
    assert(calls == 4096);

    // Every possible stop offset, including the last byte and binary zeroes.
    const int temporary[] = { EINTR, EAGAIN, EWOULDBLOCK };
    for (unsigned i = 0; i < sizeof input; ++i) {
        setup(sizeof input, i, temporary[i % 3]);
        chunk = 83;
        run(1, 1, 1, sizeof input);
    }
    // Keep the budget across separate lines on the very same stream.
    setup(17, 5, EINTR);
    run(1, 1, 1, 17);
    done = 0;
    run(1, 1, 1, 17);
    done = 0;
    first = EAGAIN;
    run(0, 1, 1, 5);
    setup(17, 5, EAGAIN);
    second = EINTR;
    run(0, 1, 1, 5);
    assert(calls == 3);

    const int permanent[] = { -1, EPIPE, ECONNRESET, EBADF, EACCES, EPERM, ENOBUFS, EINVAL };
    for (unsigned i = 0; i < sizeof permanent / sizeof *permanent; ++i) {
        setup(17, 5, permanent[i]);
        run(0, 0, 0, 5);
        assert(calls == 2);
    }
    const short stopped[] = { 0, POLLIN, POLLERR, POLLHUP, POLLNVAL, POLLERR | POLLOUT,
                              POLLHUP | POLLOUT, POLLNVAL | POLLOUT };
    for (unsigned i = 0; i < sizeof stopped / sizeof *stopped; ++i) {
        setup(17, 0, EAGAIN);
        events = stopped[i];
        run(0, 1, 1, 0);
        assert(calls == 1);
    }
    for (int rc = -1; rc <= 0; ++rc) {
        setup(17, 1, EAGAIN);
        result = rc;
        run(0, 1, 1, 1);
        assert(calls == 2);
    }

    setup(17, 0, EINTR);
    deadline = now;
    run(0, 0, 0, 0);
    assert(!calls);
    setup(17, 0, EAGAIN);
    now = 0;
    run(0, 0, 0, 0);
    assert(!calls);
    setup(17, 0, EAGAIN);
    deadline = now + MS;
    run(0, 1, 0, 0);
    setup(17, 0, EINTR);
    deadline = now + MS + 1;
    run(1, 1, 1, 17);
    setup(17, 0, EINTR);
    send_cost = 5 * MS;
    run(0, 1, 0, 0);
    setup(17, 0, EAGAIN);
    poll_cost = 4 * MS;  // scheduling delay; writable, yet out of time
    run(0, 1, 1, 0);
    assert(calls == 1);
    setup(17, 0, 0);
    chunk = 5;
    send_cost = 2 * MS;
    run(0, 0, 0, 10);
    setup(17, 0, 0);
    send_cost = 4 * MS;
    run(0, 0, 0, 17);
    setup(17, 0, EAGAIN);
    now = UINT64_MAX - MS;
    deadline = UINT64_MAX;
    run(0, 1, 0, 0);

    setup(17, 0, 0);
    assert(!sw_write70(-1, input, total, deadline, &used));
    assert(!sw_write70(FD, NULL, total, deadline, &used));
    assert(!sw_write70(FD, input, 0, deadline, &used));
    assert(!sw_write70(FD, input, 4097, deadline, &used));
    assert(!sw_write70(FD, input, total, deadline, NULL));
    used = 2;
    assert(!sw_write70(FD, input, total, deadline, &used));
    assert(!calls && !polls && used == 2);
    return 0;
}
"""


class LocalWrite(unittest.TestCase):
    def test_stream_budget_and_absolute_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "memory"
            env = dict(os.environ, TMPDIR=directory, CLANG_MODULE_CACHE_PATH=str(Path(directory) / "modules"))
            env.pop("SDKROOT", None)
            subprocess.run(["clang", "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-I", SW, "-x", "c", "-", "-o", binary], check=True,
                           input=HARNESS.encode(), env=env, timeout=20)
            subprocess.run([binary], check=True, env=env, timeout=5)


if __name__ == "__main__":
    unittest.main()
