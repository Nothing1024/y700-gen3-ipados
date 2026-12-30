# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay both HD verifiers on synthetic planes with host clang and zlib.

Run with python3 -B or set TB_COLOR116_SANITIZE=1 to add ASan/UBSan.
Size mode exercises explicit NEON stores on AArch64, scalar packing elsewhere.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-check27"
SW = TOOLS / "tb321fu-swdecode27"
PRELUDE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include "TbColor720.h"

#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
enum { W = 1920, H = 1080, Frames = 30, Active = W*H*3/2,
       AV_PIX_FMT_YUV420P = 0, AV_FRAME_FLAG_CORRUPT = 1 };
typedef struct {
    int width, height, format, linesize[3], decode_error_flags, flags;
    unsigned pts;
    uint8_t *data[3];
} AVFrame;
struct Clip { unsigned crc[Frames]; };
struct Result { const char *stage; unsigned frames, crc; };
typedef bool (*Verify)(const struct Clip *, const AVFrame *, struct Result *);

static unsigned stores;
#if EXPECT_SIZE != defined(__OPTIMIZE_SIZE__)
#error unexpected optimization mode
#endif
#if defined(__APPLE__) && defined(__aarch64__) && !defined(__ARM_NEON)
#error Apple arm64 must exercise the NEON path
#endif
#if defined(__aarch64__) && defined(__ARM_NEON) && EXPECT_SIZE
// Count executed stores, including the very last vector. Still use the real
// intrinsic. The ordinary build must not take this branch.
static inline void observed_store(uint8_t *out, uint8x16x2_t bytes) {
    ++stores;
    vst2q_u8(out, bytes);
}
#undef vst2q_u8
#define vst2q_u8 observed_store
enum { ExpectedStores = (W/32)*(H/2) };
#else
enum { ExpectedStores = 0 };
#endif

static uint8_t packed[Active];
static unsigned consumed, different;
static uLong observe_crc(uLong old, const uint8_t *data, unsigned count) {
    REQUIRE(count <= Active - consumed);
    different += memcmp(data, packed + consumed, count) != 0;
    consumed += count;
    return crc32(old, data, count);
}
#define crc32 observe_crc
"""

CHECKS = r"""
#undef crc32
static void check(Verify verify, AVFrame frame, unsigned checksum, const char *error, bool changed) {
    const unsigned prefix = 0xa136924b;
    struct Result r = {"initial", Frames-1, prefix};
    struct Clip clip = {0};
    clip.crc[Frames-1] = checksum;
    stores = consumed = different = 0;
    REQUIRE(verify(&clip, &frame, &r) == !error);
    bool scanned = !error || !strcmp(error, "crc");
    REQUIRE(consumed == (scanned ? Active : 0u));
    REQUIRE(stores == (scanned ? ExpectedStores : 0u));
    REQUIRE((different != 0) == changed);
    if (error) {
        REQUIRE(!strcmp(r.stage, error));
        REQUIRE(r.frames == Frames-1 && r.crc == prefix);
    } else {
        // Independently stream tight NV12 bytes into a nonzero prefix.
        REQUIRE(r.frames == Frames && r.crc == crc32(prefix, packed, Active));
    }
}

static uint8_t bound(int x) {
    int q = (x + 128) / 256;
    return q < 0 ? 0 : q > 255 ? 255 : (uint8_t)q;
}

static void colors(const AVFrame *f, unsigned y, unsigned w) {
    const uint8_t *top = f->data[0] + y*f->linesize[0];
    const uint8_t *u = f->data[1] + y/2*f->linesize[1];
    const uint8_t *v = f->data[2] + y/2*f->linesize[2];
    uint8_t guard[8*W + 15];
    memset(guard, 0xa7, sizeof guard);
    uint8_t *dst[] = {guard + 3, guard + 10 + 4*w};
    tb_color720_row_pair(top, top + f->linesize[0], u, v, dst[0], dst[1], w);
    for (unsigned j = 0; j < 2; ++j) for (unsigned x = 0; x < w; ++x) {
        int l = 298*(packed[(y+j)*W + x] - 16);
        const uint8_t *uv = packed + W*H + y/2*W + (x & ~1u);
        int cb = uv[0]-128, cr = uv[1]-128;
        uint8_t pixel[] = {bound(l+459*cr), bound(l-55*cb-136*cr), bound(l+541*cb), 255};
        REQUIRE(!memcmp(dst[j] + 4*x, pixel, 4));
    }
    for (unsigned x = 0; x < 3; ++x) REQUIRE(guard[x] == 0xa7);
    for (unsigned x = 0; x < 7; ++x) REQUIRE(dst[0][4*w+x] == 0xa7);
    for (unsigned x = 10+8*w; x < sizeof guard; ++x) REQUIRE(guard[x] == 0xa7);
}

