# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The optional 12-frame comparison is distinct from the ordinary 66-frame run."""
import copy
import json
from pathlib import Path
import runpy
import shutil
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = runpy.run_path(str(ROOT / "tests/test_ipados27_video25.py"))
parse, evaluate = BASE["parse"], BASE["evaluate"]
FIELDS = BASE["VIDEO"]["DELIVERY_FIELDS"]


def encode(rows):
    return b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in rows)


def comparison():
    rows = BASE["rows"]()[:2] + BASE["rows"]()[:2]
    state = {name: 0 for name in FIELDS}
    state.update(sessions=2, framesIn=9, framesOut=9, directSent=9)
    rows[0]["baseline"] = list(state.values())
    for i, row in enumerate(rows):
        if i < 2:
            row.update(mode="software", hardware=False)
        else:
            for name, step in dict(sessions=1, framesIn=3, framesOut=3, directSent=3, demtReplies=3,
                                   dbufReplies=8, dfrmSync=3, dfrmSyncReplies=3, dfrmDecodeOrder=3,
                                   dfrmSyncDeferred=3).items():
                state[name] += step
        row.update(probe="software", delivery=list(state.values()),
                   trace=dict(submitted=3, submit_errors=0, submit_status=0, submit_flags=0,
                              callback_errors=0, callback_status=0, callback_flags=0, callback_image=True))
    return rows


def result(rows):
    return evaluate(parse(encode(rows)), BASE["counters"](6))


class CompareSoft(unittest.TestCase):
    def test_orders_and_legacy(self):
        rows = comparison()
        self.assertEqual(parse(encode(rows)), rows)
        summary = result(rows)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["probe"], "software")
        self.assertEqual(summary["required_minimum"]["decodePayload"], 6)
        self.assertEqual(summary["delta_issues"], {})
        self.assertEqual(summary["delta"]["software/265"]["sessions"], 0)
        self.assertEqual(summary["delta"]["default/264"]["framesOut"], 3)
        self.assertNotIn("demtLastError", summary["delta"]["default/264"])
        self.assertFalse(evaluate(rows, BASE["counters"](5))["ok"])
        ordinary = BASE["rows"]()
        self.assertNotIn("probe", evaluate(parse(encode(ordinary)), BASE["counters"](66)))
        for wrong in (rows[::-1], [rows[0], *ordinary[1:]], [*ordinary[:2], *rows[2:]],
                      [*rows[:2], *ordinary[2:]], [*rows[:3], rows[2]]):
            with self.assertRaises(ValueError):
                parse(encode(wrong))
        for index, field in ((0, "probe"), (0, "baseline"), (0, "trace"), (3, "probe"), (2, "trace")):
            bad = copy.deepcopy(rows)
            del bad[index][field]
            with self.assertRaises(ValueError):
                parse(encode(bad))
        for index, edit in ((0, dict(probe=True)), (1, dict(probe="normal")), (1, dict(baseline=None)),
                            (0, dict(baseline=[0]*23)), (0, dict(baseline=[False]*24)),
                            (0, dict(platform="macos")), (0, dict(hardware=None)), (0, dict(hardware=True)),
                            (0, dict(fnv1a32=0)), (0, dict(frames=2)), (1, dict(mode="default"))):
            bad = copy.deepcopy(rows)
            bad[index].update(edit)
            with self.subTest(index=index, edit=edit), self.assertRaises(ValueError):
                parse(encode(bad))

    def test_unverified_hardware_and_missing_snapshots(self):
        for status, reason in ((None, "unknown_hardware"), (True, "hardware_enabled")):
            rows = comparison()
            rows[0].update(hardware=status, ok=False)
            summary = result(rows)
            self.assertEqual(summary["failed_clips"], ["software/264"])
            self.assertIn(reason, summary["delta_issues"]["software/264"])
            self.assertFalse(summary["ok"])
        rows = comparison()
        rows[2].update(hardware=None)
        self.assertIn("unknown_hardware", result(rows)["delta_issues"]["default/264"])
        rows = comparison()
        rows[0]["baseline"] = None
        self.assertEqual(result(rows)["delta_issues"], {"software/264": ["missing_snapshot"]})
        rows = comparison()
        del rows[1]["delivery"]
        summary = result(rows)
        self.assertEqual(set(summary["delta_issues"]), {"software/265", "default/264"})
        self.assertEqual(set(summary["delta"]), {"software/264", "default/265"})
        self.assertFalse(summary["ok"])

    def test_counter_contamination_and_modes(self):
        for index, name, n, reason in (
            (0, "sessions", 1, "unexpected_iris_activity"), (1, "directSent", -1, "counter_regression"),
            (0, "demtLastError", 2**32-12911, "changed_error_status"),
            (2, "framesIn", 1, "framesIn"), (2, "framesOut", -1, "framesOut"),
            (2, "demtReplies", -1, "demtReplies"), (2, "dbufReplies", -6, "dbufReplies"),
            (2, "copySent", 1, "sent"), (2, "dfrmSync", 1, "dfrm"),
            (3, "dfrmSyncReplies", -1, "dfrm_replies"), (3, "dbufErrors", 1, "dbufErrors"),
        ):
            rows = comparison()
            rows[index]["delivery"][FIELDS.index(name)] += n
            summary = result(rows)
            key = f"{rows[index]['mode']}/{rows[index]['codec']}"
            with self.subTest(name=name):
                self.assertIn(reason, summary["delta_issues"][key])
                self.assertFalse(summary["ok"])
        rows = comparison()
        for row in rows[2:]:
            row.update(hardware=False, delivery=rows[1]["delivery"])
        self.assertTrue(result(rows)["ok"])
        self.assertEqual(result(rows)["required_minimum"]["decodePayload"], 0)
        rows = comparison()
        for row in rows[2:]:
            for old, new in (("directSent", "copySent"), ("dfrmSync", "dfrmAsync"),
                             ("dfrmSyncReplies", "dfrmAsyncReplies")):
                a, b = FIELDS.index(old), FIELDS.index(new)
                delta = row["delivery"][a] - rows[0]["baseline"][a]
                row["delivery"][a] -= delta
                row["delivery"][b] += delta
            row["delivery"][FIELDS.index("dfrmSyncDeferred")] = 0
        self.assertTrue(result(rows)["ok"])


