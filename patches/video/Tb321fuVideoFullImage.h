// SPDX-License-Identifier: BSD-2-Clause-Patent
// Request one full-resolution frame from our four signed, progressive, silent
// MP4 fixtures. A caller-owned background worker supplies a cancellation gate.
// No URL, track service, player, audio or access to displayed content.
#pragma once
#include "Tb321fuVideoProfile.h"
#include "Tb321fuVideoScrub.h"
#include "Tb321fuVideoFullExpected.h"
#include <VideoToolbox/VTUtilities.h>
#include <pthread.h>

struct tb_full_result {
    CGImageRef image; // +1 if stage is zero. The caller releases it.
    unsigned stage,submitted,callbacks;
    OSStatus status;
    uint32_t crc;
    CMTime pts;
};

static inline bool tb_full_retain(void *ctx,CMSampleBufferRef sample) {
    CMSampleBufferRef *kept=ctx;
    if (*kept || !sample || !CMSampleBufferIsValid(sample) || !CMSampleBufferDataIsReady(sample) ||
        CMSampleBufferGetNumSamples(sample)!=1) return false;
    *kept=(CMSampleBufferRef)CFRetain(sample);
    return true;
}

static inline bool tb_full_clock(struct tb_full_result *r,struct tb_scrub_limit limit) {
    if (!r->stage) {
        if (limit.cancelled && limit.cancelled(limit.context)) r->stage=18;
        else if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)>=limit.deadline) r->stage=17;
    }
    return !r->stage;
}

static inline bool tb_full_pixels(struct tb_full_result *r,CVPixelBufferRef pixel,
                                  unsigned w,unsigned h,struct tb_scrub_limit limit) {
    if (!pixel || !tb_profile_matches(pixel) || CVPixelBufferGetWidth(pixel)!=w ||
        CVPixelBufferGetHeight(pixel)!=h) { r->stage=31; return false; }
    CVReturn status=CVPixelBufferLockBaseAddress(pixel,kCVPixelBufferLock_ReadOnly);
    if (status) { r->stage=32; r->status=status; return false; }
    uint32_t table[256],crc=UINT32_MAX;
    for (unsigned k=0;k<256;++k) {
        uint32_t x=k;
        for (unsigned i=0;i<8;++i) x=(x>>1)^((0u-(x&1))&0xedb88320u);
        table[k]=x;
    }
    for (unsigned p=0;p<2 && !r->stage;++p) {
        size_t stride=CVPixelBufferGetBytesPerRowOfPlane(pixel,p);
        const uint8_t *plane=CVPixelBufferGetBaseAddressOfPlane(pixel,p);
        if (!plane || stride<w || stride>16384 || CVPixelBufferGetWidthOfPlane(pixel,p)!=(w>>p) ||
            CVPixelBufferGetHeightOfPlane(pixel,p)!=(h>>p)) { r->stage=33; break; }
        for (unsigned y=0;y<(h>>p);++y) {
            if (!(y%64) && !tb_full_clock(r,limit)) break;
            const uint8_t *row=plane+stride*y;
            for (unsigned i=0;i<w;++i) crc=table[(crc^row[i])&255]^(crc>>8);
        }
    }
    status=CVPixelBufferUnlockBaseAddress(pixel,kCVPixelBufferLock_ReadOnly);
    if (!r->stage && status) { r->stage=34; r->status=status; }
    if (!r->stage) r->crc=~crc;
    return tb_full_clock(r,limit);
}

static inline struct tb_full_result tb_full_create(unsigned movie,unsigned position,
        bool disable_hardware,struct tb_scrub_limit limit) {
    struct tb_full_result result={0};
    CMSampleBufferRef sample=NULL;
    if (movie>=4 || position>=30 || pthread_main_np()) {
        result.stage=1;
        return result;
    }
    if (!tb_full_clock(&result,limit)) return result;
    struct tb_scrub *s=tb_scrub_open_mode(movie,TB_SCRUB_INDIVIDUAL,disable_hardware);
    if (!s) { result.stage=2; return result; }
    const unsigned w=s->index.width,h=s->index.height;
    if (s->index.depth!=8 || (w==1280?720u:1080u)!=h) result.stage=2;
    else if (tb_full_clock(&result,limit) && !tb_scrub_session(s)) {
        result.stage=s->stats.stage?s->stats.stage:4;
        result.status=s->stats.status;
    }
    if (!result.stage) {
        struct tb_movie_window *q=&s->window;
        q->accept=tb_full_retain;
        q->context=&sample;
        q->first=q->next=position;
        q->end=position+1;
        while (q->stats.submitted<q->end && tb_full_clock(&result,limit)) {
            tb_movie_submit(q,s->session,s->format,true);
            result.submitted=q->stats.submitted;
            result.callbacks=q->stats.callbacks;
            if (q->stats.stage) { result.stage=q->stats.stage; result.status=q->stats.status; }
        }
        if (tb_full_clock(&result,limit)) {
            OSStatus status=VTDecompressionSessionFinishDelayedFrames(s->session);
            if (!status) status=VTDecompressionSessionWaitForAsynchronousFrames(s->session);
            if (status) { result.stage=14; result.status=status; }
        }
        if (!result.stage && (!sample || q->stats.stage || q->stats.submitted!=position+1 ||
            q->stats.callbacks!=q->stats.submitted || q->stats.excluded!=position ||
            q->stats.supplied!=1 || q->stats.peak_held!=1 || q->held || q->next!=q->end))
            result.stage=16;
    }
    // No mutable decoder storage is used by the image producer below.
    tb_scrub_destroy(s);
    if (tb_full_clock(&result,limit)) {
        result.pts=CMSampleBufferGetOutputPresentationTimeStamp(sample);
        CMTime duration=CMSampleBufferGetDuration(sample);
        if (!CMTIME_IS_NUMERIC(result.pts) || !CMTIME_IS_NUMERIC(duration) ||
            CMTimeCompare(result.pts,CMTimeMake(position,30)) || CMTimeCompare(duration,CMTimeMake(1,30)))
            result.stage=30;
    }
    if (!result.stage) {
        CVImageBufferRef pixel=CMSampleBufferGetImageBuffer(sample);
        if (tb_full_pixels(&result,pixel,w,h,limit)) {
            if (result.crc!=tb_full_expected[movie][position]) result.stage=35;
            else {
                result.status=VTCreateCGImageFromCVPixelBuffer(pixel,NULL,&result.image);
                if (result.status || !result.image) result.stage=36;
                else if (CGImageGetWidth(result.image)!=w || CGImageGetHeight(result.image)!=h ||
                         CGImageGetBitsPerComponent(result.image)!=8 || CGImageGetBitsPerPixel(result.image)!=32 ||
                         !CGImageGetColorSpace(result.image) || !CVImageBufferGetColorSpace(pixel) ||
                         !CFEqual(CGImageGetColorSpace(result.image),CVImageBufferGetColorSpace(pixel)))
                    result.stage=37;
            }
        }
    }
    if (sample) CFRelease(sample);
    if (!tb_full_clock(&result,limit) && result.image) {
        CGImageRelease(result.image);
        result.image=NULL;
    }
    return result;
}
