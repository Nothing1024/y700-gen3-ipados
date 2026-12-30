# SPDX-License-Identifier: BSD-2-Clause-Patent
"""First-callback diagnostics for the silent 320x192 timed VideoToolbox run."""
import copy
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = runpy.run_path(str(ROOT / "tests/test_ipados27_video25.py"))
parse = BASE["parse"]
evaluate = BASE["evaluate"]


def encode(rows):
    return b"".join(json.dumps(r, separators=(",", ":")).encode() + b"\n" for r in rows)


def failures():
    rows = BASE["rows"]()
    for r in rows:
        r.update(stage=9, status=-12911, frames=0, callbacks=1, ok=False, delivery=[2**32 - 1] * 24,
                 trace=dict(submitted=1, submit_errors=0, submit_status=0, submit_flags=0,
                            callback_errors=1, callback_status=-12911, callback_flags=0, callback_image=False))
        if r["height"] == 192:
            r["black"] = dict(gate="ready", pts=True, duration=None, status=-15595, image=False,
                              surface=None, shared=True, width=0, height=0, format=0,
                              lock=None, unlock=None, us=500)
    return rows


class BlackProtocol(unittest.TestCase):
    def test_old_and_new_results(self):
        r = BASE["rows"]()
        self.assertEqual(parse(encode(r)), r)
        self.assertEqual(evaluate(r, BASE["counters"](66))["black"], {})
        r = failures()
        r[1]["black"].update(status=0, image=True, surface=True, width=320, height=192,
                             format=0x34323076, lock=0, unlock=-6661)
        summary = evaluate(parse(encode(r)), BASE["counters"](66))
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["black"], {"default/264": r[0]["black"], "default/265": r[1]["black"]})
        self.assertEqual(len(summary["failed_clips"]), 4)
        for status in (-2**31, -15593, -6662, 0, 2**31 - 1):
            r[0]["black"]["status"] = status
            self.assertEqual(parse(encode(r)), r)
        for gate in ("thermal", "snapshot", "deadline", "unavailable"):
            r[0]["black"].update(gate=gate, status=None, image=None, us=0, shared=None)
            self.assertEqual(parse(encode(r)), r)

    def test_inconsistent_or_unexpected_data(self):
        for edit in (dict(extra=0), dict(pts=0), dict(duration=1), dict(image=0), dict(shared="false"),
                     dict(status=None), dict(status=False), dict(surface=True), dict(width=1),
                     dict(gate="ready", image=None), dict(gate="thermal"), dict(gate="unknown"),
                     dict(gate=[]), dict(format=1.0), dict(us=-1), dict(status=2**31),
                     dict(lock=0), dict(unlock=0), dict(status=0, image=True, lock=0),
                     dict(status=0, image=True, lock=-1, unlock=0)):
            r = failures()
            r[0]["black"].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                parse(encode(r))
        for field in ("trace", "delivery"):
            r = failures()
            del r[0][field]
            with self.assertRaises(ValueError):
                parse(encode(r))
        for edit in (dict(status=-12906), dict(skip="thermal"), dict(stage=8), dict(frames=1),
                     dict(black=None), dict(black=[]), dict(callbacks=2)):
            r = failures()
            r[0].update(edit)
            with self.assertRaises(ValueError):
                parse(encode(r))
        for edit in (dict(submitted=2), dict(callback_image=True),
                     dict(submit_status=-1, submit_errors=1), dict(callback_status=-12906)):
            r = failures()
            r[0]["trace"].update(edit)
            with self.assertRaises(ValueError):
                parse(encode(r))
        for r, i in ((BASE["rows"](), 0), (failures(), 2)):
            r[i]["black"] = failures()[0]["black"]
            with self.assertRaises(ValueError):
                parse(encode(r))

    def test_skip_and_packet_bound(self):
        r = failures()
        b = r[0]["black"]
        b.update(status=0, image=True, lock=0, unlock=-2**31, surface=False,
                 width=2**32-1, height=2**32-1, format=2**32-1, us=2**32-1)
        r[1]["black"] = copy.deepcopy(b)
        for row in r:
            row.update(max_frame_us=2**32-1, init_us=2**32-1, decode_and_check_us=2**32-1)
            row["trace"]["callback_flags"] = row["trace"]["submit_flags"] = 2**32-3
        self.assertLessEqual(len(encode(r)), 4096)
        self.assertEqual(parse(encode(r)), r)
        for bad in (dict(skip="thermal"), dict(skip="snapshot"), dict(skip="deadline"), dict(skip=None)):
            r = BASE["rows"]()
            r[0].update(bad)
            with self.assertRaises(ValueError):
                parse(encode(r))


