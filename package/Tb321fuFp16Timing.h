// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "Tb321fuLatch27.h"

namespace tb_vb25 {
// A delayed work-loop callback can race the coarse timer. Only the IRQ
// path passes a timestamp. The caller has already verified the flush,
// DMA, both pipes and any repeated-surface frame counters. No change to
// ownership or confirmation time is made here.
static inline bool relock(bool enabled, uint64_t submitted, uint64_t irq,
                          uint64_t now, uint64_t period, uint64_t poll,
                          bool &coarse) {
    if (!enabled || !poll || poll > period / 4 || irq <= submitted ||
        irq > now || now - irq > poll) return false;
    coarse = false;
    return true;
}

// A repeat may pass its first complete dual-pipe check on the 2 ms retry.
// Keep the original edge only in that narrow window, while it is still the
// latest hardware phase. This never substitutes an IRQ for confirmation.
static inline bool retryPhase(uint64_t submitted, uint64_t edge, uint64_t now,
                              uint64_t anchor, uint64_t latest, uint64_t period,
                              uint64_t poll, uint64_t elapsedNs, bool &coarse) {
    if (!poll || poll > period / 4 || edge <= submitted || now <= edge ||
        anchor != edge || latest != edge || now - edge >= period / 2 ||
        elapsedNs < 2000000 || elapsedNs >= 3000000) return false;
    coarse = false;
    return true;
}

// At 60 fps on a 120 Hz panel the latch-only IRQ can be gated for one
// intervening refresh. Permit the same two skipped polls only at an exact
// hardware phase, with the original third deadline as the fallback.
static inline bool combine(bool enabled, uint64_t &deadline, uint64_t lead,
                           uint64_t poll, uint64_t period, uint64_t anchor,
                           uint64_t now, uint64_t irq) {
    if (enabled && irq && irq == anchor && now >= irq && now - irq >= period) {
        // Addition cannot wrap because irq + period <= now. combine()
        // requires the resulting age to be strictly less than one period.
        anchor += period;
        irq = anchor;
    }
    return tb_latch27::combine(deadline, lead, poll, period, anchor, now, irq);
}
}
