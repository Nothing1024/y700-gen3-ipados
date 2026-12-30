// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compare two 160x90 box filters on each of the four verified private movies.
// No playback, color conversion, display surface or audio. An interval covers
// only the downsample itself. The second pass reverses order and output slots.
#include <stdlib.h>
#include "Tb321fuVideoMp4Files.h"
#include "Tb321fuVideoWindowBindings.h"
#include "Tb321fuVideoPreviewNeon.h"
#include "Tb321fuVideoShrinkExpected.h"

struct tb_shrink_trial {
    struct tb_hd_run hd;
    uint64_t deadline,wall[2],cpu[2];
    unsigned movie,pairs,wall_wins,cpu_wins;
    uint32_t crc;
    uint8_t (*out)[TB_PREVIEW_SIZE];
};

static bool tb_shrink_budget(struct tb_shrink_trial *t) {
    if (tb_video_clock()>=t->deadline) tb_video_fail(&t->hd.common,16,0);
    return !t->hd.common.stage;
}

static uint32_t tb_shrink_crc(const struct tb_shrink_trial *t,const uint8_t *bytes) {
    uint32_t crc=UINT32_MAX;
    for (unsigned i=0;i<TB_PREVIEW_SIZE;++i) crc=t->hd.crc_table[0][(crc^bytes[i])&255]^(crc>>8);
    return ~crc;
}

__attribute__((noinline))
static bool tb_shrink_pair(struct tb_shrink_trial *t,const struct tb_preview_source *source,
                            unsigned frame,unsigned round) {
    struct tb_video_run *run=&t->hd.common;
    if (!tb_shrink_budget(t)) return false;
    const unsigned first=(t->movie+frame+round)&1;
    uint64_t wall[2],cpu[2];
    memset(t->out[0],0x32,TB_PREVIEW_SIZE);
    memset(t->out[1],0x69,TB_PREVIEW_SIZE);
    for (unsigned k=0;k<2;++k) {
        const unsigned which=first^k;
        uint8_t *output=t->out[which^round];
        const uint64_t c0=clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
        const uint64_t t0=tb_video_clock();
        bool ok=which?tb_preview_shrink_neon(source,output,TB_PREVIEW_SIZE):
                      tb_preview_shrink(source,output,TB_PREVIEW_SIZE);
        const uint64_t t1=tb_video_clock();
        const uint64_t c1=clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
        const int32_t where=(int32_t)(1+frame*4+round*2+which);
        if (!ok) tb_video_fail(run,47,where);
        else if (!t0 || t1<=t0 || t1-t0>=1000000000ull) tb_video_fail(run,51,where);
        else if (!c0 || !c1) tb_video_fail(run,52,where);
        else if (c1<=c0 || c1-c0>=1000000000ull) tb_video_fail(run,53,where);
        if (!tb_shrink_budget(t)) return false;
        wall[which]=t1-t0;
        cpu[which]=c1-c0;
    }
    if (memcmp(t->out[0],t->out[1],TB_PREVIEW_SIZE)) tb_video_fail(run,48,(int32_t)(1+frame));
    t->crc=tb_shrink_crc(t,t->out[0]);
    if (t->crc!=tb_shrink_expected[t->movie][frame]) tb_video_fail(run,49,(int32_t)(1+frame));
    if (!tb_shrink_budget(t)) return false;
    for (unsigned i=0;i<2;++i) {
        t->wall[i]+=wall[i];
        t->cpu[i]+=cpu[i];
    }
    t->wall_wins+=wall[1]<wall[0];
    t->cpu_wins+=cpu[1]<cpu[0];
    ++t->pairs;
    return true;
}