static void picture(unsigned phase) {
    // Generate tight NV12 first, then scatter into three independent planes.
    uint32_t seed = 0x27ab1463 + phase;
    for (unsigned i = 0; i < Active; ++i) {
        seed = seed * 1664525u + 1013904223u;
        packed[i] = (uint8_t)(seed >> 24);
    }
    const uint8_t extremes[] = {0,255,15,16,17,234,235,236,127,128,129,1,254,16,235,0};
    memcpy(packed, extremes, sizeof extremes);
    memcpy(packed + W*H, extremes, sizeof extremes);
    unsigned crc = (unsigned)crc32(0, packed, Active);
    AVFrame f = {.width=W, .height=H, .format=AV_PIX_FMT_YUV420P, .pts=Frames-1};
    uint8_t *base[3];
    for (unsigned p = 0; p < 3; ++p) {
        unsigned cols = p ? W/2 : W, rows = p ? H/2 : H;
        unsigned offset = phase ? (phase + 5*p) % 32 : 0;
        unsigned stride = cols + (phase ? 1+6*p : 0);
        // The last active byte is also the last allocated byte of each plane.
        size_t span = offset + (rows-1)*stride + cols;
        base[p] = malloc(span);
        REQUIRE(base[p]);
        memset(base[p], 0xa0+p, span);
        f.data[p] = base[p] + offset;
        f.linesize[p] = (int)stride;
        for (unsigned y = 0; y < rows; ++y) for (unsigned x = 0; x < cols; ++x)
            f.data[p][y*stride+x] = packed[p ? W*H + y*W + 2*x + p-1 : y*W+x];
    }
    const unsigned widths[] = {1, 15, 16, 17, 31, 32, 33, W-1, W};
    for (unsigned i = 0; i < sizeof widths / sizeof *widths; ++i) {
        colors(&f, 0, widths[i]);
        colors(&f, H-2, widths[i]);
    }
    Verify workers[] = {verify_app, verify_sw};
    for (unsigned k = 0; k < 2; ++k) {
        Verify fn = workers[k];
        check(fn, f, crc, NULL, false);
        AVFrame bad = f;
        bad.linesize[1] = W/2 - 1;
        check(fn, bad, crc, "layout", false);
        bad = f;
        bad.linesize[2] = 16385;
        check(fn, bad, crc, "layout", false);
        bad = f;
        ++bad.pts;
        check(fn, bad, crc, "order", false);
        if (phase != 1) continue;
        check(fn, f, crc ^ 1u, "crc", false);
        bad = f;
        for (int i = 1; i <= 2; ++i) {
            bad.data[i] = f.data[3-i];
            bad.linesize[i] = f.linesize[3-i];
        }
        check(fn, bad, crc, "crc", true);
        for (int i = 0; i < 3; ++i) {
            uint8_t *last = f.data[i] + ((i ? H/2 : H)-1)*f.linesize[i] + (i ? W/2 : W)-1;
            *last ^= 1;
            check(fn, f, crc, "crc", true);
            *last ^= 1;
        }
    }
    for (unsigned i = 0; i < 3; ++i) free(base[i]);
}
int main(void) {
    picture(0);
    picture(1);
    picture(15);
    picture(31);
    printf("%d stores per HD image\n", ExpectedStores);
    return 0;
}
"""


def verifier(path, name):
    text = path.read_text()
    start = text.index("static bool verify(")
    end = text.index("\n}", start) + 2
    # Keep both original function bodies. Only the optional worker clock is disabled.
    return text[start:end].replace("bool verify(", f"bool verify_{name}(", 1) + "\n"


@unittest.skipUnless(shutil.which("clang"), "requires a host C compiler and zlib")
class SizeColor(unittest.TestCase):
    def test_hd_rows_and_crc(self):
        model = (PRELUDE + verifier(APP / "PreviewHD.m", "app") +
                 verifier(SW / "TbSwDecode27.c", "sw") + CHECKS)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            exe = Path(tmp) / "synthetic"
            flags = []
            if env.get("TB_COLOR116_SANITIZE") == "1":
                flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            for opt in ("-Os", "-O2"):
                with self.subTest(optimization=opt):
                    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", opt,
                                    f"-DEXPECT_SIZE={int(opt == '-Os')}", *flags, "-I", APP,
                                    "-x", "c", "-", "-lz", "-o", exe],
                                   input=model, cwd=tmp, text=True, env=env, check=True, timeout=30)
                    subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
