// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdbool.h>
#include <stdint.h>

#if TB_FRAME_EARLY_ASSET && (TB_FRAME_EARLY_ASSET != 1 || TB_FRAME_FIRST_STEP != 1 || TB_FRAME_VERIFIED_READ != 1)
#error "Early asset measurement requires first-frame steps on verified reads"
#endif

#if TB_FRAME_VERIFIED_READ && (TB_FRAME_VERIFIED_READ != 1 || TB_FRAME_ASSET_PARTS != 1 || \
                               TB_FRAME_MOTION != 1 || CHECK27_PREVIEW_LOCAL)
#error "Fixed-file preflight requires the standalone v29 reader"
#endif

#if TB_FRAME_ASSET_PARTS && (TB_FRAME_ASSET_PARTS != 1 || TB_FRAME_THREE_STRIPES != 1 || \
                             TB_FRAME_LOCAL_WAKE != 1 || TB_FRAME_REORDER != 1 || TB_AV_LOCAL != 1)
#error "Asset timing requires the standalone three-stripe motion reader"
#endif

#if CHECK27_PREVIEW_REORDER
#if !CHECK27_PREVIEW_MOTION || !TB_FRAME_REORDER || TB_FRAME_LOCAL_WAKE
#error "The B-picture preview requires the app motion reader without standalone wakeup"
#endif
#elif TB_FRAME_REORDER && (!TB_FRAME_MOTION || !TB_FRAME_LOCAL_WAKE || CHECK27_PREVIEW_LOCAL)
#error "Reordered packets require the standalone motion reader with wakeup"
#endif

#if CHECK27_PREVIEW_MOTION
#if !TB_FRAME_MOTION || !CHECK27_PREVIEW_LOCAL || !CHECK27_PREVIEW_FULL_RES || !CHECK27_PREVIEW || !TB_AV_LOCAL
#error "The motion preview requires the local 720p preview and motion reader"
#endif
#elif TB_FRAME_MOTION && CHECK27_PREVIEW_LOCAL
#error "Motion fixtures require the explicit motion preview"
#endif

struct TbFrameLocal {
#if TB_FRAME_MOTION
    // Caller uses static or heap storage, never a large automatic array.
    uint8_t data[128 * 1024];
#else
    uint8_t data[4096];
#endif
    unsigned offsets[31], length, verified, samples, payload;
#if TB_FRAME_LOCAL_WAKE
    // Absolute CLOCK_MONOTONIC_RAW microseconds on success only. In order:
    // worker entry, file verified, tracks loaded, reader started, packets
    // verified, worker cleanup complete, group completion seen by caller.
    uint64_t readMarks[7];
#if TB_FRAME_ASSET_PARTS
    // The two inner boundaries of each of readMarks[1..2] and [2..3].
    uint64_t assetMarks[4];
#if TB_FRAME_EARLY_ASSET
    // Successful H.264 preflight only. Included in its end-to-end duration.
    unsigned earlyAssetUs;
#endif
#endif
#endif
};

#ifdef __cplusplus
extern "C" {
#endif
#if CHECK27_PREVIEW_LOCAL
// App callers run on a worker. Each preview supplies its own stop token and deadline.
typedef bool (^TbFrameLocalGate)(void);
// The app's serial preview worker may already have returned on cancellation.
bool tb_frame_local_busy(void);
#else
// The standalone probe also supports calling from the main thread.
typedef bool (*TbFrameLocalGate)(void);
#endif
#if CHECK27_PREVIEW_LOCAL
// Synchronously verify both fixed preview inputs. Neither is returned on failure.
bool tb_frame_local_pair(struct TbFrameLocal out[2], TbFrameLocalGate allowed);
#endif
// Synchronous. Index 0 is AVC, 1 is HEVC.
// The first access unit includes the format's parameter sets.
// 'allowed' is evaluated only on the calling thread. On failure, only
// complete, verified access units contribute to the returned counters.
// Motion builds expose no data or offsets on failure, including cancellation.
bool tb_frame_local(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed);
#if TB_FRAME_VERIFIED_READ
// Only the two pinned reordered movies. No AV timestamps or reader marks here.
// Failure zeros the whole output. A full tb_frame_local pass for each file is
// still mandatory before accepting a run, including all track and timing checks.
bool tb_frame_verified_read(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed);
#endif
#ifdef __cplusplus
}
#endif
