#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise v11 sampling and unwind in memory, without media or real thread controls."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


# Reuse the v10 scripted getter, setter and clocks. No test discovery or execution.
V10 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_qos_safety112.py")))
ROOT = V10["ROOT"]
BASE = V10["STUBS"]
SETUP = r'''
#define TB_SWDECODE_PIXEL_MAP113 1
enum { Frames = 30, Active = 3110400 };
static unsigned position, samples, pending;
static int fake_core(size_t *cpu) {
    if (pending) {
        // One lookup per completed image. Two out-of-range cases, then
        // a failed query that nevertheless wrote a plausible core number.
        unsigned n = (pending - 1) % 11;
        pending = 0;
        ++samples;
        *cpu = n == 9 ? SIZE_MAX : n == 10 ? 4 : n;
        return n == 10;
    }
    static const size_t ids[] = {0, 7, 8, 3};
    REQUIRE(cores < 4);
    *cpu = ids[cores++];
    return cores == 4;
}
'''
DECODE = r'''
#include "PixelMap113.h"
#define input110(frame,n) true
#define verify(clip,frame,r) ((r)->frame_end_us[(r)->frames] = 2*(r)->frames+1, ++(r)->frames > 0)
static const char *convert(unsigned index, struct Result *r) {
    unsigned frame = index * Frames + r->rgb_frames;
    REQUIRE(!pending && r->frames == r->rgb_frames + 1);
    if (frame == position) {
        if (IS(rgba)) return "rgba";
        if (IS(interrupt)) return "transport";
        if (IS(halt)) return "thermal";
    }
    r->rgb_end_us[r->rgb_frames++] = 2*(frame % Frames + 1);
    pending = frame + 1;
    return NULL;
}
#define pixels110(frame,index,g,end,r) convert(index,r)
static const char *decode(unsigned index, struct Gate *g, uint64_t end, struct Result *r) {
    REQUIRE(asset && reads == 2 && (int)index == clips && g && end == 2500);
    REQUIRE(clocks == 2*clips+1 && clocks == cores && !pending);
    ++clips;
    const char *stop = NULL;
    for (unsigned i = 0; i < Frames; ++i) {
        struct Frame { unsigned pts; } f = {i}, *frame = &f;
        /* Actual v11 code from the order check through the map hook. */
        @FRAME@
        REQUIRE(!pending);
    }
    r->stage = "ok";
done:
    REQUIRE(!pending);
    return stop;
}
#define PLATFORM "macos"
#define SW_VERSION "11"
#define SW_ENGINE "ffmpeg-9.0.2-neon"
static char final[SWFinalBytes];
static bool stream_send(const char *line, size_t len) {
    REQUIRE(!terminal && !final[0] && len < sizeof final && len && line[len - 1] == '\n');
    terminal = "sealed";
    memcpy(final, line, len - 1);
    final[len - 1] = 0;
    return true;
}
// Retain the real v8 timestamp and prefix shape checks, with synthetic zero CRCs.
typedef unsigned long uLong;
static const uint32_t hdPrefix108[2][Frames+1] = {{0}};
#define crc32_combine(old,...) (old)
#define main diagnostic
'''

REPLAY = r'''
#undef main
static void bounds(void) {
    struct SWRun112 run = empty112();
    struct Result results[2] = {0};
    char out[200];
    int n = emit113(out, sizeof out, &run, results);
    REQUIRE(n > 0 && (size_t)n + 1 < sizeof out && out[n] == 0);
    for (size_t cap = 0; cap <= (size_t)n; ++cap) {
        memset(out, '!', sizeof out);
        int rc = emit113(out, cap, &run, results);
        REQUIRE(rc == -1 && out[cap] == '!');
    }
    REQUIRE(emit113(out, n+1, &run, results) == n && !out[n]);
    struct Result *r = &results[1];
    REQUIRE(!sample113(r));
    r->frames = r->rgb_frames = Frames + 1;
    REQUIRE(!sample113(r) && emit113(out, sizeof out, &run, results) == -1);
    r->frames = 0;
    r->rgb_frames = 1;
    REQUIRE(!sample113(r) && emit113(out, sizeof out, &run, results) == -1);
    r->frames = 2;
    REQUIRE(!sample113(r));
    r->frames = 1;
    const char bad[] = {0, '.', '/', '8', '9', 'a', (char)255};
    for (size_t i = 0; i < sizeof bad; ++i) {
        r->frame_cores113[0] = bad[i];
        REQUIRE(emit113(out, sizeof out, &run, results) == -1);
    }
    r->frame_cores113[0] = 0;
    pending = 1;
    REQUIRE(sample113(r) && r->frame_cores113[0] == '0' && !sample113(r));
    REQUIRE(!cores && !pending && samples == 1);
    r->frame_cores113[Frames-1] = '?';
    REQUIRE(emit113(out, sizeof out, &run, results) == -1);
}
int main(void) {
    char *argv[] = {"worker", "--host-test", NULL};
    char scenario[40];
    fault = "bounds";
    bounds();
    while (scanf("%39s%u", scenario, &position) == 2) {
        fault = scenario;
        original = current = 17;
        offset = relative = -3;
        reads = writes = clocks = cores = clips = closed = 0;
        asset = false;
        final[0] = 0;
        pending = samples = 0;
        terminal = NULL;
        int rc = diagnostic(2, argv);
        REQUIRE(!pending && closed == 1 && clocks == 2*clips && cores == clocks);
        REQUIRE(current == original && relative == offset);
        printf("{\"rc\":%d,\"clips\":%d,\"writes\":%d,\"samples\":%u,\"wire\":%s}\n",
               rc, clips, writes, samples, final[0] ? final : "null");
    }
    return 0;
}
'''


