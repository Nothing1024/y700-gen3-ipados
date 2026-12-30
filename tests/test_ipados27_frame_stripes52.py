# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pin 3 x 240 to v28 only, including the recorded image and partial streams."""
from pathlib import Path
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

UPLOAD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_upload49.py")))
BUILD, PRIOR = UPLOAD["BUILD"], UPLOAD["PRIOR"]
FLAGS = dict(UPLOAD["FLAGS"], three_stripes=True)


class ThreeStripes(unittest.TestCase):
    def test_build_requires_shared_input(self):
        for key in UPLOAD["FLAGS"]:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(FLAGS | {key: False}))
        for bad in (None, 0, 1, "yes"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(FLAGS | {"three_stripes": bad}))
        bad = subprocess.run([sys.executable, "-B", PRIOR["TOOL"] / "build.py", "--host", "--three-stripes",
                              "--output", "unused"], capture_output=True, timeout=8)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--three-stripes requires --linear-upload", bad.stderr)

    def test_packer_config_and_frame_version(self):
        helper = UPLOAD["BASE"]["pack"]
        motion = helper["FrameMotion"]()
        motion.setUpClass()
        base = motion.base
        prior = [*helper["V21"], "--frame-rows180", "--frame-lead", "--frame-reader-wake",
                 "--frame-reorder", "--frame-linear-target", "--frame-linear-upload"]
        current = [*prior, "--frame-three-stripes"]
        clips = BUILD["fixtures"](motion=True, reorder=True)
        with patch.dict(motion.simulate.__globals__, V21=prior):
            old, before, opts = motion.simulate(clips=clips)
        with patch.dict(motion.simulate.__globals__, V21=current):
            new, after, now = motion.simulate(clips=clips)
        self.assertEqual(new, dict(old, three_stripes=True))
        self.assertEqual(now, dict(opts, frame_three_stripes=True))
        self.assertEqual(before["variants"], after["variants"])
        self.assertEqual(before["addon_files"], after["addon_files"])
        self.assertNotIn("frame_three_stripes", before)
        self.assertIs(after["frame_three_stripes"], True)
        for selected, version in ((opts, 27), (now, 28)):
            for candidate in (26, 27, 28, 29):
                check = base.live.check_probe_mode
                if candidate == version:
                    check("frame", dict(t=45, version=candidate), selected)
                else:
                    with self.assertRaises(ValueError):
                        check("frame", dict(t=45, version=candidate), selected)
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_three_stripes=bad))
            with self.assertRaises(ValueError):
                base.pack["stage_live_tools"]([], None, video=False, frame_three_stripes=bad)
        with self.assertRaises(ValueError):
            base.pack["stage_live_tools"]([], None, video=False, frame_three_stripes=True)
        for flag in prior:
            with self.subTest(missing=flag), self.assertRaises(ValueError):
                base.options(dict(after, **{flag[2:].replace("-", "_"): False}))
        harness = helper["LOCAL"]["HARNESS"]
        full = harness["BASE"] + harness["SINGLE"] + current
        for flag in full[:-1]:
            with self.subTest(missing=flag):
                base.reject([arg for arg in full if arg != flag])

    @unittest.skipUnless(PRIOR["MAC"] and (PRIOR["LAB"] / "receipt.json").exists(), "Verified host required")
    def test_720p_pixels_and_stream_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, raw in BUILD["fixtures"](motion=True, reorder=True).items():
                (work / name).write_bytes(raw)
            exe = BUILD["build_executable"](work / "app", host=True, **FLAGS)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            proc = subprocess.run([exe, "--host-test"], capture_output=True, env=env, timeout=12)
        self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout[-280:]))
        self.assertLessEqual(len(proc.stdout), 4096)
        parse = PRIOR["WIRE"]["_parse_stream"]
        result = parse(proc.stdout, host=True)
        self.assertEqual((result["version"], result["stripes"], result["ok"]), (28, 3, True))
        for row in result["clips"]:
            self.assertEqual((row["drawn"], row["commands"], row["checked"]), (30, 90, 110592000))
            self.assertEqual(row["source_crc32"], row["output_crc32"])
            self.assertEqual((row["submitted"], row["b_frames"], row["eof"]), (31, 14, True))
        lines = proc.stdout.splitlines(keepends=True)
        prefix = b"".join(lines[:-1])
        short = parse(prefix, host=True)
        self.assertEqual((short["ok"], short["status"], short["version"]), (False, "interrupted", 28))
        for key, bad in (("stripes", 4), ("stripes", 2), ("stripes", True), ("stage", "blit"),
                         ("version", 27), ("version", 29)):
            obj = json.loads(lines[-1])
            obj[key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                parse(prefix + json.dumps(obj, separators=(",", ":")).encode() + b"\n", host=True)
        for clip in (0, 1):
            for bad in (89, 91, 120):
                obj = json.loads(lines[-1])
                obj["clips"][clip]["commands"] = bad
                with self.subTest(clip=clip, commands=bad), self.assertRaises(ValueError):
                    parse(prefix + json.dumps(obj, separators=(",", ":")).encode() + b"\n", host=True)
        stale = proc.stdout.replace(b'"v":28', b'"v":27').replace(b'"version":28', b'"version":27')
        with self.assertRaises(ValueError):
            parse(stale, host=True)
        with self.assertRaises(ValueError):
            parse(proc.stdout.replace(b'"v":28', b'"v":27', 1), host=True)
        with self.assertRaises(ValueError):
            parse(proc.stdout, host=False)


if __name__ == "__main__":
    unittest.main()
