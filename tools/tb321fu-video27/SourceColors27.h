// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only for the fixed four-patch JPEG and the two 720p fixture IDRs.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <CoreVideo/CVPixelBuffer.h>
#include <ImageIO/ImageIO.h>
#include <stdbool.h>
#include <stdint.h>
#include "SourceJPEG27.h"

struct ColorCheck {
    unsigned checked, peak601, peak709;
    int lock, unlock;
    bool layout;
};

static inline void color_peak(unsigned *peak, unsigned value, unsigned expected) {
    unsigned delta = value >= expected ? value - expected : expected - value;
    if (*peak < delta) *peak = delta;
}

// Fixed dimensions bound rows to 720 and bytes per row to 16384.
// Require space through the final visible byte, independent of row padding.
static inline size_t color_span(const uint8_t *p, size_t stride, size_t row, size_t rows) {
    if (!p || !rows || rows > 720 || !row || stride < row || stride > 16384) return 0;
    size_t span = (rows - 1) * stride + row;
    return span > UINTPTR_MAX - (uintptr_t)p ? 0 : span;
}

static inline bool color_bgra(const uint8_t *p, size_t stride, size_t size, bool hd,
                              struct ColorCheck *r) {
    static const uint8_t jpeg[4][3] = {{16,16,16},{240,240,240},{216,48,48},{40,64,216}};
    // RGB references for both 1280x720 IDRs, quadrants followed by the bar.
    // Decode the fixed input with FFmpeg and scale from TV to full range
    // using in_color_matrix=bt601 or bt709. Keep 60+ pixels from all edges.
    static const uint8_t rgb601[5][3] = {
        {88,20,0},{42,106,158},{72,188,149},{249,223,159},{82,241,215}
    };
    static const uint8_t rgb709[5][3] = {
        {94,25,0},{36,103,161},{63,175,149},{252,221,156},{69,224,216}
    };
    size_t span = color_span(p, stride, hd ? 5120 : 1280, hd ? 720 : 192);
    if (!span || span > size) return false;
    for (unsigned j = 0; j < 6; ++j) for (unsigned i = 0; i < 8; ++i) {
        unsigned x = hd ? 64 + 160*i : 20 + 40*i;
        unsigned y = hd ? 60 + 120*j : 16 + 32*j;
        unsigned k = hd && !i ? 4 : 2*(j >= 3) + (i >= 4);
        const uint8_t *pixel = p + y*stride + x*4;
        if (pixel[3] != 255) return false;
        for (unsigned c = 0; c < 3; ++c) {
            color_peak(&r->peak601, pixel[2-c], hd ? rgb601[k][c] : jpeg[k][c]);
            color_peak(&r->peak709, pixel[2-c], hd ? rgb709[k][c] : jpeg[k][c]);
        }
        ++r->checked;
    }
    return true;
}

static inline bool color_nv12(CVPixelBufferRef image, struct ColorCheck *r) {
    // Video-range Y, Cb, Cr from the four source RGB triples in color_bgra.
    static const uint8_t yuv601[4][3] = {{30,128,128},{222,128,128},{100,103,202},{80,198,107}};
    static const uint8_t yuv709[4][3] = {{30,128,128},{222,128,128},{88,111,202},{76,197,111}};
    if (!CVPixelBufferIsPlanar(image) || CVPixelBufferGetPlaneCount(image) != 2) return false;
    for (unsigned n = 0; n < 2; ++n) {
        if (CVPixelBufferGetWidthOfPlane(image, n) != (320u >> n) ||
            CVPixelBufferGetHeightOfPlane(image, n) != (192u >> n)) return false;
    }
    const uint8_t *luma = CVPixelBufferGetBaseAddressOfPlane(image, 0);
    const uint8_t *uv = CVPixelBufferGetBaseAddressOfPlane(image, 1);
    size_t ys = CVPixelBufferGetBytesPerRowOfPlane(image, 0);
    size_t cs = CVPixelBufferGetBytesPerRowOfPlane(image, 1);
    size_t a = color_span(luma, ys, 320, 192), b = color_span(uv, cs, 320, 96);
    if (!a || !b || a + b > CVPixelBufferGetDataSize(image) ||
        ((uintptr_t)luma + a > (uintptr_t)uv && (uintptr_t)uv + b > (uintptr_t)luma)) return false;
    for (unsigned j = 0; j < 6; ++j) for (unsigned i = 0; i < 8; ++i) {
        unsigned x = 20 + 40*i, y = 16 + 32*j, k = 2*(j >= 3) + (i >= 4);
        uint8_t values[] = {luma[y*ys+x], uv[(y/2)*cs+x], uv[(y/2)*cs+x+1]};
        for (unsigned c = 0; c < 3; ++c) {
            color_peak(&r->peak601, values[c], yuv601[k][c]);
            color_peak(&r->peak709, values[c], yuv709[k][c]);
        }
        ++r->checked;
    }
    return true;
}

