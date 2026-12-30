// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone timed trial. The same four silent MP4 files and reference CRCs
// as the AVAssetReader test. No AVFoundation, file URL, network or audio.
#include "Tb321fuVideoMp4Files.h"
#include "Tb321fuVideoWindowBindings.h"

struct tb_window_trial {
    struct tb_hd_run hd;
    CMSampleBufferRef hold[3];
    unsigned phase, position, end, complete, seek_mask, hold_mask;
    unsigned excluded, empty, submitted;
    uint32_t full_crc;
    uint64_t deadline;
};

static bool tb_window_verify(struct tb_window_trial *t, CMSampleBufferRef sample, unsigned index) {
    struct tb_video_run *run=&t->hd.common;
    const struct tb_video_api *a=run->a;
    if (tb_video_clock()>=t->deadline) {
        tb_video_fail(run,16,0);
        return false;
    }
    if (!sample || index>=TB_HD_COUNT || !a->CMSampleBufferIsValid(sample) ||
        !a->CMSampleBufferDataIsReady(sample) || a->CMSampleBufferGetNumSamples(sample)!=1) {
        tb_video_fail(run,41,0);
        return false;
    }
    CMTime pts=a->CMSampleBufferGetPresentationTimeStamp(sample);
    CMTime delivered=a->CMSampleBufferGetOutputPresentationTimeStamp(sample);
    CMTime duration=a->CMSampleBufferGetDuration(sample);
    if (!CMTIME_IS_NUMERIC(delivered) || !CMTIME_IS_NUMERIC(duration) ||
        a->CMTimeCompare(delivered,a->CMTimeMake(index,30)) ||
        a->CMTimeCompare(duration,a->CMTimeMake(1,30))) {
        tb_video_fail(run,42,0);
        return false;
    }
    // The original HD callback checks geometry, both planes, the exact PTS
    // and the per-frame CRC. Only the first pass contributes to full_crc.
    run->frames=index;
    tb_hd_output(&t->hd,run,0,0,a->CMSampleBufferGetImageBuffer(sample),pts,duration);
    return !run->stage && run->frames==index+1;
}

static bool tb_window_collect(void *ctx, CMSampleBufferRef sample) {
    struct tb_window_trial *t=ctx;
    if (t->phase<1 || t->phase>3 || t->position>=t->end || t->hold[t->phase-1] ||
        !tb_window_verify(t,sample,t->position)) return false;
    if (t->phase==1) ++t->complete;
    if (++t->position==t->end) {
        t->hold[t->phase-1]=(CMSampleBufferRef)CFRetain(sample);
        if (t->phase>1) t->seek_mask|=1u<<(t->phase-2);
    }
    return true;
}

static void tb_window_recheck(struct tb_window_trial *t, unsigned slot, unsigned index) {
    if (!tb_window_verify(t,t->hold[slot],index)) {
        tb_video_fail(&t->hd.common,43,0);
        return;
    }
    t->hold_mask|=1u<<slot;
    CFRelease(t->hold[slot]);
    t->hold[slot]=NULL;
}

static void tb_window_decode(struct tb_window_trial *t, unsigned id) {
    const struct tb_mp4_file file=tb_mp4_files[id];
    const unsigned first[3]={0,13,0}, count[3]={30,1,1};
    struct tb_video_run *run=&t->hd.common;
    if (file.length>8192 || !file.bytes || !file.length) {
        tb_video_fail(run,44,0);
        return;
    }
    for (unsigned p=0;p<3 && !run->stage;++p) {
        t->phase=p+1;
        if (tb_video_clock()>=t->deadline) {
            tb_video_fail(run,16,0);
            break;
        }
        t->position=first[p];
        t->end=t->position+count[p];
        const struct tb_movie_window_stats result=tb_movie_play_window(
            file.bytes,file.length,first[p],count[p],false,true,tb_window_collect,t,t->deadline);
        t->submitted+=result.submitted;
        t->excluded+=result.excluded;
        t->empty+=result.excluded-result.excluded_images;
        if (result.stage) tb_video_fail(run,100+result.stage,result.status);
        if (t->position!=t->end || !t->hold[p] || result.peak_held!=1 ||
            result.submitted!=t->end || result.excluded!=first[p] || result.supplied!=count[p])
            tb_video_fail(run,45,0);
        if (run->stage) break;
        if (!p) {
            t->full_crc=~t->hd.running;
            if (t->complete!=30 || t->full_crc!=t->hd.clip->all_crc) {
                tb_video_fail(run,15,0);
                break;
            }
            tb_window_recheck(t,0,29);
        }
    }
    if (!run->stage) {
        // Keep picture 13 across a complete new decoder session for picture 0.
        t->phase=4;
        tb_window_recheck(t,1,13);
        if (!run->stage) tb_window_recheck(t,2,0);
        if (run->callbacks!=35 || t->seek_mask!=3 || t->hold_mask!=7 ||
            t->submitted!=45 || t->excluded!=13 || t->empty>13)
            tb_video_fail(run,46,0);
    }
    for (unsigned i=0;i<3;++i) if (t->hold[i]) {
        CFRelease(t->hold[i]);
        t->hold[i]=NULL;
    }
}

static void tb_video_hd(const struct tb_video_api *api, int error,
                        void (*emit)(void *,const char *), void *ctx) {
    const uint64_t deadline=tb_video_clock()+20000000000ull;
    const int32_t missing=error?0:tb_window_missing(api);
    for (unsigned i=0;i<TB_HD_CLIPS;++i) {
        const uint64_t start=tb_video_clock();
        struct tb_window_trial t={.hd={.clip=&tb_hd[i],.common={.a=api,.codec=tb_hd[i].codec}},
                                  .deadline=start+6000000000ull};
        struct tb_video_run *run=&t.hd.common;
        if (t.deadline>deadline) t.deadline=deadline;
        tb_hd_init(&t.hd);
        if (error) tb_video_fail(run,(unsigned)error,0);
        else if (missing) tb_video_fail(run,40,missing);
        else tb_window_decode(&t,i);
        uint32_t elapsed=tb_video_us(start);
        if (tb_video_clock()>=t.deadline) tb_video_fail(run,16,0);
        char line[116];
        int n=snprintf(line,sizeof line,"M2A_TVI %u %u %u %d %u %u %u %u %u %u %u %u %u %u",
            run->codec,t.hd.clip->w,run->stage,run->status,t.phase,t.complete,t.full_crc,
            t.seek_mask,t.hold_mask,t.excluded,t.empty,t.submitted,elapsed,t.hd.callback_us);
        if (n>0 && (size_t)n<sizeof line) emit(ctx,line);
    }
}
