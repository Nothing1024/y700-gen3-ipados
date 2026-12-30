// SPDX-License-Identifier: BSD-2-Clause-Patent
// Independent scalar reference. Read one decoded 8-bit I420 frame at a time.
#include <stdint.h>
#include <stdio.h>
#include <zlib.h>

enum { W = 960*SCALE, H = 540*SCALE, N = W*H };
static uint8_t frame[N*3/2], rgba[W*4], uv[W];

static uint8_t channel(int n) {
    if (n <= 0) return 0;
    n = (n + 128) / 256;
    return n > 255 ? 255 : (uint8_t)n;
}

int main(void) {
    uLong nvPrefix = 0, rgbPrefix = 0;
    const uint8_t *u = frame + N, *v = u + N/4;
    for (unsigned i = 0; i < FRAMES; ++i) {
        if (fread(frame, 1, sizeof frame, stdin) != sizeof frame) return 1;
        uLong nv = crc32(0, frame, N), rgb = 0;
        nvPrefix = crc32(nvPrefix, frame, N);
        for (unsigned y = 0; y < H; ++y) {
            for (unsigned x = 0; x < W; ++x) {
                unsigned p = y/2 * (W/2) + x/2;
                int l = 298*(frame[y*W+x] - 16), d = u[p] - 128, e = v[p] - 128;
                rgba[4*x]   = channel(l + 459*e);
                rgba[4*x+1] = channel(l - 55*d - 136*e);
                rgba[4*x+2] = channel(l + 541*d);
                rgba[4*x+3] = 255;
                if (!(y & 1)) uv[x] = x & 1 ? v[p] : u[p];
            }
            rgb = crc32(rgb, rgba, sizeof rgba);
            rgbPrefix = crc32(rgbPrefix, rgba, sizeof rgba);
            if (!(y & 1)) {
                nv = crc32(nv, uv, W);
                nvPrefix = crc32(nvPrefix, uv, W);
            }
        }
        printf("%lu %lu %lu %lu\n", nv, rgb, nvPrefix, rgbPrefix);
    }
    return fgetc(stdin) == EOF && !ferror(stdin) ? 0 : 1;
}
