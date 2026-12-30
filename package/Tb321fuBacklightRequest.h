// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb321fu_bl27 {
// One atomic snapshot for the worker and its two producers. Bits 63:32 are
// the revision, 31 requests sleep, 30:16 hold 0..5000 ms and 15:0 the level.
// Level zero means keep the last completed hardware write.
// A failed power sequence may have completed only some of its writes.
constexpr uint32_t powerUnknown = 2u;
constexpr uint64_t sleepBit = 1ULL << 31;

static inline bool asleep(uint64_t request) {
    return (request & sleepBit) != 0;
}

static inline unsigned level(uint64_t request, unsigned shown) {
    const unsigned goal = request & 0xffffu;
    return goal ? goal : shown;
}

static inline uint64_t nextRevision(uint64_t request) {
    return ((request >> 32) + 1u) << 32;
}

static inline void setLevel(uint64_t *target, unsigned goal, unsigned ms) {
    uint64_t prior = __atomic_load_n(target, __ATOMIC_RELAXED);
    uint64_t next;
    do {
        // While off, defer the most recent slider value to power-on.
        next = nextRevision(prior) | (asleep(prior) ? sleepBit : (uint64_t(ms) << 16)) | goal;
    } while (!__atomic_compare_exchange_n(target, &prior, next, false,
                                          __ATOMIC_RELEASE, __ATOMIC_RELAXED));
}

static inline void setAwakeLevel(uint64_t *target, unsigned goal, unsigned ms) {
    uint64_t prior = __atomic_load_n(target, __ATOMIC_RELAXED);
    uint64_t next;
    do {
        // Positive brightness-nits from CoreBrightness wakes the lamp and applies goal.
        next = nextRevision(prior) | (uint64_t(ms) << 16) | goal;
    } while (!__atomic_compare_exchange_n(target, &prior, next, false,
                                          __ATOMIC_RELEASE, __ATOMIC_RELAXED));
}

static inline void setSleep(uint64_t *target, bool off, const uint32_t *active = nullptr) {
    uint64_t prior = __atomic_load_n(target, __ATOMIC_RELAXED);
    uint64_t next;
    do {
        if (asleep(prior) == off) {
            if (!active || __atomic_load_n(active, __ATOMIC_ACQUIRE) != powerUnknown) return;
            // Explicit retry only. Keep a concurrent slider goal or deferred level.
            next = nextRevision(prior) | (prior & 0xffffffffu);
        } else {
            // Entering sleep cancels a fade. Wake preserves any request posted
            // while asleep, including one racing this compare-and-exchange.
            next = nextRevision(prior) | (off ? sleepBit : (prior & 0xffffu));
        }
    } while (!__atomic_compare_exchange_n(target, &prior, next, false,
                                          __ATOMIC_RELEASE, __ATOMIC_RELAXED));
}
} // namespace tb321fu_bl27
