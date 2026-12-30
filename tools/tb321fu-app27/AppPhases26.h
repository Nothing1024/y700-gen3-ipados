// SPDX-License-Identifier: BSD-2-Clause-Patent
// v6 only. A timed-out worker owns its copy until the system call returns.
#pragma once
#include <stdatomic.h>

enum PhaseState { PhaseSkipped, NotStarted, QueueTimeout, CallTimeout, PhaseDone };
struct AppPhase {
    enum PhaseState state;
    unsigned queued, called;
};

static bool run_phase(struct AppSuite *s, struct AppPhase *phase, void (*check)(struct AppSuite *),
                      uint64_t deadline, dispatch_group_t workers)
{
    __block struct AppSuite local = *s;
#if TB_APP_TEXT_STEPS
    local.text_deadline = deadline;
#endif
    __block _Atomic(uint64_t) started = 0, returned = 0;
    const uint64_t queued = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (queued >= deadline) return false;
    const dispatch_time_t until = dispatch_time(DISPATCH_TIME_NOW, (int64_t)(deadline - queued));
    dispatch_group_async(workers, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC), pending = 0;
        if (now >= deadline || !atomic_compare_exchange_strong(&started, &pending, now)) return;
        @autoreleasepool {
            check(&local);
        }
#if TB_APP_TEXT_TIMING || TB_APP_TEXT_PROFILE
        // Include precise ARC lifetimes and the autorelease pool in cleanup.
        if (check == suite_text) (void)text_timing_mark(&local.text_timing, 0, deadline);
#endif
        // Publish only after the control and its cleanup have both returned.
        atomic_store(&returned, clock_gettime_nsec_np(CLOCK_MONOTONIC));
    });
    (void)dispatch_group_wait(workers, until);
    // Claim an unstarted job so it cannot start after we publish a queue timeout.
    uint64_t begin = 0;
    if (atomic_compare_exchange_strong(&started, &begin, UINT64_MAX)) {
        phase->state = QueueTimeout;
        phase->queued = (unsigned)((deadline - queued) / NSEC_PER_USEC);
        return false;
    }
    const uint64_t end = atomic_load(&returned);
    const bool complete = end && end <= deadline;
    phase->state = complete ? PhaseDone : CallTimeout;
    phase->queued = (unsigned)((begin - queued) / NSEC_PER_USEC);
    phase->called = (unsigned)(((complete ? end : deadline) - begin) / NSEC_PER_USEC);
    if (complete) *s = local;
#if TB_APP_TEXT_STEPS
    // On timeout the worker still owns local. Take one snapshot and copy
    // only immutable intervals published by that exact set of entered steps.
#if TB_APP_TEXT_TIMING || TB_APP_TEXT_PROFILE
    else if (check == suite_text) {
        const unsigned mask = atomic_load_explicit(&local.text_steps, memory_order_acquire);
        text_timing_snapshot(&s->text_timing, &local.text_timing, mask);
        atomic_store(&s->text_steps, mask);
    }
#else
    else if (check == suite_text)
        atomic_store(&s->text_steps, atomic_load_explicit(&local.text_steps, memory_order_acquire));
#endif
#endif
    return complete;
}

#if TB_APP_PCM
static void suite_pcm(struct AppSuite *s)
{
    // run_phase supplies the worker's absolute deadline. A late result can
    // only modify the block's own copy, never the completed text report.
    struct AppPcm result = pcm_check(s->text_deadline);
    if (strcmp(result.status, "budget")) s->pcm = result;
}
#endif

#if TB_APP_RATE
static void suite_rate(struct AppSuite *s)
{
    s->rate = pcm_rate_check(s->text_deadline);
}
#endif

#if TB_APP_PLANAR
static void suite_planar(struct AppSuite *s)
{
    s->planar = planar_check(s->text_deadline);
}
#endif

#if TB_APP_RESUME
static void suite_resume(struct AppSuite *s)
{
    s->resume = resume_check(s->text_deadline);
}
#endif

#if TB_APP_ORIENTATION
static void suite_orientation(struct AppSuite *s)
{
    s->orientation = orientation_check(s->text_deadline);
}
#endif

#if TB_APP_JPEG420
#include "AppJpegWorker102.h"
#endif
#if TB_APP_APNG
#include "AppAnimSuite114.h"
#endif

#if TB_APP_IMAGE_PAIR
static void suite_webp(struct AppSuite *s)
{
    struct AppImage69 r = app_image69(App69WebP, s->text_deadline);
    if (!r.late) s->webp = r;
}

#if TB_APP_HEIC_RGB
#include "AppRGBWorker91.h"
#else
static void suite_heic(struct AppSuite *s)
{
    struct AppImage69 r = app_image69(App69HEIC, s->text_deadline);
    if (!r.late) s->heic = r;
}
#endif

static bool run_image69(struct AppSuite *s, struct AppImage69 *result, void (*check)(struct AppSuite *),
                        unsigned ms, uint64_t cap, dispatch_group_t workers)
{
    // A timed-out worker can only modify run_phase's private copy.
    *result = (struct AppImage69){.stage = "budget", .late = true};
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (now >= cap || dispatch_group_wait(workers, DISPATCH_TIME_NOW)) return false;
    const uint64_t span = (uint64_t)ms * NSEC_PER_MSEC;
    const uint64_t until = cap - now < span ? cap : now + span;
    struct AppPhase phase = {0};
    return run_phase(s, &phase, check, until, workers) && !strcmp(result->stage, "ok");
}
#endif