// A partial grid or invalid alpha never counts as a successful layout.
// A complete but incorrect image retains its measured peaks for diagnosis.
static inline void color_pixels(CVPixelBufferRef image, OSType wanted, unsigned codec,
                                struct ColorCheck *out) {
    if (!out) return;
    *out = (struct ColorCheck){0};
    bool hd = codec == 264 || codec == 265;
    bool bgra = wanted == kCVPixelFormatType_32BGRA;
    if (!image || (codec && !hd) || (!bgra && (hd || wanted != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)) ||
        CVPixelBufferGetPixelFormatType(image) != wanted ||
        CVPixelBufferGetWidth(image) != (hd ? 1280u : 320u) ||
        CVPixelBufferGetHeight(image) != (hd ? 720u : 192u)) return;
    out->lock = CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (out->lock) return;
    struct ColorCheck r = {0};
    if (bgra) {
        if (!CVPixelBufferIsPlanar(image))
            r.layout = color_bgra(CVPixelBufferGetBaseAddress(image), CVPixelBufferGetBytesPerRow(image),
                                  CVPixelBufferGetDataSize(image), hd, &r);
    } else r.layout = color_nv12(image, &r);
    out->unlock = CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (!out->unlock && r.layout && r.checked == 48) *out = r;
}

static inline void color_imageio(struct ColorCheck *out) {
    if (!out) return;
    *out = (struct ColorCheck){0};
    CFDataRef data = CFDataCreateWithBytesNoCopy(NULL, color_jpeg, sizeof color_jpeg, kCFAllocatorNull);
    CGImageSourceRef src = data ? CGImageSourceCreateWithData(data, NULL) : NULL;
    CFStringRef type = src ? CGImageSourceGetType(src) : NULL;
    CGImageRef image = type && CFEqual(type, CFSTR("public.jpeg")) && CGImageSourceGetCount(src) == 1 ?
        CGImageSourceCreateImageAtIndex(src, 0, NULL) : NULL;
    if (image && CGImageGetWidth(image) == 320 && CGImageGetHeight(image) == 192) {
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef ctx = space ? CGBitmapContextCreate(NULL, 320, 192, 8, 1280, space,
            (CGBitmapInfo)kCGBitmapByteOrder32Little | (CGBitmapInfo)kCGImageAlphaPremultipliedFirst) : NULL;
        if (ctx) {
            CGContextSetBlendMode(ctx, kCGBlendModeCopy);
            CGContextDrawImage(ctx, CGRectMake(0, 0, 320, 192), image);
            struct ColorCheck r = {0};
            if (CGBitmapContextGetBytesPerRow(ctx) == 1280 &&
                color_bgra(CGBitmapContextGetData(ctx), 1280, 1280*192, false, &r) && r.checked == 48) {
                r.layout = true;
                *out = r;
            }
            CGContextRelease(ctx);
        }
        if (space) CGColorSpaceRelease(space);
    }
    if (image) CGImageRelease(image);
    if (src) CFRelease(src);
    if (data) CFRelease(data);
}