static bool tb_shrink_collect(void *context,CMSampleBufferRef sample) {
    struct tb_shrink_trial *t=context;
    struct tb_video_run *run=&t->hd.common;
    const struct tb_video_api *a=run->a;
    unsigned frame=run->frames;
    if (!tb_shrink_budget(t)) return false;
    if (frame>=TB_HD_COUNT || !sample || !a->CMSampleBufferIsValid(sample) ||
        !a->CMSampleBufferDataIsReady(sample) || a->CMSampleBufferGetNumSamples(sample)!=1) {
        tb_video_fail(run,41,0);
        return false;
    }
    CMTime pts=a->CMSampleBufferGetPresentationTimeStamp(sample);
    CMTime supplied=a->CMSampleBufferGetOutputPresentationTimeStamp(sample);
    CMTime duration=a->CMSampleBufferGetDuration(sample);
    if (!CMTIME_IS_NUMERIC(pts) || !CMTIME_IS_NUMERIC(supplied) || !CMTIME_IS_NUMERIC(duration) ||
        a->CMTimeCompare(supplied,a->CMTimeMake(frame,30)) || a->CMTimeCompare(pts,supplied) ||
        a->CMTimeCompare(duration,a->CMTimeMake(1,30))) {
        tb_video_fail(run,42,0);
        return false;
    }
    CVPixelBufferRef pixel=a->CMSampleBufferGetImageBuffer(sample);
    tb_hd_output(&t->hd,run,0,0,pixel,pts,duration);
    if (run->stage || run->frames!=frame+1) return false;
    CVReturn status=a->CVPixelBufferLockBaseAddress(pixel,kCVPixelBufferLock_ReadOnly);
    if (status) { tb_video_fail(run,12,status); return false; }
    struct tb_preview_source source={.width=t->hd.clip->w,.height=t->hd.clip->h,
                                     .format=a->CVPixelBufferGetPixelFormatType(pixel)};
    for (unsigned p=0;p<2;++p) {
        source.plane[p]=a->CVPixelBufferGetBaseAddressOfPlane(pixel,p);
        source.stride[p]=a->CVPixelBufferGetBytesPerRowOfPlane(pixel,p);
        if (source.stride[p]<=16384 && a->CVPixelBufferGetWidthOfPlane(pixel,p)==(source.width>>p) &&
            a->CVPixelBufferGetHeightOfPlane(pixel,p)==(source.height>>p))
            source.capacity[p]=source.stride[p]*(source.height>>p);
    }
    if (tb_shrink_pair(t,&source,frame,0)) tb_shrink_pair(t,&source,frame,1);
    status=a->CVPixelBufferUnlockBaseAddress(pixel,kCVPixelBufferLock_ReadOnly);
    if (status) tb_video_fail(run,13,status);
    return tb_shrink_budget(t);
}

static void tb_shrink_decode(struct tb_shrink_trial *t) {
    struct tb_video_run *run=&t->hd.common;
    if (!tb_shrink_budget(t)) return;
    const struct tb_mp4_file file=tb_mp4_files[t->movie];
    if (!file.bytes || !file.length || file.length>8192) { tb_video_fail(run,44,0); return; }
    t->out=calloc(2,sizeof *t->out);
    if (!t->out) { tb_video_fail(run,50,0); return; }
    const struct tb_movie_window_stats stats=tb_movie_play_window(file.bytes,file.length,0,
        TB_HD_COUNT,false,true,tb_shrink_collect,t,t->deadline);
    free(t->out);
    t->out=NULL;
    if (stats.stage) tb_video_fail(run,100+stats.stage,stats.status);
    if (stats.supplied!=30 || stats.submitted!=30 || stats.callbacks!=30 || stats.peak_held!=1 ||
        run->callbacks!=30 || run->frames!=30 || t->pairs!=60) tb_video_fail(run,45,0);
    if ((~t->hd.running)!=t->hd.clip->all_crc) tb_video_fail(run,46,0);
}

static uint32_t tb_shrink_us(uint64_t ns) { return (uint32_t)((ns+999)/1000); }

static void tb_video_hd(const struct tb_video_api *api,int error,void (*emit)(void *,const char *),
                        void *ctx) {
    const uint64_t deadline=tb_video_clock()+20000000000ull;
    int32_t missing=error?0:tb_window_missing(api);
    for (unsigned i=0;i<TB_HD_CLIPS;++i) {
        uint64_t start=tb_video_clock();
        struct tb_shrink_trial t={.hd={.clip=tb_hd+i,.common={.a=api,.codec=tb_hd[i].codec}},
                                  .movie=i,.deadline=start+6000000000ull};
        struct tb_video_run *run=&t.hd.common;
        if (t.deadline>deadline) t.deadline=deadline;
        tb_hd_init(&t.hd);
        if (error) tb_video_fail(run,(unsigned)error,0);
        else if (missing) tb_video_fail(run,40,missing);
        else tb_shrink_decode(&t);
        tb_shrink_budget(&t);
        char line[116];
        int n=snprintf(line,sizeof line,"M2A_TVN %u %u %u %d %u %u %u %u %u %u %u %u %u %u %u %u",
            run->codec,t.hd.clip->w,run->stage,run->status,run->frames,~t.hd.running,t.pairs,
            t.pairs*TB_PREVIEW_SIZE,t.crc,tb_shrink_us(t.wall[0]),tb_shrink_us(t.wall[1]),
            tb_shrink_us(t.cpu[0]),tb_shrink_us(t.cpu[1]),t.wall_wins,t.cpu_wins,tb_video_us(start));
        if (n>0 && (size_t)n<sizeof line) emit(ctx,line);
        if (run->stage || n<=0 || (size_t)n>=sizeof line) break;
    }
}
