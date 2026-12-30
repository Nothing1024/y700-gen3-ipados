// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mac CPU regression. No reader, external files, display, network, or hardware codec.
#define _DARWIN_C_SOURCE
#include <arm_neon.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>
#include <libavcodec/avcodec.h>
#include <libavutil/cpu.h>
#include <libavutil/log.h>

enum { W=1280, H=720, Frames=30, Active=W*H*3/2 };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[Frames+1], crc[Frames], all;
};
struct Result {
    const char *stage;
    int error;
    unsigned frames, crc, drawn, submitted, bFrames;
    bool eof;
};
#include "Fixtures.h"
#include "Timing.h"
#include "DecodeReference.h" // unmodified project neon_only(), verify(), and pinned prefix table

static uint64_t deadline;
static const char *stopped;
static bool tb_frame_allowed(void) {
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)>=deadline) stopped="timeout";
    return stopped==NULL;
}

// Record the real calls. Error tests alter selected input timestamps, never
// return values, and deliberately request boundaries at the wrong moment.
enum Case { Valid, Shifted, BadPTS, BadDTS, BadCRC, Bounds, Closed, EmptyEOF,
            ExtraEOF, PrematureEOF, Gate, Duplicate, MissedDraw, Cases };
static enum Case test;
static unsigned sent, received, decoded;
static int last_rc;
static bool badPacket;
static int record_send(AVCodecContext *c, AVPacket *pkt) {
    unsigned n=sent++;
    if (n>Frames || !!pkt!=(n<Frames)) badPacket=true;
    if (pkt && n<Frames) {
        int expected=n==0||n==29 ? (int)n : n&1 ? (int)n+1 : (int)n-1;
        if (pkt->pts!=expected || pkt->dts!=(int)n-1 || pkt->duration!=1 ||
            pkt->time_base.num!=1 || pkt->time_base.den!=30) badPacket=true;
        if (test==Shifted) { ++pkt->pts; ++pkt->dts; }
        if (test==BadPTS && n==2) pkt->pts=AV_NOPTS_VALUE;
        if (test==BadDTS && n==1) pkt->dts=1;
    }
    return last_rc=avcodec_send_packet(c,pkt);
}
static int record_receive(AVCodecContext *c, AVFrame *f) {
    ++received;
    last_rc=avcodec_receive_frame(c,f);
    if (!last_rc) ++decoded;
    return last_rc;
}
#define avcodec_send_packet record_send
#define avcodec_receive_frame record_receive
#include "TbFrameReorder27.h"
#undef avcodec_send_packet
#undef avcodec_receive_frame

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "clip=%u case=%d line=%d stage=%s frames=%u rc=%d\n", \
            index, test, __LINE__, r.stage, r.frames, last_rc); goto done; } } while(0)
#define STAGE(text) (!strcmp(r.stage,text))