static struct AppSuite run_phases(uint64_t cap, bool late, struct AppPhase phases[3],
                                  dispatch_group_t workers)
{
    const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    const uint64_t total = start + (late ? 750ull : 2250ull) * NSEC_PER_MSEC;
    const uint64_t pair = start + 750ull * NSEC_PER_MSEC;
    if (total < cap) cap = total;
    struct AppSuite s = {.sql = "budget", .text = "budget", .pdf = "budget"};
    for (unsigned i = 0; i < 3; ++i) phases[i].state = NotStarted;
    const uint64_t first = pair < cap ? pair : cap;
    if (!run_phase(&s, &phases[0], suite_sql, first, workers) ||
        !run_phase(&s, &phases[1], suite_pdf, first, workers)) return s;
    const uint64_t text = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 1500ull * NSEC_PER_MSEC;
    run_phase(&s, &phases[2], suite_text, text < cap ? text : cap, workers);
#if TB_APP_ORIENTATION
    // No concurrent or late image work. Do not borrow time from earlier phases.
    if (phases[2].state == PhaseDone) {
        s.orientation.status = "budget";
        const uint64_t until = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 100ull * NSEC_PER_MSEC;
        struct AppPhase phase = {0};
        if (!dispatch_group_wait(workers, DISPATCH_TIME_NOW))
            run_phase(&s, &phase, suite_orientation, until < cap ? until : cap, workers);
    }
#endif
#if TB_APP_JPEG420
    if (s.orientation.status && !strcmp(s.orientation.status, "ok"))
        run_jpeg420(&s, cap, workers);
#endif
#if TB_APP_APNG
    if (s.orientation.status && !strcmp(s.orientation.status, "ok"))
        run_apng(&s, cap, workers);
#endif
#if TB_APP_IMAGE_PAIR
    if (s.orientation.status && !strcmp(s.orientation.status, "ok") &&
        run_image69(&s, &s.webp, suite_webp, 100, cap, workers)) {
#if TB_APP_HEIC_RGB
        run_rgb91(&s, cap, workers);
#else
        run_image69(&s, &s.heic, suite_heic, 250, cap, workers);
#endif
    }
#endif
#if TB_APP_PCM
    if (phases[2].state == PhaseDone) {
        s.pcm.status = "budget";
        const uint64_t until = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 100ull * NSEC_PER_MSEC;
        struct AppPhase phase = {0};
        if (!dispatch_group_wait(workers, DISPATCH_TIME_NOW))
            run_phase(&s, &phase, suite_pcm, until < cap ? until : cap, workers);
#if TB_APP_RATE
        // Keep the completed type check if the second worker expires. Both
        // share the original absolute 100 ms deadline and the suite cap.
        if (!strcmp(s.pcm.status, "ok")) {
            s.rate.status = "budget";
            if (!dispatch_group_wait(workers, DISPATCH_TIME_NOW))
                run_phase(&s, &phase, suite_rate, until < cap ? until : cap, workers);
#if TB_APP_PLANAR
            // Reuse the original deadline. Never queue behind an unfinished conversion.
            if (!strcmp(s.rate.status, "ok")) {
                s.planar.status = "budget";
                if (!dispatch_group_wait(workers, DISPATCH_TIME_NOW))
                    run_phase(&s, &phase, suite_planar, until < cap ? until : cap, workers);
#if TB_APP_RESUME
                if (!strcmp(s.planar.status, "ok")) {
                    s.resume.status = "budget";
                    if (!dispatch_group_wait(workers, DISPATCH_TIME_NOW))
                        run_phase(&s, &phase, suite_resume, until < cap ? until : cap, workers);
                }
#endif
            }
#endif
        }
#endif
    }
#endif
    return s;
}

static bool append_phases(char *buffer, size_t size, const struct AppPhase phases[3])
{
    static const char *const keys[] = {"sqlite", "pdf", "text"};
    static const char *const states[] = {"skipped", "not_started", "queue_timeout", "call_timeout", "done"};
    size_t used = strlen(buffer);
    for (unsigned i = 0; i < 3; ++i) {
        struct AppPhase p = phases[i];
        char queue[16] = "null", call[16] = "null";
        if (p.state == QueueTimeout || p.state == CallTimeout || p.state == PhaseDone)
            snprintf(queue, sizeof queue, "%u", p.queued);
        if (p.state == CallTimeout || p.state == PhaseDone)
            snprintf(call, sizeof call, "%u", p.called);
        int n = snprintf(buffer + used, size - used,
                         "%s\"%s\":{\"state\":\"%s\",\"queue_us\":%s,\"call_us\":%s}%s",
                         i ? "," : ",\"phases\":{", keys[i], states[p.state], queue, call, i == 2 ? "}" : "");
        if (n <= 0 || (size_t)n >= size - used) return false;
        used += (size_t)n;
    }
    return true;
}
