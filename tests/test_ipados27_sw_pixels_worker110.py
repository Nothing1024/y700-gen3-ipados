#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Source-only v8 worker invariants. No decoder, SDK, device or media required."""
import json
from pathlib import Path
import unittest


HERE = Path(__file__).resolve().parents[1] / "tools" / "tb321fu-swdecode27"
WORKER = (HERE / "TbSwDecode27.c").read_text()
PROGRESS = (HERE / "Progress27.h").read_text()
PIXELS = (HERE / "Pixels110.h").read_text()


def select(text, enabled):
    """Project only the outer pixels switches, preserving all older directives."""
    lines = text.splitlines(True)
    result = []
    at = 0
    while at < len(lines):
        if lines[at].strip() != "#if TB_SWDECODE_PIXELS110":
            result.append(lines[at])
        else:
            begin, alternate, depth = at + 1, None, 1
            while depth:
                at += 1
                line = lines[at]
                if line.startswith("#if"):
                    depth += 1
                elif line.startswith("#endif"):
                    depth -= 1
                elif depth == 1 and alternate is None and line.startswith(("#else", "#elif")):
                    alternate = at
            if enabled:
                result.extend(lines[begin:alternate or at])
            elif alternate is not None:
                if lines[alternate].startswith("#elif"):
                    result.append(lines[alternate].replace("#elif", "#if", 1))
                    result.extend(lines[alternate+1:at+1])
                else:
                    result.extend(lines[alternate+1:at])
        at += 1
    return "".join(result)


