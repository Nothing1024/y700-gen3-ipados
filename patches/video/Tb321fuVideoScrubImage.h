// SPDX-License-Identifier: BSD-2-Clause-Patent
// Render ONLY these four application-owned fixtures. They have no matrix
// tag. Limited-range BT.709 is the explicit preview convention for this app.
#pragma once
#include <CoreGraphics/CoreGraphics.h>
#include <CoreFoundation/CoreFoundation.h>
#include <stdint.h>
#include "Tb321fuVideoScrubQueue.h"

static inline uint32_t tb_preview_crc32(const uint8_t *p,size_t n) {
    uint32_t t[256];
    for (unsigned i=0;i<256;++i) {
        uint32_t x=i;
        for (unsigned j=0;j<8;++j) x=(x>>1)^((0u-(x&1))&0xedb88320u);
        t[i]=x;
    }
    uint32_t crc=UINT32_MAX;
    for (size_t i=0;i<n;++i) crc=(crc>>8)^t[(crc^p[i])&255];
    return ~crc;
}

static inline uint8_t tb_preview_byte(int32_t q16) {
    return q16<=0?0:q16>=255*65536?255:(uint8_t)((q16+32768)/65536);
}

// The returned image owns all of its pixel storage. The caller must release
// it. Do not infer a matrix for other media from the size of a video frame.
static inline CGImageRef tb_preview_image(const uint8_t *nv12,size_t n,uint32_t *checksum) {
    if (!nv12 || n!=TB_SCRUB_PREVIEW_BYTES || !checksum) return NULL;
    const unsigned width=160,height=90,row=width*4;
    CFMutableDataRef data=CFDataCreateMutable(NULL,row*height);
    if (!data) return NULL;
    CFDataSetLength(data,row*height);
    uint8_t *rgba=CFDataGetMutableBytePtr(data);
    if (!rgba) {
        CFRelease(data);
        return NULL;
    }
    for (unsigned y=0;y<height;++y) for (unsigned x=0;x<width;++x) {
        const unsigned uv=width*height+(y/2)*width+(x&~1u);
        const int y0=(nv12[y*width+x]-16)*76309,u=nv12[uv]-128,v=nv12[uv+1]-128;
        uint8_t *out=rgba+y*row+x*4;
        out[0]=tb_preview_byte(y0+117489*v);
        out[1]=tb_preview_byte(y0-13975*u-34925*v);
        out[2]=tb_preview_byte(y0+138438*u);
        out[3]=255;
    }
    *checksum=tb_preview_crc32(rgba,row*height);
    CGColorSpaceRef color=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGDataProviderRef provider=CGDataProviderCreateWithCFData(data);
    CFRelease(data);
    CGImageRef image=NULL;
    if (color && provider)
        image=CGImageCreate(width,height,8,32,row,color,kCGBitmapByteOrder32Big|kCGImageAlphaLast,
                            provider,NULL,false,kCGRenderingIntentDefault);
    if (provider) CGDataProviderRelease(provider);
    if (color) CGColorSpaceRelease(color);
    return image;
}
