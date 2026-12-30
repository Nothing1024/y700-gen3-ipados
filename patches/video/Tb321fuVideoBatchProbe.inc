// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two order-balanced passes of the signed, four-fixture, no-audio worker.
// Each method materializes eight ordered thumbnails. No UI or playback API.
#include <stdlib.h>
#include "Tb321fuVideoMp4Files.h"
#include "Tb321fuVideoWindowBindings.h"
#include "Tb321fuVideoPreview.h"
#include "Tb321fuVideoBatchReference.h"

struct tb_preview_set {
    uint8_t image[8][TB_PREVIEW_SIZE];
};

struct tb_preview_trial {
    struct tb_hd_run hd;
    struct tb_preview_set *out;
    uint64_t deadline,checks,resize;
    unsigned slot,sessions,submitted,callbacks,images,supplied,peak;
    unsigned pts_mask,pixel_mask;
    uint32_t raw_crc,preview_crc;
};

static bool tb_preview_before(struct tb_preview_trial *t) {
    if (tb_video_clock()>=t->deadline) tb_video_fail(&t->hd.common,16,0);
    return !t->hd.common.stage;
}

static bool tb_preview_accumulate(struct tb_preview_trial *t,uint64_t start,uint64_t *counter) {
    const uint64_t end=tb_video_clock();
    if (end<=start || end-start>UINT64_MAX-*counter) tb_video_fail(&t->hd.common,14,0);
    else *counter+=end-start;
    return tb_preview_before(t);
}

static bool tb_preview_make(struct tb_preview_trial *t,CVImageBufferRef image,
                            unsigned first,uint8_t mask) {
    struct tb_video_run *run=&t->hd.common;
    const struct tb_video_api *a=run->a;
    const uint64_t start=tb_video_clock();
    CVReturn rc=a->CVPixelBufferLockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
    if (rc) {
        tb_video_fail(run,12,rc);
        return false;
    }
    // tb_hd_output verified format, dimensions, plane sizes and both CRCs.
    // Re-read the addresses and strides after taking our own read lock.
    struct tb_preview_source source={.format=a->CVPixelBufferGetPixelFormatType(image),
        .width=t->hd.clip->w,.height=t->hd.clip->h};
    for (unsigned p=0;p<2;++p) {
        source.plane[p]=a->CVPixelBufferGetBaseAddressOfPlane(image,p);
        source.stride[p]=a->CVPixelBufferGetBytesPerRowOfPlane(image,p);
        if (source.stride[p]<=16384 && a->CVPixelBufferGetWidthOfPlane(image,p)==(source.width>>p) &&
            a->CVPixelBufferGetHeightOfPlane(image,p)==(source.height>>p))
            source.capacity[p]=source.stride[p]*(source.height>>p);
    }
    const bool ok=tb_preview_shrink(&source,t->out->image[first],TB_PREVIEW_SIZE);
    rc=a->CVPixelBufferUnlockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
    if (rc || !ok) tb_video_fail(run,47,rc);
    if (!run->stage) for (unsigned j=first+1;j<8;++j)
        if (mask&(1u<<j)) memcpy(t->out->image[j],t->out->image[first],TB_PREVIEW_SIZE);
    return tb_preview_accumulate(t,start,&t->resize);
}

