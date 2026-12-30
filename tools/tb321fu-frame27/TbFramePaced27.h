// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included by TbFrame27.c only for the local, one-command-at-a-time v19 probe.
// No frame queue, compressed RGBA staging or second CPU stripe.
#pragma once

enum { PaceRow = Width * 4 };
_Static_assert(Width == 1280 && Height == 720 && !(TbTargetHeight % 2) &&
               TargetBytes * TbStripes == RGBA, "All bands must contain whole chroma rows");

static uint64_t paceBase, packetStart;
static unsigned baseUs;

#if TB_FRAME_DEADLINES
#include "TbFrameTimer27.h"
static uint64_t firstReady;
#if TB_FRAME_LEAD
// Only move the first HEVC packet into spare time after the last verified
// H.264 picture. Never run a second decoder or queue more than one frame.
enum { SwitchLeadUs = 12000 };
static unsigned switchUs[2];
static uint64_t switch_release(void) {
    return firstReady + (Frames-1) * 1000000ull / 30;
}
#endif
static unsigned timerUs[8], pairsUs[4][3], pairCount;

static unsigned greater_us(unsigned a, unsigned b) { return a > b ? a : b; }

static bool pace_wait(uint64_t due) {
    struct TbFrameWake w;
    if (!tb_frame_wait_until(due, workEnd, &w)) {
        if (tb_frame_allowed()) stopped = "clock";
        return false;
    }
    if (w.requested) {
        ++timerUs[0];
        timerUs[1] += w.requested;
        timerUs[2] += w.fired;
        timerUs[3] += w.resumed;
        timerUs[4] = greater_us(timerUs[4], w.resumed);
        timerUs[5] = greater_us(timerUs[5], w.fired > w.requested ? w.fired - w.requested : 0);
        timerUs[6] = greater_us(timerUs[6], w.resumed - w.fired);
        timerUs[7] += w.fired < w.requested;
    }
    return tb_frame_allowed();
}

static void pace_controls(void) {
    if (!tb_frame_allowed() || !tb_frame_progress("timers")) return;
    // Measure the exact same 10 ms request in AB / BA / BA / AB order.
    // No control is counted as playback time and partial pairs are omitted.
    for (unsigned i = 0; i < 4; ++i) {
        for (unsigned j = 0; j < 2; ++j) {
            if (!tb_frame_allowed()) return;
            if (now_us() + 10000 >= workEnd) { stopped = "timeout"; return; }
            if ((j == 0) == (i == 0 || i == 3)) {
                uint64_t start = now_us();
                if (usleep(10000)) { stopped = "clock"; return; }
                pairsUs[i][0] = (unsigned)(now_us() - start);
            } else {
                struct TbFrameWake w;
                if (!tb_frame_wait_until(0, workEnd, &w) || w.requested != 10000) {
                    if (tb_frame_allowed()) stopped = "clock";
                    return;
                }
                pairsUs[i][1] = w.fired;
                pairsUs[i][2] = w.resumed;
            }
            if (!tb_frame_allowed()) return;
        }
        ++pairCount;
    }
    (void)tb_frame_progress("done");
}
#endif

// Each slot belongs to one image in display order. Both clips share a
// clock. Never skip a late image or reuse one still being drawn.
static bool pace_begin(unsigned index, unsigned pick) {
    if (pick == 0 || pick == 1 || pick == 29 || pick % 5 == 0) {
        char mark[20];
        snprintf(mark, sizeof mark, "pace%u-%u", 264 + index, pick);
        if (!tb_frame_progress(mark)) return false;
    }
    if (!index && !pick) paceBase = now_us();
#if TB_FRAME_DEADLINES
    // Keep cold decoding on the timeline. Measure the 59 subsequent
    // ready-to-ready deadlines from the first verified image.
    const unsigned ordinal = index * Frames + pick;
    uint64_t due = ordinal ? firstReady + (ordinal-1) * 1000000ull / 30 : paceBase;
#if TB_FRAME_LEAD
    if (index == 1 && !pick) due = switch_release() - SwitchLeadUs;
#endif
#else
    const uint64_t due = paceBase + (index * Frames + pick) * 1000000ull / 30;
#endif
    for (;;) {
        if (!tb_frame_allowed()) return false;
        uint64_t now = now_us();
        if (now >= due) {
            packetStart = now;
            return true;
        }
        // Re-check absolute time and the original thermal gate even if
        // interrupted. Sleep in short intervals, without spinning.
#if TB_FRAME_DEADLINES
        if (!pace_wait(due)) return false;
#else
        uint64_t delay = due - now;
        usleep((unsigned)(delay > 10000 ? 10000 : delay));
#endif
    }
}

