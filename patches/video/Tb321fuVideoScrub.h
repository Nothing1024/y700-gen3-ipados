// SPDX-License-Identifier: BSD-2-Clause-Patent
// One caller-owned, serialized timeline. Only built-in, verified silent MP4
// fixtures in decode order. No access to a player, output surface or audio.
#pragma once
#include <stdlib.h>
#include <time.h>
#include "Tb321fuVideoBatchSparse.h"
#include "Tb321fuVideoPreview.h"
#include "Tb321fuVideoMp4Files.h"

enum tb_scrub_policy {
    TB_SCRUB_INDIVIDUAL, // Independent seeks, no cache hits
    TB_SCRUB_TARGETS,    // Last 8 requested images
    TB_SCRUB_NEARBY,     // Up to 7 previous images on the way to a request
    TB_SCRUB_PREFIX,     // Only the part already crossed, up to 30 thumbnails
    TB_SCRUB_DIRECTIONAL // Backfill only after a short reverse step
};

struct tb_scrub_stats {
    unsigned sessions,submitted,callbacks,images,previews,hits,delivered,peak,stage;
    OSStatus status;
};

struct tb_scrub {
    struct tb_movie_index index;
    struct tb_movie_window window;
    struct tb_scrub_stats stats;
    VTDecompressionSessionRef session;
    CMVideoFormatDescriptionRef format;
    uint64_t age[30],tick;
    unsigned capacity,key[30],previous;
    bool disable_hardware;
    enum tb_scrub_policy policy;
    uint8_t images[][TB_PREVIEW_SIZE];
};

static inline unsigned tb_scrub_lookup(const struct tb_scrub *s,unsigned position) {
    if (s->policy!=TB_SCRUB_INDIVIDUAL)
        for (unsigned i=0;i<s->capacity;++i)
            if (s->age[i] && s->key[i]==position) return i;
    return s->capacity;
}

static inline bool tb_scrub_collect(void *context,CMSampleBufferRef sample) {
    struct tb_scrub *s=context;
    const unsigned position=s->window.next;
    if (position>=30 || !sample || !CMSampleBufferIsValid(sample) ||
        !CMSampleBufferDataIsReady(sample) || CMSampleBufferGetNumSamples(sample)!=1) return false;
    const CMTime pts=CMSampleBufferGetOutputPresentationTimeStamp(sample);
    if (!CMTIME_IS_NUMERIC(pts) || CMTimeCompare(pts,CMTimeMake(position,30))) return false;
    unsigned slot=tb_scrub_lookup(s,position);
    if (slot<s->capacity) {
        s->age[slot]=++s->tick;
        return true;
    }
    slot=0;
    for (unsigned j=1;j<s->capacity;++j) if (s->age[j]<s->age[slot]) slot=j;
    CVImageBufferRef pixel=CMSampleBufferGetImageBuffer(sample);
    const CVPixelBufferLockFlags flags=kCVPixelBufferLock_ReadOnly;
    if (!pixel || CVPixelBufferGetPlaneCount(pixel)!=2 ||
        CVPixelBufferGetWidth(pixel)!=s->index.width || CVPixelBufferGetHeight(pixel)!=s->index.height ||
        CVPixelBufferLockBaseAddress(pixel,flags)) return false;
    struct tb_preview_source source={.format=CVPixelBufferGetPixelFormatType(pixel),
        .width=s->index.width,.height=s->index.height};
    for (unsigned p=0;p<2;++p) {
        source.plane[p]=CVPixelBufferGetBaseAddressOfPlane(pixel,p);
        source.stride[p]=CVPixelBufferGetBytesPerRowOfPlane(pixel,p);
        if (source.stride[p]<=16384 && CVPixelBufferGetWidthOfPlane(pixel,p)==(source.width>>p) &&
            CVPixelBufferGetHeightOfPlane(pixel,p)==(source.height>>p))
            source.capacity[p]=source.stride[p]*(source.height>>p);
    }
    const bool ok=tb_preview_shrink(&source,s->images[slot],TB_PREVIEW_SIZE);
    if (CVPixelBufferUnlockBaseAddress(pixel,flags) || !ok) return false;
    ++s->stats.previews;
    s->key[slot]=position;
    s->age[slot]=++s->tick;
    return true;
}

