// SPDX-License-Identifier: BSD-2-Clause-Patent
// Application-owned, pinned silent movies only. Output is an in-process,
// display-ordered sequence of borrowed image samples. No screen or audio sink.
#pragma once
#include "Tb321fuVideoMp4Memory.h"
#include "Tb321fuVideoSample.h"
#include <CoreMedia/CMFormatDescriptionBridge.h>
#include <VideoToolbox/VTDecompressionSession.h>
#include <VideoToolbox/VTDecompressionProperties.h>

typedef bool (*tb_movie_accept)(void *, CMSampleBufferRef);

struct tb_movie_window_stats {
    unsigned stage;
    OSStatus status;
    unsigned submitted, callbacks, excluded, excluded_images, supplied, peak_held;
};

struct tb_movie_window {
    const struct tb_movie_index *movie;
    struct tb_movie_window_stats stats;
    tb_movie_accept accept;
    void *context;
    unsigned first, next, end, held;
    CMSampleBufferRef pending[30];
    OSType type;
};

static inline void tb_movie_error(struct tb_movie_window *q, unsigned stage, OSStatus status) {
    if (!q->stats.stage) {
        q->stats.stage=stage;
        q->stats.status=status;
    }
}

// With the two asynchronous/temporal flags clear, each call receives exactly
// one result before DecodeFrame returns. Retain at most two *future* images
// for I-B-B-B-P, while the current image is handed to the client.
static inline void tb_movie_receive(void *context, void *source, OSStatus status,
                                    VTDecodeInfoFlags flags, CVImageBufferRef image,
                                    CMTime pts, CMTime duration) {
    struct tb_movie_window *q=context;
    const struct tb_movie_index *m=q->movie;
    const unsigned i=q->stats.callbacks++;
    if (q->stats.stage) return;
    if (status || i>=30 || i+1!=q->stats.submitted || source!=m->picture+i) {
        tb_movie_error(q,9,status);
        return;
    }
    const unsigned slot=(unsigned)m->picture[i].pts/m->duration;
    if (slot<q->first || slot>=q->end) {
        ++q->stats.excluded;
        q->stats.excluded_images+=image!=NULL;
        return;
    }
    if (!image || (flags&kVTDecodeInfo_FrameDropped) || slot<q->next || q->pending[slot] ||
        !CMTIME_IS_NUMERIC(pts) || !CMTIME_IS_NUMERIC(duration) ||
        CMTimeCompare(pts,CMTimeMake(m->picture[i].pts,m->timescale)) ||
        CMTimeCompare(duration,CMTimeMake(m->duration,m->timescale)) ||
        CVPixelBufferGetWidth(image)!=m->width || CVPixelBufferGetHeight(image)!=m->height ||
        CVPixelBufferGetPixelFormatType(image)!=q->type || CVPixelBufferGetPlaneCount(image)!=2) {
        tb_movie_error(q,10,0);
        return;
    }
    if (q->held>=2 && slot!=q->next) {
        tb_movie_error(q,11,0);
        return;
    }
    q->pending[slot]=tb_video_create_output_sample(image,pts,duration);
    if (!q->pending[slot]) {
        tb_movie_error(q,12,0);
        return;
    }
    ++q->held;
    if (q->held>q->stats.peak_held) q->stats.peak_held=q->held;
    while (q->next<q->end && q->pending[q->next]) {
        CMSampleBufferRef sample=q->pending[q->next];
        if (!q->accept(q->context,sample)) {
            tb_movie_error(q,13,0);
            return;
        }
        q->pending[q->next++]=NULL;
        --q->held;
        ++q->stats.supplied;
        CFRelease(sample);
    }
}

