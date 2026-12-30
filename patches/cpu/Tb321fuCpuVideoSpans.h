// SPDX-License-Identifier: MIT
// Host experiment. Verify whole chroma rows independently from each end.
// A single non-neutral sample leaves its entire 2-row pair to vImage.
#pragma once
#include "Tb321fuCpuVideoSmall.h"

static inline void tbv_gray_range(const vImage_Buffer *y,const vImage_Buffer *d,
                                  size_t first,size_t end) {
    for(size_t r=first;r<end;r++) {
        const uint8_t *src=tbv_row(y,r);
        uint8_t *dest=(uint8_t *)d->data+r*d->rowBytes;
        size_t x=0;
        for(;x+16<=y->width;x+=16) tbv_desaturate16(src+x,dest+4*x);
        if(x!=y->width) tbv_desaturate16(src+y->width-16,dest+4*(y->width-16));
    }
}

static inline vImage_Error tbv_spans(const vImage_Buffer *y,const vImage_Buffer *c,
        const vImage_Buffer *d,const vImage_YpCbCrToARGB *matrix,const uint8_t order[4],
        uint8_t alpha,vImage_Flags flags,TbVideoObservations *seen) {
    if(y->width<16 || y->width*y->height>=2073600 || flags!=kvImageDoNotTile)
        return tbv_small(y,c,d,matrix,order,alpha,flags,seen);

    size_t first=0,end=y->height;
    while(first<end && tbv_black(y,c,first)) first+=2;
    while(first<end && tbv_black(y,c,end-2)) end-=2;
    *seen=(TbVideoObservations){.top=first,.bottom=y->height-end,.flags=flags};
    size_t from=first,to=end;
    while(from<to && tbv_constant(tbv_row(c,from/2),y->width,128)) from+=2;
    while(from<to && tbv_constant(tbv_row(c,to/2-1),y->width,128)) to-=2;
    if(from<to) {
        seen->vimage=1;
        const vImage_Buffer activeY={(uint8_t *)y->data+from*y->rowBytes,to-from,y->width,y->rowBytes};
        const vImage_Buffer activeC={(uint8_t *)c->data+(from/2)*c->rowBytes,(to-from)/2,c->width,c->rowBytes};
        const vImage_Buffer activeD={(uint8_t *)d->data+from*d->rowBytes,to-from,d->width,d->rowBytes};
        vImage_Error rc=vImageConvert_420Yp8_CbCr8ToARGB8888(&activeY,&activeC,&activeD,matrix,order,alpha,flags);
        if(rc) return rc;
    } else {
        seen->neutral=first<end;
    }
#ifdef TBV_TRACE_SPANS
    TBV_TRACE_SPANS(first,from,to,end);
#endif
    tbv_fill(d,0,first);
    tbv_gray_range(y,d,first,from);
    tbv_gray_range(y,d,to,end);
    tbv_fill(d,end,y->height);
    return kvImageNoError;
}
