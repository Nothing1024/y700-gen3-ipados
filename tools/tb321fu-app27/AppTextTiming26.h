// SPDX-License-Identifier: BSD-2-Clause-Patent
// v11. Only the worker touches the active timestamps. Each interval is
// written once, before the release operation that announces the next step.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

struct TextInterval {
    unsigned wall_us;
    int cpu_us; // -1 when the thread clock was unavailable or inconsistent
    bool complete;
};
struct TextTiming {
    struct TextInterval step[5];
    unsigned active;
    uint64_t wall_ns, cpu_ns;
};

static uint64_t text_thread_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) != 0 || t.tv_sec < 0 ||
        t.tv_nsec < 0 || t.tv_nsec >= 1000000000 ||
        (uint64_t)t.tv_sec >= UINT64_MAX / 1000000000ull) return UINT64_MAX;
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

static bool text_timing_mark(struct TextTiming *timing, unsigned next, uint64_t deadline)
{
    const uint64_t cpu = text_thread_ns();
    const uint64_t wall = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (wall > deadline) return false;
    if (timing->active) {
        // Adjacent steps share a timestamp. Truncate each difference so their
        // sum cannot exceed the enclosing, independently truncated call_us.
        struct TextInterval item = {
            .wall_us = (unsigned)((wall - timing->wall_ns) / 1000),
            .cpu_us = -1, .complete = true
        };
        if (cpu != UINT64_MAX && cpu >= timing->cpu_ns && cpu - timing->cpu_ns <= 1500000000ull)
            item.cpu_us = (int)((cpu - timing->cpu_ns) / 1000);
        timing->step[__builtin_ctz(timing->active)] = item;
    }
    timing->active = next;
    timing->wall_ns = wall;
    timing->cpu_ns = cpu;
    return true;
}

// The acquired mask may include gaps when CoreText goes straight to cleanup.
// Never read the highest set slot, even if the worker has since returned.
static void text_timing_snapshot(struct TextTiming *dst, const struct TextTiming *src, unsigned mask)
{
    for (unsigned i = 0; i < 4; ++i)
        if ((mask & (1u << i)) && (mask >> (i + 1))) dst->step[i] = src->step[i];
}

static bool append_text_timing(char *buffer, size_t size, const struct TextTiming *timing)
{
    size_t used = strlen(buffer);
    if (used >= size) return false;
    for (unsigned i = 0; i < 5; ++i) {
        const struct TextInterval item = timing->step[i];
        char value[32] = "null";
        if (item.complete) {
            if (item.cpu_us < 0) snprintf(value, sizeof value, "[%u,null]", item.wall_us);
            else snprintf(value, sizeof value, "[%u,%d]", item.wall_us, item.cpu_us);
        }
        const int n = snprintf(buffer + used, size - used, "%s%s%s",
                               i ? "," : ",\"text_timing\":[", value, i == 4 ? "]" : "");
        if (n <= 0 || (size_t)n >= size - used) return false;
        used += (size_t)n;
    }
    return true;
}
