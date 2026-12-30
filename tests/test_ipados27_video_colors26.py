# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Color control results, gate combinations, Mac replay and offline arm64e link."""
import copy
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / "test_ipados27_video_negotiation26.py"))
GATES = runpy.run_path(str(HERE / "test_ipados27_video_negotiation_gates26.py"))
ROOT, TOOL, ENV, parse, encode, evaluate, live, AUX = (BASE[k] for k in
    ("ROOT", "TOOL", "ENV", "parse_video", "encode", "evaluate", "video_for_image", "AUX"))
BUILD = runpy.run_path(str(TOOL / "build.py"))
OPTIONS = dict(video=True, muted_adsp=True, seconds=95, video_colors=True)
LAYOUT = [1, 0, 0, 48, 1, 1]
BGRA, NV12 = 1111970369, 875704438


def control():
    return [dict(probe="colors", platform="ipados", mode=mode, codec=codec, t=45,
                 skip=None, us=1000+i, stage=0, status=0, hw_status=(0 if codec else -12900) if i else None,
                 hardware=True if codec else None, submit=[0, 0] if i else None,
                 output=[1, 0, 4, 7, 1, NV12 if i == 3 else BGRA] if i else [0]*6,
                 pixels=([1, 0, 0, 48, 16, 1] if codec else [1, 0, 0, 48, 0, 12] if i == 3 else LAYOUT[:]),
                 host=[2, 2, 2, 0, 0, 0, 2, 0])
            for i, (mode, codec) in enumerate((("imageio", 0), ("software-bgra", 0), ("auto-bgra", 0),
                                               ("auto-420v", 0), ("auto-bgra", 264), ("auto-bgra", 265)))]


