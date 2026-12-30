// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional v23. The caller confirms the unchanged power snapshot before publishing.
#pragma once
#include <stdint.h>

struct AppEvent115 {
    const char *stage;
    uint32_t query_us, span_us;
    uint64_t irq, ipi, timer;
    uint32_t max_irq;
#if TB_APP_IRQ_OBSERVE157
    uint32_t joint;
#endif
};

struct AppEventCursor115 {
    uint64_t start_ns, end_ns;
    uint32_t prior[8][3];
    unsigned next;
};

#if TB_APP_CPU_EVENTS && ((TARGET_OS_IOS && !TARGET_OS_SIMULATOR) || TB_APP_CPU_EVENTS_TEST)
#include <stddef.h>
#include <string.h>
#if !TB_APP_CPU_EVENTS_TEST
#include <mach/mach.h>
#include <mach/processor_info.h>
#include <time.h>
#endif

#if TB_APP_IRQ_OBSERVE157
#include "AppJoint157.h"
_Static_assert(sizeof(struct AppEvent115) == 48, "use existing arm64 padding");
#endif

// Copy only these three public counters. No per-CPU fields leave the cursor.
_Static_assert(offsetof(processor_cpu_stat_data_t, irq_ex_cnt) == 0 &&
               offsetof(processor_cpu_stat_data_t, ipi_cnt) == 4 &&
               offsetof(processor_cpu_stat_data_t, timer_cnt) == 8 &&
               PROCESSOR_CPU_STAT_COUNT * sizeof(integer_t) == sizeof(processor_cpu_stat_data_t),
               "unexpected ARM CPU statistics layout");

static struct AppEvent115 app_event115(struct AppEventCursor115 *cursor, unsigned index,
                                      uint64_t deadline_ns, uint32_t remaining_us)
{
    const struct AppEvent115 empty = {0};
    if (!cursor) return empty;
    const unsigned expected = cursor->next;
    cursor->next = 5; // A gap, error or timeout ends the optional series.
    if (index >= 5 || index != expected || !remaining_us || remaining_us > 250000)
        return empty;

    const uint64_t budget = (uint64_t)remaining_us * 1000;
    const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (!start || start >= deadline_ns) return empty;

    uint64_t check = start;
    const char *error = NULL;
    uint32_t now[8][3];
    if (index && (start <= cursor->start_ns || start < cursor->end_ns ||
                  start - cursor->start_ns > 10000000000ull)) {
        error = "clock";
    } else {
        host_t host = mach_host_self();
        if (!MACH_PORT_VALID(host)) {
            error = "host";
        } else {
            check = clock_gettime_nsec_np(CLOCK_MONOTONIC);
            if (check >= start && check < deadline_ns && check - start < budget) {
                natural_t ncpu = 0;
                processor_info_array_t info = NULL;
                mach_msg_type_number_t words = 0;
                if (host_processor_info(host, PROCESSOR_CPU_STAT, &ncpu, &info, &words)
                    != KERN_SUCCESS) {
                    error = "query";
                } else {
                    if (!info || ncpu != 8 || words != 8 * PROCESSOR_CPU_STAT_COUNT) {
                        error = "shape";
                    } else {
                        for (unsigned i = 0; i < 8; ++i)
                            memcpy(now[i], info + i * PROCESSOR_CPU_STAT_COUNT, sizeof now[i]);
                    }
                    // The returned length is in integer_t words, including on a shape error.
                    if (info && words &&
                        vm_deallocate(mach_task_self(), (vm_address_t)info,
                                      (vm_size_t)words * sizeof(*info)) != KERN_SUCCESS)
                        error = "release";
                }
            }
            if (mach_port_deallocate(mach_task_self(), host) != KERN_SUCCESS)
                error = "release";
        }
    }
    const uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (check < start || end < check || end <= start || end >= deadline_ns || end - start > budget ||
        check - start >= budget)
        return empty;
    const uint32_t us = (uint32_t)((end - start + 999) / 1000);
    if (error) return (struct AppEvent115){.stage = error, .query_us = us};

    struct AppEvent115 point = {.stage = index ? "ok" : "base", .query_us = us};
    if (index) {
        point.span_us = (uint32_t)((start - cursor->start_ns + 999) / 1000);
        for (unsigned i = 0; i < 8; ++i) {
            const uint32_t *old = cursor->prior[i];
            for (unsigned j = 0; j < 3; ++j) {
                if (now[i][j] < old[j])
                    return (struct AppEvent115){.stage = "counter", .query_us = us};
            }
            const uint32_t irq = now[i][0] - old[0];
            point.irq += irq;
            point.ipi += now[i][1] - old[1];
            point.timer += now[i][2] - old[2];
            if (irq > point.max_irq) point.max_irq = irq;
        }
        if (!point.irq) return (struct AppEvent115){.stage = "inactive", .query_us = us};
#if TB_APP_IRQ_OBSERVE157
        point.joint = joint157(cursor->prior, now);
#endif
    }

    memcpy(cursor->prior, now, sizeof now);
    cursor->start_ns = start;
    cursor->end_ns = end;
    cursor->next = index + 1;
    return point;
}
#endif
