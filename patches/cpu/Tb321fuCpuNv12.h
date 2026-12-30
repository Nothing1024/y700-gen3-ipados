// SPDX-License-Identifier: MIT
// ARM64, two complete rows of 8-bit bi-planar 4:2:0 at a time.
// Called after m2a_nv12_to_bgra has checked all extents, pitches and overlap.
#pragma once
#include <arm_neon.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// BT.601 matrix coefficients in Q13. The chroma scale is 255/254 for
// 420f and 255/224 for 420v. Convert each term to Q5 before adding.
// vqrdmulhq_s16(128*x, k) yields round(x * k / 256) in that scale.
typedef struct {
    int16x8_t blue, green, red;
} TbCpuChroma;

static inline TbCpuChroma tb_cpu_chroma(const uint8_t *src, bool video) {
    const uint8x8x2_t uv = vld2_u8(src);
    const uint8x8_t bias = vdup_n_u8(128);
    const int16x8_t u = vshll_n_s8(vreinterpret_s8_u8(veor_u8(uv.val[0], bias)), 7);
    const int16x8_t v = vshll_n_s8(vreinterpret_s8_u8(veor_u8(uv.val[1], bias)), 7);
    const TbCpuChroma c = {
        vqrdmulhq_n_s16(u, video ? 16525 : 14573),
        vaddq_s16(vqrdmulhq_n_s16(u, video ? -3209 : -2830),
                  vqrdmulhq_n_s16(v, video ? -6660 : -5873)),
        vqrdmulhq_n_s16(v, video ? 13075 : 11530)
    };
    return c;
}

static inline int16x8_t tb_cpu_y(uint8x8_t y, bool video) {
    if (!video) return vreinterpretq_s16_u16(vshll_n_u8(y, 5));
    const int16x8_t offset = vdupq_n_s16(16 << 7);
    return vqrdmulhq_n_s16(vsubq_s16(vreinterpretq_s16_u16(vshll_n_u8(y, 7)), offset), 9539);
}

// All signed intermediate sums have magnitude below 18000 in Q5.
// A single final rounded saturating narrow clips each component to [0,255].
static inline uint8x16_t tb_cpu_component(int16x8_t lo, int16x8_t hi, int16x8_t c) {
    const uint8x8_t first = vqrshrun_n_s16(vaddq_s16(lo, vzip1q_s16(c,c)), 5);
    return vqrshrun_high_n_s16(first, vaddq_s16(hi, vzip2q_s16(c,c)), 5);
}

static inline void tb_cpu_row(const uint8_t *src, uint8_t *dst, TbCpuChroma c, bool video) {
    const uint8x16_t y = vld1q_u8(src);
    const int16x8_t lo = tb_cpu_y(vget_low_u8(y), video);
    const int16x8_t hi = tb_cpu_y(vget_high_u8(y), video);
    const uint8x16x4_t bgra = {{
        tb_cpu_component(lo, hi, c.blue), tb_cpu_component(lo, hi, c.green),
        tb_cpu_component(lo, hi, c.red), vdupq_n_u8(255)
    }};
    vst4q_u8(dst, bgra);
}

// The full tiles use the existing vImage scheduling policy. On smaller
// surfaces an unaligned pointer or a padded pitch is allowed. Partial
// 16-pixel groups use the validated vImage path for the whole image.
static inline bool tb_cpu_nv12_eligible(size_t width, size_t height) {
    return width && height && !(width & 15u) && !(height & 1u) &&
           width <= 16384u && height <= 16384u && width*height < 1920u*1080u;
}

static inline void tb_cpu_nv12_rows(bool video, size_t width, size_t height,
        const uint8_t *luma, size_t y_pitch, const uint8_t *chroma, size_t uv_pitch,
        uint8_t *dest, size_t dest_pitch) {
    for (size_t row=0; row<height; row+=2) {
        const uint8_t *a=luma+row*y_pitch, *b=chroma+(row/2)*uv_pitch;
        uint8_t *d=dest+row*dest_pitch;
        for (size_t x=0; x<width; x+=16) {
            const TbCpuChroma c = tb_cpu_chroma(b+x, video);
            tb_cpu_row(a+x, d+x*4, c, video);
            tb_cpu_row(a+y_pitch+x, d+dest_pitch+x*4, c, video);
        }
    }
}
