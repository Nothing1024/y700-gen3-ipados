// SPDX-License-Identifier: BSD-2-Clause-Patent
// Reuse the geometry, presentation time and per-picture CRC checks from
// Tb321fuVideoHd.h. AVAssetReader supplies frames instead of the VT callback.
#include "Tb321fuVideoMp4.h"

static int tb_mp4_frame(void *ctx, CVImageBufferRef image, CMTime pts) {
    struct tb_hd_run *hd = ctx;
    tb_hd_output(ctx, &hd->common, 0, 0, image, pts, (CMTime){0});
    return hd->common.stage == 0;
}

static void tb_video_hd(const struct tb_video_api *api, int error,
                        void (*emit)(void *, const char *), void *ctx) {
    const uint64_t started = tb_video_clock();
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        struct tb_hd_run hd = {.clip = &tb_hd[k], .common = {.a=api, .codec=tb_hd[k].codec}};
        struct tb_video_run *run = &hd.common;
        struct tb_mp4_result info = {0};
        tb_hd_init(&hd);
        const uint64_t start = tb_video_clock();
        if (error) tb_video_fail(run, (unsigned)error, 0);
        else if (start - started > 20000000000ull) tb_video_fail(run, 16, 0);
        else {
            unsigned stage = tb_mp4_read(k, *api->kCVPixelBufferPixelFormatTypeKey,
                                         tb_mp4_frame, &hd, &info);
            if (stage) tb_video_fail(run, stage, info.status);
        }
        const uint32_t elapsed = tb_video_us(start);
        if (run->frames != TB_HD_COUNT || run->callbacks != TB_HD_COUNT ||
            ~hd.running != hd.clip->all_crc) tb_video_fail(run, 15, 0);
        char line[116];
        int n = snprintf(line, sizeof line, "M2A_TVM %u %u %u %d %u %u %u %u %u %u",
                         run->codec, hd.clip->w, run->stage, run->status, run->frames,
                         ~hd.running, info.delivered, info.requests, elapsed, hd.callback_us);
        if (n > 0 && (size_t)n < sizeof line) emit(ctx, line);
    }
}