HEADER = r"""
#include <assert.h>
#include <string.h>
#include <sys/sysctl.h>
static unsigned reads;
static int counters(const char *name, void *out, size_t *sz, void *val, size_t len) {
    assert(!val && !len && !strcmp(name,"kern.tb321fu.vtdelivery27") && *sz == 96);
    ++reads;
    memset(out, 255, *sz);
    return 0;
}
#define TB_VIDEO_COMPARE 1
#define sysctlbyname counters
#define main standalone
#include "TbVideo27.c"
#undef main
#undef sysctlbyname
static const char *cool(struct Gate *g) { assert(g); return NULL; }
static int finish(struct Report *report) {
    assert(reads == 5 && report->lines == 4 && report->size <= 4096);
    return fwrite(report->data, 1, report->size, stdout) == report->size ? 0 : 1;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
class CompareNative(unittest.TestCase):
    def harness(self, source):
        data = BASE["TimedVideo"].compile_harness(source)
        self.assertLessEqual(len(data), 4096)
        with self.assertRaises(ValueError):
            parse(data)
        return parse(data.replace(b'"macos"', b'"ipados"'))

    def test_actual_control_flow(self):
        for flag in (0, 1):
            rows = self.harness(f"#define TB_VIDEO_ASYNC {flag}\n" + HEADER + r"""
            int main(void) {
                struct Gate gate = {.check=cool};
                struct Report report = {0};
                (void)timed_clips(&report, &gate);
                return finish(&report);
            }
            """)
            self.assertEqual(rows[0]["baseline"], [2**32-1]*24)
            self.assertTrue(all(r["frames"] == 3 and r["ok"] for r in rows[2:]))
            for r in rows[:2]:
                # A codec may have no software decoder or omit the VT property.
                self.assertEqual(r["ok"], r["hardware"] is False and r["stage"] == 0
                                 and r["frames"] == 3 and r["fnv1a32"] == r["reference"])

    def test_only_420v_and_max_counters(self):
        rows = self.harness(HEADER + r"""
        static unsigned creates;
        static VTDecompressionOutputCallbackRecord saved;
        static OSStatus create(CFAllocatorRef a, CMVideoFormatDescriptionRef fmt, CFDictionaryRef spec,
                               CFDictionaryRef attrs, const VTDecompressionOutputCallbackRecord *cb,
                               VTDecompressionSessionRef *out) {
            assert(!a && fmt && cb && out && !*out);
            assert(CFDictionaryGetCount(attrs) == 1);
            CFNumberRef pixel = CFDictionaryGetValue(attrs, kCVPixelBufferPixelFormatTypeKey);
            int32_t type = 0;
            assert(pixel && CFNumberGetValue(pixel, kCFNumberSInt32Type, &type));
            assert(type == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
            if (creates++ < 2) assert(spec && CFDictionaryGetCount(spec) == 1 &&
                CFDictionaryGetValue(spec, kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder)
                == kCFBooleanFalse);
            else assert(!spec);
            saved = *cb;
            *out = (VTDecompressionSessionRef)CFRetain(kCFBooleanTrue);
            return 0;
        }
        static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef sample, VTDecodeFrameFlags flags,
                               void *src, VTDecodeInfoFlags *info) {
            assert(s && sample && !flags && src && info);
            *info = UINT32_MAX - 2;
            CMTime t = {0};
            saved.decompressionOutputCallback(saved.decompressionOutputRefCon, src, INT32_MIN, *info, NULL, t, t);
            return 0;
        }
        static OSStatus black(VTDecompressionSessionRef session, CVPixelBufferRef *image) {
            assert(session && image && !*image);
            return -15595;
        }
        static void invalidate(VTDecompressionSessionRef s) { assert(s); }
        int main(void) {
            struct Gate g = {.check = cool};
            struct Report report = {0};
            for (unsigned i = 0; i < 2; ++i) {
                struct Decoder d = {.mode=i ? Default : Software, .gate=&g, .compare=true};
                assert(!prepare(&d));
                d.create = create;
                d.decode = decode;
                d.black = black;
                d.api.VTSessionCopyProperty = NULL;
                d.api.VTDecompressionSessionInvalidate = invalidate;
                for (unsigned codec=264; codec<=265; ++codec)
                    assert(!run_clip(&d, 0, codec, NULL, tb_video_clock(), &report));
            }
            assert(creates == 4);
            return finish(&report);
        }
        """)
        self.assertEqual(rows[0]["black"]["status"], -15595)
        self.assertTrue(all(r["stage"] == 9 and r["delivery"] == [2**32-1]*24 for r in rows))
        self.assertFalse(result(rows)["ok"])


if __name__ == "__main__":
    unittest.main()
