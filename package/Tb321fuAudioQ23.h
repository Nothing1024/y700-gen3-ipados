// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// IEEE-754 bits only, so the kernel worker never needs FP state. Round to
// nearest, ties to even. Saturate finite overflow and mute NaNs and infinities.
static inline uint32_t tb_audio_float_q23(uint32_t word) {
    const unsigned exponent=(word>>23)&255u;
    if(exponent==255 || exponent<103)return 0;
    const unsigned negative=(word>>31)!=0;
    const uint32_t limit=negative?0x800000u:0x7fffffu;
    uint32_t magnitude=limit;
    if(exponent<127) {
        const unsigned shift=127-exponent;  // 1 through 24
        const uint32_t mantissa=(word&0x7fffffu)|0x800000u;
        const uint32_t half=1u<<(shift-1);
        const uint32_t remainder=mantissa&((1u<<shift)-1);
        magnitude=mantissa>>shift;
        if(remainder>half || (remainder==half && (magnitude&1)))++magnitude;
        if(magnitude>limit)magnitude=limit;
    }
    return negative?0u-magnitude:magnitude;
}
