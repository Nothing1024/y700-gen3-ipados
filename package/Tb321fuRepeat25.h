// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// The primary display work loop is the only writer. The live sampler can
// read concurrently. Never store a request pointer or sample MMIO here.
namespace tb_repeat25 {
enum Index { IrqChecks, FrameWaits, IrqWaits, RetryOk, ShortRetries };
static uint32_t counts[5];

static inline void add(Index i) {
    const uint32_t n=__atomic_load_n(counts+i,__ATOMIC_RELAXED);
    if(n<65535u)__atomic_store_n(counts+i,n+1,__ATOMIC_RELEASE);
}

struct Trace {
    uint64_t current, queued, tried;
    bool followup, irq, waiting;

    // Consume the previous opportunity on ANY tick, even before the power,
    // flush and timeout checks. A later timer must not take credit for it.
    void begin(uint64_t seq,bool timer,bool currentIrq) {
        current=seq;
        followup=timer && seq && queued==seq;
        queued=0;
        irq=currentIrq;
        waiting=false;
    }

    // Called after the normal ownership, counter and wrap checks. Accept
    // only 0/0 or a single-link 0/1 skew as a simple lack of progress.
    void frames(uint32_t a,uint32_t b) {
        waiting=(!a || !b) && a<=1 && b<=1;
    }

    // Consume the first failed check even on a timer, stale IRQ or fault.
    // Neither an intervening tick nor a repeated IRQ grants another attempt.
    bool firstWait() {
        if(!current || current<=tried)return false;
        tried=current;
        return irq && waiting;
    }

    // Only called when a non-late confirmation was attempted. The retry
    // is already scheduled on failure. Confirmation may have
    // cleared the original repeat state, hence the saved generation.
    __attribute__((noinline)) void finish(bool confirmed) {
        if(!current)return;
        if(irq)add(IrqChecks);
        if(confirmed) {
            if(followup)add(RetryOk);
        } else if(waiting) {
            add(FrameWaits);
            if(irq) {
                add(IrqWaits);
                queued=current;
            }
        }
    }
};
}

extern "C" void tb321fu_ipados27_repeat_stats(uint32_t out[4]) {
    // Read dependent counters first. A concurrent writer cannot make
    // RetryOk > IrqWaits or IrqWaits > min(IrqChecks, FrameWaits).
    for(unsigned i=4;i>0;--i)out[i-1]=__atomic_load_n(tb_repeat25::counts+i-1,__ATOMIC_ACQUIRE);
}

// Sample before repeat_stats(). The writer publishes this only after
// IrqWaits and only if the 1 ms timer was successfully scheduled.
extern "C" uint32_t tb321fu_ipados27_short_retries(void) {
    return __atomic_load_n(tb_repeat25::counts+tb_repeat25::ShortRetries,__ATOMIC_ACQUIRE);
}
