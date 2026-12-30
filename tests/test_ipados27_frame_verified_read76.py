# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v30 uses real MP4 bytes first and requires full system track verification afterwards."""
from copy import deepcopy
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

V29 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_asset54.py")))
BUILD, PRIOR = V29["BUILD"], V29["PRIOR"]
OPTIONS = dict(V29["FLAGS"], verified_read=True)
PARSE = PRIOR["WIRE"]["_parse_stream"]


def lines(records):
    return b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in records)


class VerifiedFiles(unittest.TestCase):
    def test_requires_the_complete_original_configuration(self):
        for key in V29["FLAGS"]:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(OPTIONS | {key: False}))
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(OPTIONS | {"verified_read": bad}))
        bad = subprocess.run([sys.executable, "-B", PRIOR["TOOL"] / "build.py", "--host", "--verified-read",
                              "--output", "unused"], capture_output=True, timeout=8)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--verified-read requires --asset-parts", bad.stderr)

    def test_image_binding_for_all_flags_and_versions(self):
        helper = V29["OLD"]["UPLOAD"]["BASE"]["pack"]
        motion = helper["FrameMotion"]()
        motion.setUpClass()
        base = motion.base
        prev = [*helper["V21"], "--frame-rows180", "--frame-lead", "--frame-reader-wake",
                "--frame-reorder", "--frame-linear-target", "--frame-linear-upload", "--frame-three-stripes",
                "--frame-asset-parts"]
        current = prev + ["--frame-verified-read"]
        clips = BUILD["fixtures"](motion=True, reorder=True)
        with patch.dict(motion.simulate.__globals__, V21=prev):
            old, before, opts = motion.simulate(clips=clips)
        with patch.dict(motion.simulate.__globals__, V21=current):
            new, after, now = motion.simulate(clips=clips)
        self.assertEqual(new, dict(old, verified_read=True))
        self.assertEqual(now, dict(opts, frame_verified_read=True))
        self.assertEqual(before["variants"], after["variants"])
        self.assertEqual(before["addon_files"], after["addon_files"])
        self.assertNotIn("frame_verified_read", before)
        self.assertIs(after["frame_verified_read"], True)
        for selected, version in ((opts, 29), (now, 30)):
            for candidate in (28, 29, 30, 31):
                check = base.live.check_probe_mode
                if candidate == version:
                    check("frame", dict(t=45, version=candidate), selected)
                else:
                    with self.assertRaises(ValueError):
                        check("frame", dict(t=45, version=candidate), selected)
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_verified_read=bad))
            with self.assertRaises(ValueError):
                base.pack["stage_live_tools"]([], None, video=False, frame_verified_read=bad)
        with self.assertRaises(ValueError):
            base.pack["stage_live_tools"]([], None, video=False, frame_verified_read=True)
        for arg in prev:
            with self.assertRaises(ValueError):
                base.options(dict(after, **{arg[2:].replace("-", "_"): False}))
        harness = helper["LOCAL"]["HARNESS"]
        full = harness["BASE"] + harness["SINGLE"] + current
        for flag in full[:-1]:
            with self.subTest(missing=flag):
                base.reject([arg for arg in full if arg != flag])

    @unittest.skipUnless(PRIOR["MAC"] and (PRIOR["LAB"] / "receipt.json").exists(), "Verified host required")
    def test_pixels_and_audit_are_both_mandatory(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            files = BUILD["fixtures"](motion=True, reorder=True)
            for name, raw in files.items():
                (work / name).write_bytes(raw)
            exe = BUILD["build_executable"](work / "app", host=True, **OPTIONS)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

            def invoke():
                return subprocess.run([exe, "--host-test"], capture_output=True, env=env, timeout=12)

            run = invoke()
            self.assertEqual(run.returncode, 0, (run.stderr, run.stdout[-260:]))
            self.assertLessEqual(len(run.stdout), 4096)
            rows = [json.loads(line) for line in run.stdout.splitlines()]
            report = PARSE(run.stdout, host=True)
            self.assertEqual((report["version"], report["ok"], report["stripes"]), (30, True, 3))
            self.assertEqual([r["step"] for r in rows[-5:-1]], ["av264", "av265", "timers", "done"])
            for i, clip in enumerate(report["clips"]):
                self.assertEqual((clip["b_frames"], clip["eof"], clip["commands"]), (14, True, 90))
                self.assertEqual((clip["drawn"], clip["checked"]), (30, 110592000))
                self.assertEqual(clip["source_crc32"], clip["output_crc32"])
                parts = report["asset_us"][i]
                self.assertTrue(report["audit_us"][i] > 0)
                self.assertEqual(sum(report["reader_us"][i]), report["audit_us"][i])
                self.assertEqual([sum(parts[:3]), sum(parts[3:])], report["reader_us"][i][2:4])
                self.assertGreaterEqual(rows[i-4]["us"] - rows[i-5]["us"], report["audit_us"][i])

            # A damaged real file never falls back to the matching built-in reference.
            for name, raw in files.items():
                (work / name).write_bytes(raw[:-1])
                failed = invoke()
                self.assertNotEqual(failed.returncode, 0)
                fail = PARSE(failed.stdout, host=True)
                self.assertEqual(fail["status"], "decode")
                self.assertFalse(fail["ok"])
                self.assertEqual(fail["audit_us"], [0, 0])
                self.assertEqual([c["frames"] for c in fail["clips"]], [0, 0])
                (work / name).write_bytes(raw)

        def reject(items):
            wire = lines(items)
            self.assertLessEqual(len(wire), 4096)
            with self.assertRaises(ValueError):
                PARSE(wire, host=True)

        for count in range(1, len(rows)):
            unfinished = PARSE(lines(rows[:count]), host=True)
            self.assertEqual((unfinished["status"], unfinished["ok"]), ("interrupted", False))
        for bad in (None, {}, [], [0], [0, 0, 0], [False, 0], [0, -1], [1, 1.0], [1, 2**32]):
            reject(rows[:-1] + [dict(report, audit_us=bad)])
        for field in ("audit_us", "reader_us", "asset_us", "local"):
            partial = deepcopy(rows)
            del partial[-1][field]
            reject(partial)
        for idx in (0, 1):
            for key in ("audit_us", "reader_us", "asset_us"):
                partial = deepcopy(rows)
                if key == "audit_us":
                    partial[-1][key][idx] += 1
                else:
                    partial[-1][key][idx][0] += 1
                reject(partial)
            late = deepcopy(rows)
            late[idx - 5]["us"] = late[idx - 4]["us"] - report["audit_us"][idx] + 1
            reject(late)
            reject(rows[:idx-5] + rows[idx-4:])
            # Termination during a real reader audit must not turn 60 good frames
            # into a passing playback. The second audit cannot precede the first.
            failed = deepcopy(report)
            failed.update(status="audit", ok=False, pairs_us=[])
            for k in range(idx, 2):
                failed["reader_us"][k] = [0]*8
                failed["asset_us"][k] = [0]*6
                failed["audit_us"][k] = 10 if k == idx else 0
            prefix = rows[:idx-4]
            for status in ("audit", "timeout"):
                result = PARSE(lines(prefix + [dict(failed, status=status)]), host=True)
                self.assertEqual((result["ok"], result["status"]), (False, status))
            reject(prefix + [dict(failed, ok=True, status="ok")])
            reject(rows[:-1] + [dict(failed, ok=True, status="ok", pairs_us=report["pairs_us"])])
            reject(rows[:-1] + [failed])
            if idx == 0:
                unearned = deepcopy(failed)
                unearned["audit_us"][1] = 1
                reject(prefix + [unearned])
        reject(rows[:-1] + [dict(report, version=29)])
        reject(rows[:-1] + [dict(report, status="audit", ok=False)])
