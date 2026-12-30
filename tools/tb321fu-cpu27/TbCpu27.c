// SPDX-License-Identifier: BSD-2-Clause-Patent
// One short single-thread measurement. No file access or input from clients.
#include <TargetConditionals.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <time.h>
#include <unistd.h>

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Physical iPadOS or Mac control only"
#endif

struct report {
    const char *status;
    uint32_t t, cpu_mc, check;
#if TB_CPU_QOS_PAIR
    uint32_t q0, elapsed_us, ints_us[8], copies_us[8], thread_us[8];
#else
    uint32_t int_us, copy_us;
#endif
};

static uint64_t now_ns(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
}

static uint32_t checksum(const uint32_t row[64]) {
    const unsigned char *p = (const unsigned char *)row;
    uint32_t crc = ~0u;
    for (unsigned i = 0; i < 252; ++i) {
        crc ^= p[i];
        for (unsigned k = 0; k < 8; ++k) crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

struct snapshot { uint32_t rows[3][64]; };
_Static_assert(sizeof(struct snapshot) == 768, "snapshot27 ABI");
struct history { uint32_t t, elapsed, samples; uint64_t last_poll; };
enum decision { WAIT, SKIP, MEASURE };

// Require a newly published, coherent snapshot after observing its predecessor.
// The kernel publishes every five seconds. Reject a delayed userspace reader,
// an old sysctl buffer, a stalled temperature sensor or a mixed set of rows.
static enum decision observe(const struct snapshot *s, struct history *h,
                             uint64_t now, struct report *r) {
    const char *const tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
    const uint32_t *p = s->rows[0], *a = s->rows[1];
    for (unsigned i = 0; i < 3; ++i) {
        const uint32_t *row = s->rows[i];
        if (memcmp(row, tags[i], 8) || checksum(row) != row[63] ||
            row[2] != p[2] || row[3] != p[3] || (i && row[62] != p[63])) return SKIP;
    }
    const uint32_t t = p[2], elapsed = p[3];
    if (!t || t > 85 || t != 5 * (p[5] & 65535u) || elapsed < 1000 * t ||
        elapsed > 1000 * t + 6000 || t < h->t) return SKIP;
    if (h->t == t) {
        if (elapsed != h->elapsed || a[49] != h->samples) return SKIP;
        h->last_poll = now;
        return WAIT;
    }
    const bool fresh = h->t && t == h->t + 5 && elapsed > h->elapsed &&
        elapsed - h->elapsed <= 7000 && a[49] > h->samples && now - h->last_poll <= 1000000000ull;
    *h = (struct history){t, elapsed, a[49], now};
    if (t < 45 || (t > 55 && t < 75) || !fresh) return t == 85 ? SKIP : WAIT;
    // SUM4 validity bit 0 is the peak across CPU sensors. Quiet builds may
    // omit the battery, in which case words 37..41 store display history.
    const uint32_t cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
    const bool safe = cpu && cpu < 80000 && a[48] == 2 && !a[50] && !a[51] && a[52] == 100 &&
        (!(p[34] & 2) || (p[36] && p[36] < 80000)) &&
        (!(p[34] & 4) || (p[37] && p[37] < 43000));
    if (!safe && t < 85) return WAIT;
    r->t = t;
    r->cpu_mc = cpu;
    if (safe) return MEASURE;
    r->status = "skip_thermal";
    return SKIP;
}

#if TB_CPU_QOS_PAIR
#include "QosPair.h"
#else
static const char *measure(struct report *r) {
    const uint64_t start = now_ns(), deadline = start + 250000000ull;
    uint32_t value = 0x12345678u;
    for (uint32_t base = 0; base < 4194304u; base += 16384u) {
        if (now_ns() >= deadline) return "timeout";
        for (uint32_t i = base; i < base + 16384u; ++i)
            value += (value << 5) ^ (value >> 7) ^ i;
    }
    const uint64_t integer_ns = now_ns() - start;
    r->check = value;
    if (value != 57099291u) return "verify";

    // Each pass copies 1 MiB. Poison the destination and compare every byte
    // outside the timed region. Include setup and verification in the budget.
    static unsigned char src[1u << 20], dst[1u << 20];
    if (now_ns() >= deadline) return "timeout";
    for (unsigned i = 0; i < sizeof src; ++i) src[i] = (unsigned char)(i ^ (i >> 13) ^ value);
    uint64_t copy_ns = 0;
    for (unsigned i = 0; i < 32; ++i) {
        if (now_ns() >= deadline) return "timeout";
        memset(dst, i, sizeof dst);
        __asm__ volatile("" ::: "memory");
        const uint64_t begin = now_ns();
        memcpy(dst, src, sizeof src);
        __asm__ volatile("" ::: "memory");
        copy_ns += now_ns() - begin;
        if (memcmp(dst, src, sizeof src)) return "verify";
    }
    if (now_ns() >= deadline) return "timeout";
    if (integer_ns < 1000 || copy_ns < 1000) return "verify";
    r->int_us = (uint32_t)(integer_ns / 1000);
    r->copy_us = (uint32_t)(copy_ns / 1000);
    return "ok";
}
#endif

static bool publish(const char *line, size_t len, uint64_t deadline) {
    const struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK), .sin_port = htons(43273)};
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t size = sizeof peer;
    int client = -1;
    if (!fcntl(fd, F_SETFL, O_NONBLOCK) && !bind(fd, (const struct sockaddr *)&address, sizeof address)
            && !listen(fd, 1)) {
        struct pollfd pending = {.fd = fd, .events = POLLIN};
        const uint64_t now = now_ns();
        int ms = now < deadline ? (int)((deadline - now) / 1000000) : 0;
        if (ms > 28000) ms = 28000;
        if (ms && poll(&pending, 1, ms) == 1 && (pending.revents & POLLIN))
            client = accept(fd, (struct sockaddr *)&peer, &size);
    }
    close(fd);
    if (client < 0) return false;
    const bool sent = size == sizeof peer && peer.sin_family == AF_INET &&
        peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK) &&
        send(client, line, len, MSG_DONTWAIT | MSG_NOSIGNAL) == (ssize_t)len;
    close(client);
    return sent;
}

