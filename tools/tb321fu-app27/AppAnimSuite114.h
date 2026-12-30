// SPDX-License-Identifier: BSD-2-Clause-Patent
// Three APNG frames after the existing orientation phase. The caller owns the hard timeout.
#pragma once
#include "AppImageGate102.h"

static void suite_apng(struct AppSuite *s)
{
#if TARGET_OS_IOS
    __block uint64_t previous = 0;
#endif
    s->apng = app_anim114(s->anim_queued, s->text_deadline, ^bool(void) {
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

static void run_apng(struct AppSuite *s, uint64_t cap, dispatch_group_t workers)
{
    s->apng = app114_empty("budget");
    s->anim_queued = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    const uint64_t end = app_anim114_deadline(s->anim_queued, cap);
    if (!end || dispatch_group_wait(workers, DISPATCH_TIME_NOW)) return;
    struct AppPhase phase = {0};
    // run_phase publishes only a completed private copy, never a late worker.
    (void)run_phase(s, &phase, suite_apng, end, workers);
}

static bool append_apng(char *buffer, size_t size, const struct AppAnim114 *r,
                        const struct Capacity *volume)
{
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    // A skipped phase has a zero-initialized suite. Never report an unmeasured delay as zero.
    const struct AppAnim114 skipped = app114_empty("skipped");
    if (!r->stage) r = &skipped;
    char delay[App114Frames][12];
    for (unsigned i = 0; i < App114Frames; ++i) {
        const int count = r->delay_us[i] < 0 ?
            snprintf(delay[i], sizeof delay[i], "null") :
            snprintf(delay[i], sizeof delay[i], "%d", r->delay_us[i]);
        if (count <= 0 || (size_t)count >= sizeof delay[i]) return false;
    }
    const char *flag = volume->status && !strcmp(volume->status, "ok") ?
        boolean(volume->read_only) : "null";
    const int n = snprintf(buffer + used, size - used,
        ",\"apng\":{\"stage\":\"%s\",\"frames\":%u,\"delay_us\":[%s,%s,%s],"
        "\"copy_errors\":%u,\"over_errors\":%u,\"elapsed_us\":%u},\"var_read_only\":%s",
        r->stage, r->frames, delay[0], delay[1], delay[2],
        r->copy_errors, r->over_errors, r->elapsed_us, flag);
    return n > 0 && (size_t)n < size - used;
}
