// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/socket.h>
#include <time.h>

// The caller reserves the line once against the stream cap and owns fd.
// Share one zero-initialized budget across the stream. On false, stop the
// stream: a prefix (even the entire last line) may already have been written.
static bool sw_write70(int fd, const char *line, size_t length,
                       uint64_t until_ns, unsigned *used) {
    if (fd < 0 || !line || !length || length > 4096 || !used || *used > 1) return false;
    while (length) {
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        if (!now || now >= until_ns) return false;
        ssize_t sent = send(fd, line, length, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (sent > 0) {
            if ((size_t)sent > length) return false;
            line += sent;
            length -= (size_t)sent;
            continue;
        }
        if (sent != -1 || *used) return false;
        const int error = errno;
        if (error != EINTR && error != EAGAIN && error != EWOULDBLOCK) return false;
        *used = 1;
        now = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        if (!now || now >= until_ns || until_ns - now <= 1000000) return false;
        struct pollfd out = { .fd = fd, .events = POLLOUT };
        if (poll(&out, 1, 1) != 1 || out.revents != POLLOUT) return false;
        // The next iteration checks the absolute deadline again before send.
    }
    const uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    return end && end < until_ns;
}