static inline void tb_movie_submit(struct tb_movie_window *q, VTDecompressionSessionRef session,
                                   CMVideoFormatDescriptionRef format, bool omit_excluded) {
    const struct tb_movie_index *m=q->movie;
    const unsigned n=q->stats.submitted;
    const struct tb_movie_picture *p=m->picture+n;
    const unsigned slot=(unsigned)p->pts/m->duration;
    const bool hidden=slot<q->first || slot>=q->end;
    const CMSampleTimingInfo timing={CMTimeMake(m->duration,m->timescale),
        CMTimeMake(p->pts,m->timescale),CMTimeMake(p->dts,m->timescale)};
    CMBlockBufferRef block=NULL;
    CMSampleBufferRef sample=NULL;
    OSStatus status=CMBlockBufferCreateWithMemoryBlock(NULL,(void *)p->bytes.p,p->bytes.n,
        kCFAllocatorNull,NULL,0,p->bytes.n,0,&block);
    if (status || !block) tb_movie_error(q,5,status);
    if (!q->stats.stage) {
        status=CMSampleBufferCreateReady(NULL,block,format,1,1,&timing,1,&p->bytes.n,&sample);
        if (status || !sample) tb_movie_error(q,6,status);
    }
    if (!q->stats.stage && n) {
        CFArrayRef entries=CMSampleBufferGetSampleAttachmentsArray(sample,true);
        if (!entries || CFArrayGetCount(entries)!=1) tb_movie_error(q,7,0);
        else {
            CFMutableDictionaryRef item=(CFMutableDictionaryRef)CFArrayGetValueAtIndex(entries,0);
            if (!item) tb_movie_error(q,7,0);
            else CFDictionarySetValue(item,kCMSampleAttachmentKey_NotSync,kCFBooleanTrue);
        }
    }
    if (!q->stats.stage) {
        ++q->stats.submitted;
        VTDecodeInfoFlags flags=0;
        const VTDecodeFrameFlags mode=hidden && omit_excluded?kVTDecodeFrame_DoNotOutputFrame:0;
        status=VTDecompressionSessionDecodeFrame(session,sample,mode,(void *)p,&flags);
        if (status || (!hidden && (flags&kVTDecodeInfo_FrameDropped)) ||
            q->stats.callbacks!=q->stats.submitted) tb_movie_error(q,8,status);
    }
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
}

// The client verifies each embedded file's hash before calling, and keeps its
// bytes alive until return. first is a zero-based display index. Seek starts
// at the sole sync sample of the selected file. No implicit fallback or retry.
static inline struct tb_movie_window_stats tb_movie_play_window(
        const uint8_t *data, size_t n, unsigned first, unsigned count, bool disable_hardware,
        bool omit_excluded, tb_movie_accept accept, void *context) {
    struct tb_movie_index index;
    if (!accept || first>=30 || !count || count>30-first || !tb_movie_index(data,n,&index))
        return (struct tb_movie_window_stats){.stage=1};
    const int32_t type=index.depth==10?kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange:
        kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    struct tb_movie_window q={.movie=&index,.accept=accept,.context=context,.first=first,
                              .next=first,.end=first+count,.type=(OSType)type};
    CMVideoFormatDescriptionRef format=NULL;
    VTDecompressionSessionRef session=NULL;
    CFNumberRef number=NULL;
    CFDictionaryRef output=NULL,spec=NULL;
    OSStatus status=CMVideoFormatDescriptionCreateFromBigEndianImageDescriptionData(NULL,
        index.description.p,index.description.n,CFStringGetSystemEncoding(),
        kCMImageDescriptionFlavor_ISOFamily,&format);
    if (status || !format || CMFormatDescriptionGetMediaSubType(format)!=
        (index.codec==264?kCMVideoCodecType_H264:kCMVideoCodecType_HEVC)) {
        tb_movie_error(&q,2,status);
        goto cleanup;
    }
    number=CFNumberCreate(NULL,kCFNumberSInt32Type,&type);
    const void *pixel_key=kCVPixelBufferPixelFormatTypeKey,*pixel_value=number;
    if (number) output=CFDictionaryCreate(NULL,&pixel_key,&pixel_value,1,
        &kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    if (disable_hardware) {
        const void *key=kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder;
        const void *value=kCFBooleanFalse;
        spec=CFDictionaryCreate(NULL,&key,&value,1,&kCFTypeDictionaryKeyCallBacks,
                                &kCFTypeDictionaryValueCallBacks);
    }
    if (!output || (disable_hardware && !spec)) {
        tb_movie_error(&q,3,0);
        goto cleanup;
    }
    VTDecompressionOutputCallbackRecord callback={tb_movie_receive,&q};
    status=VTDecompressionSessionCreate(NULL,format,spec,output,&callback,&session);
    if (status || !session) {
        tb_movie_error(&q,4,status);
        goto cleanup;
    }
    while (!q.stats.stage && q.next<q.end && q.stats.submitted<30)
        tb_movie_submit(&q,session,format,omit_excluded);
    status=VTDecompressionSessionFinishDelayedFrames(session);
    if (status) tb_movie_error(&q,14,status);
    status=VTDecompressionSessionWaitForAsynchronousFrames(session);
    if (status) tb_movie_error(&q,15,status);
    if (q.next!=q.end || q.held || q.stats.supplied!=count ||
        q.stats.submitted!=q.stats.callbacks || q.stats.excluded+count!=q.stats.submitted)
        tb_movie_error(&q,16,0);
cleanup:
    if (session) {
        VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    for (unsigned i=0;i<30;++i) if (q.pending[i]) CFRelease(q.pending[i]);
    if (spec) CFRelease(spec);
    if (output) CFRelease(output);
    if (number) CFRelease(number);
    if (format) CFRelease(format);
    return q.stats;
}
