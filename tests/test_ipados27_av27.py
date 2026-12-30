# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline checks for the six serial AVFoundation probes and the device report."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-av27"
PROTOCOL = runpy.run_path(str(TOOL / "protocol.py"))
parse_av = PROTOCOL["parse_av"]


SEQUENCE_CONTROL = r"""
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <sys/sysctl.h>
static unsigned reads, opens;
static int fixture_open(const char *path, int flags) {
    if (reads || ++opens > 4 || (flags & O_ACCMODE) != O_RDONLY) abort();
    return open(path, flags);
}
static int counters(const char *key, void *out, size_t *size, void *input, size_t count) {
    if (opens != 4 || ++reads != 1 || strcmp(key, "kern.tb321fu.vtsequence27") ||
        !out || *size != 32 || input || count) abort();
    const char *mode = getenv("CONTROL_MODE");
    uint32_t words[8] = {30, 30, 0, 0, 30, 30, 0, 0};
    if (!strcmp(mode, "missing")) return -1;
    if (!strcmp(mode, "short")) *size = 28;
    if (!strcmp(mode, "large")) *size = 36;
    if (!strcmp(mode, "overflow")) words[6] = UINT32_MAX;
    if (!strcmp(mode, "invalid")) words[3] = 1;
    if (!strcmp(mode, "zero")) memset(words, 0, sizeof words);
    if (!strcmp(mode, "partial")) {
        words[1] = 3; words[2] = 12; words[3] = 8;
        words[4] = 27; words[5] = 1; words[6] = 15; words[7] = 11;
    }
    memcpy(out, words, sizeof words);
    return 0;
}
#define open(path, flags) fixture_open(path, flags)
#define sysctlbyname counters
#define main probe_main
#include "TbAv27.m"
#undef main
int main(int argc, char **argv) {
    int rc = probe_main(argc, argv);
    return reads == 1 && opens == 4 ? rc : 99;
}
"""


def encode(data):
    return json.dumps(data, separators=(",", ":")).encode("ascii") + b"\n"


def report():
    rows = []
    for method in PROTOCOL["METHODS"]:
        for i in range(2):
            checked, crc = PROTOCOL["TOTALS"][method][i]
            generator = method == "generator"
            rows.append(dict(method=method, codec=264+i, stage="ok", error=0, underlying=0,
                             frames=3 if generator else 30, checked=checked, crc32=crc,
                             peak709=1 if generator else 0, peak601=16 if generator else 0,
                             requests=0 if generator else 2,
                             delivered=0 if generator else PROTOCOL["MOVIES"][i] + 2))
    return dict(platform="ipados", status="ok", ok=True, t=50, cpu_mc=79300, version=1, results=rows)


def stop(row, stage):
    row.update(stage=stage, **{k: 0 for k in PROTOCOL["NUMBERS"] | PROTOCOL["CODES"]})


def local_report():
    r = report()
    r["version"] = 3
    for i, row in enumerate(r["results"]):
        row.update(verified=PROTOCOL["MOVIES"][i % 2], requests=0, delivered=0, markers=4 if i in (2, 3) else 0)
    return r


def marker_report():
    r = local_report()
    r["version"] = 4
    for row in r["results"]:
        row.update(dict.fromkeys(PROTOCOL["DISTRIBUTION"], 0))
    r["results"][4].update(markers=38, marker_pts_unique=30, marker_no_pts=4, marker_off_grid=3,
                            marker_empty=30, marker_dropped=3, marker_end=2, marker_tagged=32)
    return r


def sequence_report():
    r = marker_report()
    r.update(version=5, sequence=[30, 30, 0, 0, 30, 30, 0, 0])
    for row in r["results"][:2]:
        stop(row, "disabled")
        row.update(verified=0)
    return r


def readiness_report(sequence):
    r = sequence_report() if sequence else marker_report()
    r["version"] += 2
    for row in r["results"][4:]:
        row.update(marker_ready=row["markers"], marker_failed=0, marker_status=0)
    return r


