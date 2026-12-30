// SPDX-License-Identifier: BSD-2-Clause-Patent
// Application-side fallback for an owned, decoded x420 or 420v image. Use with
// an independent application BGRA pool and private, reusable scratch storage.
#pragma once
#include <CoreGraphics/CGColorSpace.h>
#include <CoreMedia/CMSampleBuffer.h>
#include "Tb321fuVideoX420Buffer.h"

enum tb_x420_status {
    TB_X420_OK, TB_X420_INPUT, TB_X420_POOL_FULL, TB_X420_POOL, TB_X420_LAYOUT,
    TB_X420_COPY, TB_X420_CONVERT, TB_X420_FORMAT, TB_X420_SAMPLE
};
struct tb_x420_result {
    enum tb_x420_status status;
    CMSampleBufferRef sample; // +1 on success; the caller releases it.
};

static inline bool tb_x420_fill_bgra(CVPixelBufferRef pixel,OSType input,const uint8_t *copy,size_t capacity,
                                     size_t w,size_t h) {
    if (!pixel || w<16 || !h || w>16384 || h>16384 || ((w|h)&1) ||
        CVPixelBufferLockBaseAddress(pixel,0)!=kCVReturnSuccess) return false;
    uint8_t *out=(uint8_t *)CVPixelBufferGetBaseAddress(pixel);
    const size_t pitch=CVPixelBufferGetBytesPerRow(pixel),bytes=CVPixelBufferGetDataSize(pixel);
    bool valid=pitch>=4*w && pitch<=65536 && bytes>=pitch*h &&
               tb_video_sdr709_bgra_rows(input,true,w,h,copy,capacity,out,pitch,bytes,0,h);
    if (valid && pitch>4*w)
        for (size_t row=0;row<h;++row) memset(out+pitch*row+4*w,0,pitch-4*w);
    return CVPixelBufferUnlockBaseAddress(pixel,0)==kCVReturnSuccess && valid;
}

static inline bool tb_x420_color(CVPixelBufferRef pixel,CVPixelBufferRef image,CGColorSpaceRef rgb) {
    // Do not copy arbitrary source attachments or leave YUV data on an RGB
    // frame retrieved from the pool. The image must be a full square-pixel
    // frame. No source aperture, rotation or aspect adjustment is applied.
    CVBufferRemoveAllAttachments(pixel);
    const CVAttachmentMode mode=kCVAttachmentMode_ShouldPropagate;
    CVBufferSetAttachment(pixel,kCVImageBufferCGColorSpaceKey,rgb,mode);
    CVBufferSetAttachment(pixel,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2,mode);
    CVBufferSetAttachment(pixel,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2,mode);
    CGColorSpaceRef output=CVImageBufferGetColorSpace(pixel);
    return output && CFEqual(output,rgb) && CVImageBufferIsFlipped(pixel)==CVImageBufferIsFlipped(image) &&
           tb_x420_matches(pixel,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2) &&
           tb_x420_matches(pixel,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2);
}

// A full pool never blocks or starts conversion. Release completed samples
// before retrying. Use the original presentation time, independent of DTS.
static inline struct tb_x420_result tb_video_sdr709_create_sample(CVPixelBufferRef image,OSType expected,
        CVPixelBufferPoolRef pool,CFDictionaryRef limits,uint8_t *copy,size_t bytes,
        CMTime pts,CMTime duration) {
    struct tb_x420_result result={TB_X420_INPUT,NULL};
    if (!image || !pool || !limits || !copy || !CMTIME_IS_NUMERIC(pts) || pts.timescale<=0 ||
        !CMTIME_IS_NUMERIC(duration) || duration.timescale<=0 || duration.value<=0 || duration.epoch)
        return result;
    CFNumberRef limit=(CFNumberRef)CFDictionaryGetValue(limits,kCVPixelBufferPoolAllocationThresholdKey);
    int maxHeld=0;
    if (!limit || CFGetTypeID(limit)!=CFNumberGetTypeID() ||
        !CFNumberGetValue(limit,kCFNumberIntType,&maxHeld) || maxHeld<=0) return result;
    const size_t w=CVPixelBufferGetWidth(image),h=CVPixelBufferGetHeight(image);
    const size_t unit=expected==TB_VIDEO_X420?2:1;
    if (w<16 || !h || ((w|h)&1) || w>16384 || h>16384 || bytes!=3*w*h*unit/2 ||
        !tb_video_sdr709_profile(image,expected)) return result;
    const CGSize display=CVImageBufferGetDisplaySize(image);
    const CGRect crop=CVImageBufferGetCleanRect(image);
    CGColorSpaceRef rgb=CVImageBufferGetColorSpace(image);
    if (display.width!=w || display.height!=h || crop.origin.x || crop.origin.y ||
        crop.size.width!=w || crop.size.height!=h || !rgb || CGColorSpaceGetModel(rgb)!=kCGColorSpaceModelRGB)
        return result;
    CVPixelBufferRef pixel=NULL;
    CVReturn rc=CVPixelBufferPoolCreatePixelBufferWithAuxAttributes(NULL,pool,limits,&pixel);
    if (rc!=kCVReturnSuccess || !pixel) {
        if (pixel) CVPixelBufferRelease(pixel);
        result.status=rc==kCVReturnWouldExceedAllocationThreshold?TB_X420_POOL_FULL:TB_X420_POOL;
        return result;
    }
    CMVideoFormatDescriptionRef format=NULL;
    const CMSampleTimingInfo timing={duration,pts,kCMTimeInvalid};
    if (CVPixelBufferGetPixelFormatType(pixel)!=kCVPixelFormatType_32BGRA ||
        CVPixelBufferGetWidth(pixel)!=w || CVPixelBufferGetHeight(pixel)!=h || CVPixelBufferIsPlanar(pixel))
        result.status=TB_X420_LAYOUT;
    else if (!tb_video_copy_sdr709_reader(image,expected,w,h,copy,bytes))
        result.status=TB_X420_COPY;
    else if (!tb_x420_fill_bgra(pixel,expected,copy,bytes,w,h))
        result.status=TB_X420_CONVERT;
    else if (!tb_x420_color(pixel,image,rgb) ||
             CMVideoFormatDescriptionCreateForImageBuffer(NULL,pixel,&format) || !format)
        result.status=TB_X420_FORMAT;
    else if (CMSampleBufferCreateReadyWithImageBuffer(NULL,pixel,format,&timing,&result.sample) ||
             !result.sample || !CMSampleBufferIsValid(result.sample) || !CMSampleBufferDataIsReady(result.sample)) {
        if (result.sample) CFRelease(result.sample);
        result=(struct tb_x420_result){TB_X420_SAMPLE,NULL};
    } else result.status=TB_X420_OK;
    if (format) CFRelease(format);
    CVPixelBufferRelease(pixel);
    return result;
}

static inline struct tb_x420_result tb_video_x420_create_sample(CVPixelBufferRef image,
        CVPixelBufferPoolRef pool,CFDictionaryRef limits,uint8_t *copy,size_t bytes,
        CMTime pts,CMTime duration) {
    return tb_video_sdr709_create_sample(image,TB_VIDEO_X420,pool,limits,copy,bytes,pts,duration);
}
