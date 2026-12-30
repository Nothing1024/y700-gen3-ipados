// SPDX-License-Identifier: BSD-2-Clause-Patent
// Limited-range 8-bit NV12 copied into private contiguous storage. A caller
// must supply the explicit Core Video matrix attachment. Never infer it from
// the dimensions or from the RGB colour space of an underlying IOSurface.
#pragma once
#include <Accelerate/Accelerate.h>
#include <CoreFoundation/CoreFoundation.h>
#include <stdbool.h>
#include <stdint.h>

enum tb_video_matrix { TB_VIDEO_UNKNOWN, TB_VIDEO_601, TB_VIDEO_709 };

static inline enum tb_video_matrix tb_video_matrix_for(CFTypeRef tag,
                                                        CFStringRef tag601, CFStringRef tag709) {
    if (!tag || !tag601 || !tag709 || CFGetTypeID(tag) != CFStringGetTypeID() || CFEqual(tag601,tag709))
        return TB_VIDEO_UNKNOWN;
    if (CFEqual(tag,tag601)) return TB_VIDEO_601;
    if (CFEqual(tag,tag709)) return TB_VIDEO_709;
    return TB_VIDEO_UNKNOWN;
}

static inline bool tb_video_420v_bgra(enum tb_video_matrix matrix, size_t width, size_t height,
                                     uint8_t *copy, size_t copy_size, uint8_t *out, size_t out_size) {
    if ((matrix != TB_VIDEO_601 && matrix != TB_VIDEO_709) || !copy || !out ||
        !width || !height || ((width|height)&1u) || width > 16384 || height > 16384) return false;
    const size_t pixels = width*height;
    const uintptr_t y = (uintptr_t)copy, dst = (uintptr_t)out;
    if (copy_size < pixels*3/2 || out_size < pixels*4 ||
        copy_size > UINTPTR_MAX-y || out_size > UINTPTR_MAX-dst ||
        !(y+copy_size <= dst || dst+out_size <= y)) return false;
    const vImage_YpCbCrPixelRange limits = {16,128,235,240,255,0,255,1};
    const vImage_YpCbCrToARGBMatrix *coefficients = matrix == TB_VIDEO_709 ?
        kvImage_YpCbCrToARGBMatrix_ITU_R_709_2 : kvImage_YpCbCrToARGBMatrix_ITU_R_601_4;
    vImage_YpCbCrToARGB conversion;
    if (vImageConvert_YpCbCrToARGB_GenerateConversion(coefficients, &limits, &conversion,
            kvImage420Yp8_CbCr8, kvImageARGB8888, kvImageNoFlags)) return false;
    const vImage_Buffer luma = {copy,height,width,width};
    const vImage_Buffer uv = {copy+pixels,height/2,width/2,width};
    const vImage_Buffer result = {out,height,width,width*4};
    const uint8_t bgra[4] = {3,2,1,0};
    const vImage_Flags flags = pixels < 1920u*1080u ? kvImageDoNotTile : kvImageNoFlags;
    return vImageConvert_420Yp8_CbCr8ToARGB8888(&luma,&uv,&result,&conversion,bgra,255,flags) == kvImageNoError;
}