static bool tb_preview_collect(void *ctx,CMSampleBufferRef sample,unsigned index,uint8_t slots) {
    struct tb_preview_trial *t=ctx;
    struct tb_video_run *run=&t->hd.common;
    const struct tb_video_api *a=run->a;
    if (!tb_preview_before(t)) return false;
    const uint64_t start=tb_video_clock();
    if (!slots || (slots&t->pts_mask) || index>=TB_HD_COUNT || !sample ||
        !a->CMSampleBufferIsValid(sample) || !a->CMSampleBufferDataIsReady(sample) ||
        a->CMSampleBufferGetNumSamples(sample)!=1) {
        tb_video_fail(run,41,0);
        return false;
    }
    const CMTime pts=a->CMSampleBufferGetPresentationTimeStamp(sample);
    const CMTime output=a->CMSampleBufferGetOutputPresentationTimeStamp(sample);
    const CMTime duration=a->CMSampleBufferGetDuration(sample);
    if (!CMTIME_IS_NUMERIC(output) || !CMTIME_IS_NUMERIC(pts) || !CMTIME_IS_NUMERIC(duration) ||
        a->CMTimeCompare(output,a->CMTimeMake(index,30)) || a->CMTimeCompare(pts,output) ||
        a->CMTimeCompare(duration,a->CMTimeMake(1,30))) {
        tb_video_fail(run,42,0);
        return false;
    }
    CVImageBufferRef image=a->CMSampleBufferGetImageBuffer(sample);
    unsigned first=8;
    for (unsigned j=0;j<8;++j) if (slots&(1u<<j)) {
        if (tb_preview_positions[j]!=index) {
            tb_video_fail(run,43,0);
            return false;
        }
        t->pts_mask|=1u<<j;
        if (first==8) first=j;
        // Both methods perform the same eight full-resolution checks.
        run->frames=index;
        tb_hd_output(&t->hd,run,0,0,image,pts,duration);
        if (run->stage || run->frames!=index+1) return false;
    }
    if (first>=8 || !tb_preview_accumulate(t,start,&t->checks)) return false;
    return tb_preview_make(t,image,first,slots);
}

static bool tb_preview_single(void *ctx,CMSampleBufferRef sample) {
    struct tb_preview_trial *t=ctx;
    return t->slot<8 && tb_preview_collect(t,sample,tb_preview_positions[t->slot],
                                           (uint8_t)(1u<<t->slot));
}

static void tb_preview_stats(struct tb_preview_trial *t,struct tb_movie_window_stats s,
                             unsigned submitted,unsigned supplied) {
    ++t->sessions;
    t->submitted+=s.submitted;
    t->callbacks+=s.callbacks;
    t->images+=s.supplied+s.excluded_images;
    t->supplied+=s.supplied;
    if (s.peak_held>t->peak) t->peak=s.peak_held;
    if (s.stage) tb_video_fail(&t->hd.common,100+s.stage,s.status);
    if (s.submitted!=submitted || s.callbacks!=submitted || s.supplied!=supplied ||
        s.peak_held!=1 || s.excluded_images>s.excluded || s.excluded+supplied!=submitted)
        tb_video_fail(&t->hd.common,45,0);
}

static void tb_preview_check(struct tb_preview_trial *t,unsigned id,unsigned method) {
    struct tb_video_run *run=&t->hd.common;
    const uint64_t start=tb_video_clock();
    t->raw_crc=~t->hd.running;
    if (t->pts_mask!=255 || run->callbacks!=8 || t->sessions!=(method?1u:8u) ||
        t->submitted!=(method?30u:79u) || t->supplied!=(method?6u:8u) ||
        t->raw_crc!=tb_preview_full[id][method]) {
        tb_video_fail(run,46,0);
        return;
    }
    // Check every requested image and the complete strip in request order,
    // after the final decoder session and all pixel buffers have been released.
    uint32_t all=UINT32_MAX;
    const uint32_t *table=t->hd.crc_table[0];
    for (unsigned j=0;j<8;++j) {
        if (!tb_preview_before(t)) return;
        uint32_t frame=UINT32_MAX;
        for (unsigned i=0;i<TB_PREVIEW_SIZE;++i) {
            const uint8_t byte=t->out->image[j][i];
            frame=(frame>>8)^table[(frame^byte)&255];
            all=(all>>8)^table[(all^byte)&255];
        }
        if (~frame!=tb_preview_each[id][j]) {
            tb_video_fail(run,48,(int32_t)j);
            return;
        }
        t->pixel_mask|=1u<<j;
    }
    t->preview_crc=~all;
    if (t->preview_crc!=tb_preview_strip[id]) tb_video_fail(run,49,0);
    tb_preview_accumulate(t,start,&t->checks);
}

