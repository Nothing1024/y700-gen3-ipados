# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A first-picture marker may only accompany the full verified reader."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

V30 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_verified_read76.py")))
HELPER = V30["V29"]["OLD"]["UPLOAD"]["BASE"]["pack"]
V30_ARGS = [*HELPER["V21"], "--frame-rows180", "--frame-lead", "--frame-reader-wake",
            "--frame-reorder", "--frame-linear-target", "--frame-linear-upload",
            "--frame-three-stripes", "--frame-asset-parts", "--frame-verified-read"]
STEP = "--frame-first-step"


class FirstFrameWire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.motion = HELPER["FrameMotion"]()
        cls.motion.setUpClass()
        cls.base = cls.motion.base
        cls.clips = V30["BUILD"]["fixtures"](motion=True, reorder=True)

    def render(self, flags):
        with patch.dict(self.motion.simulate.__globals__, V21=flags):
            return self.motion.simulate(clips=self.clips)

    def test_unchanged_v30_and_exact_image_version(self):
        old, before, opts = self.render(V30_ARGS)
        new, after, now = self.render([*V30_ARGS, STEP])
        self.assertNotIn("frame_first_step", before)
        self.assertNotIn("first_step", old)
        self.assertEqual(new, dict(old, first_step=True))
        self.assertEqual(now, dict(opts, frame_first_step=True))
        self.assertEqual(before["variants"], after["variants"])
        self.assertEqual(before["addon_files"], after["addon_files"])
        self.assertIs(after["frame_first_step"], True)
        check = self.base.live.check_probe_mode
        for selected, required in ((opts, 30), (now, 31)):
            for version in (29, 30, 31, 32):
                with self.subTest(selected=required, version=version):
                    progress = dict(t=45, version=version)
                    if version == required:
                        check("frame", progress, selected)
                    else:
                        with self.assertRaises(ValueError):
                            check("frame", progress, selected)

    def test_bad_types_and_incomplete_paths(self):
        _, report, _ = self.render([*V30_ARGS, STEP])
        stage = self.base.pack["stage_live_tools"]
        for bad in (None, 0, 1, "yes"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    self.base.options(dict(report, frame_first_step=bad))
                with self.assertRaises(ValueError):
                    stage([], None, video=False, frame_first_step=bad)
        with self.assertRaises(ValueError):
            stage([], None, video=False, frame_first_step=True)
        harness = HELPER["LOCAL"]["HARNESS"]
        args = harness["BASE"] + harness["SINGLE"] + V30_ARGS + [STEP]
        for missing in V30_ARGS:
            with self.subTest(missing=missing):
                with self.assertRaises(ValueError):
                    self.base.options(dict(report, **{missing[2:].replace("-", "_"): False}))
                self.base.reject([arg for arg in args if arg != missing])

    @unittest.skipUnless(V30["PRIOR"]["MAC"] and (V30["PRIOR"]["LAB"] / "receipt.json").exists(),
                         "Verified host required")
    def test_metal_and_both_tracks_with_steps(self):
        from tempfile import TemporaryDirectory
        import json
        import os
        import subprocess

        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            for name, contents in self.clips.items():
                (dest / name).write_bytes(contents)
            executable = V30["BUILD"]["build_executable"](dest / "client", host=True,
                                                          **V30["OPTIONS"], first_step=True)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            trial = subprocess.run([executable, "--host-test"], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=12, env=env)
            self.assertEqual(trial.returncode, 0, (trial.stderr, trial.stdout[-260:]))
            self.assertLessEqual(len(trial.stdout), 4096)
            rows = [json.loads(line) for line in trial.stdout.splitlines()]
            self.assertEqual(len(rows), 36)
            self.assertEqual([p["s"][0] for p in rows[3:-1]], list(range(3, 35)))
            self.assertEqual([p["v"] for p in rows[:-1]], [31] * 35)
            result = V30["PARSE"](trial.stdout, host=True)
            self.assertEqual((result["version"], result["ok"], result["stripes"]), (31, True, 3))
            for i, clip in enumerate(result["clips"]):
                self.assertEqual((clip["b_frames"], clip["eof"], clip["commands"]), (14, True, 90))
                self.assertEqual((clip["drawn"], clip["checked"]), (30, 110592000))
                self.assertEqual(clip["source_crc32"], clip["output_crc32"])
                self.assertGreater(result["audit_us"][i], 0)
                self.assertEqual(sum(result["reader_us"][i]), result["audit_us"][i])
            for slot in range(10, 15):
                with self.subTest(omitted=slot), self.assertRaises(ValueError):
                    V30["PARSE"](V30["lines"](rows[:slot] + rows[slot+1:]), host=True)


if __name__ == "__main__":
    unittest.main()