static uint64_t timed(struct report *r) {
    struct history h = {0};
    uint64_t deadline = now_ns() + 90000000000ull;
    uint64_t stale = now_ns() + 10000000000ull;
    while (now_ns() < stale && now_ns() + 1000000000ull < deadline) {
        struct snapshot s;
        size_t n = sizeof s;
        if (!sysctlbyname("kern.tb321fu.snapshot27", &s, &n, NULL, 0)) {
            if (n != sizeof s) break;
            const uint32_t previous = h.t;
            const uint64_t now = now_ns();
            const enum decision d = observe(&s, &h, now, r);
            if (h.t != previous) {
                stale = now + 8000000000ull;
                // Bound publication by the kernel progress clock. Allow for
                // polling lag rather than using launchd's later start time.
                const uint32_t end_ms = previous && previous >= 40 ? 89500 : 88500;
                const uint64_t end = now + (h.elapsed < end_ms ? end_ms - h.elapsed : 0) * 1000000ull;
                if (end < deadline) deadline = end;
            }
            if (d == SKIP) break;
            if (d == MEASURE) {
                if (now_ns() + 300000000ull >= deadline) {
                    *r = (struct report){.status = "skip_snapshot"};
                    break;
                }
                r->status = measure(r);
                break;
            }
        }
        // A single low-rate observer before the measurement window.
        (void)poll(NULL, 0, h.t < 40 ? 1000 : 250);
    }
    return deadline;
}

int main(int argc, char **argv) {
    struct report r = {.status = "skip_snapshot"};
    const bool probe = argc == 2 && !strcmp(argv[1], "--timed-probe");
    uint64_t deadline = 0;
    if (probe) {
        alarm(90);
        deadline = timed(&r);
    }
#if TARGET_OS_OSX
    else if (argc == 2 && !strcmp(argv[1], "--control")) r.status = measure(&r);
#endif
    else return 2;
    const bool ok = !strcmp(r.status, "ok");
#if TB_CPU_QOS_PAIR
    char line[512];
    int n = pair_json(line, sizeof line, &r, ok);
#else
    char line[256];
    int n = snprintf(line, sizeof line, "{\"platform\":\"%s\",\"status\":\"%s\",\"t\":%u,\"cpu_mc\":%u,"
                     "\"int_us\":%u,\"copy_us\":%u,\"check\":%u,\"ok\":%s}\n",
                     PLATFORM, r.status, r.t, r.cpu_mc, r.int_us, r.copy_us, r.check, ok ? "true" : "false");
#endif
    if (n <= 0 || (size_t)n >= sizeof line) return 1;
    if (probe ? !publish(line, (size_t)n, deadline) : fputs(line, stdout) < 0) return 1;
    return ok ? 0 : 1;
}