class AV27(unittest.TestCase):
    def test_v6_v7_readiness_only_for_pixel_markers(self):
        for sequence in (False, True):
            r = readiness_report(sequence)
            self.assertEqual(parse_av(encode(r)), r)
            for i, edits in ((0, {"marker_ready": 0}), (2, {"marker_failed": 0}),
                             (3, {"marker_status": 0}), (4, {"marker_failed": 1}),
                             (4, {"marker_ready": -1}), (4, {"marker_ready": True}),
                             (4, {"marker_failed": 0.0}), (4, {"marker_status": False}),
                             (4, {"marker_status": -16750}), (5, {"marker_failed": 1}),
                             (5, {"marker_ready": 1})):
                bad = readiness_report(sequence)
                bad["results"][i].update(edits)
                with self.subTest(index=i, edits=edits), self.assertRaises(ValueError):
                    parse_av(encode(bad))
            for name in ("marker_ready", "marker_failed", "marker_status"):
                bad = readiness_report(sequence)
                del bad["results"][5][name]
                with self.assertRaises(ValueError):
                    parse_av(encode(bad))
            with self.assertRaises(ValueError):
                parse_av(encode(dict(r, version=r["version"] - 2)))
            with self.assertRaises(ValueError):
                parse_av(encode(dict(r, version=6 if sequence else 7)))
            if sequence:
                with self.assertRaises(ValueError):
                    parse_av(encode(dict(r, sequence=[31] * 8)))

    def test_v6_v7_empty_failure_unknown_and_cutoff(self):
        for sequence in (False, True):
            r = readiness_report(sequence)
            row = r["results"][4]
            stop(row, "read")
            r.update(ok=False, status="reader")
            for ready, failed, status in ((0, 0, 0), (38, 0, 0), (35, 2, -16750),
                                          (0, 38, -(2**31)), (37, 1, 2**31 - 1)):
                row.update(marker_ready=ready, marker_failed=failed, marker_status=status)
                self.assertEqual(parse_av(encode(r)), r)
                with self.assertRaises(ValueError):
                    parse_av(encode(dict(r, ok=True, status="ok")))
            for code in (-(2**31)-1, 2**31, None, True, 1.0):
                row["marker_status"] = code
                with self.assertRaises(ValueError):
                    parse_av(encode(r))
            r.update(ok=False, status="timeout")
            for idx in ([4, 5] if sequence else [4, 5, 0, 1]):
                item = r["results"][idx]
                stop(item, "timeout" if idx == 4 else "skipped")
                item.update(verified=0, markers=0, **dict.fromkeys(PROTOCOL["DISTRIBUTION"], 0))
                if idx >= 4:
                    item.update(marker_ready=0, marker_failed=0, marker_status=0)
            self.assertEqual(parse_av(encode(r)), r)
            row["marker_failed"] = 1
            with self.assertRaises(ValueError):
                parse_av(encode(r))

    def test_v5_sequence_never_substitutes_for_app_frames(self):
        r = sequence_report()
        for counters in (None, [0] * 8, [30, 1, 28, 1, 30, 0, 0, 30], [30, 0, 0, 0, 3, 1, 1, 0]):
            self.assertTrue(parse_av(encode(dict(r, sequence=counters)))["ok"])
        # Even perfect VPU counters cannot turn an empty Reader into a pass.
        stop(r["results"][4], "read")
        r.update(ok=False, status="reader")
        self.assertEqual(parse_av(encode(r)), r)
        with self.assertRaises(ValueError):
            parse_av(encode(dict(r, ok=True, status="ok")))
        r["results"][4].update(stage="ok")
        with self.assertRaises(ValueError):
            parse_av(encode(dict(r, ok=True, status="ok")))

    def test_v5_validates_all_six_rows_and_counter_groups(self):
        r = sequence_report()
        self.assertEqual(parse_av(encode(r)), r)
        for counters in ({}, "missing", False, [], [0] * 7, [0] * 9,
                         [30, 30, 1, 0, 1, 0, 0, 0], [0, 0, 0, 0, 29, 28, 1, 1],
                         [0, 0, 0, 1, 0, 0, 0, 0]):
            with self.subTest(counters=counters), self.assertRaises(ValueError):
                parse_av(encode(dict(r, sequence=counters)))
        for i in range(8):
            for bad in (True, 0.0, None, -1, 31):
                counters = [30, 0, 0, 0] * 2
                counters[i] = bad
                with self.assertRaises(ValueError):
                    parse_av(encode(dict(r, sequence=counters)))
        for idx, edits in ((0, {"stage": "skipped"}), (1, {"stage": "ok"}), (0, {"verified": 3559}),
                           (1, {"frames": 1}), (0, {"marker_empty": 1}), (0, {"error": -1}),
                           (1, {"underlying": 1}), (1, {"codec": 264}), (2, {"stage": "disabled"}),
                           (3, {"markers": 9}), (4, {"markers": 39}), (4, {"marker_no_pts": 30}),
                           (5, {"crc32": 0}), (5, {"verified": 0})):
            bad = sequence_report()
            bad["results"][idx].update(edits)
            with self.subTest(idx=idx, edits=edits), self.assertRaises(ValueError):
                parse_av(encode(bad))
        for bad in (dict(marker_report(), sequence=None), dict(marker_report(), version=5),
                    dict(marker_report(), version=5, sequence=None), dict(r, version=4),
                    dict(r, ok=False, status="generator"), dict(r, results=r["results"][2:])):
            with self.assertRaises(ValueError):
                parse_av(encode(bad))
        del r["sequence"]
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    def test_v5_cutoff_applies_only_to_active_rows(self):
        r = sequence_report()
        r.update(ok=False, status="timeout")
        for idx in (4, 5):
            row = r["results"][idx]
            stop(row, "timeout" if idx == 4 else "skipped")
            row.update(verified=0, markers=0, **dict.fromkeys(PROTOCOL["DISTRIBUTION"], 0))
        self.assertEqual(parse_av(encode(r)), r)
        good = sequence_report()
        r["results"][5] = good["results"][5]
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        for row in r["results"][2:]:
            stop(row, "skipped")
            row.update(verified=0, markers=0, **dict.fromkeys(PROTOCOL["DISTRIBUTION"], 0))
        r.update(status="thermal", t=55, cpu_mc=91000, sequence=None)
        self.assertEqual(parse_av(encode(r)), r)
        r.update(status="snapshot", t=0, cpu_mc=0)
        self.assertEqual(parse_av(encode(r)), r)

    def test_v4_marker_distribution(self):
        r = marker_report()
        self.assertEqual(parse_av(encode(r)), r)
        for idx, edits in (
            (0, dict(markers=1)), (1, dict(marker_tagged=1)), (2, dict(markers=9)),
            (3, dict(marker_no_pts=4)), (4, dict(markers=39)), (4, dict(marker_pts_unique=31)),
            (4, dict(marker_pts_unique=0)), (4, dict(marker_no_pts=6)), (4, dict(marker_no_pts=36)),
            (4, dict(marker_off_grid=-1)), (4, dict(marker_dropped=True)), (4, dict(marker_tagged=29)),
            (4, dict(marker_tagged=36)), (4, dict(marker_tagged=39, marker_empty=38)),
            (4, dict(marker_end=33)), (4, dict(marker_empty=0)), (4, dict(error=-12911)),
            (4, dict(requests=1)), (4, dict(verified=0)), (4, dict(crc32=0)), (4, dict(frames=29)),
            (5, dict(marker_off_grid=1)), (5, dict(marker_pts_unique=1)),
        ):
            bad = marker_report()
            bad["results"][idx].update(edits)
            with self.subTest(index=idx, edits=edits), self.assertRaises(ValueError):
                parse_av(encode(bad))
        for name in PROTOCOL["DISTRIBUTION"]:
            bad = marker_report()
            del bad["results"][4][name]
            with self.assertRaises(ValueError):
                parse_av(encode(bad))
        for bad in (dict(r, version=3), dict(local_report(), version=4)):
            with self.assertRaises(ValueError):
                parse_av(encode(bad))

    def test_v4_empty_samples_never_replace_images(self):
        r = marker_report()
        r.update(status="reader", ok=False)
        row = r["results"][4]
        # An extra marker after the last verified frame still fails this item.
        row.update(stage="marker")
        self.assertEqual(parse_av(encode(r)), r)
        stop(row, "read")
        self.assertEqual(parse_av(encode(r)), r)
        row.update(marker_pts_unique=0, marker_no_pts=38, marker_off_grid=0)
        self.assertEqual(parse_av(encode(r)), r)
        row.update(stage="start")
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        row.update(stage="ok")
        r.update(status="ok", ok=True)
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        r.update(status="timeout", ok=False)
        for idx in (4, 5, 0, 1):
            row = r["results"][idx]
            stop(row, "timeout" if idx == 4 else "skipped")
            row.update(verified=0, markers=0, **dict.fromkeys(PROTOCOL["DISTRIBUTION"], 0))
        self.assertEqual(parse_av(encode(r)), r)
        r["results"][4].update(markers=1, marker_no_pts=1)
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    def test_local_file_verification(self):
        r = local_report()
        self.assertEqual(parse_av(encode(r)), r)
        # The original file probe stopped both pixel readers on the ninth
        # zero-sample return. Preserve the eight accepted markers and no images.
        r.update(status="reader", ok=False)
        for row in r["results"][4:]:
            stop(row, "marker")
            row.update(markers=8)
        self.assertEqual(parse_av(encode(r)), r)
        for index, edits in (
            (0, {"verified": True}), (0, {"verified": 0}), (1, {"verified": 3559}),
            (2, {"requests": 1}), (3, {"delivered": 2735}), (4, {"markers": 9}),
            (5, {"checked": 1}), (4, {"frames": 29}), (3, {"crc32": 0}), (0, {"markers": 1}),
        ):
            r = local_report()
            r["results"][index].update(edits)
            with self.subTest(index=index, edits=edits), self.assertRaises(ValueError):
                parse_av(encode(r))
        for version in (1, 2):
            with self.assertRaises(ValueError):
                parse_av(encode(dict(local_report(), version=version)))
        r = local_report()
        del r["results"][3]["verified"]
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        for stage, code in (("file_open", 2), ("file_stat", 0), ("file_read", 5), ("file_mismatch", 0)):
            r = local_report()
            r.update(status="demux", ok=False)
            row = r["results"][2]
            stop(row, stage)
            row.update(markers=0, verified=0, error=code)
            self.assertEqual(parse_av(encode(r)), r)
            for edit in (dict(verified=3559), dict(underlying=-1), dict(error=-1),
                         dict(stage="loader"), dict(markers=1)):
                bad = [*r["results"]]
                bad[2] = dict(row, **edit)
                with self.assertRaises(ValueError):
                    parse_av(encode(dict(r, results=bad)))
        r = local_report()
        r.update(status="timeout", ok=False)
        for index in (4, 5, 0, 1):
            row = r["results"][index]
            stop(row, "timeout" if index == 4 else "skipped")
            row.update(verified=0)
        self.assertEqual(parse_av(encode(r)), r)
        r["results"][0]["verified"] = 3559
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    def test_v2_readers_first_and_bounded_markers(self):
        r = report()
        r["version"] = 2
        for row in r["results"]:
            row["markers"] = 0 if row["method"] == "generator" else 2
        self.assertEqual(parse_av(encode(r)), r)
        for idx, bad in ((0, 1), (2, 9), (4, True), (5, -1)):
            row = r["results"][idx]
            original, row["markers"] = row["markers"], bad
            with self.assertRaises(ValueError):
                parse_av(encode(r))
            row["markers"] = original
        r.update(ok=False, status="reader")
        stop(r["results"][4], "marker")
        stop(r["results"][0], "image_timeout")
        self.assertEqual(parse_av(encode(r)), r)
        r["status"] = "thermal"
        stop(r["results"][0], "skipped")
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        stop(r["results"][1], "skipped")
        self.assertEqual(parse_av(encode(r)), r)
        r["results"][0]["markers"] = 1
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    def test_envelope(self):
        r = report()
        data = encode(r)
        self.assertEqual(parse_av(data), r)
        for raw in (None, [], b"", data * 2, data[:-1], data + b"\n", b" " * 4096 + data, b"\xff" + data,
                    data.replace(b'"frames":', b'"frames":1,"frames":', 1), data.replace(b"ipados", b"macos"),
                    encode(dict(r, version=True)), encode(dict(r, t=40)), encode(dict(r, t=60)),
                    encode(dict(r, cpu_mc=80000)), encode(dict(r, ok=1)), encode(dict(r, status=[])),
                    encode(dict(r, results=r["results"][::-1])), encode(dict(r, results=r["results"][:-1]))):
            with self.assertRaises(ValueError):
                parse_av(raw)

    def test_output_checks(self):
        for n, field, value in ((0, "peak709", 4), (0, "frames", 2), (0, "checked", 2774),
                                (0, "requests", 1), (0, "peak601", 256), (1, "peak601", True),
                                (2, "checked", 2635), (2, "error", -12911), (2, "codec", 264.0),
                                (3, "crc32", 0), (3, "requests", 129), (3, "delivered", 2734),
                                (3, "stage", []), (4, "underlying", 2**63), (4, "checked", 41471999),
                                (4, "crc32", 3469756933), (4, "unexpected", False), (5, "frames", 29)):
            r = report()
            r["results"][n][field] = value
            with self.subTest(n=n, field=field), self.assertRaises(ValueError):
                parse_av(encode(r))

    def test_stage_failures_are_separate(self):
        r = report()
        for idx, stage in ((4, "read"), (2, "packet"), (1, "image")):
            row = r["results"][idx]
            stop(row, stage)
            row.update(error=-11800, underlying=-12911)
            r.update(status=row["method"], ok=False)
            self.assertEqual(parse_av(encode(r)), r)
        r.update(status="ok", ok=True)
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    def test_skip_and_timeout(self):
        r = report()
        r.update(ok=False, status="thermal")
        for row in r["results"][2:]:
            stop(row, "skipped")
        self.assertEqual(parse_av(encode(r)), r)
        stop(r["results"][1], "timeout")
        r.update(status="timeout")
        self.assertEqual(parse_av(encode(r)), r)
        r["results"][-1] = report()["results"][-1]
        with self.assertRaises(ValueError):
            parse_av(encode(r))
        for row in r["results"]:
            stop(row, "skipped")
        r.update(status="snapshot", t=0, cpu_mc=0)
        self.assertEqual(parse_av(encode(r)), r)
        r.update(status="thermal", t=55, cpu_mc=88700)
        self.assertEqual(parse_av(encode(r)), r)
        r["results"][3].update(checked=1)
        with self.assertRaises(ValueError):
            parse_av(encode(r))

    @unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(tool) for tool in
                         ("xcrun", "ffmpeg", "ffprobe")), "requires Apple frameworks and fixture tools")
    def test_mac_controls(self):
        builder = runpy.run_path(str(TOOL / "build.py"))
        with tempfile.TemporaryDirectory() as tmp:
            exe = builder["build_executable"](Path(tmp) / "mac", host=True)
            bad = subprocess.run([exe, "--timed-probe"], timeout=5, capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (2, b""))
            raw = subprocess.check_output([exe, "--host-test"], timeout=43)
            with self.assertRaises(ValueError):
                parse_av(raw)
            control = json.loads(raw)
            self.assertEqual(control["version"], 2)
            self.assertEqual((control["platform"], control["t"], control["cpu_mc"]), ("macos", 0, 0))
            # Substitute just the host envelope to exercise the device row validator.
            control.update(platform="ipados", t=50, cpu_mc=78500)
            verified = parse_av(encode(control))
            self.assertTrue(verified["ok"])
            self.assertEqual([row["frames"] for row in verified["results"]], [3, 3, 30, 30, 30, 30])

    @unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(tool) for tool in
                         ("xcrun", "ffmpeg", "ffprobe")), "requires Apple frameworks and fixture tools")
    def test_mac_local_controls(self):
        builder = runpy.run_path(str(TOOL / "build.py"))
        fixtures = builder["fixtures"]()
        self.assertEqual(list(fixtures), ["tb321fu-av27-264-6e9a72a213c0100a.mp4",
                                          "tb321fu-av27-265-60aebc80a64f2d8b.mp4"])
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            exe = builder["build_executable"](work / "mac", host=True, local=True)
            a, b = [work / name for name in fixtures]
            for i, (name, movie) in enumerate(fixtures.items()):
                self.assertIn(hashlib.sha256(movie).hexdigest()[:16], name)
                self.assertEqual(len(movie), PROTOCOL["MOVIES"][i])
                (work / name).write_bytes(movie)

            def run(ok):
                result = subprocess.run([exe, "--host-test"], timeout=43, capture_output=True)
                self.assertEqual(result.returncode, 0 if ok else 1)
                self.assertLess(len(result.stdout), 4096)
                self.assertNotIn(str(work).encode(), result.stdout)
                with self.assertRaises(ValueError):
                    parse_av(result.stdout)
                control = json.loads(result.stdout)
                self.assertEqual((control["platform"], control["version"], control["ok"]), ("macos", 6, ok))
                control.update(platform="ipados", t=45, cpu_mc=62000)
                return parse_av(encode(control))["results"]

            rows = run(True)
            self.assertEqual([r["frames"] for r in rows], [3, 3, 30, 30, 30, 30])
            self.assertEqual([r["verified"] for r in rows], [3559, 2735] * 3)
            self.assertTrue(all(not r["requests"] and not r["delivered"] for r in rows))
            self.assertEqual({name: (work/name).read_bytes() for name in fixtures}, fixtures)
            # A replaced but equal-length file must never reach the parser.
            changed = bytearray(fixtures[a.name])
            changed[-1] ^= 1
            a.write_bytes(changed)
            b.unlink()
            self.assertEqual([r["stage"] for r in run(False)], ["file_mismatch", "file_open"] * 3)
            a.write_bytes(fixtures[a.name][:-1])
            b.symlink_to(a)
            self.assertEqual([r["stage"] for r in run(False)], ["file_mismatch", "file_open"] * 3)
            a.unlink()
            a.mkdir()
            self.assertEqual([r["stage"] for r in run(False)], ["file_stat", "file_open"] * 3)

    @unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(tool) for tool in
                         ("xcrun", "ffmpeg", "ffprobe")), "requires Apple frameworks and fixture tools")
    def test_mac_sequence_control(self):
        builder = runpy.run_path(str(TOOL / "build.py"))
        env = {key: value for key, value in os.environ.items() if key != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with self.assertRaises(ValueError):
                builder["build"](work, sequence=True)
            fixtures = builder["fixtures"]()
            for name, movie in fixtures.items():
                (work / name).write_bytes(movie)
            exe = work / "host"
            subprocess.run([sys.executable, "-B", TOOL / "build.py", "--sequence", "--host", "--output", exe],
                           check=True, env=env, timeout=60)
            device = builder["build"](work, local=True, sequence=True)
            self.assertEqual(subprocess.check_output(["lipo", "-archs", device], env=env).strip(), b"arm64e")
            for binary in (exe, device):
                contents = binary.read_bytes()
                self.assertNotIn(b"AVAssetImageGenerator", contents)
                self.assertIn(b"kern.tb321fu.vtsequence27", contents)

            def control(mode, ok=True):
                proc = subprocess.run([exe, "--host-test"], env=env | {"CONTROL_MODE": mode},
                                      capture_output=True, timeout=43)
                self.assertEqual(proc.returncode, 0 if ok else 1)
                self.assertLess(len(proc.stdout), 4096)
                self.assertNotIn(str(work).encode(), proc.stdout)
                with self.assertRaises(ValueError):
                    parse_av(proc.stdout)
                data = json.loads(proc.stdout)
                self.assertEqual((data["platform"], data["version"], data["ok"]), ("macos", 7, ok))
                self.assertEqual([row["stage"] for row in data["results"][:2]], ["disabled"] * 2)
                data.update(platform="ipados", t=50, cpu_mc=65000)
                return parse_av(encode(data))

            actual = control("native")
            self.assertIsNone(actual["sequence"])
            self.assertEqual([row["frames"] for row in actual["results"]], [0, 0, 30, 30, 30, 30])
            (work / "Fixtures.h").write_text(builder["header"](sequence=True))
            exe = work / "mock"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=14.4",
                            "-DTB_AV_LOCAL=1", "-DTB_AV_SEQUENCE=1", "-fobjc-arc", "-fblocks",
                            "-Wall", "-Wextra", "-Werror", "-I", tmp, "-I", TOOL, "-x", "objective-c", "-",
                            "-framework", "Foundation", "-framework", "AVFoundation", "-framework", "CoreMedia",
                            "-framework", "CoreVideo", "-framework", "CoreGraphics", "-lz", "-o", exe,
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all"],
                           input=SEQUENCE_CONTROL.encode(), env=env, check=True, timeout=30)
            for mode in ("missing", "short", "large", "overflow", "invalid"):
                self.assertIsNone(control(mode)["sequence"])
            self.assertEqual(control("zero")["sequence"], [0] * 8)
            self.assertEqual(control("partial")["sequence"], [30, 3, 12, 8, 27, 1, 15, 11])
            (work / next(iter(fixtures))).unlink()
            failed = control("complete", ok=False)
            self.assertEqual(failed["sequence"], [30, 30, 0, 0] * 2)
            self.assertEqual(failed["status"], "demux")
            self.assertEqual([row["frames"] for row in failed["results"]], [0, 0, 0, 30, 0, 30])

    @unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(tool) for tool in
                         ("xcrun", "ffmpeg", "ffprobe")), "requires Apple frameworks and fixture tools")
    def test_mac_marker_replay(self):
        builder = runpy.run_path(str(TOOL / "build.py"))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, movie in builder["fixtures"]().items():
                (work / name).write_bytes(movie)
            (work / "Fixtures.h").write_text(builder["header"]())
            exe = work / "replay"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=14.4",
                            "-DTB_AV_LOCAL=1", "-fobjc-arc", "-fblocks", "-O2", "-Wall", "-Wextra",
                            "-Werror", "-I", tmp, TOOL / "ReplayMarkers.m", "-framework", "Foundation",
                            "-framework", "AVFoundation", "-framework", "CoreMedia", "-framework", "CoreVideo",
                            "-framework", "CoreGraphics", "-lz", "-o", exe], check=True, timeout=30)
            rows = subprocess.check_output([exe], timeout=43, text=True).splitlines()
            # Stage, reads (including termination), frames, bytes, CRC, accepted
            # markers, distinct PTS, no PTS, off-grid, empty, dropped, end, union,
            # ready, failed, first failure. Demux never inspects readiness.
            self.assertEqual(rows, [
                "ok 69 30 41472000 2143915236 38 30 4 3 30 3 2 32 38 0 0",
                "marker 69 30 41472000 2143915236 38 30 4 3 30 3 2 32 38 0 0",
                "read 39 0 0 0 38 30 4 3 30 3 2 32 35 2 -16750",
                "marker 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0",
                "marker 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0",
                "marker 9 0 0 0 8 0 0 0 0 0 0 0 0 0 0",
            ])


if __name__ == "__main__":
    unittest.main()