static void tb_preview_decode(struct tb_preview_trial *t,unsigned id,unsigned method) {
    struct tb_video_run *run=&t->hd.common;
    if (!tb_preview_before(t)) return;
    if (id>=TB_HD_CLIPS || method>1 || !t->out || !tb_mp4_files[id].bytes ||
        !tb_mp4_files[id].length || tb_mp4_files[id].length>8192) {
        tb_video_fail(run,44,0);
        return;
    }
    const struct tb_mp4_file file=tb_mp4_files[id];
    if (method) {
        struct tb_batch_status batch=tb_movie_batch_sparse(file.bytes,file.length,
            tb_preview_positions,8,false,tb_preview_collect,t,t->deadline);
        tb_preview_stats(t,batch.decoder,30,6);
        if (batch.delivered!=255 || batch.pictures!=6) tb_video_fail(run,45,0);
    } else {
        for (t->slot=0;t->slot<8 && tb_preview_before(t);++t->slot) {
            const unsigned first=tb_preview_positions[t->slot];
            struct tb_movie_window_stats s=tb_movie_play_window(file.bytes,file.length,first,1,
                false,true,tb_preview_single,t,t->deadline);
            tb_preview_stats(t,s,first+1,1);
        }
    }
    if (tb_preview_before(t)) tb_preview_check(t,id,method);
}

static uint32_t tb_preview_us(uint64_t ns) {
    return ns/1000>=UINT32_MAX?UINT32_MAX:(uint32_t)((ns+999)/1000);
}

static bool tb_preview_run(const struct tb_video_api *api,int error,int32_t missing,
                           void (*emit)(void *,const char *),void *ctx,unsigned id,
                           unsigned pass,unsigned method,uint64_t deadline) {
    const uint64_t start=tb_video_clock();
    struct tb_preview_trial t={.hd={.clip=&tb_hd[id],.common={.a=api,.codec=tb_hd[id].codec}},
                               .deadline=start+5500000000ull};
    if (t.deadline>deadline) t.deadline=deadline;
    struct tb_video_run *run=&t.hd.common;
    if (error) tb_video_fail(run,(unsigned)error,0);
    else if (missing) tb_video_fail(run,40,missing);
    else if (tb_preview_before(&t)) {
        tb_hd_init(&t.hd);
        t.out=calloc(1,sizeof *t.out);
        if (!t.out) tb_video_fail(run,50,0);
        else tb_preview_decode(&t,id,method);
        free(t.out);
    }
    const uint64_t end=tb_video_clock();
    if (end>=t.deadline) tb_video_fail(run,16,0);
    const uint32_t elapsed=tb_preview_us(end-start),check=tb_preview_us(t.checks),
                   resize=tb_preview_us(t.resize);
    if (end<=start || !check || !resize || elapsed<=(uint64_t)check+resize)
        tb_video_fail(run,14,0);
    char line[116];
    int n=snprintf(line,sizeof line,"M2A_TVB %u %u %u %d %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u",
        run->codec,t.hd.clip->w,run->stage,run->status,pass,method,t.sessions,t.submitted,
        t.callbacks,t.images,t.supplied,t.peak,t.pts_mask,t.pixel_mask,t.raw_crc,t.preview_crc,
        elapsed,check,resize);
    if (n<=0 || (size_t)n>=sizeof line) return false;
    emit(ctx,line);
    return !run->stage;
}

static void tb_video_hd(const struct tb_video_api *api,int error,
                        void (*emit)(void *,const char *),void *ctx) {
    const uint64_t deadline=tb_video_clock()+28000000000ull;
    const int32_t missing=error?0:tb_window_missing(api);
    for (unsigned pass=0;pass<2;++pass) for (unsigned i=0;i<TB_HD_CLIPS;++i) {
        for (unsigned turn=0;turn<2;++turn) {
            const unsigned method=(pass+i+turn)&1;
            if (!tb_preview_run(api,error,missing,emit,ctx,i,pass,method,deadline)) return;
        }
    }
}