// Never keep a full image between requests. Dropping the session releases
// decoder references as well. Already copied thumbnails remain valid.
static inline void tb_scrub_drop(struct tb_scrub *s) {
    if (!s) return;
    if (s->session) {
        VTDecompressionSessionInvalidate(s->session);
        CFRelease(s->session);
        s->session=NULL;
    }
    for (unsigned i=0;i<30;++i) if (s->window.pending[i]) CFRelease(s->window.pending[i]);
    s->window=(struct tb_movie_window){0};
}

static inline void tb_scrub_destroy(struct tb_scrub *s) {
    if (!s) return;
    tb_scrub_drop(s);
    if (s->format) CFRelease(s->format);
    free(s);
}

static inline struct tb_scrub *tb_scrub_open_mode(unsigned movie,enum tb_scrub_policy policy,
                                                 bool disable_hardware) {
    if (movie>=4 || movie>=sizeof tb_mp4_files/sizeof *tb_mp4_files ||
        (unsigned)policy>TB_SCRUB_DIRECTIONAL) return NULL;
    const unsigned capacity=policy==TB_SCRUB_PREFIX?30:(policy==TB_SCRUB_INDIVIDUAL?1:8);
    const struct tb_mp4_file f=tb_mp4_files[movie];
    struct tb_scrub *s=calloc(1,sizeof *s+capacity*TB_PREVIEW_SIZE);
    if (!s) return NULL;
    s->capacity=capacity;
    s->policy=policy;
    s->disable_hardware=disable_hardware;
    struct tb_movie_index *m=&s->index;
    if (f.length>8192 || !tb_movie_index(f.bytes,f.length,m) || !tb_batch_in_order(m) ||
        m->codec!=264+movie%2 || m->width!=(movie<2?1280u:1920u) ||
        CMVideoFormatDescriptionCreateFromBigEndianImageDescriptionData(NULL,
            m->description.p,m->description.n,CFStringGetSystemEncoding(),
            kCMImageDescriptionFlavor_ISOFamily,&s->format) ||
        !s->format || CMFormatDescriptionGetMediaSubType(s->format)!=
        (m->codec==264?kCMVideoCodecType_H264:kCMVideoCodecType_HEVC)) {
        tb_scrub_destroy(s);
        return NULL;
    }
    return s;
}

static inline struct tb_scrub *tb_scrub_open(unsigned movie,enum tb_scrub_policy policy) {
    return tb_scrub_open_mode(movie,policy,false);
}

static inline bool tb_scrub_fail(struct tb_scrub *s,unsigned stage,OSStatus status) {
    if (!s->stats.stage) {
        s->stats.stage=stage;
        s->stats.status=status;
    }
    tb_scrub_drop(s);
    return false;
}

static inline bool tb_scrub_session(struct tb_scrub *s) {
    const int32_t type=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    s->window=(struct tb_movie_window){.movie=&s->index,.accept=tb_scrub_collect,.context=s,
                                       .type=(OSType)type};
    CFNumberRef number=CFNumberCreate(NULL,kCFNumberSInt32Type,&type);
    if (!number) return tb_scrub_fail(s,3,0);
    const void *key=kCVPixelBufferPixelFormatTypeKey,*value=number;
    CFDictionaryRef output=CFDictionaryCreate(NULL,&key,&value,1,&kCFTypeDictionaryKeyCallBacks,
                                             &kCFTypeDictionaryValueCallBacks);
    CFRelease(number);
    if (!output) return tb_scrub_fail(s,3,0);
    CFDictionaryRef spec=NULL;
    if (s->disable_hardware) {
        const void *hw_key=kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder;
        const void *hw_value=kCFBooleanFalse;
        spec=CFDictionaryCreate(NULL,&hw_key,&hw_value,1,&kCFTypeDictionaryKeyCallBacks,
                                &kCFTypeDictionaryValueCallBacks);
        if (!spec) {
            CFRelease(output);
            return tb_scrub_fail(s,3,0);
        }
    }
    VTDecompressionOutputCallbackRecord callback={tb_movie_receive,&s->window};
    const OSStatus rc=VTDecompressionSessionCreate(NULL,s->format,spec,output,&callback,&s->session);
    if (spec) CFRelease(spec);
    CFRelease(output);
    if (rc || !s->session) return tb_scrub_fail(s,4,rc);
    ++s->stats.sessions;
    return true;
}

