// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional, bounded read-only observations after a successful v15 run.
#pragma once

enum { AppPowerCount = 5 };
struct AppPowerPoint {
    uint32_t t, elapsed, cpu, gpu, speed, thermal, lowPower, queryUs;
};

#if TB_APP_CPU_EVENTS
#include "AppCpuEvents115.h"
#include "AppEventsSuite115.h"
#if defined(TB_APP_USAGE291)
#include "AppUsage291.h"
#endif
#endif

#if TARGET_OS_IOS
static void app_power_sample(struct AppPowerPoint points[AppPowerCount], struct TbSample anchor,
#if TB_APP_CPU_EVENTS
                             struct AppEvent115 events[AppPowerCount],
#endif
#if defined(TB_APP_USAGE291)
                             struct AppUsage291 *usage,
#endif
                             uint64_t deadline)
{
    if (anchor.t != 55 || !anchor.elapsed || anchor.elapsed > 57000 || !anchor.samples) return;
    const uint64_t interval = 250ull * NSEC_PER_MSEC;
    struct AppPowerPoint pending = {0};
    uint32_t prior[3][64], data[3][64];
    uint64_t last = 0;
    unsigned seen = anchor.t;
#if TB_APP_CPU_EVENTS
    struct AppEventCursor115 cursor = {0};
    struct AppEvent115 pending_event = {0};
#if defined(TB_APP_USAGE291)
    struct AppUsage291 pending_usage = {0};
#if defined(TB_APP_USAGE320)
    bool first_confirmed = false;
    uint64_t event_finished = 0;
#endif
#endif
#endif
    for (unsigned i = 0; i < 112 && (seen < 80 || pending.t); ++i) {
        // The app clock only measures local durations and the original deadline.
        // Never subtract a primary elapsed value from this clock.
        uint64_t before = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (!before || before < last || before >= deadline || deadline - before <= interval) break;
#if defined(TB_APP_USAGE320)
        if (before < event_finished) break;
#endif
        if (usleep(250000)) break;
        uint64_t poll = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (poll < before || poll - before < interval || poll >= deadline) break;
        size_t size = sizeof data;
        struct TbSample sample;
        bool valid = !sysctlbyname("kern.tb321fu.snapshot27", data, &size, NULL, 0) &&
                     tb_sample(data, size, &sample);
        uint64_t at = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (at < poll || at >= deadline) break;

        // The next regular poll confirms the exact snapshot around both
        // Foundation reads. Reject a crossing or a failed confirmation.
        if (pending.t && valid && at - poll <= interval && at - last < 5ull * NSEC_PER_SEC &&
            !memcmp(prior, data, sizeof prior)) {
            const unsigned slot = (pending.t - 60) / 5;
            points[slot] = pending;
#if TB_APP_CPU_EVENTS
            events[slot] = pending_event;
#if defined(TB_APP_USAGE320)
            if (!slot && pending_usage.query_us && before >= pending_usage.finished)
                first_confirmed = app_event115_success(&pending_event, 0);
            if (slot == 4 && first_confirmed && app_events115_complete(points, events))
                *usage = pending_usage;
#elif defined(TB_APP_USAGE291)
            if (slot == 4 && pending_usage.query_us && before >= pending_usage.finished)
                *usage = pending_usage;
#endif
#endif
        }
#if TB_APP_CPU_EVENTS
        pending_event = (struct AppEvent115){0};
#endif
        pending.t = 0;
        last = at;
        if (!valid) continue;
        if (sample.t < seen || sample.t > 80) break;
        if (sample.t == seen) continue;
        seen = sample.t; // Consume this slot once, including failures.
        if (at - poll > interval || !tb_fresh(anchor, sample) || sample.elapsed < seen * 1000 ||
            sample.elapsed > (seen + 2) * 1000) continue;
#if defined(TB_APP_USAGE320)
        const bool first = anchor.t == 55 && seen == 60 && sample.elapsed - anchor.elapsed <= 7000;
#endif
        anchor = sample;
        const uint32_t cpu = data[0][35], speed = data[1][52];
        if (!(data[0][34] & 1) || !cpu || cpu > 150000 || sample.gpu <= 0 || !speed || speed > 100)
            continue;

        // No workload is started, even when the machine is hot or throttled.
        NSInteger thermal = -1;
        BOOL low = NO;
        uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (start < at || start >= deadline) break;
        @autoreleasepool {
            @try {
                NSProcessInfo *info = NSProcessInfo.processInfo;
                if (info) {
                    thermal = info.thermalState;
                    low = info.isLowPowerModeEnabled;
                }
            } @catch (NSException *exception) {
                (void)exception;
                thermal = -1;
            }
        }
        last = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (last < start || last >= deadline) break;
        if (last == start || last - start > interval || thermal < NSProcessInfoThermalStateNominal ||
            thermal > NSProcessInfoThermalStateCritical) continue;
        pending = (struct AppPowerPoint){seen, sample.elapsed, cpu, (uint32_t)sample.gpu, speed,
            (uint32_t)thermal, low ? 1u : 0u, (uint32_t)((last - start + 999) / 1000)};
        memcpy(prior, data, sizeof prior);
#if TB_APP_CPU_EVENTS
        // Only a confirmed predecessor permits the next query. Never sample a missing slot later.
        const unsigned slot = (seen - 60) / 5;
        if ((!slot || app_event115_success(&events[slot - 1], slot - 1)) &&
            pending.queryUs < 250000 && deadline - last > interval) {
            uint32_t remaining = 250000 - pending.queryUs;
            uint64_t earliest = last;
#if defined(TB_APP_USAGE320)
            // Run once before the IRQ baseline, never inside a delta. Reserve
            // at least one event microsecond and debit even a failed read.
            if (first && thermal <= NSProcessInfoThermalStateFair && cpu < 80000 && tb_cool(sample) &&
                !data[1][50] && speed == 100 &&
                (!(data[0][34] & 4) || (data[0][37] && data[0][37] < 43000))) {
                pending_usage = usage_read291(start, last, deadline, pending.queryUs + 1u);
                earliest = clock_gettime_nsec_np(CLOCK_MONOTONIC);
                if (earliest < last || earliest < pending_usage.finished || earliest >= deadline) break;
                if (earliest - start >= interval || deadline - earliest <= interval) continue;
                const uint32_t cost = (uint32_t)((earliest - last + 999) / 1000);
                if (cost >= remaining) continue;
                remaining -= cost;
            }
#endif
            pending_event = app_event115(&cursor, slot, deadline, remaining);
            uint64_t stop = clock_gettime_nsec_np(CLOCK_MONOTONIC);
            if (stop < earliest || stop >= deadline) break;
            if (stop - start > interval) pending_event = (struct AppEvent115){0};
#if defined(TB_APP_USAGE320)
            if (pending_event.query_us > remaining) pending_event = (struct AppEvent115){0};
            event_finished = stop;
#elif defined(TB_APP_USAGE291)
            // This last slot is consumed once even if the optional read fails.
            if (slot == 4 && app_event115_success(&pending_event, slot) &&
                thermal <= NSProcessInfoThermalStateFair && cpu < 80000 && tb_cool(sample) &&
                !data[1][50] && speed == 100 &&
                (!(data[0][34] & 4) || (data[0][37] && data[0][37] < 43000))) {
                pending_usage = usage_read291(start, stop, deadline,
                                              pending.queryUs + pending_event.query_us);
            }
#endif
            // Keep the existing Foundation close timestamp for the confirmation window.
        }
#endif
    }
}
#endif

static bool app_power_fields(char *out, size_t size, const char *suite,
                             const struct AppPowerPoint points[AppPowerCount])
{
    int used = snprintf(out, size, "%s,\"power_state\":[", suite);
    if (used < 0 || (size_t)used >= size) return false;
    for (unsigned i = 0; i < AppPowerCount; ++i) {
        const struct AppPowerPoint p = points[i];
        const char *tail = i + 1 < AppPowerCount ? "," : "]";
        int n = p.t ? snprintf(out + used, size - used, "[%u,%u,%u,%u,%u,%u,%u,%u]%s",
                              p.t, p.elapsed, p.cpu, p.gpu, p.speed, p.thermal, p.lowPower, p.queryUs, tail)
                    : snprintf(out + used, size - used, "null%s", tail);
        if (n <= 0 || (size_t)n >= size - used) return false;
        used += n;
    }
    return true;
}
