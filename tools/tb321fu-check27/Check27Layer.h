// SPDX-License-Identifier: BSD-2-Clause-Patent
// A receipt for a paused layer. No claim about scanout, presentation PTS or hardware.
#pragma once
#include <math.h>
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool pinned, tracks, prepared, located, ready, requested, returned, received, sameTime;
    bool geometry, checked;
    uint32_t expected, actual;
} LayerReceipt;

static inline bool layerTarget(unsigned index, bool exact, int64_t value, int32_t scale, int64_t epoch) {
    return (index == 0 || index == 13) && exact && !epoch && scale > 0 && value >= 0 &&
           value <= scale && value*30 == (int64_t)index*scale;
}

static inline bool layerWithin(double now, double start) {
    return isfinite(now) && isfinite(start) && now >= start && now < start + 6.;
}

static inline bool layerMayRead(LayerReceipt r, double now, double start, double locatedAt,
                                bool active, bool paused, bool atTarget) {
    return active && paused && atTarget && r.pinned && r.tracks && r.prepared && r.located &&
           r.ready && !r.requested && layerWithin(now,start) &&
           locatedAt >= start && now >= locatedAt + .25;
}

static inline bool layerMatched(LayerReceipt r) {
    return r.pinned && r.tracks && r.prepared && r.located && r.ready && r.requested &&
           r.returned && r.received && r.sameTime && r.geometry && r.checked && r.actual == r.expected;
}