// A gate may stop work after a synchronous decode. It cannot interrupt a
// framework call. The gate must not call back into this timeline. An expired,
// cancelled or failed timeline is terminal and must be destroyed by its owner.
struct tb_scrub_limit {
    uint64_t deadline;
    bool (*cancelled)(void *);
    void *context;
};

static inline bool tb_scrub_ok(struct tb_scrub *s,struct tb_scrub_limit limit) {
    if (limit.cancelled && limit.cancelled(limit.context)) return tb_scrub_fail(s,18,0);
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)>=limit.deadline) return tb_scrub_fail(s,17,0);
    return true;
}

static inline bool tb_scrub_read(struct tb_scrub *s,unsigned position,uint8_t *dest,
                                 size_t size,struct tb_scrub_limit limit) {
    if (!s || s->stats.stage || position>=30 || size<TB_PREVIEW_SIZE ||
        !tb_video_separate(s,sizeof *s+s->capacity*TB_PREVIEW_SIZE,dest,TB_PREVIEW_SIZE)) return false;
    if (!tb_scrub_ok(s,limit)) return false;
    unsigned slot=tb_scrub_lookup(s,position);
    if (slot<s->capacity) {
        s->age[slot]=++s->tick;
        ++s->stats.hits;
    } else {
        struct tb_movie_window *q=&s->window;
        if (s->session && position<q->stats.submitted) tb_scrub_drop(s);
        if (!s->session && !tb_scrub_session(s)) return false;
        unsigned first=position;
        if (s->policy==TB_SCRUB_PREFIX) first=0;
        const bool reverse=s->stats.delivered && s->previous>position &&
                           s->previous-position<s->capacity;
        if (s->policy==TB_SCRUB_NEARBY || (s->policy==TB_SCRUB_DIRECTIONAL && reverse))
            first=position>7?position-7:0;
        if (first<q->stats.submitted) first=q->stats.submitted;
        q->first=q->next=first;
        q->end=position+1;
        while (q->stats.submitted<q->end) {
            if (!tb_scrub_ok(s,limit)) return false;
            const struct tb_movie_window_stats before=q->stats;
            tb_movie_submit(q,s->session,s->format,true);
            const struct tb_movie_window_stats after=q->stats;
            s->stats.submitted+=after.submitted-before.submitted;
            s->stats.callbacks+=after.callbacks-before.callbacks;
            s->stats.images+=after.supplied+after.excluded_images-before.supplied-before.excluded_images;
            if (after.peak_held>s->stats.peak) s->stats.peak=after.peak_held;
            if (after.stage) return tb_scrub_fail(s,after.stage,after.status);
            if (after.submitted!=before.submitted+1 || after.callbacks!=after.submitted ||
                after.excluded+after.supplied!=after.submitted || after.peak_held>1 || q->held)
                return tb_scrub_fail(s,16,0);
        }
        if (q->next!=q->end) return tb_scrub_fail(s,16,0);
        if (position==29 || s->policy==TB_SCRUB_INDIVIDUAL) tb_scrub_drop(s);
        slot=s->policy==TB_SCRUB_INDIVIDUAL?0:tb_scrub_lookup(s,position);
        if (slot>=s->capacity || s->key[slot]!=position || !s->age[slot])
            return tb_scrub_fail(s,19,0);
    }
    if (!tb_scrub_ok(s,limit)) return false;
    memcpy(dest,s->images[slot],TB_PREVIEW_SIZE);
    s->previous=position;
    ++s->stats.delivered;
    return true;
}
