// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#if TB_FRAME_POLL && !TB_FRAME_PAIR
#error "Polling comparison requires the paired path"
#endif
#if TB_FRAME_NOTIFY && !TB_FRAME_POLL
#error "Completion notification requires the paired polling path"
#endif
#if TB_FRAME_FULL_RES && (!TB_FRAME_NOTIFY || TB_FRAME_COLOR_PAIR)
#error "The full-size comparison requires v9 options without the v10 color pass"
#endif
#if TB_FRAME_STRIPES && !TB_FRAME_FULL_RES
#error "Four equal-height stripes require the full-size comparison"
#endif
#if TB_FRAME_SINGLE && !TB_FRAME_STRIPES
#error "The single pass is only available for striped 720p frames"
#endif
#if TB_FRAME_YUV_GPU && (!TB_FRAME_SINGLE || TB_FRAME_ROW_PAIR || TB_FRAME_NEON_PAIR || TB_FRAME_COLOR_PAIR)
#error "GPU conversion requires one striped pass without a CPU timing comparison"
#endif
#if TB_FRAME_NV12_PREFETCH && !TB_FRAME_YUV_GPU
#error "NV12 prefetch requires the GPU conversion pass"
#endif
#if TB_FRAME_FULL_RES
enum { TbVideoWidth = 1280, TbVideoHeight = 720 };
#else
enum { TbVideoWidth = 640, TbVideoHeight = 360 };
#endif
#if TB_FRAME_REORDER && !TB_FRAME_LOCAL_WAKE
#error "B-picture timing requires the measured local reader"
#endif
#if TB_FRAME_LINEAR_UPLOAD && (TB_FRAME_LINEAR_UPLOAD != 1 || TB_FRAME_LINEAR_TARGET != 1 || TB_FRAME_REORDER != 1)
#error "Linear upload requires the v26 linear target and reordered 720p frames"
#endif
#if TB_FRAME_THREE_STRIPES && (TB_FRAME_THREE_STRIPES != 1 || TB_FRAME_LINEAR_UPLOAD != 1)
#error "Three 240-row stripes require the v27 shared input and output"
#endif
#if TB_FRAME_LOCAL_WAKE && !TB_FRAME_LEAD
#error "Reader wake timing requires the HEVC preroll comparison"
#endif
#if TB_FRAME_LEAD && !TB_FRAME_ROWS180
#error "HEVC preroll requires four 180-row bands and first-frame measurements"
#endif
#if TB_FRAME_ROWS180 && (!TB_FRAME_MOTION || !TB_FRAME_DEADLINES || !TB_FRAME_PACED)
#error "The 180-row comparison requires the timed motion fixtures"
#endif
#if TB_FRAME_PACED
#if !TB_FRAME_LOCAL || !TB_FRAME_SINGLE || !TB_FRAME_PROFILE || !TB_FRAME_NOTIFY || TB_FRAME_YUV_GPU
#error "Paced drawing requires local 720p CPU conversion with completion notifications"
#endif
#if TB_FRAME_THREE_STRIPES
// Retain the v22 timing fields and all v27 prerequisites. Only geometry changes.
enum { TbStripes = 3, TbTargetHeight = TbVideoHeight / TbStripes };
_Static_assert(TbTargetHeight == 240 && TbTargetHeight * TbStripes == TbVideoHeight,
               "Three complete, chroma-aligned stripes per 720p frame");
#elif TB_FRAME_ROWS180
enum { TbStripes = 4, TbTargetHeight = TbVideoHeight / TbStripes };
_Static_assert(TbTargetHeight == 180 && TbTargetHeight * TbStripes == TbVideoHeight,
               "Use the same full-resolution bands as the four-command path");
#else
enum { TbStripes = 8, TbTargetHeight = TbVideoHeight / TbStripes };
_Static_assert(TbTargetHeight == 90 && TbTargetHeight * TbStripes == TbVideoHeight,
               "Every stripe must contain whole chroma rows");
#endif
#elif TB_FRAME_STRIPES
enum { TbStripes = 4, TbTargetHeight = TbVideoHeight / TbStripes };
_Static_assert(TbTargetHeight == 180 && TbTargetHeight * TbStripes == TbVideoHeight,
               "A stripe covers exactly one quarter of the full-height frame");
#else
enum { TbTargetHeight = TbVideoHeight };
#endif

#ifdef __cplusplus
extern "C" {
#endif

// The caller owns thermal and overall time limits. All calls are serial.
bool tb_frame_allowed(void);
#ifndef TB_FRAME_PROGRESS
#define TB_FRAME_PROGRESS 0
#endif
#if TB_FRAME_PROGRESS
// Fixed labels before device/library/pipeline/target and the first frame's
// upload/draw/commit/status/readback. A failed publication stops the probe.
bool tb_frame_progress(const char *stage);
#endif
bool tb_frame_metal_start(void);
#if TB_FRAME_LINEAR_UPLOAD
// Borrow after start. CPU writes only between completed passes. Never free.
uint8_t *tb_frame_metal_input(void);
#endif
#if TB_FRAME_NOTIFY
struct TbFrameNotify {
    unsigned total_us, calls, max_us, timeouts, immediate, fallback;
};
#endif
#if TB_FRAME_POLL
struct TbFrameSleep {
    unsigned total_us, calls, max_us, over_5ms;
};

static inline unsigned tb_frame_poll_delay(bool fixed, uint64_t elapsed_us) {
    return !fixed && elapsed_us < 8000 ? 250 : 1000;
}

static inline void tb_frame_note_sleep(struct TbFrameSleep *s, unsigned elapsed_us) {
    s->total_us += elapsed_us;
    ++s->calls;
    if (elapsed_us > s->max_us) s->max_us = elapsed_us;
    s->over_5ms += elapsed_us > 5000;
}
#endif
#if TB_FRAME_PROFILE
// One command in flight. The borrowed shared buffer is valid until the next
// submission or stop, and is exposed only after successful completion.
struct TbFramePass {
    unsigned index, next;
#if TB_FRAME_NV12_PREFETCH
    // Only the blocking caller can issue this work. No pointer escapes to the handler.
    uint8_t *ahead;
    unsigned frame, prefetched;
#endif
    uint8_t *spare;
    const uint8_t *pixels;
    bool attempted, valid;
    unsigned submit_us, wait_us, prefetch_us;
#if TB_FRAME_NOTIFY
    bool use_notify;
    uint64_t deadline_us;
    struct TbFrameNotify notice;
#endif
#if TB_FRAME_POLL
    bool fixed_poll;
    struct TbFrameSleep sleep;
#elif TB_FRAME_PAIR
    bool copy;
#endif
};
#if TB_FRAME_NV12_PREFETCH
bool tb_frame_next_nv12(unsigned index, unsigned frame, unsigned next, uint8_t *dest);
#elif !TB_FRAME_POLL
bool tb_frame_prefetch(unsigned index, unsigned frame, uint8_t *dest);
#endif
bool tb_frame_metal_profile(const uint8_t *rgba, size_t stride, struct TbFramePass *pass);
#else
// Upload 640 x 360 RGBA8 and copy 921600 tightly packed bytes to a separate
// buffer only on completion. Compare them to the decoded input in the caller.
bool tb_frame_metal_draw(const uint8_t *rgba, size_t stride, uint8_t *readback, size_t readbackBytes);
#endif
const char *tb_frame_metal_stage(void);
void tb_frame_metal_stop(void);

#ifdef __cplusplus
}
#endif
