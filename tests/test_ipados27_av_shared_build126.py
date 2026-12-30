# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the diagnostic variant and confirm its single read-only observation."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

V12 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_handoff_build109.py")))
TOOL, BUILD, OPTIONS = (V12[k] for k in ("TOOL", "BUILD", "OPTIONS"))
SDK = sys.platform == "darwin" and shutil.which("xcrun")
PROPERTY = "_kVTDecompressionPropertyKey_PixelBufferPoolIsShared"


class SharedBuild(unittest.TestCase):
    def test_explicit_dependencies_only(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "unused"
            for opts in ([dict(shared=x) for x in (0, 1, [], None, "true")] +
                         [dict(shared=True, **{k: v}) for k in OPTIONS for v in (False, 1)] +
                         [dict(shared=True, delivery=True), dict(shared=True, sequence=True)]):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    BUILD["build"](target, **(OPTIONS | opts))
            for flags in ([], ["--hd", "--hd-hevc", "--idr"], ["--handoff", "--hd", "--hd-hevc"]):
                p = subprocess.run([sys.executable, "-B", TOOL / "build.py", "--output", target,
                                    "--shared", *flags], timeout=10, capture_output=True)
                self.assertEqual(p.returncode, 2)
            self.assertFalse(target.exists())

    @unittest.skipUnless(SDK, "Apple SDK required")
    def test_only_new_video_import_is_public_property(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            uses = []
            for enabled in (False, True):
                exe = BUILD["build"](base / str(enabled), **OPTIONS, shared=enabled)
                raw = exe.read_bytes()
                self.assertIs(b"shared_status\0" in raw, enabled)
                self.assertIs(PROPERTY.encode() + b"\0" in raw, enabled)
                self.assertTrue(all(label in raw for label in V12["MARKS"]))
                imports = set(subprocess.check_output(["xcrun", "nm", "-uj", exe], text=True).splitlines())
                self.assertIn("_VTSessionCopyProperty", imports)
                self.assertNotIn("_VTSessionSetProperty", imports)
                self.assertNotIn("_CVPixelBufferPoolCreatePixelBuffer", imports)
                self.assertNotIn("_OBJC_CLASS_$_AVPlayer", imports)
                uses.append({n for n in imports if n.startswith(("_VT", "_kVT", "_CV", "_CM", "_OBJC_CLASS_$_AV"))})
            self.assertNotIn(PROPERTY, uses[0])
            self.assertEqual(uses[1], uses[0] | {PROPERTY})

    @unittest.skipUnless(SDK, "Apple SDK required")
    def test_host_missing_sample_cannot_synthesize_property(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            exe = BUILD["build_executable"](root / "bin" / BUILD["NAME"], host=True, shared=True, **OPTIONS)
            p = subprocess.run([exe, "--host-test"], cwd=root, capture_output=True, timeout=12)
            self.assertEqual(p.returncode, 1)
            self.assertLess(len(p.stdout), 4096)
            self.assertEqual(p.stdout.count(b"\n"), 1)
            self.assertNotIn(b"shared", p.stdout)
            row = json.loads(p.stdout)
            self.assertEqual([row[k] for k in ("platform", "version", "status", "ok")],
                             ["macos", 13, "reader", False])
            entry, = row["results"]
            self.assertEqual(entry["reader"]["status"], "local_file")
            self.assertIsNone(entry["vt"])
            self.assertEqual(entry["vt_us"], 0)
            self.assertEqual(entry["handoff"], [[None, None], [None, None]])
            with self.assertRaises(ValueError):
                runpy.run_path(str(TOOL / "protocol.py"))["parse_av"](p.stdout)


if __name__ == "__main__":
    unittest.main()
