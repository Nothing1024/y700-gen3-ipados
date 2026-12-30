// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include after the v23 verify() and the pinned reorderPTS/reorderDTS tables.
// Two verified Annex B streams only. The caller must first bind the entirety
// of data, length and offsets to clip as in load_local(). No parser, no queue.
#pragma once

_Static_assert(Frames == 30 && W == 1280 && H == 720, "Only the fixed B-picture pair");

static bool tb_reorder_gate(struct Result *r) {
    if (tb_frame_allowed()) return true;
    r->stage = stopped;
    return false;
}

static bool tb_reorder_send(const struct Clip *clip, const uint8_t *data, const unsigned *offsets,
                            AVCodecContext *ctx, AVPacket *packet, struct Result *r, unsigned n) {
    if (!tb_reorder_gate(r)) return false;
    if (n > Frames) { r->stage = "count"; return false; }
    if (n < Frames) {
        const unsigned begin = offsets[n], end = offsets[n+1];
        r->stage = "packet";
        if (begin != clip->offsets[n] || end != clip->offsets[n+1] ||
            begin >= end || end > clip->length || end - begin > 6297u) return false;
        r->error = av_new_packet(packet, (int)(end - begin));
        if (r->error < 0) return false;
        memcpy(packet->data, data + begin, end - begin);
        packet->pts = reorderPTS[n];
        packet->dts = reorderDTS[n];
        packet->duration = 1;
        packet->time_base = (AVRational){1, 30};
    }
    r->stage = "send";
#if TB_FRAME_FIRST_STEP
    const bool first = !n && clip == &clips[0];
    if (first && (!tb_frame_progress("p0") || !tb_reorder_gate(r))) return false;
#endif
    r->error = avcodec_send_packet(ctx, n == Frames ? NULL : packet);
#if TB_FRAME_FIRST_STEP
    if (first && !r->error && !tb_frame_progress("s0")) return false;
#endif
    av_packet_unref(packet);
    if (r->error == 0) ++r->submitted;
    return r->error == 0 && tb_reorder_gate(r);
}

// A startup EAGAIN and the gap after each completed picture are expected.
// Drain must terminate with EOF. Any other transition fails without a retry.
static bool tb_reorder_boundary(AVCodecContext *ctx, AVFrame *frame, struct Result *r, bool eof) {
    if (!tb_reorder_gate(r)) return false;
    int rc = avcodec_receive_frame(ctx, frame);
    if (rc >= 0) av_frame_unref(frame);
    if (!tb_reorder_gate(r)) return false;
    if (rc == (eof ? AVERROR_EOF : AVERROR(EAGAIN))) {
        if (eof) r->eof = true;
        return true;
    }
    if (eof && (rc >= 0 || rc == AVERROR(EAGAIN))) {
        // All 30 pictures were already consumed. Reject a trailing picture or
        // a missing terminal EOF without rolling back any verified counters.
        r->stage = "receive";
        r->error = AVERROR_INVALIDDATA;
    } else if (rc >= 0 || rc == AVERROR_EOF || rc == AVERROR(EAGAIN)) {
        r->stage = "count";
    } else {
        r->stage = "receive";
        r->error = rc;
    }
    return false;
}

// Call once per *display* slot, after pace_begin(index, pick).
// #0 sends packets 0 and 1; #1..28 send pick+1; #29 sends NULL exactly once.
// On success the caller borrows frame until tb_reorder_finish. Failure aborts
// this clip; normal outer cleanup owns ctx, packet and frame on every exit.
static bool tb_reorder_next(const struct Clip *clip, const uint8_t *data, const unsigned *offsets,
                            AVCodecContext *ctx, AVPacket *packet, AVFrame *frame,
                            struct Result *r, unsigned pick) {
    if (pick >= Frames || pick != r->frames || pick != r->drawn) {
        r->stage = "order"; return false;
    }
    if (!pick && (!tb_reorder_send(clip, data, offsets, ctx, packet, r, 0) ||
                  !tb_reorder_boundary(ctx, frame, r, false))) return false;
    if (!tb_reorder_send(clip, data, offsets, ctx, packet, r, pick+1)) return false;
    const int rc = avcodec_receive_frame(ctx, frame);
    if (!tb_reorder_gate(r)) return false;
    if (rc == AVERROR_EOF || rc == AVERROR(EAGAIN)) { r->stage = "count"; return false; }
    if (rc < 0) { r->stage = "receive"; r->error = rc; return false; }
#if TB_FRAME_FIRST_STEP
    if (!pick && clip == &clips[0] && !tb_frame_progress("pic")) return false;
#endif
    const enum AVPictureType type = !pick ? AV_PICTURE_TYPE_I :
        (pick < Frames-1 && (pick & 1)) ? AV_PICTURE_TYPE_B : AV_PICTURE_TYPE_P;
    if (ctx->has_b_frames != 1 || frame->pts != pick ||
        frame->pkt_dts != (pick == Frames-1 ? AV_NOPTS_VALUE : (int64_t)pick) ||
        frame->pict_type != type || !!(frame->flags & AV_FRAME_FLAG_KEY) != !pick) {
        r->stage = "order"; return false;
    }
    if (frame->flags & (AV_FRAME_FLAG_DISCARD | AV_FRAME_FLAG_INTERLACED)) {
        r->stage = "layout"; return false;
    }
    if (!verify(clip, frame, r)) return false;
    if (type == AV_PICTURE_TYPE_B) ++r->bFrames;
    return true;
}

// Call only after complete image consumption. No second AVFrame is allocated.
static bool tb_reorder_finish(AVCodecContext *ctx, AVFrame *frame, struct Result *r, unsigned pick) {
    av_frame_unref(frame);
    if (pick >= Frames || pick+1 != r->frames || pick+1 != r->drawn) {
        r->stage = "order"; return false;
    }
    return tb_reorder_boundary(ctx, frame, r, pick == Frames-1);
}
