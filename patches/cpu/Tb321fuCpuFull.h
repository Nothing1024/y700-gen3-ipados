// SPDX-License-Identifier: MIT
// Full-range NV12 only. The caller verifies the storage and all row extents.
#pragma once
#include "Tb321fuCpuNv12.h"

// R(c) = floor((c+16)/32) is the rounded Q5 chroma contribution.
// Integer 420f luma commutes with this rounding. The complement computes
// -c-1, so R(~c) == -R(c), including half-way values. Only one of the
// two unsigned, clipped magnitudes can be nonzero for any chroma lane.
static inline void tb_cpu_full_pair(int16x8_t c, uint8x16_t upper, uint8x16_t lower,
                                     uint8x16_t *a, uint8x16_t *b) {
    const uint8x8_t positive = vqrshrun_n_s16(c, 5);
    const uint8x16_t split = vqrshrun_high_n_s16(positive, vmvnq_s16(c), 5);
    const uint8x16_t add = vzip1q_u8(split, split);
    const uint8x16_t sub = vzip2q_u8(split, split);
    *a = vqsubq_u8(vqaddq_u8(upper, add), sub);
    *b = vqsubq_u8(vqaddq_u8(lower, add), sub);
}

static inline void tb_cpu_full_tile(const uint8_t *luma, size_t y_pitch, const uint8_t *uv,
                                    uint8_t *dest, size_t dest_pitch) {
    const TbCpuChroma c = tb_cpu_chroma(uv, false);
    const uint8x16_t top = vld1q_u8(luma), bottom = vld1q_u8(luma+y_pitch);
    uint8x16x4_t a, b;
    tb_cpu_full_pair(c.blue,  top, bottom, &a.val[0], &b.val[0]);
    tb_cpu_full_pair(c.green, top, bottom, &a.val[1], &b.val[1]);
    tb_cpu_full_pair(c.red,   top, bottom, &a.val[2], &b.val[2]);
    a.val[3] = b.val[3] = vdupq_n_u8(255u);
    vst4q_u8(dest, a);
    vst4q_u8(dest+dest_pitch, b);
}

static inline bool tb_cpu_full_eligible(size_t width, size_t height) {
    return width>=16u && height && !((width|height)&1u) &&
           width<=16384u && height<=16384u && width*height<1920u*1080u;
}

static inline void tb_cpu_full_rows(size_t width, size_t height,
        const uint8_t *luma, size_t y_pitch, const uint8_t *chroma, size_t uv_pitch,
        uint8_t *dest, size_t dest_pitch) {
    for (size_t row=0; row<height; row+=2) {
        const uint8_t *y = luma+row*y_pitch, *uv = chroma+(row/2)*uv_pitch;
        uint8_t *d = dest+row*dest_pitch;
        for (size_t x=0; x+16<=width; x+=16)
            tb_cpu_full_tile(y+x, y_pitch, uv+x, d+x*4, dest_pitch);
        // Width is even and >= 16. Recompute up to 14 identical pixels from
        // the last chroma-aligned group without touching any row padding.
        if (width&15u) {
            const size_t tail = width-16;
            tb_cpu_full_tile(y+tail, y_pitch, uv+tail, d+tail*4, dest_pitch);
        }
    }
}
