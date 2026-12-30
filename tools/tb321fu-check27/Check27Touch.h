// SPDX-License-Identifier: BSD-2-Clause-Patent
// Foreground direct-touch delivery to UIWindow. No contact IDs or per-touch storage.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <math.h>

typedef struct {
    unsigned count, at8, at16, at33, skipped;
} Check27TouchAges;

typedef struct {
    Check27TouchAges ages;
    unsigned started, stopped;
    bool validBegin;
} Check27TouchBatch;

typedef struct {
    Check27TouchAges ages;
    unsigned mismatches, interrupted;
    double lastEvent; // monotonicity guard only, cleared on focus or geometry change
} Check27Touch;

static inline bool Check27TouchFresh(double stamp, double now, double since, double previous) {
    return since > 0 && stamp >= since && stamp > previous && stamp <= now &&
           isfinite(now) && now - stamp <= 1.;
}

static inline void Check27TouchAdd(Check27TouchBatch *batch, double stamp, double now,
                                   double since, double previous, bool began) {
    if (began) ++batch->started;
    if (!Check27TouchFresh(stamp, now, since, previous)) {
        ++batch->ages.skipped;
        return;
    }
    if (began) batch->validBegin = true;
    // Round to microseconds before applying inclusive thresholds.
    const unsigned us = (unsigned)((now - stamp) * 1000000. + .5);
    ++batch->ages.count;
    batch->ages.at8 += us >= 8000;
    batch->ages.at16 += us >= 16000;
    batch->ages.at33 += us >= 33000;
}

static inline unsigned Check27TouchSum(unsigned a, unsigned b) {
    return UINT32_MAX - a < b ? UINT32_MAX : a + b;
}

static inline void Check27TouchInterrupt(Check27Touch *s, unsigned live) {
    s->interrupted = Check27TouchSum(s->interrupted, live);
    s->lastEvent = 0;
}

static inline bool Check27TouchCommit(Check27Touch *s, Check27TouchBatch b, unsigned previous,
                                      unsigned live, double stamp, double now, double since) {
    const bool changed = b.ages.count || b.ages.skipped || b.stopped;
    const bool fresh = Check27TouchFresh(stamp, now, since, s->lastEvent);
    // A count mismatch cannot identify a lost finger, an unseen system gesture or its cause.
    if (changed && fresh && previous && previous + b.started != live + b.stopped)
        s->mismatches = Check27TouchSum(s->mismatches, 1);
    const bool use = fresh && (previous || b.validBegin);
    if (changed && use) s->lastEvent = stamp;
    Check27TouchAges *a = &s->ages;
    a->skipped = Check27TouchSum(a->skipped, b.ages.skipped);
    if (!use) a->skipped = Check27TouchSum(a->skipped, b.ages.count);
    else {
        a->count = Check27TouchSum(a->count, b.ages.count);
        a->at8 = Check27TouchSum(a->at8, b.ages.at8);
        a->at16 = Check27TouchSum(a->at16, b.ages.at16);
        a->at33 = Check27TouchSum(a->at33, b.ages.at33);
    }
    return use;
}
