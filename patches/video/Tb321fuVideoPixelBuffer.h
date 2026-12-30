// SPDX-License-Identifier: BSD-2-Clause-Patent
// Adapter for a CVPixelBuffer owned by the current application. Keep the
// result private until successful return. The caller owns both lifetimes.
#pragma once
#include <CoreVideo/CVPixelBuffer.h>
#include "Tb321fuVideoLinear.h"

static inline bool tb_video_fill_pixel_buffer(const struct tb_linear_picture *picture,
                                              CVPixelBufferRef buffer) {
    if (!picture || !buffer || !picture->width || !picture->height ||
        picture->width>16384 || picture->height>16384 ||
        CVPixelBufferGetWidth(buffer)!=picture->width || CVPixelBufferGetHeight(buffer)!=picture->height ||
        CVPixelBufferGetPlaneCount(buffer)!=2) return false;
    struct tb_linear_output out={.width=picture->width,.height=picture->height,
                                 .type=CVPixelBufferGetPixelFormatType(buffer)};
    if (CVPixelBufferLockBaseAddress(buffer,0)!=kCVReturnSuccess) return false;
    bool valid=true;
    for (unsigned p=0;p<2;++p) {
        const size_t rows=CVPixelBufferGetHeightOfPlane(buffer,p);
        const size_t pitch=CVPixelBufferGetBytesPerRowOfPlane(buffer,p);
        if (rows!=(out.height>>p) || CVPixelBufferGetWidthOfPlane(buffer,p)!=(out.width>>p) ||
            !pitch || pitch>65536) {
            valid=false;
            break;
        }
        out.stride[p]=pitch;
        out.capacity[p]=rows*pitch;
        out.plane[p]=(uint8_t *)CVPixelBufferGetBaseAddressOfPlane(buffer,p);
    }
    valid=valid && tb_video_export_linear(picture,&out);
    return CVPixelBufferUnlockBaseAddress(buffer,0)==kCVReturnSuccess && valid;
}
