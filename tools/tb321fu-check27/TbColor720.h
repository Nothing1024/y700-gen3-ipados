// SPDX-License-Identifier: BSD-2-Clause-Patent
#ifndef TB_COLOR720_H
#define TB_COLOR720_H
#include <stdint.h>

#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>

// Split the 8.8 coefficients into an integer part and a signed remainder.
// 298 = 256+42, 459 = 512-53, -136 = -256+120, 541 = 512+29.
// For bytes 0..255 the three remainders lie in [-27113,28222]. The shift
// adds 128 before arithmetic division, preserving the scalar rounding.
static inline int16x8x3_t tb_color720_mix(uint8x8_t luma, int16x8_t d, int16x8_t e) {
    const int16x8_t y = vreinterpretq_s16_u16(vmovl_u8(luma));
    const int16x8_t c = vmlaq_n_s16(vdupq_n_s16(-298*16), y, 42);
    const int16x8_t g = vmlsq_n_s16(vmlaq_n_s16(c, e, 120), d, 55);
    int16x8x3_t rgb;
    rgb.val[0] = vrsraq_n_s16(vaddq_s16(y, vshlq_n_s16(e, 1)), vmlsq_n_s16(c, e, 53), 8);
    rgb.val[1] = vrsraq_n_s16(vsubq_s16(y, e), g, 8);
    rgb.val[2] = vrsraq_n_s16(vaddq_s16(y, vshlq_n_s16(d, 1)), vmlaq_n_s16(c, d, 29), 8);
    return rgb;
}
#endif

static inline uint8_t tb_color720_channel(int value) {
    return value <= 0 ? 0 : value >= 255 * 256 ? 255 : (uint8_t)((value + 128) / 256);
}

// One full-width limited-range BT.709 YUV420P row. The caller selects the
// chroma row. Each chroma plane supplies ceil(width/2) bytes. The separate
// output row holds 4*width RGBA bytes. No alignment or padding is required.
static inline void tb_color720_row(const uint8_t *y, const uint8_t *u, const uint8_t *v,
                                   uint8_t *rgba, unsigned width) {
    unsigned x = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    for (; width - x >= 16; x += 16, rgba += 64) {
        const uint8x16_t luma = vld1q_u8(y + x);
        const int16x8_t d = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(u + (x >> 1)), vdup_n_u8(128)));
        const int16x8_t e = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(v + (x >> 1)), vdup_n_u8(128)));
        const int16x8x3_t lo = tb_color720_mix(vget_low_u8(luma), vzip1q_s16(d, d), vzip1q_s16(e, e));
        const int16x8x3_t hi = tb_color720_mix(vget_high_u8(luma), vzip2q_s16(d, d), vzip2q_s16(e, e));
        uint8x16x4_t out;
        for (unsigned i = 0; i < 3; ++i)
            out.val[i] = vqmovun_high_s16(vqmovun_s16(lo.val[i]), hi.val[i]);
        out.val[3] = vdupq_n_u8(255);
        vst4q_u8(rgba, out);
    }
#endif
    for (; x < width; ++x, rgba += 4) {
        int c = 298 * (y[x] - 16), d = u[x >> 1] - 128, e = v[x >> 1] - 128;
        rgba[0] = tb_color720_channel(c + 459*e);
        rgba[1] = tb_color720_channel(c - 55*d - 136*e);
        rgba[2] = tb_color720_channel(c + 541*d);
        rgba[3] = 255;
    }
}

#if defined(__aarch64__) && defined(__ARM_NEON)
// For each channel, floor((298*(Y-16)+C+128)/256) equals
// floor((149*(Y-16)+floor(C/2)+64)/128), even for negative C.
// Center Y at 40 so 149*(Y-40) fits int16 (-5960..32035). Add the
// remaining 149*(40-16) once to each chroma term for the 2x2 block.
struct tb_color720_chroma {
    int16x8_t r, g, b, blue_extra;
};

