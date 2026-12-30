# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Probe protocol tests and a local, silent VideoToolbox control run."""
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
VIDEO = runpy.run_path(str(ROOT / "scripts/tb321fu_ipados27_video.py"))
parse = VIDEO["parse_video"]
evaluate = VIDEO["evaluate"]


def rows():
    return [dict(platform="ipados", mode=mode, codec=codec, width=w, height=h,
                 frames=count, callbacks=count, expected=count, stage=0, status=0, hardware=True,
                 reference=reference, init_us=5000, decode_and_check_us=32100, max_frame_us=2500,
                 ok=True, **{checksum: reference})
            for mode, codec, w, h, count, checksum, reference in VIDEO["CLIPS"]]


def encode(items):
    return b"".join(json.dumps(row).encode("ascii") + b"\n" for row in items)


def counters(n):
    return dict(irisObserved=1, irisStage=6, irisAttach=1, vtStage=2,
                irisError=0, irisFirmware=0, irisSmmuFault=0, vtHostErrors=0,
                mediaDrops=0, mediaFailedSessions=0, vtDrops=0, decodeError=0,
                vtSessions=4, decodeInputQueued=n, decodeOutputQueued=n, decodePayload=n)


class TimedVideo(unittest.TestCase):
    def test_optional_delivery_and_trace(self):
        r = rows()
        trace = dict(submitted=3, submit_errors=0, submit_status=0, submit_flags=0,
                     callback_errors=0, callback_status=0, callback_flags=4, callback_image=True)
        r[0].update(delivery=list(range(24)), trace=trace)
        r[1]["delivery"] = [0] * 24
        r[1]["delivery"][11] = 2**32 - 12911
        r[1]["delivery"][14] = 2**32 - 12906
        parsed = parse(encode(r))
        self.assertEqual(parsed, r)
        summary = evaluate(parsed, counters(66))
        self.assertEqual(summary["delivery"]["default/264"]["dbufNoSurface"], 23)
        self.assertEqual(summary["delivery"]["default/265"]["demtLastError"], -12911)
        self.assertEqual(summary["delivery"]["default/265"]["dbufLastError"], -12906)
        self.assertEqual(summary["traces"], {"default/264": trace})
        for delivery in (None, 3, {}, [0] * 23, [0] * 25, *([v] * 24 for v in (False, -1, 2**32, 1.0))):
            with self.assertRaises(ValueError):
                parse(encode([{**r[0], "delivery": delivery}, *r[1:]]))
        for bad in (None, {}, dict(trace, submitted=True), dict(trace, submitted=2),
                    dict(trace, callback_status=-12911), dict(trace, submit_flags=2),
                    dict(trace, callback_image=None), dict(trace, callback_image=1),
                    dict(trace, submit_errors=1, submit_status=-12911), dict(trace, extra=0)):
            with self.assertRaises(ValueError):
                parse(encode([{**r[0], "trace": bad}, *r[1:]]))
        with self.assertRaises(ValueError):
            parse(encode(r).replace(b"ipados", b"macos"))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_callback_and_submit_are_independent(self):
        harness = r"""
        #include <sys/sysctl.h>
        #include <assert.h>
        #include <string.h>
        #include <stdint.h>
        static unsigned reads;
        static int snapshot(const char *key, void *data, size_t *size, void *write, size_t n) {
            assert(!strcmp(key, "kern.tb321fu.vtdelivery27") && *size == 96 && !write && !n);
            memset(data, 0xff, *size);
            ++reads;
            if (reads == 2) *size -= 4;
            return reads == 3 ? -1 : 0;
        }
        #define sysctlbyname snapshot
        #define main standalone
        #include "TbVideo27.c"
        #undef main
        #undef sysctlbyname
        static VTDecompressionOutputCallbackRecord saved;
        static OSStatus create(CFAllocatorRef a, CMVideoFormatDescriptionRef fmt, CFDictionaryRef spec,
                               CFDictionaryRef attrs, const VTDecompressionOutputCallbackRecord *cb,
                               VTDecompressionSessionRef *out) {
            assert(!a && fmt && attrs && cb && out && !*out);
            (void)spec;
            saved = *cb;
            *out = (VTDecompressionSessionRef)CFRetain(kCFBooleanTrue);
            return 0;
        }
        static void *pending;
        static void close_session(VTDecompressionSessionRef session) { assert(session && !pending); }
        static void deliver(void *source) {
            CMTime t = {0};
            saved.decompressionOutputCallback(saved.decompressionOutputRefCon, source, -12911,
                                              kVTDecodeInfo_Asynchronous, NULL, t, t);
        }
        #if TB_VIDEO_ASYNC
        static unsigned waits;
        static OSStatus complete(VTDecompressionSessionRef session) {
            assert(session && pending && ((struct tb_video_run *)pending)->callbacks == 0);
            ++waits;
            if (reads != 2) deliver(pending);
            pending = NULL;
            return reads == 2 ? -12903 : 0;
        }
        #endif
        static OSStatus decode(VTDecompressionSessionRef session, CMSampleBufferRef sample,
                               VTDecodeFrameFlags flags, void *source, VTDecodeInfoFlags *result) {
            assert(session && sample && source && result && !pending);
            assert(flags == (TB_VIDEO_ASYNC ? kVTDecodeFrame_EnableAsynchronousDecompression : 0));
            if (reads == 3) { *result = kVTDecodeInfo_FrameDropped; return -12906; }
            if (TB_VIDEO_ASYNC) pending = source;
            else deliver(source);
            *result = TB_VIDEO_ASYNC ? kVTDecodeInfo_Asynchronous : 0;
            return 0;
        }
        int main(void) {
            struct Report report = {0};
            for (int h = 0; h < 2; ++h) {
                struct Decoder d = {.mode = h ? Hardware : Default};
                assert(!prepare(&d));
                d.create = create;
                d.decode = decode;
                #if TB_VIDEO_ASYNC
                assert(d.wait);
                d.wait = complete;
                #endif
                d.api.VTDecompressionSessionInvalidate = close_session;
                d.api.VTSessionCopyProperty = NULL;
                for (unsigned k = 0; k < 2; ++k)
                    assert(!run_clip(&d, 0, k+264, h ? &tb_hd[k] : NULL, tb_video_clock(), &report));
            }
            assert(reads == 4 && report.lines == 4);
            #if TB_VIDEO_ASYNC
            assert(waits == 3);
            #endif
            return fwrite(report.data, 1, report.size, stdout) == report.size ? 0 : 1;
        }
        """
        result = self.compile_harness("#define TB_VIDEO_ASYNC 0\n" + harness)
        with self.assertRaises(ValueError):
            parse(result)
        records = parse(result.replace(b'"macos"', b'"ipados"'))
        self.assertEqual(records[0]["delivery"], [2**32 - 1] * 24)
        self.assertEqual(records[0]["trace"], dict(
            submitted=1, submit_status=0, submit_errors=0, submit_flags=0, callback_errors=1,
            callback_status=-12911, callback_flags=1, callback_image=False))
        self.assertEqual((records[0]["stage"], records[0]["status"]), (9, -12911))
        for record in records[1:3]:
            self.assertNotIn("delivery", record)
        self.assertEqual(records[3]["trace"], dict(
            submitted=1, submit_status=-12906, submit_errors=1, submit_flags=2, callback_errors=0,
            callback_status=0, callback_flags=0, callback_image=None))
        self.assertEqual((records[3]["stage"], records[3]["status"]), (8, -12906))
        async_result = self.compile_harness("#define TB_VIDEO_ASYNC 1\n" + harness)
        asynchronous = parse(async_result.replace(b'"macos"', b'"ipados"'))
        self.assertEqual(asynchronous[0]["trace"], dict(records[0]["trace"], submit_flags=1))
        self.assertEqual((asynchronous[0]["stage"], asynchronous[0]["status"]), (9, -12911))
        self.assertEqual((asynchronous[2]["stage"], asynchronous[2]["status"]), (8, -12903))
        self.assertEqual(asynchronous[3]["trace"], records[3]["trace"])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_timed_sessions_request_iosurfaces(self):
        # Inspect the actual VT creation call for both sample readers. Returning
        # a creation failure keeps this test independent of hardware support.
        harness = r"""
        #define main standalone
        #include "TbVideo27.c"
        #undef main
        #include <assert.h>
        static unsigned calls;
        static OSStatus inspect(CFAllocatorRef a, CMVideoFormatDescriptionRef fmt,
                                CFDictionaryRef spec, CFDictionaryRef attrs,
                                const VTDecompressionOutputCallbackRecord *cb,
                                VTDecompressionSessionRef *out) {
            assert(!a && fmt && cb && out && !*out);
            assert(CFDictionaryGetCount(attrs) == 2);
            CFDictionaryRef ios = CFDictionaryGetValue(attrs, kCVPixelBufferIOSurfacePropertiesKey);
            assert(ios && CFGetTypeID(ios) == CFDictionaryGetTypeID() && !CFDictionaryGetCount(ios));
            CFNumberRef pixel = CFDictionaryGetValue(attrs, kCVPixelBufferPixelFormatTypeKey);
            int32_t type = 0;
            assert(pixel && CFNumberGetValue(pixel, kCFNumberSInt32Type, &type));
            assert(type == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
            if (calls++ < 2) assert(!spec);
            else assert(spec && CFDictionaryGetCount(spec) == 1 && CFDictionaryGetValue(spec,
                kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder) == kCFBooleanTrue);
            return -12906;
        }
        int main(void) {
            struct Report report = {0};
            for (int h = 0; h < 2; ++h) {
                struct Decoder d = {.mode = h ? Hardware : Default};
                assert(!prepare(&d));
                d.create = inspect;
                for (unsigned k = 0; k < 2; ++k)
                    assert(!run_clip(&d, 0, k+264, h ? &tb_hd[k] : NULL, tb_video_clock(), &report));
            }
            assert(calls == 4 && report.lines == 4);
        }
        """
        self.compile_harness(harness)

    @staticmethod
    def compile_harness(harness):
        hd = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-hd.py"))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "Tb321fuVideoClips.h").write_text(hd["header"](json.loads(hd["CLIPS"].read_bytes())))
            (work / "test.c").write_text(harness)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-I", work, "-I", ROOT / "patches/video", "-I", ROOT / "tools/tb321fu-video27",
                            work / "test.c", "-framework", "CoreFoundation", "-framework", "CoreVideo",
                            "-framework", "VideoToolbox", "-o", work / "test"], env=env, check=True)
            return subprocess.check_output([work / "test"], cwd=work, timeout=5, env=env)

    def test_fixture_inventory_and_format(self):
        r = rows()
        data = encode(r)
        self.assertEqual(parse(data), r)
        for payload in (None, b"", b"\xff" + data, data[:-1], data + b"\n", data * 4,
                        data.replace(b'"codec":', b'"codec": 264, "codec":', 1),
                        data.replace(b'"platform":', b'"extra": true, "platform":', 1),
                        data.replace(b'ipados', b'macos'), encode([*r[:3], r[0]]),
                        encode(r[::-1]), encode([[], *r[1:]]), encode(r[:3])):
            with self.assertRaises(ValueError):
                parse(payload)
        for field, value in (("hardware", 1), ("ok", 1), ("codec", 264.0), ("status", -2**31-1),
                             ("height", 720), ("init_us", 2**32), ("stage", 17), ("stage", False),
                             ("frames", 2), ("callbacks", 4), ("fnv1a32", 1), ("reference", 1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse(encode([{**r[0], field: value}, *r[1:]]))

    def test_no_false_hardware_success(self):
        r = rows()
        r[0]["hardware"] = None  # Default can successfully decode with unknown hardware status.
        r[1]["hardware"] = False
        self.assertTrue(evaluate(parse(encode(r)), counters(60))["ok"])
        r[2]["hardware"] = None
        with self.assertRaises(ValueError):
            parse(encode(r))
        r[2]["ok"] = False
        r[3].update(ok=False, hardware=None, frames=0, callbacks=0, crc32=0, stage=5, status=-12906)
        self.assertEqual(evaluate(parse(encode(r)), counters(66))["failed_clips"],
                         ["hardware/264", "hardware/265"])

    def test_aux5_requires_payload_and_clean_counters(self):
        decoded = parse(encode(rows()))
        self.assertTrue(evaluate(decoded, counters(66))["ok"])
        for aux in (None, counters(0), counters(65), dict(counters(66), vtSessions=3),
                    dict(counters(66), irisSmmuFault=1), dict(counters(66), decodeError=1),
                    dict(counters(66), vtStage=1), dict(counters(66), mediaFailedSessions=1)):
            self.assertFalse(evaluate(decoded, aux)["ok"])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_host_control(self):
        self.check_host_control(async_decode=False)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_host_async_control(self):
        self.check_host_control(async_decode=True)

    def check_host_control(self, *, async_decode):
        build = runpy.run_path(str(ROOT / "tools/tb321fu-video27/build.py"))["build_executable"]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "video"
            build(exe, host=True, async_decode=async_decode)
            bad = subprocess.run([exe, "--timed-probe", "invalid"], capture_output=True, timeout=5)
            self.assertEqual((bad.returncode, bad.stdout), (2, b""))
            # Default selection can be software on hosts without a hardware decoder.
            result = subprocess.run([exe, "default", "all"], capture_output=True, timeout=30, check=True)
            data = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([(r["codec"], r["height"]) for r in data],
                             [(c, h) for h in (192, 720, 1080) for c in (264, 265)])
            self.assertEqual(sum(r["frames"] for r in data), 126)
            self.assertTrue(all(r["platform"] == "macos" and r["ok"] for r in data))
            for row in data[:4]:
                fixture = next(f for f in VIDEO["CLIPS"] if (row["codec"], row["height"]) == (f[1], f[3]))
                self.assertEqual(row[fixture[5]], fixture[6])


if __name__ == "__main__":
    unittest.main()
