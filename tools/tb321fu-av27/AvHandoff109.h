// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private to the fixed, single-IDR worker. No additional VT calls or retries.
#pragma once
#include <stdbool.h>

enum { Delivery109 = 22, Raster109 = 8 };
struct AvPoint109 {
    uint32_t delivery[Delivery109], raster[Raster109];
    bool hasDelivery, hasRaster;
};

#if TARGET_OS_IOS
// Clock both sides of the eligibility/thermal query too. The caller keeps
// reader_us and vt_us separately and uses last only as a monotonic floor.
static const char *gate109(uint64_t deadline, uint64_t *last, HD97Gate eligible) {
    uint64_t before = now_ns();
    if (!before || before < *last || before >= deadline || deadline - before > 6ull * NSEC_PER_SEC)
        return "timeout";
    BOOL active = eligible();
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    uint64_t after = now_ns();
    if (after < before || after >= deadline) return "timeout";
    *last = after;
    // read_one preserves the reason latched by eligible(), including thermal.
    if (!active) return "snapshot";
    if (state != NSProcessInfoThermalStateNominal && state != NSProcessInfoThermalStateFair)
        return "thermal";
    return NULL;
}
#endif

static const char *observe109(struct AvPoint109 *point, uint64_t deadline,
                              uint64_t *last, HD97Gate eligible) {
#if TARGET_OS_IOS
    // Exclude the two non-counter fields, original delivery words 11 and 14.
    static const uint8_t fields[] = {0,1,2,3,4,5,6,7,8,9,10,12,13,15,16,17,18,19,20,21,22,23};
    _Static_assert(sizeof fields == Delivery109 && Raster109 == 8, "Expected v12 handoff counters");
    uint32_t raw[24] = {0};
    size_t size = sizeof raw;
    const char *stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    int rc = sysctlbyname("kern.tb321fu.vtdelivery27", raw, &size, NULL, 0);
    stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    if (!rc && size == sizeof raw) {
        for (unsigned i = 0; i < Delivery109; ++i) point->delivery[i] = raw[fields[i]];
        point->hasDelivery = true;
    }

    size = sizeof point->raster;
    stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    rc = sysctlbyname("kern.tb321fu.vtraster27", point->raster, &size, NULL, 0);
    stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    point->hasRaster = !rc && size == sizeof point->raster;
#else
    (void)point;
    (void)deadline;
    (void)last;
    (void)eligible;
#endif
    return NULL;
}

static id values109(const uint32_t *words, unsigned count, bool valid) {
    if (!valid) return NSNull.null;
    NSMutableArray *values = [NSMutableArray arrayWithCapacity:count];
    for (unsigned i = 0; i < count; ++i) [values addObject:@(words[i])];
    return [values copy];
}

static NSArray *pair109(const struct AvPoint109 *point) {
    return @[values109(point->delivery, Delivery109, point->hasDelivery),
             values109(point->raster, Raster109, point->hasRaster)];
}

// These are separate, non-atomic, system-wide observations. Consistency
// does not imply that this invocation caused any counter to increase.
static bool consistent109(const struct AvPoint109 points[2]) {
    static const uint8_t shared[] = {7,8,9,10,16,5}; // indices AFTER the two omissions
    for (unsigned p = 0; p < 2; ++p) {
        if (!points[p].hasDelivery || !points[p].hasRaster) return false;
        for (unsigned i = 0; i < sizeof shared; ++i)
            if (points[p].raster[i] != points[p].delivery[shared[i]]) return false;
    }
    for (unsigned i = 0; i < Delivery109; ++i)
        if (points[1].delivery[i] < points[0].delivery[i]) return false;
    for (unsigned i = 0; i < Raster109; ++i)
        if (points[1].raster[i] < points[0].raster[i]) return false;
    return true;
}