static inline struct tb_color720_chroma tb_color720_prepare(int16x8_t d, int16x8_t e) {
    const int16x8_t bias = vdupq_n_s16(149*(40-16));
    const int16x8_t half_d = vsraq_n_s16(bias, d, 1);
    struct tb_color720_chroma c;
    // Arithmetic right shift takes the floor also for negative d or e.
    // Split floor(541d/2) into 206d + floor(d/2) and 64d to fit int16.
    c.r = vmlaq_n_s16(vsraq_n_s16(bias, e, 1), e, 229);
    c.g = vmlsq_n_s16(vmlsq_n_s16(half_d, d, 28), e, 68);
    c.b = vmlaq_n_s16(half_d, d, 206);
    c.blue_extra = vshlq_n_s16(d, 6);
    return c;
}

static inline uint8x8x3_t tb_color720_shade(uint8x8_t y, struct tb_color720_chroma c) {
    const uint16x8_t offset = vdupq_n_u16((uint16_t)(-149*40));
    const int16x8_t luma = vreinterpretq_s16_u16(vmlal_u8(offset, y, vdup_n_u8(149)));
    // Saturating the final sum preserves the byte clamp. The split blue
    // add can only overflow when d>0 and c.b>0, already clipped to 255.
    uint8x8x3_t rgb;
    rgb.val[0] = vqrshrun_n_s16(vqaddq_s16(luma, c.r), 7);
    rgb.val[1] = vqrshrun_n_s16(vqaddq_s16(luma, c.g), 7);
    rgb.val[2] = vqrshrun_n_s16(vqaddq_s16(vqaddq_s16(luma, c.blue_extra), c.b), 7);
    return rgb;
}

static inline uint8x16_t tb_color720_zip(uint8x8_t even, uint8x8_t odd) {
    const uint8x8x2_t bytes = vzip_u8(even, odd);
    return vcombine_u8(bytes.val[0], bytes.val[1]);
}

static inline uint8x16x4_t tb_color720_pair16(const uint8_t *y, struct tb_color720_chroma c) {
    const uint8x8x2_t luma = vld2_u8(y);
    const uint8x8x3_t even = tb_color720_shade(luma.val[0], c);
    const uint8x8x3_t odd = tb_color720_shade(luma.val[1], c);
    uint8x16x4_t out;
    // Fixed indices keep the three channels in registers in size builds.
    out.val[0] = tb_color720_zip(even.val[0], odd.val[0]);
    out.val[1] = tb_color720_zip(even.val[1], odd.val[1]);
    out.val[2] = tb_color720_zip(even.val[2], odd.val[2]);
    out.val[3] = vdupq_n_u8(255);
    return out;
}
#endif

// Two consecutive YUV420P luma rows sharing one chroma row. Each input Y
// supplies width bytes, each U/V ceil(width/2). The two independent output
// rows hold 4*width bytes each. No alignment or padding is required.
static inline void tb_color720_row_pair(const uint8_t *y0, const uint8_t *y1,
                                        const uint8_t *u, const uint8_t *v,
                                        uint8_t *rgba0, uint8_t *rgba1, unsigned width) {
    unsigned x = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    for (; width - x >= 16; x += 16, rgba0 += 64, rgba1 += 64) {
        const int16x8_t d = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(u + (x >> 1)), vdup_n_u8(128)));
        const int16x8_t e = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(v + (x >> 1)), vdup_n_u8(128)));
        const struct tb_color720_chroma c = tb_color720_prepare(d, e);
        vst4q_u8(rgba0, tb_color720_pair16(y0 + x, c));
        vst4q_u8(rgba1, tb_color720_pair16(y1 + x, c));
    }
#endif
    if (x < width) {
        tb_color720_row(y0 + x, u + (x >> 1), v + (x >> 1), rgba0, width - x);
        tb_color720_row(y1 + x, u + (x >> 1), v + (x >> 1), rgba1, width - x);
    }
}
#endif
