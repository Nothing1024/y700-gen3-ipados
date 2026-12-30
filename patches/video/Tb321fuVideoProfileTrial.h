// SPDX-License-Identifier: BSD-2-Clause-Patent
// Twelve 160 x 90 samples only. Three private sRGB outputs and one NV12
// input. Creates no layer or window. Only writes to the owned thumbnail.
#pragma once
#include "Tb321fuVideoProfile.h"
#include "Tb321fuVideoScrubImage.h"
#include "Tb321fuVideoPreview.h"
#include "Tb321fuVideoProfileReference.h"

enum { TB_PROFILE_BYTES=TB_PREVIEW_Y*4 };
struct tb_profile_storage {
    uint8_t nv12[TB_PREVIEW_SIZE],rgba[3][TB_PROFILE_BYTES];
};
struct tb_profile_trial {
    struct tb_hd_run hd;
    struct tb_profile_storage *memory;
    CGColorSpaceRef srgb;
    CGImageRef last;
    unsigned movie,tags,checked,held,peak[2],sum[2],changed;
    uint32_t retained_crc;
    uint64_t deadline;
};

static unsigned tb_profile_flags(CVImageBufferRef image) {
    unsigned bits=0;
    const CFStringRef keys[]={kCVImageBufferYCbCrMatrixKey,kCVImageBufferColorPrimariesKey,
                              kCVImageBufferTransferFunctionKey};
    const CFStringRef values[]={kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                                kCVImageBufferColorPrimaries_ITU_R_709_2,
                                kCVImageBufferTransferFunction_ITU_R_709_2};
    for (unsigned i=0;i<3;++i) {
        CFTypeRef v=CVBufferCopyAttachment(image,keys[i],NULL);
        if (v && CFEqual(v,values[i])) bits|=1u<<i;
        if (v) CFRelease(v);
    }
    if (CVImageBufferGetColorSpace(image)) bits|=8;
    if (tb_profile_matches(image)) bits|=16;
    return bits;
}

static bool tb_profile_budget(struct tb_profile_trial *t) {
    if (tb_video_clock()>=t->deadline) tb_video_fail(&t->hd.common,16,0);
    return !t->hd.common.stage;
}

static bool tb_profile_reduce(struct tb_profile_trial *t,CVImageBufferRef image,unsigned slot) {
    struct tb_video_run *run=&t->hd.common;
    CVReturn s=CVPixelBufferLockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
    if (s) { tb_video_fail(run,12,s); return false; }
    struct tb_preview_source src={.format=CVPixelBufferGetPixelFormatType(image),
                                 .width=t->hd.clip->w,.height=t->hd.clip->h};
    for (unsigned p=0;p<2;++p) {
        src.plane[p]=CVPixelBufferGetBaseAddressOfPlane(image,p);
        src.stride[p]=CVPixelBufferGetBytesPerRowOfPlane(image,p);
        if (src.stride[p]<=16384 && CVPixelBufferGetWidthOfPlane(image,p)==(src.width>>p) &&
            CVPixelBufferGetHeightOfPlane(image,p)==(src.height>>p))
            src.capacity[p]=src.stride[p]*(src.height>>p);
    }
    bool ok=tb_preview_shrink(&src,t->memory->nv12,TB_PREVIEW_SIZE);
    s=CVPixelBufferUnlockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
    if (!ok || s) tb_video_fail(run,47,s);
    else if (tb_preview_crc32(t->memory->nv12,TB_PREVIEW_SIZE)!=tb_profile_nv12[t->movie][slot])
        tb_video_fail(run,48,0);
    return tb_profile_budget(t);
}

