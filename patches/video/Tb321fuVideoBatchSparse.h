// SPDX-License-Identifier: BSD-2-Clause-Patent
// This optimization is only for the pinned four 8-bit fixtures whose decode
// and display orders coincide. Reject reordered movies explicitly.
#pragma once
#include "Tb321fuVideoBatch.h"

static inline bool tb_batch_in_order(const struct tb_movie_index *index) {
    if (!index || index->depth!=8 || index->duration!=1000 || index->timescale!=30000) return false;
    for (unsigned i=0;i<30;++i) {
        const struct tb_movie_picture *picture=index->picture+i;
        if (picture->pts!=(int32_t)(i*1000) || picture->dts!=picture->pts) return false;
    }
    return true;
}

// As in tb_movie_play_window, the input bytes are borrowed until return,
// the caller verifies the exact fixture first, and callbacks are synchronous.
static inline struct tb_batch_status tb_movie_batch_sparse(const uint8_t *data,size_t length,
        const unsigned *requested,unsigned count,bool disable_hardware,
        tb_batch_accept accept,void *client) {
    struct tb_batch_context consumer={.accept=accept,.client=client};
    struct tb_movie_index index;
    if (!accept || !tb_batch_plan(requested,count,&consumer.plan) || length>8192 ||
        !tb_movie_index(data,length,&index) || !tb_batch_in_order(&index))
        return (struct tb_batch_status){.decoder={.stage=1}};
    const int32_t type=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    struct tb_movie_window q={.movie=&index,.accept=tb_batch_collect,.context=&consumer,
                              .type=(OSType)type};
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
    // Step the requested one-frame range forward without rewinding the
    // decoder. All earlier references are still submitted in decode order.
    for (unsigned i=consumer.plan.first;!q.stats.stage && i<=consumer.plan.last;++i) {
        if (!consumer.plan.destinations[i]) continue;
        q.first=q.next=consumer.next=i;
        q.end=i+1;
        while (!q.stats.stage && q.stats.submitted<q.end)
            tb_movie_submit(&q,session,format,true);
        if (q.next!=q.end || consumer.next!=q.end || q.held || q.stats.callbacks!=q.stats.submitted)
            tb_movie_error(&q,16,0);
    }
    status=VTDecompressionSessionFinishDelayedFrames(session);
    if (status) tb_movie_error(&q,14,status);
    status=VTDecompressionSessionWaitForAsynchronousFrames(session);
    if (status) tb_movie_error(&q,15,status);
    if (q.stats.submitted!=consumer.plan.last+1 || q.stats.submitted!=q.stats.callbacks ||
        q.stats.excluded+q.stats.supplied!=q.stats.submitted || q.stats.supplied!=consumer.plan.unique ||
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
    consumer.status.decoder=q.stats;
    return consumer.status;
}
