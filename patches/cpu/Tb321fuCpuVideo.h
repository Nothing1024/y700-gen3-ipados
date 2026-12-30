// SPDX-License-Identifier: MIT
// Separate macOS experiment. Only call after the original display converter
// accepts allocation, plane order, dimensions, output extent and all pitches.
// Always run the ordinary 420v algorithm when the exact shortcuts do not apply.
#pragma once
#include <TargetConditionals.h>
#if !TARGET_OS_OSX || !defined(__arm64__)
#error Experimental 420v conversion is not available to the tablet
#endif
#include "Tb321fuCpuNv12.h"
#include <Accelerate/Accelerate.h>
#include <string.h>

typedef struct {
    size_t top, bottom;
    bool neutral;
    vImage_Flags flags;
    unsigned vimage;
} TbVideoObservations;

// Compare only active bytes. A failed hint rejects a shortcut immediately.
// A successful hint alone never authorizes an alternative conversion.
static inline bool tbv_constant(const uint8_t *p,size_t n,uint8_t value) {
    if (p[0]!=value || p[n/2]!=value || p[n-1]!=value) return false;
    const uint8x16_t expected=vdupq_n_u8(value);
    uint8x16_t bad=vdupq_n_u8(0);
    size_t x=0;
    for(;x+64<=n;x+=64) {
        uint8x16x4_t b=vld1q_u8_x4(p+x);
        uint8x16_t a=vorrq_u8(veorq_u8(b.val[0],expected),veorq_u8(b.val[1],expected));
        uint8x16_t c=vorrq_u8(veorq_u8(b.val[2],expected),veorq_u8(b.val[3],expected));
        bad=vorrq_u8(bad,vorrq_u8(a,c));
    }
    for(;x+16<=n;x+=16) bad=vorrq_u8(bad,veorq_u8(vld1q_u8(p+x),expected));
    if(vmaxvq_u8(bad)) return false;
    for(;x<n;x++) if(p[x]!=value) return false;
    return true;
}

static inline const uint8_t *tbv_row(const vImage_Buffer *plane,size_t r) {
    return (const uint8_t *)plane->data+r*plane->rowBytes;
}

static inline bool tbv_black(const vImage_Buffer *y,const vImage_Buffer *c,size_t r) {
    return tbv_constant(tbv_row(y,r),y->width,16) &&
           tbv_constant(tbv_row(y,r+1),y->width,16) &&
           tbv_constant(tbv_row(c,r/2),y->width,128);
}

static inline bool tbv_gray(const vImage_Buffer *c,size_t width,size_t from,size_t to) {
    if(width<16 || tbv_row(c,(from+to)/4)[width/2]!=128 ||
       tbv_row(c,to/2-1)[width-1]!=128) return false;
    for(size_t r=from/2;r<to/2;r++)
        if(!tbv_constant(tbv_row(c,r),width,128)) return false;
    return true;
}

static inline void tbv_fill(const vImage_Buffer *d,size_t from,size_t to) {
    if(from>=to) return;
    const uint8_t black[4]={0,0,0,255};
    uint8_t *dest=(uint8_t *)d->data+from*d->rowBytes;
    if(d->rowBytes==d->width*4) memset_pattern4(dest,black,(to-from)*d->rowBytes);
    else for(size_t r=from;r<to;r++)
        memset_pattern4(dest+(r-from)*d->rowBytes,black,d->width*4);
}

static inline void tbv_desaturate16(const uint8_t *y,uint8_t *d) {
    uint8x16_t luma=vld1q_u8(y);
    int16x8_t lo=tb_cpu_y(vget_low_u8(luma),true),hi=tb_cpu_y(vget_high_u8(luma),true);
    uint8x16_t g=vqrshrun_high_n_s16(vqrshrun_n_s16(lo,5),hi,5);
    const uint8x16x4_t b={{g,g,g,vdupq_n_u8(255)}};
    vst4q_u8(d,b);
}

// Match the existing BT.601 video-range matrix and [B,G,R,A] byte order.
// Recompute complete 16-pixel groups at the right edge if necessary. The
// original area selects the flags even when full black row pairs are omitted.
static inline vImage_Error tbv_convert(const vImage_Buffer *y,const vImage_Buffer *c,
        const vImage_Buffer *d,const vImage_YpCbCrToARGB *matrix,const uint8_t order[4],
        uint8_t alpha,vImage_Flags flags,TbVideoObservations *seen) {
    size_t first=0,end=y->height;
    while(first<end && tbv_black(y,c,first)) first+=2;
    while(first<end && tbv_black(y,c,end-2)) end-=2;
    *seen=(TbVideoObservations){.top=first,.bottom=y->height-end,.flags=flags};
    if(first<end && tbv_gray(c,y->width,first,end)) {
        seen->neutral=true;
        for(size_t r=first;r<end;r++) {
            const uint8_t *src=tbv_row(y,r);
            uint8_t *dest=(uint8_t *)d->data+r*d->rowBytes;
            size_t x=0;
            for(;x+16<=y->width;x+=16) tbv_desaturate16(src+x,dest+4*x);
            if(x!=y->width) tbv_desaturate16(src+y->width-16,dest+4*(y->width-16));
        }
    } else if(first<end) {
        seen->vimage=1;
        const vImage_Buffer activeY={(uint8_t *)y->data+first*y->rowBytes,end-first,y->width,y->rowBytes};
        const vImage_Buffer activeC={(uint8_t *)c->data+(first/2)*c->rowBytes,(end-first)/2,c->width,c->rowBytes};
        const vImage_Buffer activeD={(uint8_t *)d->data+first*d->rowBytes,end-first,d->width,d->rowBytes};
        vImage_Error rc=vImageConvert_420Yp8_CbCr8ToARGB8888(&activeY,&activeC,&activeD,matrix,order,alpha,flags);
        if(rc) return rc;
    }
    tbv_fill(d,0,first);
    tbv_fill(d,end,y->height);
    return kvImageNoError;
}
