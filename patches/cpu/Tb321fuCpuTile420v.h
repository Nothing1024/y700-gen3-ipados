// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed private copies of 1280 x 720 video-range images. No IOSurface is held.
#pragma once
#include "Tb321fuVideoAutoNv12.h"
#include "Tb321fuVideoClock.h"
#include <stdlib.h>

enum { TB_TILE_W = 1280, TB_TILE_H = 720, TB_TILE_PAD = 64 };
_Static_assert(TB_HD_COUNT == 30, "expected thirty frames");
_Static_assert(kvImageNoFlags == 0 && kvImageDoNotTile != 0, "invalid vImage flags");
struct tb_video_cpu_bench {
    CVPixelBufferRef image;
    uint8_t *storage;
    unsigned compared;
    uint64_t last_cpu_us, last_wall_ns;
    struct tb_tile_sample {
        uint32_t wall[2], envelope[2];
        unsigned cpu[2], placement;
    } samples[TB_HD_COUNT];
};

#ifdef TB_TILE_MAC
extern int tb_tile_host_ready(void);
#endif

static bool tb_tile_padding_ok(const uint8_t *data, size_t span, uint8_t value) {
    for (unsigned i=0; i<TB_TILE_PAD; ++i) {
        if (data[i]!=value || data[TB_TILE_PAD+span+i]!=value) return false;
    }
    return true;
}

static void tb_vcpu_pair(struct tb_hd_run *hd) {
    struct tb_video_cpu_bench *b=hd->bench;
    struct tb_video_run *run=&hd->common;
    const unsigned i=b->compared;
    if (!b->storage || i>=TB_HD_COUNT || i+1!=run->frames ||
        hd->clip->w!=TB_TILE_W || hd->clip->h!=TB_TILE_H ||
        (run->codec!=264 && run->codec!=265)) {
        tb_video_fail(run,19,0);
        return;
    }
#ifdef TB_TILE_MAC
    if (!tb_tile_host_ready()) {
        tb_video_fail(run,22,0);
        return;
    }
#endif
    const uint64_t started=tb_video_clock();
    const size_t area=TB_TILE_W*TB_TILE_H, bytes=area*3/2, span=area*4, extent=span+2*TB_TILE_PAD;
    uint8_t *data=b->storage;
    uint8_t *base[2]={data+bytes,data+bytes+extent};
    uint8_t *saved=data+bytes+2*extent;
    memcpy(saved,data,bytes);
    memset(base[0],0x15,extent);
    memset(base[1],0xba,extent);
    // Reverse the first method and initial output slot between codecs.
    const unsigned phase=(run->codec==265);
    const unsigned first=(i&1u)^phase, serial_slot=((i>>1)&1u)^phase;
    struct tb_tile_sample *sample=&b->samples[i];
    for (unsigned pass=0;pass<2;++pass) {
        const unsigned kind=pass^first, slot=kind^serial_slot;
        const vImage_Flags flags=kind?kvImageNoFlags:kvImageDoNotTile;
        uint8_t *out=base[slot]+TB_TILE_PAD;
        if (!pass) sample->placement=kind|((slot^kind)<<1);
        if (memcmp(saved,data,bytes)) {
            tb_video_fail(run,23,0);
            return;
        }
        const uint64_t outer_start=tb_video_clock();
        const struct tb_vcpu_time before_cpu=tb_vcpu_process_time();
        const uint64_t before=tb_video_clock();
        const bool ok=tb_tile_convert(TB_AUTO_420V,TB_TILE_W,TB_TILE_H,data,bytes,
            data,TB_TILE_W,data+area,TB_TILE_W,out,TB_TILE_W*4,span,flags);
        const uint64_t after=tb_video_clock();
        const struct tb_vcpu_time after_cpu=tb_vcpu_process_time();
        const uint64_t outer_end=tb_video_clock();
        if (!ok) {
            tb_video_fail(run,19,0);
            return;
        }
        const int32_t status=tb_vcpu_elapsed(i,kind,before,after,before_cpu,after_cpu,
                                             &sample->wall[kind],&sample->cpu[kind]);
        if (status) {
            tb_video_fail(run,21,status);
            return;
        }
        if (!started || outer_start<started || outer_start<b->last_wall_ns ||
            before<outer_start || outer_end<after || before_cpu.cpu_us<b->last_cpu_us) {
            tb_video_fail(run,24,-(int32_t)(1+2*i+kind));
            return;
        }
        if (outer_end-started>250000000ull) {
            tb_video_fail(run,16,0);
            return;
        }
        // The process reading also covers both calls to getrusage. Bound it
        // with the outer elapsed interval, allowing two microseconds rounding.
        sample->envelope[kind]=(uint32_t)((outer_end-outer_start+999u)/1000u);
        if (sample->wall[kind]>sample->envelope[kind] || !sample->cpu[kind] ||
            sample->cpu[kind]>8u*sample->envelope[kind]+2u) {
            tb_video_fail(run,25,-(int32_t)(1+2*i+kind));
            return;
        }
        b->last_cpu_us=after_cpu.cpu_us;
        b->last_wall_ns=outer_end;
    }
    if (memcmp(saved,data,bytes)) {
        tb_video_fail(run,23,0);
        return;
    }
    if (!tb_tile_padding_ok(base[0],span,0x15) || !tb_tile_padding_ok(base[1],span,0xba) ||
        memcmp(base[0]+TB_TILE_PAD,base[1]+TB_TILE_PAD,span)) {
        tb_video_fail(run,20,0);
        return;
    }
    b->compared++;
}

static void tb_vcpu_report(struct tb_hd_run *hd,void (*emit)(void *,const char *),void *ctx) {
    struct tb_video_cpu_bench *b=hd->bench;
    if (b->image) CFRelease(b->image);
    free(b->storage);
    if (hd->common.stage || b->compared!=TB_HD_COUNT) return;
    // Each row contains the codec, first frame index, actual order and buffer
    // placement of two pairs, then two groups of serial / automatic wall and CPU us.
    for (unsigned i=0;i<TB_HD_COUNT;i+=2) {
        const struct tb_tile_sample *a=&b->samples[i], *d=&b->samples[i+1];
        char line[116];
        int n=snprintf(line,sizeof line,"M2A_TVF %u %u %u %u %u %u %u %u %u %u %u %u %u %u %u",
            hd->common.codec,i,a->placement|(d->placement<<2),
            a->wall[0],a->wall[1],a->cpu[0],a->cpu[1],a->envelope[0],a->envelope[1],
            d->wall[0],d->wall[1],d->cpu[0],d->cpu[1],d->envelope[0],d->envelope[1]);
        if (n<=0 || (size_t)n>=sizeof line) return;
        emit(ctx,line);
    }
}
