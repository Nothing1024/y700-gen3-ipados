// SPDX-License-Identifier: BSD-2-Clause-Patent
#ifndef TB_COLOR27_H
#define TB_COLOR27_H
#include <stdint.h>

#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif

static inline uint8_t tb_color27_channel(int value) {
    return value <= 0 ? 0 : value >= 255 * 256 ? 255 : (uint8_t)((value + 128) / 256);
}

// Limited-range BT.709 YUV420P. Each output pixel consumes a 2x2 luma block and one U/V pair.
// The output row is independent of all input planes. No aligned loads or padding required.
static inline void tb_color27_row(const uint8_t *a, const uint8_t *b, const uint8_t *u, const uint8_t *v,
                                  uint8_t *p, unsigned width) {
    unsigned x = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    for (; width - x >= 8; x += 8, p += 32) {
        int16x8_t d = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(u+x), vdup_n_u8(128)));
        int16x8_t e = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(v+x), vdup_n_u8(128)));
        uint16x8_t sum = vpadalq_u8(vpaddlq_u8(vld1q_u8(a+2*x)), vld1q_u8(b+2*x));
        int16x8_t y = vreinterpretq_s16_u16(vrshrq_n_u16(sum, 2));
        // 298=256+42, 459=512-53, -136=-256+120, 541=512+29.
        // All signed remainders fit in [-27113,28222]. SRSRA adds each
        // rounded remainder to the integer part before unsigned saturation.
        int16x8_t c = vmlaq_n_s16(vdupq_n_s16(-298*16), y, 42);
        int16x8_t g = vaddq_s16(c, vmlsq_n_s16(vmulq_n_s16(e, 120), d, 55));
        int16x8_t r0 = vaddq_s16(y, vshlq_n_s16(e, 1));
        int16x8_t b0 = vaddq_s16(y, vshlq_n_s16(d, 1));
        uint8x8x4_t rgba;
        rgba.val[0] = vqmovun_s16(vrsraq_n_s16(r0, vmlsq_n_s16(c, e, 53), 8));
        rgba.val[1] = vqmovun_s16(vrsraq_n_s16(vsubq_s16(y, e), g, 8));
        rgba.val[2] = vqmovun_s16(vrsraq_n_s16(b0, vmlaq_n_s16(c, d, 29), 8));
        rgba.val[3] = vdup_n_u8(255);
        vst4_u8(p, rgba);
    }
#endif
    for (; x < width; ++x, p += 4) {
        int luma = (a[2*x] + a[2*x+1] + b[2*x] + b[2*x+1] + 2) / 4;
        int c = 298 * (luma - 16), d = u[x] - 128, e = v[x] - 128;
        p[0] = tb_color27_channel(c + 459*e);
        p[1] = tb_color27_channel(c - 55*d - 136*e);
        p[2] = tb_color27_channel(c + 541*d);
        p[3] = 255;
    }
}
#endif
