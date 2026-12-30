// SPDX-License-Identifier: BSD-2-Clause-Patent
// Application-owned, pinned, one-second silent fixtures only. All positions
// must be known up front. Each borrowed sample is delivered in display order.
#pragma once
#include "Tb321fuVideoWindow.h"

typedef bool (*tb_batch_accept)(void *context,CMSampleBufferRef sample,
                                unsigned display_position,uint8_t destinations);

struct tb_batch_plan {
    uint8_t destinations[30]; // Bit j requests a copy in output slot j.
    unsigned first,last,unique;
};

static inline bool tb_batch_plan(const unsigned *requested,unsigned count,
                                 struct tb_batch_plan *out) {
    if (!count || count>8 || !tb_video_separate(requested,sizeof *requested*count,out,sizeof *out))
        return false;
    struct tb_batch_plan plan={.first=30};
    for (unsigned j=0;j<count;++j) {
        const unsigned frame=requested[j];
        if (frame>=30) return false;
        if (!plan.destinations[frame]) ++plan.unique;
        plan.destinations[frame]|=(uint8_t)(1u<<j);
        if (frame<plan.first) plan.first=frame;
        if (frame>plan.last) plan.last=frame;
    }
    *out=plan;
    return true;
}

struct tb_batch_status {
    struct tb_movie_window_stats decoder;
    uint8_t delivered;
    unsigned pictures;
};

struct tb_batch_context {
    struct tb_batch_plan plan;
    struct tb_batch_status status;
    tb_batch_accept accept;
    void *client;
    unsigned next;
};

static inline bool tb_batch_collect(void *ctx,CMSampleBufferRef sample) {
    struct tb_batch_context *q=ctx;
    const unsigned i=q->next;
    if (i>q->plan.last || !sample || !CMSampleBufferIsValid(sample) ||
        !CMSampleBufferDataIsReady(sample) || CMSampleBufferGetNumSamples(sample)!=1) return false;
    const CMTime actual=CMSampleBufferGetOutputPresentationTimeStamp(sample);
    if (!CMTIME_IS_NUMERIC(actual) || CMTimeCompare(actual,CMTimeMake(i,30))) return false;
    ++q->next;
    const uint8_t slots=q->plan.destinations[i];
    if (!slots) return true;
    if ((slots&q->status.delivered) || !q->accept(q->client,sample,i,slots)) return false;
    q->status.delivered|=slots;
    ++q->status.pictures;
    return true;
}

// This does not retain a full clip or choose a new pixel format. The caller
// copies its thumbnail or retains the sample before returning. A cancellation
// stops immediately, and delivered contains only the accepted destinations.
static inline struct tb_batch_status tb_movie_batch(const uint8_t *data,size_t length,
        const unsigned *requested,unsigned count,bool disable_hardware,
        tb_batch_accept accept,void *client) {
    struct tb_batch_context q={.accept=accept,.client=client};
    if (!accept || !tb_batch_plan(requested,count,&q.plan))
        return (struct tb_batch_status){.decoder={.stage=1}};
    q.next=q.plan.first;
    q.status.decoder=tb_movie_play_window(data,length,q.plan.first,q.plan.last-q.plan.first+1,
        disable_hardware,true,tb_batch_collect,&q);
    if (!q.status.decoder.stage && (q.next!=q.plan.last+1 || q.status.pictures!=q.plan.unique ||
        q.status.delivered!=(1u<<count)-1)) q.status.decoder.stage=16;
    return q.status;
}
