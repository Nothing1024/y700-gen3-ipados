// SPDX-License-Identifier: BSD-2-Clause-Patent
// Read the per-CPU C entry ticks published by the isolated arm_init_cpu probe.
#pragma once
#include <stdint.h>
#if !defined(TB321FU_CORE_ENTRY) || TB321FU_CORE_ENTRY != 1 || \
    !defined(TB321FU_CORE_QUERY) || TB321FU_CORE_QUERY != 1 || \
    !defined(TB321FU_CPU_START_TIMING) || TB321FU_CPU_START_TIMING != 1
#error Requires the isolated CPU startup query build
#endif

extern "C" uint64_t tb321fu_arm_entry[8][16];
namespace tb_cpu {
static inline void reportArmEntry(unsigned sample, unsigned seconds) {
    unsigned long long first[8]={};
    for(unsigned cpu=1;cpu<=7;cpu++)
        first[cpu]=__atomic_load_n(&tb321fu_arm_entry[cpu][0],__ATOMIC_ACQUIRE);
    printf("[TB321FU-CORE-ENTRY] id=%u t=%u ticks=%llu/%llu/%llu/%llu/%llu/%llu/%llu\n",
           sample,seconds,first[1],first[2],first[3],first[4],first[5],first[6],first[7]);
}
}
