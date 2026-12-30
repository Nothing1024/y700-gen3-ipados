// SPDX-License-Identifier: BSD-2-Clause-Patent
// One short-lived diagnostic thread. No affinity, QoS override or service change.
#pragma once
#include <pthread.h>
#include <pthread/qos.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>

#if TB_SWDECODE_PIXEL_QOS112 != 1 || TB_SWDECODE_ASSET_PIXELS111 != 1
#error "The scheduling comparison requires the asset-backed all-frame control"
#endif
__attribute__((used)) static const char pxq_marker[] = "TB321FU_SW_PIXEL_QOS_112";
#if TB_SWDECODE_PIXEL_USER112
__attribute__((used)) static const char pxu_marker[] = "TB321FU_SW_PIXEL_USER_112";
#endif

struct SWRun112 {
    int original, relative, during, after;
    bool changed, confirmed;
    struct SWInterval112 {
        uint64_t start;
        int cpu_us, before, after;
    } clip[2];
};

static struct SWRun112 empty112(void) {
    const struct SWInterval112 none = { UINT64_MAX, -1, -1, -1 };
    return (struct SWRun112){ -1, 0, -1, -1, false, false, { none, none } };
}

static bool matches112(int requested, int offset) {
    qos_class_t got = QOS_CLASS_UNSPECIFIED;
    int relative = 0;
    return !pthread_get_qos_class_np(pthread_self(), &got, &relative) &&
           (int)got == requested && relative == offset;
}

static bool enter112(struct SWRun112 *run) {
    qos_class_t original = QOS_CLASS_UNSPECIFIED;
    int offset = 0;
    if (pthread_get_qos_class_np(pthread_self(), &original, &offset) || offset < -15 || offset > 0)
        return false;
    switch (original) {
    case QOS_CLASS_UNSPECIFIED:
        if (offset) return false;
        break;
    case QOS_CLASS_BACKGROUND: case QOS_CLASS_UTILITY: case QOS_CLASS_DEFAULT:
    case QOS_CLASS_USER_INITIATED: case QOS_CLASS_USER_INTERACTIVE:
        break;
    default: return false;
    }
    run->original = (int)original;
    run->relative = offset;
    run->during = run->original;
#if TB_SWDECODE_PIXEL_USER112
    if (pthread_set_qos_class_self_np(QOS_CLASS_USER_INITIATED, 0)) return false;
    run->changed = true;
    run->during = QOS_CLASS_USER_INITIATED;
#endif
    run->confirmed = matches112(run->during, run->changed ? 0 : offset);
    return run->confirmed;
}

static bool finish112(struct SWRun112 *run) {
    const bool valid = !run->confirmed ||
        matches112(run->during, run->changed ? 0 : run->relative);
    run->confirmed = false;
    int target = run->original, relative = run->relative;
#if TB_SWDECODE_PIXEL_USER112
    if (run->changed) {
        // Unspecified cannot be requested. As in CPU27, drop to background
        // for final serialization only. The diagnostic then exits.
        if (target == QOS_CLASS_UNSPECIFIED) {
            target = QOS_CLASS_BACKGROUND;
            relative = 0;
        }
        if (pthread_set_qos_class_self_np((qos_class_t)target, relative)) return false;
        run->changed = false;
        if (!matches112(target, relative)) return false;
    }
#else
    (void)relative;
#endif
    run->after = target;
    return valid;
}

// Also cover transport and clock failures which leave main before the report.
static void unwind112(struct SWRun112 *run) {
    if (run->changed) (void)finish112(run);
}

static uint64_t thread112(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) ||
        t.tv_sec < 0 || t.tv_nsec < 0 || t.tv_nsec >= 1000000000 ||
        (uint64_t)t.tv_sec > (UINT64_MAX - (uint64_t)t.tv_nsec) / 1000000000ULL)
        return UINT64_MAX;
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}

static int core112(void) {
    size_t cpu = SIZE_MAX;
    return !pthread_cpu_number_np(&cpu) && cpu < 8 ? (int)cpu : -1;
}

static void begin_clip112(struct SWInterval112 *row) {
    row->before = core112();
    row->start = thread112();
}

static void end_clip112(struct SWInterval112 *row) {
    const uint64_t stop = thread112();
    row->after = core112();
    if (stop != UINT64_MAX && stop >= row->start && stop - row->start < 40000000000ULL)
        row->cpu_us = (int)((stop - row->start) / 1000);
}

static int emit112(char *out, size_t room, const struct SWRun112 *run) {
    const struct SWInterval112 *a = &run->clip[0], *b = &run->clip[1];
    return snprintf(out, room, ",\"qos\":[%d,%d,%d,%d,%d,%d,%d,%d,%d,%d]}\n",
                    run->original, run->relative, run->during, run->after,
                    a->cpu_us, a->before, a->after, b->cpu_us, b->before, b->after);
}