# Exercise the actual C readers, waiting logic, CRC checks and wire formatter.
# The decoder injects a failed callback. Successful black copies have a real
# CoreVideo buffer, which is locked and released by the code under test.
HARNESS = r"""
#include <assert.h>
#include <sys/sysctl.h>
#include <stdint.h>
#include <string.h>
#include <zlib.h>
static int test, snaps, count, closes, copies, pending, busy;
static unsigned temp = 70000;
static int observe(const char *name, void *data, size_t *size, void *write, size_t n) {
    assert(!write && !n);
    if (!strcmp(name, "kern.tb321fu.vtdelivery27")) {
        assert(*size == 96);
        memset(data, 255, *size);
        return 0;
    }
    assert(!strcmp(name, "kern.tb321fu.snapshot27") && *size == 768);
    uint32_t (*w)[64] = data;
    memset(w, 0, *size);
    const char *tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
    unsigned t = snaps++ ? 45 : 40;
    if (test == 5) t += 10;
    w[0][5] = t / 5;
    w[0][34] = 7; w[0][35] = temp; w[0][36] = 67000; w[0][37] = 33000;
    w[1][48] = 2; w[1][49] = 10*t; w[1][52] = 100;
    for (unsigned i=0; i<3; ++i) {
        memcpy(w[i], tags[i], 8);
        w[i][2] = t; w[i][3] = 1000*t;
        if (i) w[i][62] = w[0][63];
        w[i][63] = crc32(0, (const Bytef *)w[i], 252);
    }
    if (test == 4 && count) w[1][63] ^= 1;
    return 0;
}
#define TB_VIDEO_TEST_GATE 1
#define sysctlbyname observe
#define main standalone
#include "TbVideo27.c"
#undef main
#undef sysctlbyname
static VTDecompressionOutputCallbackRecord cb;
static void *source;
static OSStatus create(CFAllocatorRef a, CMVideoFormatDescriptionRef fmt, CFDictionaryRef spec,
                       CFDictionaryRef attrs, const VTDecompressionOutputCallbackRecord *output,
                       VTDecompressionSessionRef *out) {
    (void)a; (void)fmt; (void)spec; (void)attrs;
    assert(!*out && output && !pending);
    cb = *output;
    *out = (VTDecompressionSessionRef)CFRetain(kCFBooleanTrue);
    return 0;
}
static void close_session(VTDecompressionSessionRef session) {
    assert(session && !pending && !busy);
    closes++;
}
static OSStatus property(VTSessionRef session, CFStringRef key, CFAllocatorRef allocator, void *result) {
    CFTypeRef *out = result;
    (void)allocator;
    assert(session && key && !*out);
    *out = CFRetain(kCFBooleanTrue);
    return 0;
}
static OSStatus black(VTDecompressionSessionRef session, CVPixelBufferRef *out) {
    assert(session && out && !*out && !pending && !busy && copies == closes && count < 3);
    assert(test == 0);
    if (!copies++) return -15595;
    return CVPixelBufferCreate(NULL, 320, 192, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, NULL, out);
}
static void deliver(void) {
    CMTime pts = {count == 1 ? 0 : 1, 30, kCMTimeFlags_Valid, 0};
    CMTime duration = {1000, 30000, count == 1 ? kCMTimeFlags_Valid : 0, 0};
    busy = 1;
    cb.decompressionOutputCallback(cb.decompressionOutputRefCon, source, -12911,
                                  TB_VIDEO_ASYNC ? 1 : 0, NULL, pts, duration);
    busy = 0;
    if (test == 1) temp = 80000;
    pending = 0;
}
static OSStatus decode(VTDecompressionSessionRef session, CMSampleBufferRef sample, VTDecodeFrameFlags flags,
                       void *context, VTDecodeInfoFlags *info) {
    assert(session && sample && !pending && context && info);
    assert(flags == (TB_VIDEO_ASYNC ? kVTDecodeFrame_EnableAsynchronousDecompression : 0));
    count++;
    source = context;
    pending = 1;
    *info = TB_VIDEO_ASYNC ? 1 : 0;
    if (!TB_VIDEO_ASYNC) deliver();
    return test == 2 && !TB_VIDEO_ASYNC ? -12906 : 0;
}
#if TB_VIDEO_ASYNC
static OSStatus complete(VTDecompressionSessionRef session) {
    assert(session && pending);
    deliver();
    return test == 2 ? -12903 : 0;
}
#endif
int main(int argc, char **argv) {
    assert(argc == 2);
    test = atoi(argv[1]);
    if (test == 5) temp = 81000;
    struct Gate g = {.check = temperature};
    qualify(&g);
    if (test == 6) g.until = tb_video_clock();
    if (test == 7) g.observed = tb_video_clock() - 7000000001ull;
    struct Report report = {0};
    for (int h=0; h<2; ++h) {
        struct Decoder d = {.mode = h ? Hardware : Default, .gate = &g};
        assert(!prepare(&d));
        d.create = create; d.decode = decode; d.black = test == 3 ? NULL : black;
        d.api.VTDecompressionSessionInvalidate = close_session;
        d.api.VTSessionCopyProperty = property;
        #if TB_VIDEO_ASYNC
        d.wait = complete;
        #endif
        for (unsigned k=0; k<2; ++k)
            assert(!run_clip(&d, 0, k+264, h ? &tb_hd[k] : NULL, tb_video_clock(), &report));
    }
    assert(count == closes && count == (test >= 5 ? 0 : test == 1 || test == 4 ? 1 : 4));
    assert(copies == (test == 0 ? 2 : 0));
    assert(report.lines == 4 && report.size <= 4096);
    return fwrite(report.data, 1, report.size, stdout) == report.size ? 0 : 1;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
class BlackHarness(unittest.TestCase):
    def test_sync_async_and_stops(self):
        hd = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-hd.py"))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "Tb321fuVideoClips.h").write_text(hd["header"](json.loads(hd["CLIPS"].read_bytes())))
            (work / "test.c").write_text(HARNESS)
            for flag in (0, 1):
                subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                                f"-DTB_VIDEO_ASYNC={flag}", "-I", work, "-I", ROOT / "patches/video",
                                "-I", ROOT / "tools/tb321fu-video27", work / "test.c", "-framework",
                                "CoreFoundation", "-framework", "CoreVideo", "-lz", "-o", work / "test"],
                               env=env, check=True)
                for test in range(8):
                    with self.subTest(asynchronous=flag, test=test):
                        data = subprocess.check_output([work / "test", str(test)], cwd=work, timeout=4, env=env)
                        self.assertLessEqual(len(data), 4096)
                        with self.assertRaises(ValueError):
                            parse(data)
                        rows = parse(data.replace(b'"macos"', b'"ipados"'))
                        summary = evaluate(rows, BASE["counters"](66))
                        self.assertFalse(summary["ok"])
                        self.assertFalse(any("black" in r for r in rows[2:]))
                        if test == 0:
                            a, b = [r["black"] for r in rows[:2]]
                            self.assertEqual(a["status"], -15595)
                            self.assertTrue(a["pts"] and a["duration"] and a["shared"])
                            self.assertIs(b["pts"], False)
                            self.assertIsNone(b["duration"])
                            self.assertEqual((b["width"], b["height"], b["format"]), (320, 192, 0x34323076))
                            self.assertEqual((b["status"], b["lock"], b["unlock"]), (0, 0, 0))
                        elif test == 2:
                            self.assertFalse(summary["black"])
                        elif test == 3:
                            self.assertTrue(all(r["black"]["gate"] == "unavailable" for r in rows[:2]))
                        else:
                            reason = {1: "thermal", 4: "snapshot", 5: "thermal", 6: "deadline", 7: "snapshot"}[test]
                            self.assertEqual(set(summary["skipped"].values()), {reason})
                            self.assertEqual(len(summary["skipped"]), 3 if test in (1, 4) else 4)
                            if test in (1, 4):
                                self.assertEqual(rows[0]["black"]["gate"], reason)
                                self.assertIsNone(rows[0]["black"]["status"])


if __name__ == "__main__":
    unittest.main()
