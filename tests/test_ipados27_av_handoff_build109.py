# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Fixed single IDR session, optional read-only handoff observation."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT/"tools/tb321fu-av27"
BUILD = runpy.run_path(str(TOOL/"build.py"))
OPTIONS = dict(local=True, hd=True, hd_hevc=True, idr=True, handoff=True)
MARKS = (b"handoff\0", b"counters\0", b"kern.tb321fu.vtdelivery27\0", b"kern.tb321fu.vtraster27\0")


class HandoffBuild(unittest.TestCase):
    def test_fixed_only(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)/"unused"
            for change in (dict(handoff=1), dict(handoff=0), dict(handoff=None), dict(handoff="true"),
                           dict(idr=1), dict(idr=False), dict(local=False), dict(sequence=True),
                           dict(hd=False), dict(hd_hevc=False), dict(delivery=True)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    BUILD["build"](target, **(OPTIONS | change))
            self.assertFalse(target.exists())

    def test_cli_requires_single_hevc_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/"unused"
            for args in ([], ["--hd"], ["--hd", "--hd-hevc"], ["--hd", "--hd-hevc", "--delivery"],
                         ["--hd", "--hd-hevc", "--idr", "--sequence"], ["--hd", "--idr"]):
                p = subprocess.run([sys.executable, "-B", TOOL/"build.py", "--output", exe,
                                    "--handoff", *args], timeout=10, capture_output=True)
                self.assertEqual(p.returncode, 2)
                self.assertFalse(exe.exists())

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "Apple SDK required")
    def test_binary_has_only_intended_new_telemetry(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            def extract(enabled):
                exe = BUILD["build"](base/str(enabled), **(OPTIONS | dict(handoff=enabled)))
                imports = set(subprocess.check_output(["xcrun", "nm", "-uj", exe], text=True).splitlines())
                raw = exe.read_bytes()
                for mark in MARKS:
                    self.assertEqual(mark in raw, enabled, mark)
                self.assertNotIn(b"marker_info\0", raw)
                self.assertIn(b"hardware_status\0", raw)
                self.assertEqual({i for i in imports if i.startswith("_VTDecompressionSession")}, {
                    "_VTDecompressionSessionCreate", "_VTDecompressionSessionInvalidate",
                    "_VTDecompressionSessionDecodeFrameWithOutputHandler"})
                self.assertIn("_sysctlbyname", imports)
                return imports
            plain = extract(False)
            observed = extract(True)
            for name in observed:
                self.assertFalse(any(term in name for term in (
                    "AVCapture", "AVPlayer", "AudioUnit", "AVAudio", "AudioQueue", "CVPixelBufferCreate",
                    "VideoEncoder", "NSURLSession", "UIApplication", "_MTL", "_connect", "_sendto",
                    "IOSurface", "AVSampleBufferDisplayLayer")), name)
            sensitive = ("_VT", "_CV", "_CM", "_OBJC_CLASS_$_AV")
            self.assertEqual({n for n in observed if n.startswith(sensitive)},
                             {n for n in plain if n.startswith(sensitive)})

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "Apple SDK required")
    def test_missing_local_input_never_observes(self):
        with tempfile.TemporaryDirectory() as folder:
            here = Path(folder)
            exe = BUILD["build_executable"](here/"bin"/BUILD["NAME"], host=True, **OPTIONS)
            status = subprocess.run([exe, "--host-test"], cwd=here, capture_output=True, timeout=12)
            self.assertEqual(status.returncode, 1)
            self.assertLess(len(status.stdout), 4096)
            self.assertEqual(status.stdout.count(b"\n"), 1)
            row = json.loads(status.stdout)
            self.assertEqual([row[k] for k in ("platform","version","status","ok")],
                             ["macos", 12, "reader", False])
            entry, = row["results"]
            self.assertEqual(entry["reader"]["status"], "local_file")
            self.assertIsNone(entry["vt"])
            self.assertEqual(entry["vt_us"], 0)
            self.assertEqual(entry["handoff"], [[None, None], [None, None]])
            with self.assertRaises(ValueError):
                runpy.run_path(str(TOOL/"protocol.py"))["parse_av"](status.stdout)


if __name__ == "__main__":
    unittest.main()