static CGImageRef tb_profile_reference(struct tb_profile_trial *t,CGColorSpaceRef native) {
    struct tb_video_run *run=&t->hd.common;
    CVPixelBufferRef image=NULL;
    CGImageRef output=NULL;
    CVReturn s=CVPixelBufferCreate(NULL,160,90,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                   NULL,&image);
    if (s || !image) { tb_video_fail(run,51,s); goto cleanup; }
    s=CVPixelBufferLockBaseAddress(image,0);
    if (s) { tb_video_fail(run,52,s); goto cleanup; }
    if (CVPixelBufferGetPlaneCount(image)!=2 || CVPixelBufferGetWidth(image)!=160 ||
        CVPixelBufferGetHeight(image)!=90 ||
        CVPixelBufferGetPixelFormatType(image)!=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
        tb_video_fail(run,53,0);
    for (unsigned p=0;!run->stage && p<2;++p) {
        uint8_t *dest=CVPixelBufferGetBaseAddressOfPlane(image,p);
        size_t stride=CVPixelBufferGetBytesPerRowOfPlane(image,p);
        if (!dest || stride<160 || stride>4096 || CVPixelBufferGetWidthOfPlane(image,p)!=(160u>>p) ||
            CVPixelBufferGetHeightOfPlane(image,p)!=(90u>>p)) {
            tb_video_fail(run,53,0);
            break;
        }
        for (unsigned y=0;y<(90u>>p);++y)
            memcpy(dest+y*stride,t->memory->nv12+p*TB_PREVIEW_Y+y*160,160);
    }
    s=CVPixelBufferUnlockBaseAddress(image,0);
    if (s || !native) tb_video_fail(run,54,s);
    if (!tb_profile_budget(t)) goto cleanup;
    CVBufferSetAttachment(image,kCVImageBufferCGColorSpaceKey,native,kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(image,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(image,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(image,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    if (!tb_profile_matches(image)) { tb_video_fail(run,55,0); goto cleanup; }
    OSStatus status=VTCreateCGImageFromCVPixelBuffer(image,NULL,&output);
    if (status || !output) tb_video_fail(run,56,status);
    else if (CGImageGetWidth(output)!=160 || CGImageGetHeight(output)!=90 ||
             CGImageGetBitsPerPixel(output)!=32 || CGImageGetBitsPerComponent(output)!=8 ||
             !CGImageGetColorSpace(output) || !CFEqual(CGImageGetColorSpace(output),native))
        tb_video_fail(run,57,0);
cleanup:
    if (image) CFRelease(image);
    if (output && run->stage) { CGImageRelease(output); output=NULL; }
    return output;
}

static bool tb_profile_draw(struct tb_profile_trial *t,CGImageRef image,
                            CGColorSpaceRef space,unsigned slot) {
    if (!tb_profile_budget(t)) return false;
    if (!image || slot>2 || !space) { tb_video_fail(&t->hd.common,58,0); return false; }
    uint8_t *bytes=t->memory->rgba[slot];
    memset(bytes,0,TB_PROFILE_BYTES);
    CGContextRef c=CGBitmapContextCreate(bytes,160,90,8,640,space,
                                         kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
    if (!c) { tb_video_fail(&t->hd.common,59,0); return false; }
    CGContextSetInterpolationQuality(c,kCGInterpolationNone);
    CGContextDrawImage(c,CGRectMake(0,0,160,90),image);
    CGContextRelease(c);
    for (unsigned i=3;i<TB_PROFILE_BYTES;i+=4) if (bytes[i]!=255) {
        tb_video_fail(&t->hd.common,60,0);
        return false;
    }
    return tb_profile_budget(t);
}

static bool tb_profile_compare(struct tb_profile_trial *t,CVImageBufferRef image,unsigned slot) {
    struct tb_video_run *run=&t->hd.common;
    if (t->checked!=slot || t->last) { tb_video_fail(run,49,0); return false; }
    if (!tb_profile_reduce(t,image,slot)) return false;
    CGColorSpaceRef native=CVImageBufferGetColorSpace(image);
    uint32_t crc=0;
    CGImageRef items[3]={0};
    items[0]=tb_preview_image(t->memory->nv12,TB_PREVIEW_SIZE,&crc);
    if (!items[0] || crc!=tb_profile_rgba[t->movie][slot]) {
        tb_video_fail(run,61,0); goto cleanup;
    }
    items[1]=tb_profile_preview(items[0],t->tags==31);
    if (!items[1] || !native || !CGImageGetColorSpace(items[1]) ||
        !CFEqual(CGImageGetColorSpace(items[1]),native)) {
        tb_video_fail(run,62,0); goto cleanup;
    }
    items[2]=tb_profile_reference(t,native);
    if (!items[2]) goto cleanup;
    for (unsigned i=0;i<3;++i) {
        if (i==1) {
            if (!tb_profile_draw(t,items[i],native,i)) goto cleanup;
            if (tb_preview_crc32(t->memory->rgba[i],TB_PROFILE_BYTES)!=crc) {
                tb_video_fail(run,63,0); goto cleanup;
            }
        }
        if (!tb_profile_draw(t,items[i],t->srgb,i)) goto cleanup;
        if (!i && tb_preview_crc32(t->memory->rgba[i],TB_PROFILE_BYTES)!=crc) {
            tb_video_fail(run,63,0); goto cleanup;
        }
    }
    for (unsigned j=0;j<TB_PROFILE_BYTES;++j) {
        if ((j&3)==3) continue;
        for (unsigned i=0;i<2;++i) {
            int delta=(int)t->memory->rgba[i][j]-(int)t->memory->rgba[2][j];
            unsigned d=(unsigned)(delta<0?-delta:delta);
            if (d>t->peak[i]) t->peak[i]=d;
            t->sum[i]+=d;
            if (i && d) ++t->changed;
        }
    }
    ++t->checked;
    if (slot==2) {
        t->last=items[2];
        items[2]=NULL;
        t->retained_crc=tb_preview_crc32(t->memory->rgba[2],TB_PROFILE_BYTES);
    }
cleanup:
    for (unsigned i=0;i<3;++i) if (items[i]) CGImageRelease(items[i]);
    return tb_profile_budget(t);
}

static void tb_profile_finish(struct tb_profile_trial *t) {
    if (!t->hd.common.stage && tb_profile_draw(t,t->last,t->srgb,0)) {
        if (tb_preview_crc32(t->memory->rgba[0],TB_PROFILE_BYTES)!=t->retained_crc)
            tb_video_fail(&t->hd.common,64,0);
        else t->held=1;
    }
    if (t->last) CGImageRelease(t->last);
    if (t->srgb) CGColorSpaceRelease(t->srgb);
}
