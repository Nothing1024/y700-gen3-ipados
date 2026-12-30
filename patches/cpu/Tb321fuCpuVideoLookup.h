// SPDX-License-Identifier: MIT
// Independent macOS comparison. Keep the 420v converter's original tiling flag
// for fully verified monochrome rows, black fills, and the colored middle.
#pragma once
#include "Tb321fuCpuVideo.h"

// The vImage Conversion and Transform headers document Planar8-to-PlanarF
// lookup of opaque 32-bit pixels. Copy BGRA bytes with no float arithmetic.
// The matrix's luma term is rounded first to Q5, then to an unsigned byte.
static inline void tbv_lookup_table(Pixel_F dest[256]) {
    _Static_assert(sizeof(Pixel_F)==4,"expected 32-bit entries");
    for(unsigned y=0;y<256;y++) {
        const unsigned q5=(9539u*(y>16?y-16:0)+128u)>>8;
        const unsigned value=(q5+16u)>>5;
        const uint8_t g=(uint8_t)(value>255?255:value);
        const uint8_t bgra[]={g,g,g,255};
        memcpy(&dest[y],bgra,sizeof(bgra));
    }
}

static inline vImage_Buffer tbv_slice(const vImage_Buffer *src,size_t first,size_t end) {
    return (vImage_Buffer){(uint8_t *)src->data+first*src->rowBytes,end-first,src->width,src->rowBytes};
}

static inline vImage_Error tbv_lut(const vImage_Buffer *y,const vImage_Buffer *c,
        const vImage_Buffer *d,const vImage_YpCbCrToARGB *matrix,const uint8_t order[4],
        uint8_t alpha,vImage_Flags flags,TbVideoObservations *seen) {
    if((((uintptr_t)d->data|d->rowBytes)&3)!=0)
        return tbv_convert(y,c,d,matrix,order,alpha,flags,seen);
    size_t first=0,end=y->height;
    while(first<end && tbv_black(y,c,first)) first+=2;
    while(first<end && tbv_black(y,c,end-2)) end-=2;
    *seen=(TbVideoObservations){.top=first,.bottom=y->height-end,.flags=flags};
    if(first<end) {
        const vImage_Buffer src=tbv_slice(y,first,end),out=tbv_slice(d,first,end);
        vImage_Error rc;
        if(tbv_gray(c,y->width,first,end)) {
            seen->neutral=true;
            Pixel_F table[256];
            tbv_lookup_table(table);
            rc=vImageLookupTable_Planar8toPlanarF(&src,&out,table,flags);
        } else {
            seen->vimage=1;
            const vImage_Buffer uv=tbv_slice(c,first/2,end/2);
            rc=vImageConvert_420Yp8_CbCr8ToARGB8888(&src,&uv,&out,matrix,order,alpha,flags);
        }
        if(rc) return rc;
    }
    const Pixel_8888 black={0,0,0,255};
    if(first) {
        const vImage_Buffer top=tbv_slice(d,0,first);
        vImage_Error rc=vImageBufferFill_ARGB8888(&top,black,flags);
        if(rc) return rc;
    }
    if(end<y->height) {
        const vImage_Buffer bottom=tbv_slice(d,end,y->height);
        return vImageBufferFill_ARGB8888(&bottom,black,flags);
    }
    return kvImageNoError;
}
