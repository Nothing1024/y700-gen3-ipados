// SPDX-License-Identifier: MIT
// Independent 420f / BT.601 experiment for tagged host fixtures only.
// This function has no entry point in the display plugin.
#pragma once
#include <arm_neon.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { int16x8_t u,v; } TbCpuUV;

static inline TbCpuUV tb_cpu_uv_data(uint8x8x2_t bytes) {
    const uint8x8_t center=vdup_n_u8(128);
    return (TbCpuUV){
        vmovl_s8(vreinterpret_s8_u8(veor_u8(bytes.val[0],center))),
        vmovl_s8(vreinterpret_s8_u8(veor_u8(bytes.val[1],center)))};
}

static inline TbCpuUV tb_cpu_uv_sum(TbCpuUV a,TbCpuUV b) {
    return (TbCpuUV){vaddq_s16(a.u,b.u),vaddq_s16(a.v,b.v)};
}

// Represent Cb and Cr in quarter steps. The last sample extends to the edge.
static inline TbCpuUV tb_cpu_uv_line(const uint8_t *uv,bool last,TbCpuUV *odd) {
    const uint8x8x2_t pair=vld2_u8(uv);
    uint8x8x2_t next;
    if(last) {
        next.val[0]=vext_u8(pair.val[0],vdup_lane_u8(pair.val[0],7),1);
        next.val[1]=vext_u8(pair.val[1],vdup_lane_u8(pair.val[1],7),1);
    } else next=vld2_u8(uv+2);
    const TbCpuUV even=tb_cpu_uv_data(pair);
    *odd=tb_cpu_uv_sum(even,tb_cpu_uv_data(next));
    return tb_cpu_uv_sum(even,even);
}

static inline uint8x8x3_t tb_cpu_uv_color(uint8x8_t luma,TbCpuUV c) {
    const int16x8_t y=vreinterpretq_s16_u16(vmovl_u8(luma));
    int32x4_t g0=vmull_n_s16(vget_low_s16(c.u),-2819);
    int32x4_t g1=vmull_high_n_s16(c.u,-2819);
    g0=vmlal_n_s16(g0,vget_low_s16(c.v),-5850);
    g1=vmlal_high_n_s16(g1,c.v,-5850);
    const int16x8_t g=vrshrn_high_n_s32(vrshrn_n_s32(g0,15),g1,15);
    return (uint8x8x3_t){{
        vqmovun_s16(vaddq_s16(y,vqrdmulhq_n_s16(c.u,14516))),
        vqmovun_s16(vaddq_s16(y,g)),
        vqmovun_s16(vaddq_s16(y,vqrdmulhq_n_s16(c.v,11485)))}};
}

static inline void tb_cpu_uv_store(const uint8_t *luma,uint8_t *out,TbCpuUV even,TbCpuUV odd) {
    const uint8x8x2_t y=vld2_u8(luma);
    const uint8x8x3_t lo=tb_cpu_uv_color(y.val[0],even),hi=tb_cpu_uv_color(y.val[1],odd);
    uint8x16x4_t bgra;
    for(unsigned i=0;i<3;++i) {
        const uint8x8x2_t both=vzip_u8(lo.val[i],hi.val[i]);
        bgra.val[i]=vcombine_u8(both.val[0],both.val[1]);
    }
    bgra.val[3]=vdupq_n_u8(255);
    vst4q_u8(out,bgra);
}

static inline bool tb_cpu_uv_extent(size_t pitch,size_t rows,size_t width,size_t size){
    return rows && width && pitch>=width && size>=width && rows-1<=(size-width)/pitch;
}

static inline bool tb_cpu_bilinear_420f(uint32_t format,size_t width,size_t height,const void *memory,size_t bytes,
       const uint8_t *luma,size_t yPitch,const uint8_t *chroma,size_t cPitch,uint8_t *out,size_t pitch,size_t capacity) {
    const uintptr_t src=(uintptr_t)memory, dst=(uintptr_t)out, y=(uintptr_t)luma, c=(uintptr_t)chroma;
    if(format!=0x34323066u || !src || !dst || width<16 || !height || (width|height)&1u ||
       width>16384 || height>16384 || bytes>UINTPTR_MAX-src || capacity>UINTPTR_MAX-dst ||
       !(src+bytes<=dst || dst+capacity<=src) || y<src || c<=y || c-src>=bytes ||
       !tb_cpu_uv_extent(yPitch,height,width,c-y) ||
       !tb_cpu_uv_extent(cPitch,height/2,width,bytes-(c-src)) ||
       !tb_cpu_uv_extent(pitch,height,4*width,capacity))return false;
    for(size_t row=0;row<height;row+=2) {
        const uint8_t *top=chroma+(row/2)*cPitch;
        const uint8_t *bottom=row+2<height?top+cPitch:top;
        for(size_t step=0;step<width;step+=16) {
            const size_t x=step+16>width?width-16:step;
            const bool last=x+16==width;
            TbCpuUV odd0,odd1;
            const TbCpuUV even0=tb_cpu_uv_line(top+x,last,&odd0);
            const TbCpuUV even1=tb_cpu_uv_line(bottom+x,last,&odd1);
            const uint8_t *a=luma+row*yPitch+x;
            uint8_t *b=out+row*pitch+4*x;
            tb_cpu_uv_store(a,b,tb_cpu_uv_sum(even0,even0),tb_cpu_uv_sum(odd0,odd0));
            tb_cpu_uv_store(a+yPitch,b+pitch,tb_cpu_uv_sum(even0,even1),tb_cpu_uv_sum(odd0,odd1));
        }
    }
    return true;
}
