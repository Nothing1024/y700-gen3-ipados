// SPDX-License-Identifier: BSD-2-Clause-Patent
// ARM64, application-owned packed copy of progressive x420 or 420v.
// The caller must have verified SDR BT.709 and both Left attachments.
// Matches the chroma phase observed for the recorded AVAssetReader samples.
#pragma once
#include <arm_neon.h>
#include "Tb321fuVideoLinear.h"

struct tb_x420_uv {int16x8_t u,v;};

static inline int16x8_t tb_x420_q5(uint16x8_t a,unsigned bias) {
    // Discard the six padding bits. Keep five fractional bits so horizontal
    // and vertical interpolation are exact before the matrix multiply.
    return vreinterpretq_s16_u16(vsubq_u16(vshlq_n_u16(vshrq_n_u16(a,6),5),vdupq_n_u16(bias<<5)));
}

static inline struct tb_x420_uv tb_x420_load(const uint8_t *uv,bool ten) {
    if (!ten) {
        // 8-bit video codes scaled to the same Q5 representation as P010.
        const uint8x8x2_t p=vld2_u8(uv);
        const uint8x8_t bias=vdup_n_u8(128);
        return (struct tb_x420_uv){
            vshll_n_s8(vreinterpret_s8_u8(veor_u8(p.val[0],bias)),7),
            vshll_n_s8(vreinterpret_s8_u8(veor_u8(p.val[1],bias)),7)};
    }
    const uint16x8_t a=vreinterpretq_u16_u8(vld1q_u8(uv));
    const uint16x8_t b=vreinterpretq_u16_u8(vld1q_u8(uv+16));
    return (struct tb_x420_uv){tb_x420_q5(vuzp1q_u16(a,b),512),tb_x420_q5(vuzp2q_u16(a,b),512)};
}

static inline struct tb_x420_uv tb_x420_right(const uint8_t *uv,struct tb_x420_uv a,bool edge,bool ten) {
    if (!edge) return tb_x420_load(uv+(ten?4:2),ten);
    return (struct tb_x420_uv){vextq_s16(a.u,vdupq_laneq_s16(a.u,7),1),
                               vextq_s16(a.v,vdupq_laneq_s16(a.v,7),1)};
}

static inline struct tb_x420_uv tb_x420_average(struct tb_x420_uv a,struct tb_x420_uv b) {
    return (struct tb_x420_uv){vhaddq_s16(a.u,b.u),vhaddq_s16(a.v,b.v)};
}

// BT.709 video range, Y=(code-64)*255/876 and C=(code-512)*255/896.
// Q15 multipliers with signed Q5 samples. All sums fit in signed 16 bits.
static inline void tb_x420_eight(uint8_t *dst,const uint8_t *src,int16x8_t u,int16x8_t v,bool ten) {
    const int16x8_t y=ten?tb_x420_q5(vreinterpretq_u16_u8(vld1q_u8(src)),64):
        vreinterpretq_s16_u16(vsubq_u16(vshll_n_u8(vld1_u8(src),7),vdupq_n_u16(16<<7)));
    const int16x8_t luma=vqrdmulhq_n_s16(y,9539);
    const int16x8_t blue=vaddq_s16(luma,vqrdmulhq_n_s16(u,17305));
    const int16x8_t green=vaddq_s16(luma,vaddq_s16(vqrdmulhq_n_s16(u,-1747),vqrdmulhq_n_s16(v,-4366)));
    const int16x8_t red=vaddq_s16(luma,vqrdmulhq_n_s16(v,14686));
    const uint8x8x4_t bgra={{vqrshrun_n_s16(blue,5),vqrshrun_n_s16(green,5),
                             vqrshrun_n_s16(red,5),vdup_n_u8(255)}};
    vst4_u8(dst,bgra);
}

static inline void tb_x420_line(uint8_t *dst,const uint8_t *src,struct tb_x420_uv a,struct tb_x420_uv b,bool ten) {
    const struct tb_x420_uv odd=tb_x420_average(a,b);
    tb_x420_eight(dst,src,vzip1q_s16(a.u,odd.u),vzip1q_s16(a.v,odd.v),ten);
    tb_x420_eight(dst+32,src+(ten?16:8),vzip2q_s16(a.u,odd.u),vzip2q_s16(a.v,odd.v),ten);
}

// No allocation. The last vector may overlap the preceding vector but never
// reads past the active row. The rightmost and lowest sample are replicated.
// For disjoint bands first/end are even and relative to the ORIGINAL frame.
// Interpolation across a band boundary still reads the next input row.
static inline bool tb_video_sdr709_bgra_rows(uint32_t format,bool verified_sdr709_left,
                                          size_t w,size_t h,const uint8_t *copy,size_t bytes,
                                          uint8_t *bgra,size_t stride,size_t capacity,
                                          size_t first,size_t end) {
    const bool ten=format==TB_VIDEO_X420;
    const size_t unit=ten?2:1;
    if ((!ten && format!=TB_VIDEO_420V) || !verified_sdr709_left || w<16 || !h || ((w|h)&1) ||
        first>=end || end>h || ((first|end)&1) ||
        w>16384 || h>16384 || bytes!=3*w*h*unit/2 || stride<4*w || stride>65536 ||
        capacity<(h-1)*stride+4*w || !tb_video_separate(copy,bytes,bgra,capacity)) return false;
    const size_t pitch=unit*w;
    for (size_t y=first;y<end;y+=2) {
        const uint8_t *luma=copy+pitch*y;
        const uint8_t *uv=copy+pitch*(h+y/2);
        const uint8_t *next=y+2<h?uv+pitch:uv;
        uint8_t *dst=bgra+stride*y;
        for (size_t x=0;;x+=16) {
            if (x>w-16) x=w-16;
            const bool edge=x==w-16;
            const size_t offset=unit*x;
            const struct tb_x420_uv a=tb_x420_load(uv+offset,ten),b=tb_x420_right(uv+offset,a,edge,ten);
            const struct tb_x420_uv c=tb_x420_load(next+offset,ten),d=tb_x420_right(next+offset,c,edge,ten);
            tb_x420_line(dst+4*x,luma+offset,a,b,ten);
            tb_x420_line(dst+stride+4*x,luma+pitch+offset,tb_x420_average(a,c),tb_x420_average(b,d),ten);
            if (edge) break;
        }
    }
    return true;
}

static inline bool tb_video_x420_bgra_rows(uint32_t format,bool verified_sdr709_left,
                                          size_t w,size_t h,const uint8_t *copy,size_t bytes,
                                          uint8_t *bgra,size_t stride,size_t capacity,
                                          size_t first,size_t end) {
    return format==TB_VIDEO_X420 && tb_video_sdr709_bgra_rows(format,verified_sdr709_left,
           w,h,copy,bytes,bgra,stride,capacity,first,end);
}

static inline bool tb_video_x420_bgra(uint32_t format,bool verified_sdr709_left,
                                     size_t w,size_t h,const uint8_t *copy,size_t bytes,
                                     uint8_t *bgra,size_t stride,size_t capacity) {
    return tb_video_x420_bgra_rows(format,verified_sdr709_left,w,h,copy,bytes,bgra,stride,capacity,0,h);
}