static const char *pace_draw(unsigned index, unsigned pick, const AVFrame *frame, struct Result *r) {
    const uint64_t begin = now_us();
    uint64_t end = begin + 1000000;
    if (workEnd < end) end = workEnd;
    unsigned phases[5] = {(unsigned)(begin - packetStart)};
#if TB_FRAME_FIRST_STEP
    // Reporting time uses the original drawing budget, never a new deadline.
    if (!index && !pick && !tb_frame_progress("raw")) return stopped;
#endif
#if TB_FRAME_LEAD
    const bool switching = index == 1 && !pick;
    uint64_t draw = begin;
    if (switching) {
        const uint64_t due = switch_release();
        // Hold only the checked raw frame. The original drawing deadline
        // and all thermal gates continue to run while waiting for release.
        while (draw < due) {
            if (!tb_frame_allowed() || !pace_wait(due)) return stopped;
            draw = now_us();
        }
    }
#endif
    uLong src = 0, dst = 0;
    for (unsigned stripe = 0; stripe < TbStripes; ++stripe) {
        if (!tb_frame_allowed()) return stopped;
        const uint64_t prep = now_us();
        if (prep >= end) return "timeout";
        for (unsigned y = 0; y < TbTargetHeight; y += 2) {
            const unsigned line = stripe * TbTargetHeight + y;
            const uint8_t *a = frame->data[0] + line * frame->linesize[0];
            const uint8_t *u = frame->data[1] + line / 2 * frame->linesize[1];
            const uint8_t *v = frame->data[2] + line / 2 * frame->linesize[2];
            uint8_t *out = rgba + y * PaceRow;
            tb_color720_row_pair(a, a + frame->linesize[0], u, v, out, out + PaceRow, Width);
        }
        phases[1] += (unsigned)(now_us() - prep);
        struct TbFramePass pass = {.index = index, .use_notify = true, .deadline_us = end};
        if (!tb_frame_metal_profile(rgba, PaceRow, &pass) || !pass.pixels)
            return stopped ? stopped : "metal";
        phases[2] += pass.submit_us;
        phases[3] += pass.wait_us;
        uint64_t check = now_us();
        if (memcmp(rgba, pass.pixels, TargetBytes)) return "readback";
        src = crc32(src, rgba, TargetBytes);
        dst = crc32(dst, pass.pixels, TargetBytes);
        phases[4] += (unsigned)(now_us() - check);
    }
    const unsigned source = (unsigned)crc32_combine(r->source, src, RGBA);
    const unsigned output = (unsigned)crc32_combine(r->output, dst, RGBA);
    if (src != expected[index][pick] || source != rgbPrefix[index][pick+1]) return "convert";
    if (dst != src || output != source) return "readback";
    if (!tb_frame_allowed()) return stopped;
    const uint64_t finish = now_us();
    if (finish >= end) return "timeout";
    // Commit the complete image only. A failed stripe never advances any
    // output checksum, timing sample or byte count.
    for (unsigned k = 0; k < 5; ++k) r->phase[k] += phases[k];
#if TB_FRAME_ROWS180
    if (!pick) memcpy(r->first, phases, sizeof phases);
#endif
#if TB_FRAME_DEADLINES
    if (!index && !pick) firstReady = finish;
#if TB_FRAME_LEAD
    if (switching) {
        switchUs[0] = (unsigned)(begin - paceBase);
        switchUs[1] = (unsigned)(draw - paceBase);
    }
#endif
#endif
    r->slots[pick][0] = (unsigned)(packetStart - paceBase);
    r->slots[pick][1] = (unsigned)(finish - paceBase);
    r->source = source;
    r->output = output;
    ++r->drawn;
    return NULL;
}
