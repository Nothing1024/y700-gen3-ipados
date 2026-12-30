// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed, single-threaded software diagnostic only. No per-frame allocations.
#pragma once

enum { SWPrefix94 = 16, SWCostChars94 = 40 };
struct SWWindow94 { uint64_t send, receive, verify, thread; };
struct SWCost94 {
    struct SWWindow94 total, prefix;
    uint64_t threadStart, verifiedAt, last;
    bool invalid;
};

static uint64_t wall94(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

static uint64_t thread94(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) ||
        t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000 ||
        (uint64_t)t.tv_sec > (UINT64_MAX - (uint64_t)t.tv_nsec) / 1000000000ULL)
        return UINT64_MAX;
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}

static uint64_t thread_delta94(uint64_t start, uint64_t finish, uint64_t wall) {
    if (start == UINT64_MAX || finish == UINT64_MAX || finish < start || finish - start > wall)
        return UINT64_MAX;
    return finish - start;
}

// These three intervals never nest. Keep the sub-microsecond remainder until
// serialization. A reversed wall clock must not produce invented durations.
static void add94(struct SWCost94 *c, uint64_t *sum, uint64_t from, uint64_t to) {
    if (from < c->last || to < from || to - from >= 40000000000ULL) {
        c->invalid = true;
        return;
    }
    *sum += to - from;
    c->last = to;
}

static int send94(AVCodecContext *ctx, const AVPacket *packet, struct SWCost94 *c) {
    uint64_t from = wall94();
    int rc = avcodec_send_packet(ctx, packet);
    add94(c, &c->total.send, from, wall94());
    return rc;
}

static bool format94(char output[SWCostChars94], const struct SWWindow94 *w) {
    if (!w) { memcpy(output, "null", 5); return true; }
    char thread[16] = "null";
    if (w->thread != UINT64_MAX) {
        int n = snprintf(thread, sizeof thread, "%u", (unsigned)(w->thread / 1000));
        if (n <= 0 || (size_t)n >= sizeof thread) return false;
    }
    int n = snprintf(output, SWCostChars94, "[%u,%u,%u,%s]", (unsigned)(w->send / 1000),
                     (unsigned)(w->receive / 1000), (unsigned)(w->verify / 1000), thread);
    return n > 0 && n < SWCostChars94;
}
