// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <stdbool.h>
#include <stdint.h>

// Synchronous, main thread only. The gate and its context never escape.
// until_ns is the existing absolute CLOCK_MONOTONIC_RAW work deadline.
#if TB_SWDECODE_PIXEL_PREP121
#if TB_SWDECODE_PIXEL_PREP121 != 1 || TB_SWDECODE_PIXEL_HEVC118 != 1 || TB_SWDECODE_EARLY_ASSET != 1
#error "Preparation timing requires the HEVC-first pixel control with its fixed local asset"
#endif
// All wall timestamps are in CLOCK_MONOTONIC_RAW nanoseconds. The CPU
// endpoints belong to the worker only. Never substitute a missing CPU clock.
struct SWAsset121 {
    uint64_t submitted, entered, verified, begin, end, drained;
    uint64_t cpu_begin, cpu_end;
};
struct SWPrep121 {
    uint64_t gate, start, finish;
    struct SWAsset121 asset;
};
bool tb_sw_early_asset121(bool (*allowed)(void *), void *context, uint64_t until_ns,
                          struct SWAsset121 *result);
#else
bool tb_sw_early_asset85(bool (*allowed)(void *), void *context, uint64_t until_ns);
#endif
