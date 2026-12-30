// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included only in the on-device HD HEVC diagnostic, never the standalone app.
#pragma once
#include <sys/sysctl.h>

// Three distinct call sites. Missing system-wide counters never change the
// reader outcome. A failed gate before or after a read stops the attempt.
static BOOL observeDelivery92(struct Result *r, unsigned point, BOOL (^eligible)(void)) {
    static const uint8_t index[] = {0,1,2,3,4,5,6,7,8,9,10,12,13,15,16,17,18,19,20,21,22};
    _Static_assert(sizeof index == sizeof r->delivery[0] / sizeof(uint32_t), "delivery counters");
    if (!proceed(r, eligible)) return NO;
    uint64_t t = now();
    if (t < r->begin || t >= r->deadline) { r->stage = "deadline"; return NO; }
    uint32_t raw[24] = {0};
    size_t size = sizeof raw;
    bool present = !sysctlbyname("kern.tb321fu.vtdelivery27", raw, &size, NULL, 0) &&
                   size == sizeof raw;
    if (!proceed(r, eligible)) return NO;
    if (present) {
        for (unsigned i = 0; i < sizeof index; ++i) r->delivery[point][i] = raw[index[i]];
        r->deliveryValid[point] = true;
    }
    return YES;
}