class PixelsWorker(unittest.TestCase):
    def ordered(self, text, *tokens):
        pos = 0
        for token in tokens:
            start = text.find(token, pos)
            self.assertGreaterEqual(start, pos, token)
            pos = start + len(token)

    def test_switches(self):
        old = select(WORKER, False) + select(PROGRESS, False)
        for token in ("TB_SWDECODE_PIXELS110", "Pixels110.h", "gate110(", "rgb_frames", "TB321FU_SW_PIXELS_110"):
            self.assertNotIn(token, old)
        self.assertIn('#define SW_INITIAL_STEP "parts"', old)
        guard = WORKER.split("#if TB_SWDECODE_PIXELS110\n", 1)[1].split("#error", 1)[0]
        for name in "PIXELS110 PARTS HD NEON PROGRESS ALLOC FOOTPRINT".split():
            self.assertIn("TB_SWDECODE_" + name + " != 1", guard)
        for name in "BASE_DISPATCH HEVC_FIRST EARLY_ASSET LOCAL_URL COST94 CORES95 COLOR104 SPANS106".split():
            self.assertIn("|| TB_SWDECODE_" + name, guard.replace("\\\n    ", ""))
        v8 = select(WORKER, True) + select(PROGRESS, True)
        self.assertEqual(v8.count('"TB321FU_SW_PIXELS_110"'), 1)
        self.assertIn('#define SW_VERSION "8"', v8)
        self.assertIn('#define SW_INITIAL_STEP "pixels"', v8)
        self.assertNotIn('#define SW_INITIAL_STEP "parts"', v8)
        self.assertIn("BudgetMs = 1500", v8)
        self.assertIn('#include "HDColorChecks.h"', PIXELS)
        self.assertIn('#include "TbColor720.h"', PIXELS)

    def test_order_and_halts(self):
        v8 = select(WORKER, True)
        self.ordered(v8, "crc != clip->crc[r->frames]", "us <= r->rgb_end_us[r->frames-1]",
                     "r->frame_end_us[r->frames] = us", "++r->frames")
        decode = v8.split("static const char *decode(", 1)[1].split("return stop;", 1)[0]
        self.ordered(decode, "gate110(", "avcodec_open2(", "i <= Frames", "gate110(",
                     'step("send"', "last_ns / 1000000 >= end", "observe_send(",
                     "gate110(", "avcodec_receive_frame(", "i == Frames && rc == AVERROR_EOF",
                     "gate110(", "frame->pts != r->frames", "!input110(", "!verify(",
                     "r->frames == 1 || r->frames % 10 == 0", '!step("frame"', "pixels110(",
                     'if (strcmp(failure, "rgba")) stop = failure;', "goto done", "gate110(",
                     "r->rgb_frames != r->frames", "r->frames == Frames && r->crc == clip->all",
                     "av_packet_free(", "av_frame_free(", "avcodec_free_context(")
        self.assertEqual(decode.count('step("frame"'), 1)
        self.ordered(v8, "!status && pass < 2", "status = decode(", "!tick110(&results[i])",
                     '!strcmp(status, "transport")) || !step("done"', "now_ms() >= end")
        self.ordered(PIXELS, "now < r->last_ns", "tick110(r)", ">= end",
                     "check(initial, end)", "tick110(r)", ">= end")

    def test_active_planes_and_strips(self):
        self.ordered(PIXELS, "AV_FRAME_FLAG_INTERLACED", "AV_FRAME_FLAG_KEY", "AV_PICTURE_TYPE_P",
                     "AVCOL_RANGE_MPEG", "AVCOL_SPC_BT709", "AVCOL_PRI_BT709", "AVCOL_TRC_BT709",
                     "p < 3", "f->linesize[p] > 16384", "av_frame_get_plane_buffer(f, p)",
                     "(rows - 1) * f->linesize[p] + cols", "offset > b->size || span > b->size - offset")
        self.ordered(PIXELS, "Strip110 = 60", "H / Strip110 == 18", "y < H; y += 2",
                     "if (!(y % Strip110)) PIXEL_CHECK110()", "tb_color720_row_pair(")
        # The bottom row may end immediately after its last active byte.
        for cols, rows in ((1920, 1080), (960, 540)):
            for stride in (cols, cols + 1, 16384):
                offsets = [(y // (1080 // rows)) * stride + cols - 1
                           for y in range(1080)]
                self.assertEqual(max(offsets) + 1, (rows - 1) * stride + cols)
        self.assertEqual(sum(y % 60 == 0 for y in range(0, 1080, 2)), 18)

    def test_cleanup_precedes_rgb_commit(self):
        f = PIXELS.split("static const char *pixels110(", 1)[1].split("static void digits110", 1)[0]
        self.assertEqual(f.count("malloc("), 1)
        self.assertNotIn("return ", f.split("done:", 1)[0])
        self.ordered(f, "gate110(", "r->rgb_crc != hdPrefix108[index][n]", "malloc(Bytes110 + 2 * Guard110)",
                     "tb_color720_row_pair", "guards110(base)", "crc32(0, pixels, Bytes110)",
                     "crc32_combine(r->rgb_crc, crc, Bytes110)", "crc != hdRGBA108[index][n]",
                     "total != hdPrefix108[index][n+1]", "kCGColorSpaceSRGB",
                     "CGDataProviderCreateWithData(base, pixels, Bytes110, release110)",
                     "kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big", "CGImageCreate(",
                     "CGImageGetDataProvider", "CGImageGetBytesPerRow", "CGImageGetBitmapInfo",
                     "CFEqual(", "done:", "CGImageRelease(", "guards110(base)", "CGDataProviderRelease(",
                     "else free(base)", "CGColorSpaceRelease(", "av_frame_unref(", "if (stop) return stop",
                     "gate110(", 'if (!valid) return "rgba"', "us <= r->frame_end_us[n]",
                     "r->rgb_end_us[n] = us", "r->rgb_crc = total", "++r->rgb_frames")
        for token in ("CGContextDraw", "IOSurface", "VideoToolbox", "AVURLAsset", "dispatch_async"):
            self.assertNotIn(token, PIXELS)

    def test_wire_bounds(self):
        self.ordered(PIXELS, "j = 5", '"0123456789abcdefghijklmnopqrstuvwxyz"[value % 36]',
                     "value /= 36", "r->frames - r->rgb_frames > 1",
                     "hdPrefix108[index][r->rgb_frames]", "r->us >= 40000000u",
                     "rgba && (!partial || r->error)", 'strcmp(s, "timeout")',
                     'strcmp(s, "snapshot")', 'strcmp(s, "thermal")',
                     "yuv <= previous || yuv > r->us", "digits110(ends + n*5",
                     "crc32_combine(expected, clips[index].crc[n], Active)",
                     "previous <= yuv || previous > r->us", "digits110(rgb + n*5",
                     "expected != r->crc", r'\"ends36\"', r'\"rgb36\"', r'\"rgb_crc32\"')
        self.assertLess(39999999, 36**5)
        # Deliberately overestimate fields that cannot all attain these widths at once.
        c = dict(codec=264, stage="snapshot", error=-(2**31), frames=30, checked=3110400*30,
                 crc32=2**32-1, elapsed_us=39999999, ends36="z"*150, rgb36="z"*150,
                 rgb_crc32=2**32-1)
        r = dict(platform="ipados", version=8, engine="ffmpeg-9.0.2-neon", t=55, cpu_mc=150000,
                 status="snapshot", ok=False, clips=[c, dict(c, codec=265)])
        self.assertLess(len(json.dumps(r, separators=(",", ":"))) + 1, 1200)
        self.assertIn("SWFinalBytes = 1200", PROGRESS)
        self.assertLessEqual(1200 + 8*156 + (23-8)*108, 4096)


if __name__ == "__main__":
    unittest.main()
