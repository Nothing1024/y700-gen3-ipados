// SPDX-License-Identifier: BSD-2-Clause-Patent
// One self-only observation after the last v24 event. No extra snapshot or retry.
#pragma once

struct AppUsage291 {
    uint32_t numer, denom, u_usec, s_usec, query_us;
    uint64_t u0, s0, u_sec, s_sec, u1, s1, finished;
};

#if TARGET_OS_IOS
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <sys/resource.h>

static bool usage_tick291(uint64_t *last, uint64_t cap, bool done)
{
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (now < *last || now > cap || (!done && now == cap)) return false;
    *last = now;
    return true;
}

static bool usage_totals291(uint64_t *user, uint64_t *system)
{
    task_absolutetime_info_data_t task = {0};
    mach_msg_type_number_t count = TASK_ABSOLUTETIME_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_ABSOLUTETIME_INFO, (task_info_t)&task, &count)
        != KERN_SUCCESS || count != TASK_ABSOLUTETIME_INFO_COUNT) return false;
    *user = task.total_user;
    *system = task.total_system;
    return true;
}

static struct AppUsage291 usage_read291(uint64_t group, uint64_t start, uint64_t deadline,
                                        uint32_t used_us)
{
    const struct AppUsage291 empty = {0};
    const uint64_t interval = 250ull * NSEC_PER_MSEC;
    if (used_us >= 250000 || start < group || start - group >= interval ||
        start >= deadline || deadline - start <= interval) return empty;
    // The original deadline has room for the next confirmation. Keep both the
    // actual group span and the sum of individually rounded durations bounded.
    const uint64_t cap = MIN(group + interval, start + (250000 - used_us) * 1000ull);
    if (deadline - cap <= interval) return empty;
    uint64_t last = start;
    struct AppUsage291 result = {0};
    mach_timebase_info_data_t base = {0};
    struct rusage r = {0};
    if (!usage_tick291(&last, cap, false) ||
        mach_timebase_info(&base) != KERN_SUCCESS || !base.numer || !base.denom ||
        !usage_tick291(&last, cap, false) ||
        !usage_totals291(&result.u0, &result.s0) || !usage_tick291(&last, cap, false) ||
        getrusage(RUSAGE_SELF, &r) || r.ru_utime.tv_sec < 0 || r.ru_utime.tv_usec < 0 ||
        r.ru_stime.tv_sec < 0 || r.ru_stime.tv_usec < 0 || !usage_tick291(&last, cap, false) ||
        !usage_totals291(&result.u1, &result.s1) || !usage_tick291(&last, cap, true) ||
        last == start) return empty;
    // An out-of-range microsecond field is diagnostic evidence. Never normalize it.
    result.numer = base.numer;
    result.denom = base.denom;
    result.u_sec = (uint64_t)r.ru_utime.tv_sec;
    result.u_usec = (uint32_t)r.ru_utime.tv_usec;
    result.s_sec = (uint64_t)r.ru_stime.tv_sec;
    result.s_usec = (uint32_t)r.ru_stime.tv_usec;
    result.query_us = (uint32_t)((last - start + 999) / 1000);
    result.finished = last;
    return result;
}
#endif

static bool usage_fields291(char *out, size_t size, const struct AppUsage291 *p)
{
    int n = p->query_us ? snprintf(out, size, "[%u,%u,%llu,%llu,%llu,%u,%llu,%u,%llu,%llu,%u]",
        p->numer, p->denom, (unsigned long long)p->u0, (unsigned long long)p->s0,
        (unsigned long long)p->u_sec, p->u_usec, (unsigned long long)p->s_sec, p->s_usec,
        (unsigned long long)p->u1, (unsigned long long)p->s1, p->query_us)
        : snprintf(out, size, "null");
    return n > 0 && (size_t)n < size;
}
