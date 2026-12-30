// SPDX-License-Identifier: BSD-2-Clause-Patent
// One JPEG after the existing orientation phase. The caller owns the hard timeout.
#pragma once
#include "AppImageGate102.h"

static void suite_jpeg420(struct AppSuite *s)
{
#if TARGET_OS_IOS
    __block uint64_t previous = 0;
#endif
    s->jpeg420 = app_jpeg420_102(s->jpeg_queued, s->text_deadline, ^bool(void) {
#if TARGET_OS_IOS
        // At most two snapshots in 100 ms. A failed check stops this attempt.
        const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (!now || now < previous) return false;
        if (!previous || now - previous >= 50ull * NSEC_PER_MSEC) {
            previous = now;
            if (!app_image_snapshot()) return false;
        }
#endif
        return true;
    });
}

static void run_jpeg420(struct AppSuite *s, uint64_t cap, dispatch_group_t workers)
{
    s->jpeg420 = (struct AppJpeg420102){.stage = "budget", .late = true};
    s->jpeg_queued = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    const uint64_t end = app_jpeg420_102_deadline(s->jpeg_queued, cap);
    if (!end || dispatch_group_wait(workers, DISPATCH_TIME_NOW)) return;
    struct AppPhase phase = {0};
    // run_phase publishes only a completed private copy, never a late worker.
    (void)run_phase(s, &phase, suite_jpeg420, end, workers);
}

static bool append_jpeg420(char *buffer, size_t size, const struct AppJpeg420102 *r)
{
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    int n = snprintf(buffer + used, size - used,
        ",\"jpeg420\":{\"stage\":\"%s\",\"checked\":%u,\"errors\":%u,\"peak_rgb\":%u,"
        "\"alpha_errors\":%u,\"elapsed_us\":%u}",
        r->stage ? r->stage : "skipped", r->checked, r->errors, r->peak_rgb,
        r->alpha_errors, r->elapsed_us);
    return n > 0 && (size_t)n < size - used;
}