static bool exercise(unsigned index) {
    const AVCodec *codec=avcodec_find_decoder(index?AV_CODEC_ID_HEVC:AV_CODEC_ID_H264);
    AVCodecContext *ctx=codec?avcodec_alloc_context3(codec):NULL;
    AVFrame *f=av_frame_alloc();
    AVPacket *p=av_packet_alloc();
    struct Result r={.stage="alloc"};
    struct Clip clip=clips[index];
    unsigned offsets[Frames+1];
    memcpy(offsets,clip.offsets,sizeof offsets);
    bool ok=false;
    stopped=NULL;
    sent=received=decoded=0;
    last_rc=0;
    badPacket=false;
    CHECK(ctx && f && p && !strcmp(codec->name,index?"hevc":"h264"));
    ctx->thread_count=1;
    ctx->thread_type=0;
    ctx->max_pixels=W*800;
    ctx->pkt_timebase=(AVRational){1,30};
    CHECK(!avcodec_open2(ctx,codec,NULL) && ctx->thread_count==1 && !ctx->active_thread_type);
    if (test==EmptyEOF || test==ExtraEOF) {
        if (test==ExtraEOF) {
            for (unsigned n=0;n<2;++n)
                CHECK(tb_reorder_send(&clip,clip.data,offsets,ctx,p,&r,n));
        }
        CHECK(!tb_reorder_boundary(ctx,f,&r,true));
        CHECK(last_rc==(test==ExtraEOF?0:AVERROR(EAGAIN)));
        CHECK(STAGE("receive") && r.error==AVERROR_INVALIDDATA && !f->data[0]);
    } else if (test==PrematureEOF) {
        CHECK(!avcodec_send_packet(ctx,NULL));
        CHECK(!tb_reorder_boundary(ctx,f,&r,false));
        CHECK(last_rc==AVERROR_EOF && STAGE("count"));
    } else {
        if (test==Gate) stopped="thermal";
        if (test==Bounds) offsets[1]=clip.length+1;
        if (test==BadCRC) clip.crc[2]^=1;
        if (test==Closed) CHECK(!avcodec_send_packet(ctx,NULL));
        for (unsigned pick=0;pick<Frames;++pick) {
            unsigned q=test==Duplicate && pick==1?0:pick;
            if (!tb_reorder_next(&clip,clip.data,offsets,ctx,p,f,&r,q)) break;
            CHECK(!p->data && f->pts==pick && r.frames==pick+1 && decoded==pick+1);
            CHECK(f->pkt_dts==(pick==29?AV_NOPTS_VALUE:(int64_t)pick));
            CHECK(f->pict_type==(!pick?AV_PICTURE_TYPE_I:
                  ((pick&1)&&pick<29)?AV_PICTURE_TYPE_B:AV_PICTURE_TYPE_P));
            CHECK(sent==pick+2 && received==2*pick+2 && r.crc==nvRef[index][pick+1]);
            if (test!=MissedDraw) ++r.drawn;
            if (!tb_reorder_finish(ctx,f,&r,pick)) break;
            CHECK(!f->data[0] && received==2*pick+3 &&
                  last_rc==(pick==29?AVERROR_EOF:AVERROR(EAGAIN)));
        }
        switch(test) {
            case Valid:
                CHECK(r.frames==30 && r.drawn==30 && r.crc==clip.all && !r.error);
                CHECK(sent==31 && received==61 && decoded==30 && last_rc==AVERROR_EOF);
                CHECK(r.submitted==31 && r.bFrames==14 && r.eof);
                break;
            case Closed: CHECK(STAGE("send") && r.error==AVERROR_EOF && !r.frames); break;
            case Gate: CHECK(STAGE("thermal") && !sent && !received); break;
            case Bounds: CHECK(STAGE("packet") && !sent && !received); break;
            case BadCRC: CHECK(STAGE("crc") && r.frames==2 && r.drawn==2); break;
            case BadDTS: case Shifted: CHECK(STAGE("order") && !r.frames && decoded==1); break;
            case BadPTS: CHECK(STAGE("order") && r.frames==1 && decoded==2); break;
            case Duplicate: CHECK(STAGE("order") && sent==2 && r.frames==1); break;
            case MissedDraw: CHECK(STAGE("order") && !r.drawn && r.frames==1); break;
            default: CHECK(false);
        }
        CHECK(r.crc==nvRef[index][r.frames]);
    }
    CHECK(!badPacket && !p->data && sent<=31 && received<=61);
    ok=true;
done:
    av_frame_free(&f); av_packet_free(&p); avcodec_free_context(&ctx);
    return ok;
}

int main(int argc,char **argv) {
    (void)argv;
    alarm(8);
    deadline=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)+6000000000ull;
    av_log_set_level(AV_LOG_QUIET);
    if (argc!=1 || strcmp(av_version_info(),"9.0.2") || !neon_only()) return 2;
    for (unsigned index=0;index<2;++index)
        for (test=Valid;test<Cases;++test)
            if (!exercise(index)) return 1;
    puts("Two real decoders: 60 ordered frames; 24 rejection cases passed");
    return 0;
}
