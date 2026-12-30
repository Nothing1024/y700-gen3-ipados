// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb_latch27 {
// A healthy VBlank IRQ already checks for completion at the edge. For one
// fresh phase only, replace the two pre-edge timer polls with the existing
// nominal third deadline. A missing IRQ still gets that timer, then normal
// fine polling. The caller must not mark it as an early coarse wake.
static inline bool combine(uint64_t &deadline, uint64_t lead, uint64_t poll,
                           uint64_t period, uint64_t anchor, uint64_t now,
                           uint64_t irq) {
    if (!irq || !poll || poll > UINT64_MAX / 2 || lead != 2 * poll ||
        anchor < irq || anchor - irq > poll || now < anchor ||
        now - irq >= period || deadline <= now || deadline > UINT64_MAX - lead)
        return false;
    const uint64_t edge = deadline + lead;
    if (edge - anchor != period) return false;
    deadline = edge;
    return true;
}
}
