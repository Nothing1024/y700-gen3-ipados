# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One restricted constructor, never a substitute for either track audit."""
from copy import deepcopy
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

API = runpy.run_path(str(Path(__file__).with_name("test_ipados27_first_frame_wire79.py")))
DATA = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_step79.py")))
V30, HELPER = API["V30"], API["HELPER"]
V31_ARGS = [*API["V30_ARGS"], API["STEP"]]
ASSET = "--frame-early-asset"
parse, wire = DATA["PARSE"], DATA["wire"]


def upgrade(rows):
    for row in rows[:-1]:
        row["v"] = 32
    rows[-1].update(version=32, early_asset_us=7510)
    return rows


class EarlyAsset(unittest.TestCase):
    def test_wire_and_bound(self):
        rows = upgrade(DATA["example"]())
        self.assertEqual(parse(wire(rows)), rows[-1])
        for count, name in enumerate(DATA["STEPS"], 1):
            result = parse(wire(rows[:count]))
            self.assertEqual((result["status"], result["ok"], result["stage"]), ("interrupted", False, name))
            self.assertNotIn("early_asset_us", result)
        for bad in (None, False, True, -1, 0, 1.0, 12001, 2**32):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(wire(rows[:-1] + [dict(rows[-1], early_asset_us=bad)]))
        for version in (31, 32):
            bad = DATA["example"]() if version == 31 else deepcopy(rows)
            if version == 31:
                bad[-1]["early_asset_us"] = 1
            else:
                del bad[-1]["early_asset_us"]
            with self.assertRaises(ValueError):
                parse(wire(bad))
        for name, stage, count in (("p0", "thermal", 0), ("p0", "send", 0), ("s0", "timeout", 1)):
            failed = upgrade(DATA["failed"](name, stage, count))
            self.assertEqual(parse(wire(failed)), failed[-1])
        # v31 test_decimal_bound uses the sum of the independent field maxima.
        self.assertLessEqual(1425 + 2587 + len(b',"early_asset_us":4294967295'), 4096)

    def test_failed_audit_before_and_after_change(self):
        for version in (31, 32):
            rows = DATA["example"]()
            if version == 32:
                upgrade(rows)
            r = rows[-1]
            r.update(ok=False, status="audit", pairs_us=[], audit_us=[10, 0],
                     reader_us=[[0]*8]*2, asset_us=[[0]*6]*2)
            prefix = rows[:DATA["STEPS"].index("av264")+1]
            self.assertEqual(parse(wire(prefix+[r])), r)
            with self.assertRaises(ValueError):
                parse(wire(prefix+[dict(r, ok=True, status="ok")]))

    def test_build_and_pack_require_first_steps(self):
        build = V30["BUILD"]
        for bad in (0, 1, None, "yes", True):
            with self.assertRaises(ValueError):
                build["build_executable"](None, early_asset=bad, first_step=bad is not True)
        for enabled in (False, True):
            with patch.dict(build["build"].__globals__, build_executable=lambda *a, **kw: kw):
                args = build["build"](".", verified_read=True, first_step=True, early_asset=enabled)
            self.assertIs(args.get("early_asset"), True if enabled else None)
        cli = subprocess.run([sys.executable, "-B", DATA["TOOL"] / "build.py", "--host", "--early-asset",
                              "--output", "unused"], capture_output=True, timeout=8)
        self.assertNotEqual(cli.returncode, 0)
        self.assertIn(b"--early-asset requires --first-step", cli.stderr)
        case = API["FirstFrameWire"]()
        case.setUpClass()
        old, before, opts = case.render(V31_ARGS)
        new, after, now = case.render([*V31_ARGS, ASSET])
        self.assertNotIn("frame_early_asset", before)
        self.assertNotIn("early_asset", old)
        self.assertEqual(new, dict(old, early_asset=True))
        self.assertEqual(now, dict(opts, frame_early_asset=True))
        self.assertEqual(before["variants"], after["variants"])
        self.assertEqual(before["addon_files"], after["addon_files"])
        self.assertIs(after["frame_early_asset"], True)
        check = case.base.live.check_probe_mode
        for selected, required in ((opts, 31), (now, 32)):
            for version in (30, 31, 32, 33):
                progress = dict(t=45, version=version)
                if version == required:
                    check("frame", progress, selected)
                else:
                    with self.assertRaises(ValueError):
                        check("frame", progress, selected)
        stage = case.base.pack["stage_live_tools"]
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                case.base.options(dict(after, frame_early_asset=bad))
            with self.assertRaises(ValueError):
                stage([], None, video=False, frame_early_asset=bad)
        with self.assertRaises(ValueError):
            stage([], None, video=False, frame_early_asset=True)
        harness = HELPER["LOCAL"]["HARNESS"]
        args = harness["BASE"] + harness["SINGLE"] + V31_ARGS + [ASSET]
        for missing in V31_ARGS:
            with self.subTest(missing=missing):
                with self.assertRaises(ValueError):
                    case.base.options(dict(after, **{missing[2:].replace("-", "_"): False}))
                case.base.reject([a for a in args if a != missing])

    @unittest.skipUnless(V30["PRIOR"]["MAC"] and (V30["PRIOR"]["LAB"] / "receipt.json").exists(),
                         "Verified host required")
    def test_metal_pixels_audits_and_corrupt_inputs(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            files = V30["BUILD"]["fixtures"](motion=True, reorder=True)
            for name, contents in files.items():
                (dest / name).write_bytes(contents)
            executable = V30["BUILD"]["build_executable"](dest / "client", host=True, **V30["OPTIONS"],
                                                          first_step=True, early_asset=True)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

            def invoke():
                return subprocess.run([executable, "--host-test"], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, timeout=12, env=env)
            trial = invoke()
            self.assertEqual(trial.returncode, 0, (trial.stderr, trial.stdout[-260:]))
            self.assertLessEqual(len(trial.stdout), 4096)
            rows = [json.loads(line) for line in trial.stdout.splitlines()]
            self.assertEqual([p["s"][0] for p in rows[3:-1]], list(range(3, 35)))
            self.assertEqual([p["v"] for p in rows[:-1]], [32] * 35)
            r = V30["PARSE"](trial.stdout, host=True)
            self.assertEqual((r["version"], r["ok"], r["stripes"]), (32, True, 3))
            self.assertTrue(0 < r["early_asset_us"] <= r["local"][0][4])
            for i, clip in enumerate(r["clips"]):
                self.assertEqual((clip["b_frames"], clip["eof"], clip["commands"]), (14, True, 90))
                self.assertEqual((clip["drawn"], clip["checked"]), (30, 110592000))
                self.assertEqual(clip["source_crc32"], clip["output_crc32"])
                self.assertGreater(r["audit_us"][i], 0)
                self.assertEqual(sum(r["reader_us"][i]), r["audit_us"][i])
            for name, raw in files.items():
                (dest / name).write_bytes(raw[:-1])
                invalid = invoke()
                self.assertNotEqual(invalid.returncode, 0)
                fail = V30["PARSE"](invalid.stdout, host=True)
                self.assertFalse(fail["ok"])
                self.assertEqual((fail["status"], fail["audit_us"]), ("decode", [0, 0]))
                self.assertEqual([c["frames"] for c in fail["clips"]], [0, 0])
                self.assertEqual(bool(fail["early_asset_us"]), len(raw) != 64164)
                (dest / name).write_bytes(raw)


if __name__ == "__main__":
    unittest.main()
