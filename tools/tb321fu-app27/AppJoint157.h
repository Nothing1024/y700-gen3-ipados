// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional, anonymous joint concentration. No sampling, I/O, time or scheduling calls.
#pragma once
#include <stdint.h>
#if TB_APP_IRQ_OBSERVE157 != 1 || TB_APP_CPU_EVENTS != 1
#error "Joint concentration requires the v23 app event sampler"
#endif

// Result 0 denotes missing evidence. The full set trivially contributes
// 1/8 = 512/4096. Check every other nonempty subset of eight slots.
// Every product is bounded by 4096 * 8 * 8 * UINT32_MAX (< 2^48).
static uint32_t joint157(const uint32_t previous[8][3], const uint32_t current[8][3])
{
    uint32_t delta[8][3];
    uint64_t count[3] = {0};
    for (unsigned i = 0; i < 8; ++i) {
        for (unsigned j = 0; j < 3; ++j) {
            if (current[i][j] < previous[i][j]) return 0;
            delta[i][j] = current[i][j] - previous[i][j];
            count[j] += delta[i][j];
        }
    }
    if (!count[0] || !count[1] || !count[2]) return 0;

    uint32_t best = 512;
    for (unsigned mask = 1; mask < 255; ++mask) {
        uint64_t sum[3] = {0};
        unsigned slots = 0;
        for (unsigned i = 0; i < 8; ++i) {
            if (!(mask & (1u << i))) continue;
            ++slots;
            for (unsigned j = 0; j < 3; ++j) sum[j] += delta[i][j];
        }
        uint32_t floor = 4096;
        for (unsigned j = 0; j < 3; ++j) {
            const uint64_t denom = slots * count[j];
            const uint64_t numer = sum[j] * 4096;
            if (numer < (best + 1u) * denom) {
                floor = 0;
                break;
            }
            const uint32_t share = (uint32_t)(numer / denom);
            if (share < floor) floor = share;
        }
        if (floor > best) best = floor;
    }
    return best;
}
