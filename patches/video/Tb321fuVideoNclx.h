// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exact colr payloads of eight SHA-verified MP4 fixtures, each 8-bit 420v.
// Keep unspecified, full-range and unrecognized values out of this path.
#pragma once
#include <CoreMedia/CMFormatDescription.h>
#include <CoreVideo/CoreVideo.h>
#include <CoreGraphics/CoreGraphics.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

static inline unsigned tb_nclx_code(const uint8_t *p,size_t n) {
    static const uint8_t bt709[11]={'n','c','l','x',0,1,0,1,0,1,0};
    static const uint8_t bt601[11]={'n','c','l','x',0,6,0,1,0,6,0};
    if (!p || n!=sizeof bt709) return 0;
    return !memcmp(p,bt709,n)?1:!memcmp(p,bt601,n)?6:0;
}

static inline bool tb_nclx_values(unsigned code,const void *values[3]) {
    if (code!=1 && code!=6) return false;
    values[0]=CVColorPrimariesGetStringForIntegerCodePoint((int)code);
    values[1]=CVTransferFunctionGetStringForIntegerCodePoint(1);
    values[2]=CVYCbCrMatrixGetStringForIntegerCodePoint((int)code);
    return values[0] && values[1] && values[2];
}

static inline bool tb_nclx_format(unsigned code,CMVideoFormatDescriptionRef format) {
    const void *expected[3];
    if (!format || !tb_nclx_values(code,expected)) return false;
    const CFStringRef keys[]={kCMFormatDescriptionExtension_ColorPrimaries,
        kCMFormatDescriptionExtension_TransferFunction,kCMFormatDescriptionExtension_YCbCrMatrix};
    for (unsigned i=0;i<3;++i) {
        CFTypeRef actual=CMFormatDescriptionGetExtension(format,keys[i]);
        if (!actual || !CFEqual(actual,expected[i])) return false;
    }
    CFTypeRef full=CMFormatDescriptionGetExtension(format,kCMFormatDescriptionExtension_FullRangeVideo);
    return !full || CFEqual(full,kCFBooleanFalse);
}

static inline bool tb_nclx_pixel(unsigned code,CVPixelBufferRef pixel) {
    const void *expected[3];
    if (!pixel || !tb_nclx_values(code,expected) ||
        CVPixelBufferGetPixelFormatType(pixel)!=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetPlaneCount(pixel)!=2) return false;
    const void *keys[]={kCVImageBufferColorPrimariesKey,kCVImageBufferTransferFunctionKey,
                        kCVImageBufferYCbCrMatrixKey};
    for (unsigned i=0;i<3;++i) {
        CFTypeRef actual=CVBufferCopyAttachment(pixel,keys[i],NULL);
        bool match=actual && CFEqual(actual,expected[i]);
        if (actual) CFRelease(actual);
        if (!match) return false;
    }
    CGColorSpaceRef native=CVImageBufferGetColorSpace(pixel);
    if (!native) return false;
    CFDictionaryRef tags=CFDictionaryCreate(NULL,keys,expected,3,&kCFTypeDictionaryKeyCallBacks,
                                           &kCFTypeDictionaryValueCallBacks);
    if (!tags) return false;
    CGColorSpaceRef space=CVImageBufferCreateColorSpaceFromAttachments(tags);
    CFRelease(tags);
    bool match=space && CFEqual(space,native);
    if (space) CGColorSpaceRelease(space);
    return match;
}
