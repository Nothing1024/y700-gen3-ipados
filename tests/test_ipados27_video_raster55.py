# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read-only copy totals surrounding the original eight synchronous pool-order sessions."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

V1 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_video_pool_order46.py")))
ROOT, TOOL, BUILD, parse = (V1[k] for k in ("ROOT", "TOOL", "BUILD", "parse"))
encode, fixture, stopped = (V1[k] for k in ("encode", "fixture", "stopped"))
MAX = (1 << 32) - 1


def raster_rows():
    rows = fixture()
    for i, item in enumerate(rows):
        item.update(version=2, raster=[i] * 8)
    rows[0]["baseline"] = [0] * 8
    return rows


class RasterWire(unittest.TestCase):
    def test_independent_verdicts_and_bounds(self):
        rows = raster_rows()
        rows[0]["baseline"] = [MAX] * 8
        rows[1].update(query=[-12900, 0], raster=None)
        rows[2].update(stage=9, status=-12911, steps=[[0, 0, 1, -12911, 0, 0, 7, 0, 0]])
        rows[3].update(stage=15, steps=[V1["GOOD"][:-1] + [0]])
        got = parse(encode(rows))
        self.assertEqual(got[0]["baseline"], [MAX] * 8)
        self.assertEqual(got[0]["raster"], [0] * 8)
        self.assertTrue(got[0]["ok"])
        self.assertTrue(got[1]["decode_ok"] and not got[1]["ok"])
        self.assertTrue(got[2]["query_ok"] and not got[2]["images"] and not got[2]["ok"])
        self.assertTrue(got[3]["images"] and not got[3]["frames"] and not got[3]["ok"])
        for r in rows:
            r["raster"] = [MAX] * 8
        data = encode(rows)
        self.assertLess(len(data), 4096)
        self.assertEqual(len(parse(b" " * (4096 - len(data)) + data)), 8)
        with self.assertRaises(ValueError):
            parse(b" " * (4097 - len(data)) + data)

    def test_schema_is_exclusive(self):
        for field in ("raster", "baseline"):
            for value in (False, 0, "", {}, [], [0]*7, [0]*9,
                          *([0]*7 + [x] for x in (None, -1, 1 << 32, True, 1.0, "1", []))):
                rows = raster_rows()
                rows[0][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    parse(encode(rows))
            rows = raster_rows()
            del rows[0][field]
            with self.assertRaises(ValueError):
                parse(encode(rows))
            raw = encode(raster_rows())
            key = b'"' + field.encode() + b'":'
            with self.assertRaises(ValueError):
                parse(raw.replace(key, key + b"null," + key, 1))
        for i in range(8):
            for first, second in ((fixture, raster_rows), (raster_rows, fixture)):
                rows = first()
                rows[i] = second()[i]
                with self.assertRaises(ValueError):
                    parse(encode(rows))
        for change in ({"version": True}, {"version": 2.0}, {"version": 3}, {"baseline": None},
                       {"us": 10000000}, {"query": [0, 1]}, {"t": 44}):
            rows = raster_rows()
            rows[3].update(change)
            with self.assertRaises(ValueError):
                parse(encode(rows))
        rows = raster_rows()
        for row in rows:
            row.update(t=0, platform="macos", raster=None)
        with self.assertRaises(ValueError):
            parse(encode(rows), platform="macos")
        rows[0]["baseline"] = None
        rows[7]["raster"] = [0]*8
        with self.assertRaises(ValueError):
            parse(encode(rows), platform="macos")

    def test_stops_are_sticky(self):
        for first in range(8):
            rows = raster_rows()
            stopped(rows, first)
            for r in rows[first:]:
                r["raster"] = None
            self.assertEqual(sum(r["ok"] for r in parse(encode(rows))), first)
            for i in {first, 7}:
                rows[i]["raster"] = [0]*8
                with self.assertRaises(ValueError):
                    parse(encode(rows))
                rows[i]["raster"] = None
        rows = raster_rows()
        stopped(rows, 0)
        for r in rows:
            r.update(skip="snapshot", t=0, raster=None)
        with self.assertRaises(ValueError):
            parse(encode(rows))
        rows[0]["baseline"] = None
        self.assertFalse(any(r["ok"] for r in parse(encode(rows))))

    def test_build_modes(self):
        build = BUILD["build"]
        with tempfile.TemporaryDirectory() as td:
            runner = Mock()
            with patch.dict(build.__globals__, build_executable=runner):
                output = build(td, pool_order=True, raster=True)
            runner.assert_called_once_with(output, async_decode=False, compare_software=False,
                                           negotiation=False, pool_order=True, raster=True)
            for change in ({"raster": 1}, {"raster": None}, {"pool_order": False}, {"pool_order": 1},
                           {"async_decode": True}, {"compare_software": True}, {"negotiation": True},
                           {"colors": True}, {"colors": 0}):
                opts = dict(raster=True, pool_order=True) | change
                with self.subTest(opts=opts), self.assertRaises(ValueError), patch(
                        "subprocess.run", side_effect=AssertionError):
                    build(td, **opts)
            for args in ([], ["--video-pool-order", "--video-colors"],
                         ["--video-pool-order", "--async-decode"]):
                p = subprocess.run([sys.executable, "-B", TOOL/"build.py", "--host", "--video-raster",
                                    *args, "--output", Path(td)/"unused"], capture_output=True, timeout=5)
                self.assertEqual(p.returncode, 2)
                self.assertIn(b"requires", p.stderr)


# All timestamps and kernel responses in this local harness are synthetic.
# The caller, VT API, two silent first pictures and pixel checks stay intact.
FAULTS = r"""
#include <assert.h>
#include <time.h>
#include <stdint.h>
#include <string.h>
enum Case { Good, Missing, Largest, Initial, Baseline, PreRead, PostRead, ClockBefore, ClockAfter };
static enum Case scenario;
static uint64_t now;
static unsigned reads, checks;
static uint64_t tick(clockid_t id) { assert(id == CLOCK_MONOTONIC_RAW); return now; }
static int synthetic_read(const char *key, void *out, size_t *size, const void *change, size_t changeSize) {
    assert(!strcmp(key, "kern.tb321fu.vtraster27") && !change && !changeSize);
    ++reads;
    assert(out && size && *size==32 && checks && reads <= 9);
    for (unsigned i = 0; i < 8; ++i)
        ((uint32_t *)out)[i] = scenario == Largest ? UINT32_MAX : 100 * reads + i;
    if (scenario == Missing) {
        if (reads == 1 || reads == 4) return -1;
        if (reads == 2) *size = 28;
        if (reads == 3) *size = 36;
        if (reads == 6) memset(out, 0, 32);
    }
    if (scenario == ClockAfter && reads == 9) now += 10000000000ull;
    return 0;
}
#define TB_VIDEO_RASTER 1
#define TB_VIDEO_POOL_ORDER 1
#define clock_gettime_nsec_np tick
#define main unused_entry
#include "TbVideo27.c"
#undef main
static const char *test_gate(struct Gate *g) {
    assert(g->tick==45);
    ++checks;
    if (scenario == Initial) return "thermal";
    if (scenario == Baseline && reads == 1) return "thermal";
    if (scenario == PreRead && checks == 9) return "snapshot";
    if (scenario == PostRead && reads == 3) return "thermal";
    if (scenario == ClockBefore && checks == 9) now += 10000000000ull;
    return NULL;
}
int main(void) {
    static const unsigned expected[] = {9,9,9,0,1,1,3,1,9};
    for (scenario = Good; scenario <= ClockAfter; ++scenario) {
        now = 1;
        reads = checks = 0;
        struct Report report = {0};
        struct Gate gate = {.tick=45, .check=test_gate};
        bool ok = negotiate_clips(&report, &gate);
        assert(ok == (scenario <= Largest) && reads == expected[scenario]);
        assert(report.lines == 8 && report.size < 4096);
        assert(fwrite(report.data, 1, report.size, stdout) == report.size);
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires Apple SDKs")
class RasterReplay(unittest.TestCase):
    setUp = V1["Replay"].setUp
    run_local = V1["Replay"].run_local
    check_imports = V1["Replay"].check_imports

    def test_unsigned_cross_link(self):
        exe = self.tmp / "ios"
        self.run_local("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                       "-Wl,-no_adhoc_codesign", "-DTB_VIDEO_POOL_ORDER=1", "-DTB_VIDEO_RASTER=1",
                       "-O2", "-Wall", "-Wextra", "-Werror", "-Wunguarded-availability-new",
                       "-I", self.tmp, "-I", ROOT/"patches/video", TOOL/"TbVideo27.c",
                       "-framework", "CoreFoundation", "-framework", "VideoToolbox",
                       "-framework", "CoreVideo", "-lz", "-o", exe)
        self.check_imports(exe, True)
        self.assertEqual(self.run_local("xcrun", "lipo", "-archs", exe).strip(), b"arm64e")
        self.assertNotIn(b"LC_CODE_SIGNATURE", self.run_local("xcrun", "otool", "-l", exe))
        self.assertIn(b"_sysctlbyname", self.run_local("xcrun", "nm", "-uj", exe).split())
        for key in (b"kern.tb321fu.snapshot27", b"kern.tb321fu.vtraster27"):
            self.assertEqual(exe.read_bytes().count(key), 1)
        self.assertNotIn(b"--host-pool-order", exe.read_bytes())

    def test_real_mac(self):
        exe = self.tmp / "mac"
        self.run_local(sys.executable, "-B", TOOL/"build.py", "--host", "--video-pool-order",
                       "--video-raster", "--output", exe)
        self.check_imports(exe)
        self.assertNotIn(b"kern.tb321fu.", exe.read_bytes())
        for _ in range(3):
            data = self.run_local(exe, "--host-pool-order")
            rows = parse(data, platform="macos")
            self.assertTrue(all(r["version"] == 2 and r["ok"] and r["raster"] is None for r in rows))
            self.assertIsNone(rows[0]["baseline"])
            self.assertEqual(sum(r["frames"] for r in rows), 8)
            self.assertEqual(sum(r["query_ok"] is True for r in rows), 4)
            self.assertLess(len(data), 4096)

    def test_synthetic_ios_totals_and_stop_boundaries(self):
        # In this temporary copy alone, compile the counter branch on Mac and
        # substitute its only system query. No device, files, socket or sysctl.
        for name in ("TbVideo27.c", "Negotiation27.h"):
            (self.tmp/name).write_bytes((TOOL/name).read_bytes())
        header = (TOOL/"PoolOrder46.h").read_text()
        self.assertEqual(header.count("sysctlbyname("), 1)
        local = header.replace("#if TARGET_OS_IOS\n", "#if 1\n").replace("sysctlbyname(", "synthetic_read(")
        (self.tmp/"PoolOrder46.h").write_text(local)
        src = self.tmp / "test.c"
        src.write_text(FAULTS)
        exe = V1["Replay"].compile(self, src, False)
        data = self.run_local(exe).splitlines()
        self.assertEqual(len(data), 72)
        reports = []
        for i in range(0, len(data), 8):
            rows = [json.loads(line) | {"platform": "ipados"} for line in data[i:i+8]]
            reports.append(parse(encode(rows)))
        good, missing, largest, initial, baseline, before, after, clock_before, clock_after = reports
        self.assertEqual(good[0]["baseline"], list(range(100, 108)))
        for i, row in enumerate(good):
            self.assertEqual(row["raster"], [100*(i+2)+x for x in range(8)])
        self.assertTrue(all(r["ok"] for rows in reports[:3] for r in rows))
        self.assertIsNone(missing[0]["baseline"])
        self.assertEqual([r["raster"] for r in missing[:3]], [None]*3)
        self.assertEqual(missing[3]["raster"], list(range(500, 508)))
        self.assertEqual(missing[4]["raster"], [0]*8)
        self.assertTrue(all(r["raster"] == [MAX]*8 for r in largest))
        for rows in (initial, baseline):
            self.assertIsNone(rows[0]["baseline"])
            self.assertTrue(all(r["stage"] == 16 and r["skip"] == "thermal" for r in rows))
        for rows, i, reason in ((before, 0, "snapshot"), (after, 1, "thermal"),
                                (clock_before, 0, "deadline"), (clock_after, 7, "deadline")):
            self.assertEqual(sum(r["ok"] for r in rows), i)
            self.assertEqual(rows[i]["frames"], 1)
            self.assertTrue(all(r["raster"] is None and r["skip"] == reason for r in rows[i:]))


if __name__ == "__main__":
    unittest.main()
