// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "Tb321fuBatteryGet.h"

#ifdef __cplusplus
extern "C" {
#endif

// Latest cached measurements. A missing word is zero with its validity bit
// clear. A measured zero (including 0 mA or 0% busy) has its bit set.
//   [0] bit (i - 1) validates word i for i = 1..11.
//   [1..3] signed milli-Celsius, max of CPU D0..D3 and CPUSS, GPU, pack.
//   [4..6] pack mV, signed mA and signed mW. Preserve the firmware's sign.
//          Pack power is derived from the same round of V and I readings.
//          It is not whole-system consumption when external power is present.
//   [7] charge % in bits 0..7, external power in bit 8, status in bits 9..11.
//   [8..11] governor D0..D3, mean MHz in bits 16..31, busy % in bits 0..15.
//           ~5 s window, maximum core busy per domain from idle deltas.
//           MHz falls back to the selected level when state is unavailable.
void tb321fu_ipados27_power_stats(uint32_t out[12]);

// Producers run only at existing driver update points. The battery driver
// serializes updates with its channel lock and passes NULL on link changes.
void tb321fu_ipados27_power_battery(const Tb321fuBatteryReading *reading);
void tb321fu_ipados27_power_cpu(const volatile uint32_t *mhz,
                                 const volatile uint32_t *busy);

#ifdef __cplusplus
}
#endif
