// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included by AppPhases26.h only for the independent RGB readback.
#pragma once

#include "AppImageGate102.h"

static void suite_heic_rgb(struct AppSuite *s)
{
#if TARGET_OS_IOS
    __block uint64_t previous = 0;
#endif
    s->heic_rgb = app_rgb91(s->rgb_queued, s->text_deadline, ^bool(void) {
        if (NSProcessInfo.processInfo.thermalState >= NSProcessInfoThermalStateSerious) return false;
#if TARGET_OS_IOS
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

static void run_rgb91(struct AppSuite *s, uint64_t cap, dispatch_group_t workers)
{
    // A late worker writes to run_phase's own private copy. Its result can
    // never replace the initial budget verdict after publication.
    s->heic_rgb = (struct AppRGB91){.stage = "budget"};
    s->rgb_queued = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    const uint64_t end = app_rgb91_deadline(s->rgb_queued, cap);
    if (!end || dispatch_group_wait(workers, DISPATCH_TIME_NOW)) return;
    struct AppPhase phase = {0};
    (void)run_phase(s, &phase, suite_heic_rgb, end, workers);
}

static bool append_rgb91(char *buffer, size_t size, const struct AppRGB91 *r)
{
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    int n = snprintf(buffer + used, size - used,
        ",\"heic_rgb\":{\"stage\":\"%s\",\"checked\":%u,\"changed\":%u,\"errors\":%u,"
        "\"peak_rgb\":%u,\"create_us\":%u,\"copy_us\":%u,\"elapsed_us\":%u}",
        r->stage ? r->stage : "skipped", r->checked, r->changed, r->errors,
        r->peak_rgb, r->create_us, r->copy_us, r->elapsed_us);
    return n > 0 && (size_t)n < size - used;
}