class ColorClient(unittest.TestCase):
    def test_menu_and_timed_mode(self):
        helpers = GATES["NegotiationGates"]
        helpers.setUpClass()
        gates = helpers()
        flag = "--video-colors"
        args = GATES["BASE"] + [GATES["VIDEO"], flag]
        for missing in args[:-1]:
            gates.reject([arg for arg in args if arg != missing])
        for other in ("--video-negotiation", "--video-software", "--async-video", "--vt-fixture",
                      "--extra-arg=tb-vf=1", "--extra-arg=vt-direct=2", "--av-probe", "--swdecode-probe",
                      "--perf-probe", "--draw-probe", "--frame-probe", "--app-probe", "--cv-probe"):
            gates.reject([*args, other])
        kwargs, report, options = gates.simulate(flag)
        self.assertEqual(kwargs, {"colors": True})
        self.assertEqual(report["variants"], gates.simulate("--video-negotiation")[1]["variants"])
        self.assertTrue(all(r["ok"] for r in live(encode(control()), options)))
        for field in ("video_negotiation", "video_software", "async_video", "av_local", "frame_local"):
            with self.assertRaises(ValueError):
                gates.options(dict(report, **{field: True}))
        for wrong in (0, 1, "true", None):
            with self.assertRaises(ValueError):
                gates.options(dict(report, video_colors=wrong))
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, colors=wrong)
        for conflict in ("async_decode", "negotiation", "compare_software"):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, colors=True, **{conflict: True})

    def test_six_rows_only(self):
        rows = control()
        data = encode(rows)
        parsed = parse(data)
        self.assertEqual([r["height"] for r in parsed], [192]*4 + [720]*2)
        self.assertEqual([r["callbacks"] for r in parsed], [0] + [1]*5)
        summary = evaluate(parsed, AUX)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["colors"], rows)
        self.assertEqual(set(summary["required_minimum"].values()), {2})
        for change in (dict(seconds=90), dict(video_colors=False), dict(muted_adsp=False),
                       dict(frame=True), dict(video_negotiation=True), dict(video_colors=1)):
            with self.assertRaises(ValueError):
                live(data, dict(OPTIONS, **change))
        for bad in (data[:-1], data.rjust(4097), encode(rows[1:]), encode(rows[::-1]),
                    data.replace(b'"stage":0', b'"stage":0,"stage":0', 1), encode(rows+rows[:1])):
            with self.assertRaises(ValueError):
                parse(bad)
        for i in range(6):
            for name in rows[i]:
                bad = copy.deepcopy(rows)
                del bad[i][name]
                with self.assertRaises(ValueError):
                    parse(encode(bad))
                for key in ("output", "pixels", "host"):
                    bad = copy.deepcopy(rows)
                    bad[i][key][0] = True
                    with self.assertRaises(ValueError):
                        parse(encode(bad))

    def test_callback_failure_stages_and_aux(self):
        changes = (
            (2, -1, None, [0]*6, [0]*6),
            (3, -2, None, [0]*6, [0]*6),
            (4, 0, None, [0]*6, [0]*6),
            (5, -3, None, [0]*6, [0]*6),
            (6, -4, [-4, 0], [0]*6, [0]*6),
            (6, 0, [0, 2], [0]*6, [0]*6),
            (7, 0, [0, 0], [0]*6, [0]*6),
            (7, 0, [0, 0], [2, 0, 0, 7, 1, BGRA], LAYOUT),
            (8, -12911, [0, 0], [1, -12911, 0, 7, 0, 0], [0]*6),
            (8, 0, [0, 0], [1, 0, 2, 7, 0, 0], [0]*6),
            (9, 0, [0, 0], [1, 0, 0, 7, 0, 0], [0]*6),
            (9, 0, [0, 0], [1, 0, 0, 5, 1, 0], [0]*6),
            (10, 0, [0, 0], [1, 0, 0, 7, 1, NV12], [0]*6),
            (10, 0, [0, 0], [1, 0, 0, 7, 1, BGRA], [0]*6),
            (11, -8, [0, 0], [1, 0, 0, 7, 1, BGRA], [0,-8,0,0,0,0]),
            (12, -9, [0, 0], [1, 0, 0, 7, 1, BGRA], [0,0,-9,0,0,0]),
            (13, 0, [0, 0], [1, 0, 0, 7, 1, BGRA], [1,0,0,48,20,6]))
        for stage, status, submit, output, pixels in changes:
            rows = control()
            r = rows[4]
            r.update(stage=stage, status=status, submit=submit, output=output, pixels=pixels)
            if submit is None:
                r.update(hardware=None, hw_status=None)
            summary = evaluate(parse(encode(rows)), AUX)
            self.assertFalse(summary["ok"])
            self.assertEqual(summary["failed_clips"], ["auto-bgra/264"])
            r.update(stage=0)
            with self.assertRaises(ValueError):
                parse(encode(rows))
        both = control()
        both[1].update(hw_status=0, hardware=True)
        result = evaluate(parse(encode(both)), dict(AUX, decodePayload=1))
        self.assertEqual(result["auxiliary_issues"], ["decodePayload"])
        self.assertEqual(result["required_minimum"]["vtSessions"], 2)

    def test_strict_fields_and_sticky_stop(self):
        for i in range(6):
            rows = control()
            for r in rows[i:]:
                r.update(skip="thermal", stage=16, hardware=None, hw_status=None, output=[0]*6,
                         submit=None, pixels=[0]*6)
            self.assertFalse(evaluate(parse(encode(rows)), AUX)["ok"])
            if i != 5:
                rows[-1] = control()[-1]
                with self.assertRaises(ValueError):
                    parse(encode(rows))
        for change in (dict(output=[1,0,4,7,0,BGRA]), dict(pixels=[1,0,1,48,1,1]), dict(pixels=[1,0,0,48,1,2]),
                       dict(pixels=[1,0,0,47,1,1]), dict(hardware=True), dict(hw_status=None), dict(us=999),
                       dict(us=6000000), dict(host=[0]*7), dict(skip="success"), dict(submit=[0,True])):
            rows = control()
            rows[2].update(**change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(encode(rows))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "Requires Apple SDKs")
    def test_mac_replay_and_device_build_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            mac, ios = Path(tmp)/"host", Path(tmp)/"device"
            BUILD["build_executable"](mac, host=True, colors=True)
            BUILD["build_executable"](ios, colors=True)
            self.assertNotIn(b"--host-colors", ios.read_bytes())
            sample = subprocess.run([mac, "--host-colors"], env=ENV, timeout=13, capture_output=True)
            self.assertEqual(sample.returncode, 0, (sample.stderr, sample.stdout))
            with self.assertRaises(ValueError):
                parse(sample.stdout)
            rows = [json.loads(line) for line in sample.stdout.splitlines()]
            self.assertEqual(len(rows), 6)
            for r in rows:
                self.assertEqual((r["platform"], r["t"], r["pixels"][3]), ("macos", 0, 48))
                self.assertLessEqual(min(r["pixels"][4:]), 5)
                r.update(platform="ipados", t=45)
            self.assertTrue(all(r["ok"] for r in live(encode(rows), OPTIONS)))


    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "Requires Apple SDKs")
    def test_gate_stops_and_no_late_submissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            binary = folder / "gate"
            hd = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-hd.py"))
            (folder / "Tb321fuVideoClips.h").write_text(hd["header"](json.loads(hd["CLIPS"].read_bytes())))
            cmd = ["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                   "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                   "-I", folder, "-I", TOOL, "-I", ROOT / "patches/video",
                   HERE / "test-ipados27-video-colors26.c", "-o", binary]
            for framework in ("CoreFoundation", "CoreVideo", "CoreMedia", "VideoToolbox", "CoreGraphics", "ImageIO"):
                cmd.extend(["-framework", framework])
            subprocess.run(cmd, env=ENV, check=True, timeout=60)
            output = subprocess.check_output([binary], env=ENV, timeout=45).splitlines()
            self.assertEqual(len(output), 69 * 6)
            for i in range(69):
                rows = [json.loads(line) for line in output[i*6:i*6+6]]
                self.assertTrue(all(r["platform"] == "macos" and r["t"] == 45 for r in rows))
                # Synthetic stamp for receiver validation only. No device results are persisted.
                results = live(encode([dict(r, platform="ipados") for r in rows]), OPTIONS)
                stop = next((j for j, r in enumerate(results) if r["skip"]), 6)
                self.assertEqual(stop == 6, i % 23 == 22)
                for j in range(stop, 6):
                    self.assertFalse(results[j]["ok"])
                    self.assertEqual(results[j]["skip"], ("snapshot", "thermal", "deadline")[i // 23])
                    if j > stop:
                        self.assertIsNone(results[j]["submit"])
                        self.assertEqual(results[j]["stage"], 16)


if __name__ == "__main__":
    unittest.main()
