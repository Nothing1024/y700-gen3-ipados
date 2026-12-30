# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v29 reader detail is additive. Keep the original clock and the three-stripe checks."""
from pathlib import Path
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_stripes52.py")))
BUILD, PRIOR = OLD["BUILD"], OLD["PRIOR"]
FLAGS = dict(OLD["FLAGS"], asset_parts=True)


class AssetTiming(unittest.TestCase):
    def test_build_options(self):
        for key in OLD["FLAGS"]:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(FLAGS | {key: False}))
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, host=True, **(FLAGS | {"asset_parts": bad}))
        bad = subprocess.run([sys.executable, "-B", PRIOR["TOOL"] / "build.py", "--host", "--asset-parts",
                              "--output", "unused"], capture_output=True, timeout=8)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--asset-parts requires --three-stripes", bad.stderr)

    def test_image_and_flags(self):
        helper = OLD["UPLOAD"]["BASE"]["pack"]
        motion = helper["FrameMotion"]()
        motion.setUpClass()
        base = motion.base
        prev = [*helper["V21"], "--frame-rows180", "--frame-lead", "--frame-reader-wake",
                "--frame-reorder", "--frame-linear-target", "--frame-linear-upload", "--frame-three-stripes"]
        current = prev + ["--frame-asset-parts"]
        clips = BUILD["fixtures"](motion=True, reorder=True)
        with patch.dict(motion.simulate.__globals__, V21=prev):
            old, before, opts = motion.simulate(clips=clips)
        with patch.dict(motion.simulate.__globals__, V21=current):
            new, after, now = motion.simulate(clips=clips)
        self.assertEqual(new, dict(old, asset_parts=True))
        self.assertEqual(now, dict(opts, frame_asset_parts=True))
        self.assertEqual(before["variants"], after["variants"])
        self.assertEqual(before["addon_files"], after["addon_files"])
        self.assertNotIn("frame_asset_parts", before)
        self.assertIs(after["frame_asset_parts"], True)
        for selected, version in ((opts, 28), (now, 29)):
            for candidate in (27, 28, 29, 30):
                check = base.live.check_probe_mode
                if candidate == version:
                    check("frame", dict(t=45, version=candidate), selected)
                else:
                    with self.assertRaises(ValueError):
                        check("frame", dict(t=45, version=candidate), selected)
        for bad in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_asset_parts=bad))
            with self.assertRaises(ValueError):
                base.pack["stage_live_tools"]([], None, video=False, frame_asset_parts=bad)
        with self.assertRaises(ValueError):
            base.pack["stage_live_tools"]([], None, video=False, frame_asset_parts=True)
        for arg in prev:
            with self.assertRaises(ValueError):
                base.options(dict(after, **{arg[2:].replace("-", "_"): False}))
        harness = helper["LOCAL"]["HARNESS"]
        full = harness["BASE"] + harness["SINGLE"] + current
        for flag in full[:-1]:
            with self.subTest(missing=flag):
                base.reject([arg for arg in full if arg != flag])

    @unittest.skipUnless(PRIOR["MAC"] and (PRIOR["LAB"] / "receipt.json").exists(), "Verified host required")
    def test_subintervals_and_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, raw in BUILD["fixtures"](motion=True, reorder=True).items():
                (work / name).write_bytes(raw)
            exe = BUILD["build_executable"](work/"app", host=True, **FLAGS)
            env = {k:v for k,v in os.environ.items() if k!="SDKROOT"}
            run = subprocess.run([exe, "--host-test"], capture_output=True, env=env, timeout=12)
        self.assertEqual(run.returncode,0,(run.stderr,run.stdout[-280:]))
        self.assertLessEqual(len(run.stdout),4096)
        parse = PRIOR["WIRE"]["_parse_stream"]
        result = parse(run.stdout, host=True)
        self.assertEqual((result["version"],result["stripes"],result["ok"]),(29,3,True))
        for clip, times, parts in zip(result["clips"], result["reader_us"], result["asset_us"], strict=True):
            self.assertEqual((clip["drawn"],clip["commands"],clip["checked"]),(30,90,110592000))
            self.assertEqual((clip["b_frames"],clip["eof"]),(14,True))
            self.assertEqual(clip["source_crc32"],clip["output_crc32"])
            self.assertEqual(len(parts),6)
            self.assertEqual([sum(parts[:3]),sum(parts[3:])],times[2:4])
        lines=run.stdout.splitlines(keepends=True)
        prefix=b"".join(lines[:-1])
        self.assertEqual(parse(prefix,host=True)["status"],"interrupted")

        def reject(candidate):
            raw=prefix+json.dumps(candidate,separators=(",",":")).encode()+b"\n"
            self.assertLessEqual(len(raw),4096)
            with self.assertRaises(ValueError):
                parse(raw,host=True)

        for clip in (0,1):
            for i in range(6):
                for v in (True,0.0,-1,result["asset_us"][clip][i]+1):
                    bad=json.loads(lines[-1])
                    bad["asset_us"][clip][i]=v
                    reject(bad)
            for badrow in (None, "0", [], [0]*5,[0]*7,{}):
                bad=json.loads(lines[-1])
                bad["asset_us"][clip]=badrow
                reject(bad)
            # Keeping the full duration cannot hide movement across the two original spans.
            bad=json.loads(lines[-1])
            parts=bad["asset_us"][clip]
            i=max(range(3),key=parts.__getitem__)
            self.assertGreater(parts[i],0)
            parts[i]-=1
            parts[3]+=1
            reject(bad)
        for key,value in (("asset_us",None),("asset_us",[]),("stripes",4),("version",28),("stage","blit")):
            reject(json.loads(lines[-1])|{key:value})
        without=json.loads(lines[-1])
        del without["asset_us"]
        reject(without)
        with self.assertRaises(ValueError):
            parse(run.stdout.replace(b'"v":29',b'"v":28',1),host=True)
        with self.assertRaises(ValueError):
            parse(run.stdout,host=False)


if __name__=="__main__":
    unittest.main()

