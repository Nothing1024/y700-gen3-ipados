// SPDX-License-Identifier: MIT
// Host-only restriction of the first 420v experiment. Enter here only from
// the validated video-range BT.601 branch of the existing release converter.
#pragma once
#include "Tb321fuCpuVideo.h"

static inline vImage_Error tbv_small(const vImage_Buffer *y,const vImage_Buffer *c,
        const vImage_Buffer *d,const vImage_YpCbCrToARGB *matrix,const uint8_t order[4],
        uint8_t alpha,vImage_Flags flags,TbVideoObservations *seen) {
    if(y->width<16 || y->width*y->height>=2073600 || flags!=kvImageDoNotTile) {
        *seen=(TbVideoObservations){.flags=flags,.vimage=1};
        return vImageConvert_420Yp8_CbCr8ToARGB8888(y,c,d,matrix,order,alpha,flags);
    }
    return tbv_convert(y,c,d,matrix,order,alpha,flags,seen);
}
