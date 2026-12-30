// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <stddef.h>
#include <stdint.h>

enum { TB_VIDEO_W = 320, TB_VIDEO_H = 192, TB_VIDEO_FRAMES = 3 };
struct tb_video_pixels {
    uint32_t samples, max_abs, hash;
};

// Read only active bytes, including chroma. A checkerboard rotation exercises
// both planes, colour ordering, crop, row stride and interframe dependencies.
static inline int tb_video_pixels_read(struct tb_video_pixels *out, unsigned frame,
                                       const uint8_t *y, size_t y_stride,
                                       const uint8_t *uv, size_t uv_stride) {
    if (!out || frame >= TB_VIDEO_FRAMES || !y || !uv ||
        y_stride < TB_VIDEO_W || uv_stride < TB_VIDEO_W ||
        y_stride > 16384 || uv_stride > 16384) return 0;
    static const uint8_t colours[][3] = {
        {48,104,160}, {96,160,96}, {144,128,80}, {208,96,144}
    };
    for (unsigned p = 0; p < 2; p++) {
        const unsigned height = TB_VIDEO_H >> p;
        const uint8_t *base = p ? uv : y;
        const size_t stride = p ? uv_stride : y_stride;
        for (unsigned row = 0; row < height; row++) {
            const uint8_t *src = base + stride * row;
            const unsigned half = (row >= height / 2) ? 2u : 0u;
            for (unsigned x = 0; x < TB_VIDEO_W; x++) {
                const unsigned cell = (frame + half + (x >= TB_VIDEO_W / 2)) & 3u;
                const unsigned component = p ? (1 + (x & 1u)) : 0;
                const int d = (int)src[x] - (int)colours[cell][component];
                const unsigned dist = (unsigned)(d < 0 ? -d : d);
                if (dist > out->max_abs) out->max_abs = dist;
                out->hash = (out->hash ^ src[x]) * 16777619u;
                out->samples++;
            }
        }
    }
    return 1;
}
