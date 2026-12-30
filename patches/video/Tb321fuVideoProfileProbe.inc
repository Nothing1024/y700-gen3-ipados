// SPDX-License-Identifier: BSD-2-Clause-Patent
// Four 30-frame software-compatible streams. Abort after the first error.
#include <stdlib.h>
#include "Tb321fuVideoMp4Files.h"
#include "Tb321fuVideoWindowBindings.h"

static bool tb_profile_collect(void *context,CMSampleBufferRef sample) {
    struct tb_profile_trial *t=context;
    struct tb_video_run *run=&t->hd.common;
    const struct tb_video_api *a=run->a;
    unsigned i=run->frames;
    if (!tb_profile_budget(t)) return false;
    if (i>=TB_HD_COUNT || !sample || !a->CMSampleBufferIsValid(sample) ||
        !a->CMSampleBufferDataIsReady(sample) || a->CMSampleBufferGetNumSamples(sample)!=1) {
        tb_video_fail(run,41,0);
        return false;
    }
    const CMTime pts=a->CMSampleBufferGetPresentationTimeStamp(sample);
    const CMTime output=a->CMSampleBufferGetOutputPresentationTimeStamp(sample);
    const CMTime duration=a->CMSampleBufferGetDuration(sample);
    if (!CMTIME_IS_NUMERIC(output) || !CMTIME_IS_NUMERIC(pts) || !CMTIME_IS_NUMERIC(duration) ||
        a->CMTimeCompare(output,a->CMTimeMake(i,30)) || a->CMTimeCompare(pts,output) ||
        a->CMTimeCompare(duration,a->CMTimeMake(1,30))) {
        tb_video_fail(run,42,0);
        return false;
    }
    CVImageBufferRef image=a->CMSampleBufferGetImageBuffer(sample);
    tb_hd_output(&t->hd,run,0,0,image,pts,duration);
    if (run->stage || run->frames!=i+1) return false;
    t->tags=tb_profile_flags(image);
    if (t->tags!=31) { tb_video_fail(run,43,0); return false; }
    if (i==0 || i==13 || i==29) return tb_profile_compare(t,image,i==0?0:i==13?1:2);
    return tb_profile_budget(t);
}

static void tb_profile_decode(struct tb_profile_trial *t) {
    struct tb_video_run *run=&t->hd.common;
    if (!tb_profile_budget(t)) return;
    const struct tb_mp4_file file=tb_mp4_files[t->movie];
    if (!file.bytes || !file.length || file.length>8192) {
        tb_video_fail(run,44,0);
        return;
    }
    t->memory=calloc(1,sizeof *t->memory);
    t->srgb=run->a->CGColorSpaceCreateWithName(*run->a->kCGColorSpaceSRGB);
    if (!t->memory || !t->srgb) tb_video_fail(run,50,0);
    if (!run->stage) {
        const struct tb_movie_window_stats r=tb_movie_play_window(file.bytes,file.length,0,
            TB_HD_COUNT,false,true,tb_profile_collect,t,t->deadline);
        if (r.stage) tb_video_fail(run,100+r.stage,r.status);
        if (r.supplied!=30 || r.submitted!=30 || r.callbacks!=30 || r.peak_held!=1 ||
            run->callbacks!=30 || run->frames!=30 || t->checked!=3)
            tb_video_fail(run,45,0);
        if ((~t->hd.running)!=t->hd.clip->all_crc) tb_video_fail(run,46,0);
    }
    tb_profile_finish(t);
    free(t->memory);
    t->memory=NULL;
}

static void tb_video_hd(const struct tb_video_api *api,int error,void (*emit)(void *,const char *),
                        void *ctx) {
    const uint64_t deadline=tb_video_clock()+20000000000ull;
    int32_t missing=error?0:tb_window_missing(api);
    for (unsigned i=0;i<TB_HD_CLIPS;++i) {
        const uint64_t start=tb_video_clock();
        struct tb_profile_trial t={.hd={.clip=tb_hd+i,.common={.a=api,.codec=tb_hd[i].codec}},
                                   .movie=i,.deadline=start+6000000000ull};
        struct tb_video_run *run=&t.hd.common;
        if (t.deadline>deadline) t.deadline=deadline;
        tb_hd_init(&t.hd);
        if (error) tb_video_fail(run,(unsigned)error,0);
        else if (missing) tb_video_fail(run,40,missing);
        else tb_profile_decode(&t);
        uint32_t elapsed=tb_video_us(start);
        tb_profile_budget(&t);
        char line[116];
        int n=snprintf(line,sizeof line,"M2A_TVZ %u %u %u %d %u %u %u %u %u %u %u %u %u %u %u %u",
            run->codec,t.hd.clip->w,run->stage,run->status,run->frames,~t.hd.running,t.tags,
            t.checked,t.held,t.peak[0],t.peak[1],t.sum[0],t.sum[1],t.changed,t.retained_crc,elapsed);
        if (n>0 && (size_t)n<sizeof line) emit(ctx,line);
        if (run->stage || n<=0 || (size_t)n>=sizeof line) break;
    }
}
