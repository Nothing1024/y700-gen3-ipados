// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the four pinned, limited-range 8-bit preview clips are supported.
// A matrix alone does not specify the RGB transfer function and primaries.
#pragma once
#include <CoreGraphics/CoreGraphics.h>
#include <CoreVideo/CoreVideo.h>
#include <stdbool.h>

static inline bool tb_profile_709(CVPixelBufferRef frame) {
    if (!frame || CVPixelBufferGetPixelFormatType(frame)!=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetPlaneCount(frame)!=2) return false;
    const CFStringRef keys[]={kCVImageBufferYCbCrMatrixKey,kCVImageBufferColorPrimariesKey,
                              kCVImageBufferTransferFunctionKey};
    const CFStringRef values[]={kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                                kCVImageBufferColorPrimaries_ITU_R_709_2,
                                kCVImageBufferTransferFunction_ITU_R_709_2};
    for (unsigned i=0;i<3;++i) {
        CFTypeRef v=CVBufferCopyAttachment(frame,keys[i],NULL);
        bool match=v && CFEqual(v,values[i]);
        if (v) CFRelease(v);
        if (!match) return false;
    }
    return true;
}

// The worker stores only an integer flag after checking all three tags and
// equality with the originating frame's color space. A retained space can be
// recreated by the UI without transferring the decoded buffer across threads.
static inline CGColorSpaceRef tb_profile_space(void) {
    const void *keys[]={kCVImageBufferYCbCrMatrixKey,kCVImageBufferColorPrimariesKey,
                        kCVImageBufferTransferFunctionKey};
    const void *values[]={kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                          kCVImageBufferColorPrimaries_ITU_R_709_2,
                          kCVImageBufferTransferFunction_ITU_R_709_2};
    CFDictionaryRef tags=CFDictionaryCreate(NULL,keys,values,3,&kCFTypeDictionaryKeyCallBacks,
                                           &kCFTypeDictionaryValueCallBacks);
    if (!tags) return NULL;
    CGColorSpaceRef result=CVImageBufferCreateColorSpaceFromAttachments(tags);
    CFRelease(tags);
    return result;
}

static inline bool tb_profile_matches(CVPixelBufferRef frame) {
    if (!tb_profile_709(frame)) return false;
    CGColorSpaceRef native=CVImageBufferGetColorSpace(frame);
    if (!native) return false;
    CGColorSpaceRef expected=tb_profile_space();
    bool match=expected && CFEqual(native,expected);
    if (expected) CGColorSpaceRelease(expected);
    return match;
}

// The input RGBA bytes were produced by *our* limited-range BT.709 YUV
// conversion. Keep the bytes unchanged and supply the matching RGB profile.
static inline CGImageRef tb_profile_preview(CGImageRef encoded,bool verified) {
    if (!verified || !encoded || CGImageGetWidth(encoded)!=160 || CGImageGetHeight(encoded)!=90 ||
        CGImageGetBitsPerComponent(encoded)!=8 || CGImageGetBitsPerPixel(encoded)!=32)
        return NULL;
    CGColorSpaceRef space=tb_profile_space();
    if (!space) return NULL;
    CGImageRef output=CGImageCreateCopyWithColorSpace(encoded,space);
    CGColorSpaceRelease(space);
    return output;
}
