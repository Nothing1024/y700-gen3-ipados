// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the ten SHA-verified private, silent MP4 fixtures. Each borrowed
// sample arrives in decode order together with its exact display index.
// Copy into caller-owned slots. Publish the strip only if all slots succeed.
#pragma once
#include <time.h>
#include "Tb321fuVideoBatch.h"
#include "Tb321fuVideoPreview.h"

static inline unsigned tb_reordered_prefix(const struct tb_movie_index *index,
                                            const struct tb_batch_plan *plan) {
    if (!index || !plan || !plan->unique || plan->unique>8 || index->timescale!=30000 ||
        index->duration!=1000 || (index->depth!=8 && index->depth!=10)) return 0;
    unsigned end=0,targets=0;
    uint32_t seen=0;
    for (unsigned i=0;i<30;++i) {
        const int32_t pts=index->picture[i].pts;
        if (pts<0 || pts>=30000 || pts%1000) return 0;
        const unsigned slot=(unsigned)pts/1000;
        if (seen&(1u<<slot)) return 0;
        seen|=1u<<slot;
        if (plan->destinations[slot]) {
            end=i+1;
            ++targets;
        }
    }
    return seen==0x3fffffffu && targets==plan->unique?end:0;
}

static inline bool tb_reordered_limit(struct tb_movie_window *q,uint64_t deadline) {
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)>=deadline) tb_movie_error(q,17,0);
    return !q->stats.stage;
}

static inline struct tb_batch_status tb_reordered(const uint8_t *data,size_t length,
        const unsigned *requested,unsigned count,bool disable_hardware,
        tb_batch_accept accept,void *client,uint64_t deadline) {
    struct tb_batch_context consumer={.accept=accept,.client=client};
    struct tb_movie_index index;
    unsigned end;
    if (!accept || !tb_batch_plan(requested,count,&consumer.plan) ||
        !tb_movie_index(data,length,&index) || !(end=tb_reordered_prefix(&index,&consumer.plan)))
        return (struct tb_batch_status){.decoder={.stage=1}};
    const int32_t type=index.depth==10?kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange:
                                         kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    struct tb_movie_window q={.movie=&index,.accept=tb_batch_collect,.context=&consumer,
                              .type=(OSType)type};
    CMVideoFormatDescriptionRef format=NULL;
    VTDecompressionSessionRef session=NULL;
    CFNumberRef number=NULL;
    CFDictionaryRef output=NULL,spec=NULL;
    if (!tb_reordered_limit(&q,deadline)) goto cleanup;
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
    if (!tb_reordered_limit(&q,deadline)) goto cleanup;
    VTDecompressionOutputCallbackRecord callback={tb_movie_receive,&q};
    status=VTDecompressionSessionCreate(NULL,format,spec,output,&callback,&session);
    if (status || !session) {
        tb_movie_error(&q,4,status);
        goto cleanup;
    }
    for (unsigned i=0;i<end && tb_reordered_limit(&q,deadline);++i) {
        const unsigned slot=(unsigned)index.picture[i].pts/1000;
        const bool wanted=consumer.plan.destinations[slot]!=0;
        // Each call is synchronous. A requested sample can be reduced in
        // place and released even if an earlier PTS has not arrived yet.
        q.first=q.next=consumer.next=slot;
        q.end=slot+(wanted?1u:0u);
        tb_movie_submit(&q,session,format,true);
        if (q.held || q.next!=q.end || consumer.next!=q.end ||
            q.stats.submitted!=i+1 || q.stats.callbacks!=i+1)
            tb_movie_error(&q,16,0);
    }
    if (!tb_reordered_limit(&q,deadline)) goto cleanup;
    status=VTDecompressionSessionFinishDelayedFrames(session);
    if (status) tb_movie_error(&q,14,status);
    status=VTDecompressionSessionWaitForAsynchronousFrames(session);
    if (status) tb_movie_error(&q,15,status);
    if (q.stats.submitted!=end || q.stats.callbacks!=end || q.stats.peak_held!=1 ||
        q.stats.excluded+q.stats.supplied!=end || q.stats.supplied!=consumer.plan.unique ||
        consumer.status.pictures!=consumer.plan.unique || consumer.status.delivered!=(1u<<count)-1)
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
    tb_reordered_limit(&q,deadline);
    consumer.status.decoder=q.stats;
    return consumer.status;
}

// Limited-range SDR x420 from the two built-in Main 10 movies. Round the
// 10-bit box sum once to video-range NV12. Caller discards output on error.
static inline bool tb_reordered_10(const struct tb_preview_source *input,
                                   uint8_t *out,size_t capacity) {
    if (!input || capacity<TB_PREVIEW_SIZE ||
        !tb_video_separate(input,sizeof *input,out,TB_PREVIEW_SIZE)) return false;
    const struct tb_preview_source src=*input;
    if (src.format!=TB_VIDEO_X420 || !((src.width==1280 && src.height==720) ||
                                        (src.width==1920 && src.height==1080))) return false;
    size_t used[2];
    for (unsigned p=0;p<2;++p) {
        if (src.stride[p]<2u*src.width || src.stride[p]>16384 || src.stride[p]%2) return false;
        used[p]=((src.height>>p)-1)*src.stride[p]+2u*src.width;
        if (used[p]>src.capacity[p] ||
            !tb_video_separate(src.plane[p],used[p],out,TB_PREVIEW_SIZE)) return false;
    }
    if (!tb_video_separate(src.plane[0],used[0],src.plane[1],used[1])) return false;
    const unsigned scale=src.width/TB_PREVIEW_W,area=scale*scale;
    for (unsigned p=0;p<2;++p) {
        const unsigned step=1u<<p;
        uint8_t *dest=out+(p?TB_PREVIEW_Y:0);
        for (unsigned y=0;y<(TB_PREVIEW_H>>p);++y) {
            uint16_t columns[1920];
            memset(columns,0,src.width*sizeof *columns);
            unsigned padding=0;
            for (unsigned j=0;j<scale;++j) {
                const uint8_t *row=src.plane[p]+(y*scale+j)*src.stride[p];
                for (unsigned i=0;i<src.width;++i) {
                    const unsigned raw=(unsigned)row[i*2]+((unsigned)row[i*2+1]<<8);
                    padding|=raw;
                    columns[i]+=(uint16_t)(raw>>6);
                }
            }
            if (padding&63u) return false;
            for (unsigned x=0;x<TB_PREVIEW_W;x+=step) {
                for (unsigned c=0;c<step;++c) {
                    unsigned sum=2*area;
                    for (unsigned j=0;j<scale;++j) sum+=columns[x*scale+j*step+c];
                    const unsigned value=sum/(4u*area);
                    dest[y*TB_PREVIEW_W+x+c]=(uint8_t)(value>255?255:value);
                }
            }
        }
    }
    return true;
}