def harness():
    src = (ROOT / "TbSwDecode27.c").read_text()
    progress = (ROOT / "Progress27.h").read_text()
    constants = progress[progress.index("enum { SWStreamBytes"):].split("};", 1)[0] + "};\n"
    model = src[src.index("struct Result {"):]
    model = model[:model.index("};") + 2]
    frame = src[src.index("if (r->frames >= Frames || r->frames > i ||"):]
    frame = frame[:frame.index("#else\n#if TB_SWDECODE_COST94")]
    assert src.count("sample113(") == frame.count("sample113(") == 1
    pixels = (ROOT / "Pixels110.h").read_text()
    emit_pixels = pixels[pixels.index("static void digits110("):]
    report = src[src.index("#if TB_SWDECODE_COST94\nstatic bool report("):]
    prefix = BASE[:BASE.index("static int fake_core(")].replace("static char wire[180];", "")
    return (prefix + SETUP + constants +
            BASE[BASE.index("static int fake_time("):BASE.index("struct Result {")].replace("int t;", "unsigned t, cpu;") +
            model + "\n" + BASE[BASE.index("enum { BudgetMs"):BASE.index("static const char *decode(")] +
            DECODE.replace("@FRAME@", frame) + emit_pixels + report + REPLAY)


@unittest.skipUnless(sys.platform == "darwin", "Darwin pthread type declarations required")
class PixelMapSafety(unittest.TestCase):
    def replay(self, user, cases):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "map113"
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            flags = []
            if env.get("TB_SW_MAP113_SANITIZE") == "1":
                flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            subprocess.run(["/usr/bin/clang", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fno-modules", *flags, f"-DTB_SWDECODE_PIXEL_USER112={int(user)}",
                            "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                           input=harness(), text=True, check=True, env=env, cwd=tmp, timeout=30)
            symbols = subprocess.check_output(["/usr/bin/nm", "-u", binary], text=True, env=env, cwd=tmp)
            self.assertNotRegex(symbols, r"_(pthread_|clock_gettime|sched_|thread_policy|alarm\b)")
            rows = subprocess.check_output([binary], text=True, timeout=5, env=env, cwd=tmp,
                                           input="".join(f"{f} {n}\n" for f, n in cases))
        self.assertEqual(len(rows.splitlines()), len(cases))
        return zip(cases, map(json.loads, rows.splitlines()))

    def check_map(self, user):
        cases = [(kind, n) for kind in ("rgba", "halt", "interrupt") for n in range(60)]
        extra = "normal verify hot pause no_tick done asset_fail end".split()
        if user:
            extra += ["restore_once", "restore_read", "verify_restore"]
        cases += [(f, 0) for f in extra]
        for (fault, at), row in self.replay(user, cases):
            with self.subTest(fault=fault, position=at, user=user):
                terminal = row["wire"]
                writes = 3 if fault in ("restore_once", "verify_restore") else 2
                self.assertEqual(row["writes"], writes if user and fault != "asset_fail" else 0)
                self.assertEqual(row["rc"], int(fault != "normal"))
                if fault in ("interrupt", "no_tick", "done", "end", "restore_once", "restore_read", "verify_restore"):
                    self.assertIsNone(terminal)
                    expected = {"interrupt": at, "no_tick": 30, "done": 30, "verify_restore": 0}
                    self.assertEqual(row["samples"], expected.get(fault, 60))
                    continue
                counts = [30, 30]
                if fault in ("rgba", "halt"):
                    counts[at // 30] = at % 30
                    if fault == "halt" and at < 30:
                        counts[1] = 0
                elif fault == "pause":
                    counts[1] = 0
                elif fault in ("asset_fail", "hot", "verify"):
                    counts = [0, 0]
                status = dict(rgba="decode", halt="thermal", hot="thermal", pause="timeout",
                              asset_fail="asset_error", verify="qos_error").get(fault, "ok")
                self.assertEqual(terminal["status"], status)
                self.assertEqual(terminal["ok"], status == "ok")
                self.assertEqual(row["samples"], sum(counts))
                self.assertEqual([len(c["rgb36"]) for c in terminal["clips"]], [5*n for n in counts])
                raw = list(counts)
                if fault in ("rgba", "halt"):
                    raw[at // 30] += 1
                self.assertEqual([c["frames"] for c in terminal["clips"]], raw)
                self.assertEqual([len(c["ends36"]) for c in terminal["clips"]], [5*n for n in raw])
                pattern = "01234567???" * 6
                expected = "".join(pattern[i:i+n].ljust(30, ".") for i, n in zip((0, 30), counts))
                self.assertEqual(terminal["core"], expected)
                self.assertNotIn("cores", terminal)
                qos = [17, -3, 25 if user else 17, 17, 9, 0, 7, 0, -1, -1]
                if row["clips"] < 2:
                    qos[7] = -1
                self.assertEqual(terminal["qos"], qos if row["clips"] else [-1, 0] + [-1]*8)

    def test_stay(self):
        self.check_map(False)

    def test_move(self):
        self.check_map(True)


if __name__ == "__main__":
    unittest.main()
