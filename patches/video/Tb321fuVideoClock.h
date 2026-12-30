// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private CPU trial. Preserve every failure including sub-microsecond reversals.
#pragma once
#include <errno.h>
#include <stdint.h>
#include <sys/resource.h>

struct tb_vcpu_time {
    uint64_t cpu_us;
    unsigned error;
};

static struct tb_vcpu_time tb_vcpu_process_time(void) {
    struct rusage value;
    if (getrusage(RUSAGE_SELF, &value))
        return (struct tb_vcpu_time){0,(unsigned)(errno ? errno : EIO)};
    if (value.ru_utime.tv_sec < 0 || value.ru_stime.tv_sec < 0 ||
        value.ru_utime.tv_usec < 0 || value.ru_stime.tv_usec < 0 ||
        value.ru_utime.tv_usec >= 1000000 || value.ru_stime.tv_usec >= 1000000 ||
        (uint64_t)value.ru_utime.tv_sec >= UINT64_MAX/2000000u ||
        (uint64_t)value.ru_stime.tv_sec >= UINT64_MAX/2000000u)
        return (struct tb_vcpu_time){0,UINT32_MAX};
    return (struct tb_vcpu_time){
        ((uint64_t)value.ru_utime.tv_sec + value.ru_stime.tv_sec)*1000000u +
        value.ru_utime.tv_usec + value.ru_stime.tv_usec,0};
}

// One signed OSStatus-sized value conveys the failed frame (zero-based),
// converter (0 vImage, 1 Q13), reason (1..9), and magnitude (capped at 999999).
static int32_t tb_vcpu_clock_error(unsigned idx, unsigned kind, unsigned reason, uint64_t magnitude) {
    const unsigned detail = magnitude > 999999 ? 999999 : (unsigned)magnitude;
    return -(int32_t)(((idx*2u + kind)*10u + reason)*1000000u + detail);
}

static int32_t tb_vcpu_elapsed(unsigned idx, unsigned kind,
                               uint64_t start, uint64_t end,
                               struct tb_vcpu_time before, struct tb_vcpu_time after,
                               uint32_t *wall_us, unsigned *cpu_us) {
    if (before.error) return tb_vcpu_clock_error(idx,kind,before.error==UINT32_MAX?8:1,
                                                before.error==UINT32_MAX?0:before.error);
    if (after.error) return tb_vcpu_clock_error(idx,kind,after.error==UINT32_MAX?9:2,
                                               after.error==UINT32_MAX?0:after.error);
    if (end < start) return tb_vcpu_clock_error(idx,kind,3,start-end);
    if (end == start) return tb_vcpu_clock_error(idx,kind,4,0);
    const uint64_t ns = end-start;
    const uint64_t us = ns/1000 + !!(ns%1000);
    if (us > 1000000) return tb_vcpu_clock_error(idx,kind,5,us-1000000);
    if (after.cpu_us < before.cpu_us) return tb_vcpu_clock_error(idx,kind,6,before.cpu_us-after.cpu_us);
    const uint64_t cpu = after.cpu_us-before.cpu_us;
    if (cpu > 8000000) return tb_vcpu_clock_error(idx,kind,7,cpu-8000000);
    *wall_us = (uint32_t)us;
    *cpu_us = (unsigned)cpu;
    return 0;
}
