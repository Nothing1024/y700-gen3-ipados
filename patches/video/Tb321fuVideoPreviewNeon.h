// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private arm64 comparison. Preserve the standard 160x90 NV12 box average
// exactly, including ties and unaligned rows. Never process row padding.
#pragma once
#include "Tb321fuVideoPreview.h"
#include <arm_neon.h>

static inline uint8x8_t tb_average144(uint16x8_t sum) {
    // ceil(2^23 / 144) = 58255. For x = sum+72 in [72,36792],
    // the excess is x*112/(144*2^23), strictly less than 1/144.
    uint16x8_t x=vaddq_u16(sum,vdupq_n_u16(72));
    uint32x4_t a=vmull_n_u16(vget_low_u16(x),58255);
    uint32x4_t b=vmull_n_u16(vget_high_u16(x),58255);
    return vshrn_n_u16(vcombine_u16(vshrn_n_u32(a,16),vshrn_n_u32(b,16)),7);
}

static inline uint8x8_t tb_interleave_uv(uint8x8_t v) {
    return vzip1_u8(v,vext_u8(v,v,4));
}

static inline uint8x8_t tb_average8_y(const uint8_t *top,size_t stride) {
    uint16x8_t a=vdupq_n_u16(0),b=a,c=a,d=a;
    for (unsigned y=0;y<8;++y) {
        const uint8_t *r=top+y*stride;
        a=vpadalq_u8(a,vld1q_u8(r));
        b=vpadalq_u8(b,vld1q_u8(r+16));
        c=vpadalq_u8(c,vld1q_u8(r+32));
        d=vpadalq_u8(d,vld1q_u8(r+48));
    }
    return vrshrn_n_u16(vpaddq_u16(vpaddq_u16(a,b),vpaddq_u16(c,d)),6);
}

static inline uint8x8_t tb_average8_uv(const uint8_t *top,size_t stride) {
    uint16x8_t a=vdupq_n_u16(0),b=a,c=a,d=a;
    for (unsigned y=0;y<8;++y) {
        const uint8_t *r=top+y*stride;
        uint8x16x2_t uv=vld2q_u8(r),next=vld2q_u8(r+32);
        a=vpadalq_u8(a,uv.val[0]);
        b=vpadalq_u8(b,next.val[0]);
        c=vpadalq_u8(c,uv.val[1]);
        d=vpadalq_u8(d,next.val[1]);
    }
    return tb_interleave_uv(vrshrn_n_u16(vpaddq_u16(vpaddq_u16(a,b),vpaddq_u16(c,d)),6));
}

static inline uint8x8_t tb_average12_y(const uint8_t *top,size_t stride) {
    // Each interleaved load splits four groups of 12 bytes into 3x4x4.
    uint16x8_t a=vdupq_n_u16(0),b=a,c=a,d=a,e=a,f=a;
    for (unsigned y=0;y<12;++y) {
        const uint8_t *r=top+y*stride;
        uint8x16x3_t left=vld3q_u8(r),right=vld3q_u8(r+48);
        a=vpadalq_u8(a,left.val[0]);
        b=vpadalq_u8(b,left.val[1]);
        c=vpadalq_u8(c,left.val[2]);
        d=vpadalq_u8(d,right.val[0]);
        e=vpadalq_u8(e,right.val[1]);
        f=vpadalq_u8(f,right.val[2]);
    }
    return tb_average144(vpaddq_u16(vaddq_u16(vaddq_u16(a,b),c),vaddq_u16(vaddq_u16(d,e),f)));
}

static inline void tb_average12_pairs(const uint8_t *r,uint16x8_t *a,uint16x8_t *b) {
    // Three adjacent UV pairs become (U0,V1), (V0,U2), (U1,V2).
    uint8x16x3_t x=vld3q_u8(r);
    x.val[1]=vrev16q_u8(x.val[1]);
    *a=vaddw_u8(*a,vget_low_u8(x.val[0]));
    *b=vaddw_high_u8(*b,x.val[0]);
    *a=vaddw_u8(*a,vget_low_u8(x.val[1]));
    *b=vaddw_high_u8(*b,x.val[1]);
    *a=vaddw_u8(*a,vget_low_u8(x.val[2]));
    *b=vaddw_high_u8(*b,x.val[2]);
}

static inline uint8x8_t tb_average12_uv(const uint8_t *top,size_t stride) {
    uint16x8_t a=vdupq_n_u16(0),b=a,c=a,d=a;
    for (unsigned y=0;y<12;++y) {
        const uint8_t *r=top+y*stride;
        tb_average12_pairs(r,&a,&b);
        tb_average12_pairs(r+48,&c,&d);
    }
    uint16x8_t u=vpaddq_u16(vuzp1q_u16(a,b),vuzp1q_u16(c,d));
    uint16x8_t v=vpaddq_u16(vuzp2q_u16(a,b),vuzp2q_u16(c,d));
    return tb_interleave_uv(tb_average144(vpaddq_u16(u,v)));
}

static inline bool tb_preview_shrink_neon(const struct tb_preview_source *input,
                                         uint8_t *output,size_t size) {
    if (!input || size<TB_PREVIEW_SIZE ||
        !tb_video_separate(input,sizeof *input,output,TB_PREVIEW_SIZE)) return false;
    const struct tb_preview_source s=*input;
    if (s.format!=TB_VIDEO_420V || !((s.width==1280 && s.height==720) ||
                                     (s.width==1920 && s.height==1080))) return false;
    size_t used[2];
    for (unsigned p=0;p<2;++p) {
        if (s.stride[p]<s.width || s.stride[p]>16384) return false;
        used[p]=((s.height>>p)-1)*s.stride[p]+s.width;
        if (used[p]>s.capacity[p] ||
            !tb_video_separate(s.plane[p],used[p],output,TB_PREVIEW_SIZE)) return false;
    }
    if (!tb_video_separate(s.plane[0],used[0],s.plane[1],used[1])) return false;
    const unsigned scale=s.width/TB_PREVIEW_W;
    for (unsigned p=0;p<2;++p) {
        uint8_t *dest=output+p*TB_PREVIEW_Y;
        for (unsigned y=0;y<(TB_PREVIEW_H>>p);++y) {
            const uint8_t *top=s.plane[p]+s.stride[p]*(y*scale);
            for (unsigned x=0;x<TB_PREVIEW_W;x+=8) {
                const uint8_t *r=top+x*scale;
                uint8x8_t next;
                if (scale==8) next=p?tb_average8_uv(r,s.stride[p]):tb_average8_y(r,s.stride[p]);
                else next=p?tb_average12_uv(r,s.stride[p]):tb_average12_y(r,s.stride[p]);
                vst1_u8(dest+y*TB_PREVIEW_W+x,next);
            }
        }
    }
    return true;
}
