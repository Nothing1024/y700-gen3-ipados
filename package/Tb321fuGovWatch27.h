// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb321fu_gov27 {
// Owned by the governor thread. Counts are per sampling round, even if
// several cores have excess idle. All durations use Mach absolute ticks.
struct Window {
    uint64_t max_span_ticks, max_lower_ticks;
    uint32_t ticks, excess_ticks, paired_ticks, max_lower_permille, incomplete_ticks;
    // Window unions use bit c for CPU c. A CPU may be in several masks
    // on different rounds. first_incomplete is one-based, zero if none.
    uint32_t unavailable_mask, regressed_mask, first_incomplete;
    uint32_t excess_mask, outside_ticks, outside_mask;
    uint32_t idle_pairs;
    uint64_t max_regressed_ticks, max_excess_ticks, max_outside_ticks;
};

class Watch {
    Window totals;
    uint64_t previous[8], pending;
    unsigned core;
    bool ready;

    // IDL2 only. Bits 0..7 mark a finite drop and 8..15 an increase
    // beyond dt + span on the last edge. Only marked origins are valid.
    uint32_t edges;
    uint64_t origin[8], lastDt;

    void observePairs(const uint64_t (&idle)[8], uint64_t dt, uint64_t span) {
        uint32_t next = 0;
        for (unsigned c = 0; c < 8; ++c) {
            const uint64_t b = previous[c], now = idle[c];
            if (b == UINT64_MAX || now == UINT64_MAX) continue;
            const bool drop = now < b;
            if (!drop && (now - b <= dt || now - b - dt <= span)) continue;
            const uint32_t bit = 1u << c;
            next |= drop ? bit : bit << 8;
            const uint32_t opposite = drop ? bit << 8 : bit;
            if (edges & opposite) {
                totals.idle_pairs |= opposite;
                // The bound is between the first and last reads. Only
                // the final span can extend it. Keep just the direction
                // when the duration sum is not representable.
                const uint64_t a = origin[c];
                if (now >= a && lastDt <= UINT64_MAX - dt &&
                    span <= UINT64_MAX - dt - lastDt && now - a <= lastDt + dt + span)
                    totals.idle_pairs |= opposite << 16;
            }
            origin[c] = b;
        }
        edges = next;
        lastDt = dt;
    }

    // The caller proves 0 < lower <= dt. Avoid 128-bit division helpers
    // even for synthesized intervals near the uint64_t limit.
    static uint32_t permille(uint64_t lower, uint64_t dt) {
        if (lower <= UINT64_MAX / 1000)
            return static_cast<uint32_t>(lower * 1000 / dt);
        uint32_t lo = 0, hi = 1000;
        while (lo < hi) {
            const uint32_t mid = (lo + hi + 1) / 2;
            // ceil(mid * dt / 1000) fits because mid <= 1000.
            const uint64_t need = (dt / 1000) * mid + ((dt % 1000) * mid + 999) / 1000;
            if (lower >= need) lo = mid;
            else hi = mid - 1;
        }
        return lo;
    }

    void baseline(const uint64_t (&idle)[8]) {
        for (unsigned c = 0; c < 8; ++c) previous[c] = idle[c];
        pending = 0;
        core = 0;
        edges = 0;
        ready = true;
    }

public:
    // Use static zero initialization or Watch watch = {}.
    void prime(const uint64_t (&idle)[8]) {
        reset();
        baseline(idle);
    }

    // A skipped poll has no new idle counters. Forget its predecessor
    // for IDL2 without touching the original GOV1 pending observation.
    void breakIdlePairs() { edges = 0; }

    void observe(const uint64_t (&idle)[8], uint64_t dt, uint64_t span, bool pairs = false) {
        if (!ready || !dt || totals.ticks == UINT32_MAX) {
            baseline(idle);
            return;
        }
        if (pairs) observePairs(idle, dt, span);
        else if (edges) breakIdlePairs();
        ++totals.ticks;
        if (span > totals.max_span_ticks) totals.max_span_ticks = span;
        uint64_t excess = 0;
        unsigned next = 0;
        bool incomplete = false;
        for (unsigned c = 0; c < 8; ++c) {
            const uint64_t before = previous[c], now = idle[c];
            previous[c] = now;
            if (before == UINT64_MAX || now == UINT64_MAX || now < before) {
                incomplete = true;
                if (before == UINT64_MAX || now == UINT64_MAX) {
                    totals.unavailable_mask |= 1u << c;
                } else {
                    totals.regressed_mask |= 1u << c;
                    const uint64_t drop = before - now;
                    if (drop > totals.max_regressed_ticks) totals.max_regressed_ticks = drop;
                }
                continue;
            }
            const uint64_t di = now - before;
            if (di > dt) {
                const uint64_t extra = di - dt;
                totals.excess_mask |= 1u << c;
                // Compare with this read's span without forming dt + span.
                if (extra > span) totals.outside_mask |= 1u << c;
                if (extra > excess) {
                    excess = extra;
                    next = c;  // ties keep the lowest index
                }
                continue;
            }
            if (c != core || pending <= span) continue;
            // Assuming accurate idle intervals on a common monotonic clock,
            // the previous read was at least pending ticks late. This read
            // was at most span ticks late. Bound the apparent busy time
            // attributable to the difference, without changing any votes.
            const uint64_t lower = pending - span;
            if (lower > dt - di) continue;
            ++totals.paired_ticks;
            if (lower > totals.max_lower_ticks) totals.max_lower_ticks = lower;
            const uint32_t ratio = permille(lower, dt);
            if (ratio > totals.max_lower_permille) totals.max_lower_permille = ratio;
        }
        if (incomplete) {
            if (!totals.first_incomplete) totals.first_incomplete = totals.ticks;
            ++totals.incomplete_ticks;
        }
        if (excess) {
            ++totals.excess_ticks;
            if (excess > totals.max_excess_ticks) totals.max_excess_ticks = excess;
            // All cores share dt and span. The largest excess also gives
            // the largest out-of-span difference for this round.
            if (excess > span) {
                ++totals.outside_ticks;
                const uint64_t outside = excess - span;
                if (outside > totals.max_outside_ticks) totals.max_outside_ticks = outside;
            }
        }
        pending = excess;
        core = next;
    }

    // Consume the view on the same thread before reset(). A fresh window
    // keeps its initial counter baseline but cannot pair across publication.
    const Window &window() const { return totals; }
    void reset() {
        // Keep reset freestanding. Aggregate assignment of this larger
        // window can turn into an out-of-line bzero on arm64e.
        edges = totals.idle_pairs = 0;
        totals.max_span_ticks = totals.max_lower_ticks = 0;
        totals.ticks = totals.excess_ticks = totals.paired_ticks = 0;
        totals.max_lower_permille = totals.incomplete_ticks = 0;
        totals.unavailable_mask = totals.regressed_mask = totals.first_incomplete = 0;
        totals.excess_mask = totals.outside_ticks = totals.outside_mask = 0;
        totals.max_regressed_ticks = totals.max_excess_ticks = totals.max_outside_ticks = 0;
        pending = 0;
        core = 0;
    }
};
} // namespace tb321fu_gov27
