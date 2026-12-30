// SPDX-License-Identifier: BSD-2-Clause-Patent
// One immutable five-second governor publication. Only the progress thread
// computes age. The absolute time and all per-core scratch stay in the kernel.
#pragma once
#include <stdint.h>

struct tb_gov_window {
    uint64_t end_ticks;
    uint32_t seq, window_us, ticks, max_span_us, excess_ticks, paired_ticks;
    uint32_t max_lower_us, max_lower_permille, incomplete_ticks;
    // IDL1 is a summary of the very same observations. Keep no raw time
    // stamps or per-processor histories in the archive.
    uint32_t unavailable_mask, regressed_mask, first_incomplete, max_regressed_us;
    uint32_t excess_mask, max_excess_us, outside_ticks, outside_mask, max_outside_us;
    // IDL2. Low to high bytes are drop/outside, outside/drop and the
    // respective subsets whose two outer readings fit the elapsed bound.
    uint32_t idle_pairs;
    // Private GOV2 payload, low to high halfwords: OK, failed, busy, timeout.
    uint64_t ddr_votes;
};

#ifdef __cplusplus
extern "C" {
#endif
int tb321fu_ipados27_gov2_enabled(void);
void tb321fu_ipados27_power_cpu_timed(const volatile uint32_t *mhz,
                                      const volatile uint32_t *busy,
                                      const struct tb_gov_window *window);
void tb321fu_ipados27_power_stats_timed(uint32_t out[12], struct tb_gov_window *window);
#ifdef __cplusplus
}
#endif
