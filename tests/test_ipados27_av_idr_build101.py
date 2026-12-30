# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build and path boundaries of the single-sample HEVC check."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/tb321fu-av27"
BUILD = runpy.run_path(str(TOOL / "build.py"))
PROTOCOL = runpy.run_path(str(TOOL / "protocol.py"))
INPUT = runpy.run_path(str(ROOT / "scripts/tb321fu_ipados27_gate2.py"))
OPTIONS = dict(local=True, hd=True, hd_hevc=True, idr=True)


class IDRBuild(unittest.TestCase):
    def test_explicit_fixed_input_and_one_mode(self):
        for delta in (dict(idr=0), dict(idr=1), dict(idr=None), dict(hd_hevc=False),
                      dict(local=False), dict(local=1), dict(hd=False), dict(sequence=True),
                      dict(delivery=True), dict(delivery=0), dict(delivery=None)):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTIONS | delta))

    def test_cli_incompatible_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "unused"
            for args in ([], ["--hd"], ["--hd-hevc"], ["--hd", "--hd-hevc", "--delivery"],
                         ["--hd", "--hd-hevc", "--sequence"]):
                p = subprocess.run([sys.executable, "-B", TOOL / "build.py", "--output", out,
                                    "--idr", *args], timeout=10, capture_output=True)
                self.assertEqual(p.returncode, 2)
                self.assertFalse(out.exists())

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple SDKs")
    def test_only_the_required_ios_media_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = BUILD["build"](tmp, **OPTIONS)
            imports = subprocess.check_output(["xcrun", "nm", "-uj", exe], text=True).splitlines()
            decode = {k for k in imports if k.startswith("_VTDecompressionSession")}
            self.assertEqual(decode, {"_VTDecompressionSessionCreate",
                                      "_VTDecompressionSessionDecodeFrameWithOutputHandler",
                                      "_VTDecompressionSessionInvalidate"})
            self.assertIn("_VTSessionCopyProperty", imports)
            self.assertIn("_kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder", imports)
            self.assertIn("_OBJC_CLASS_$_AVAssetReaderTrackOutput", imports)
            self.assertEqual([name for name in imports if any(k in name for k in (
                "IOSurface", "AVSampleBufferDisplayLayer", "AVPlayer", "AVCapture", "AVAudio",
                "AudioUnit", "AudioQueue", "CVPixelBufferCreate", "VideoEncoder", "NSURLSession",
                "UIApplication", "_MTL", "_connect", "_sendto"))], [])
            body = exe.read_bytes()
            for field in ("reader_us", "vt_us", "pixel_status", "hardware_status", "/usr/libexec",
                          INPUT["HD_HEVC_NAME"], INPUT["HD_HEVC_SHA"]):
                self.assertIn(field.encode() + b"\0", body)
            for field in ("marker_info", "luma_verified", "kern.tb321fu.vtdelivery27", "delivery"):
                self.assertNotIn(field.encode() + b"\0", body)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple SDKs")
    def test_no_fallback_to_working_directory_or_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            exe = BUILD["build_executable"](cwd / "bin" / BUILD["NAME"], host=True, **OPTIONS)
            name = INPUT["HD_HEVC_NAME"]
            movie = (TOOL.parent / "tb321fu-swdecode27/hd" / name).read_bytes()
            original, expected = cwd / name, exe.parent / name
            original.write_bytes(movie)

            def rejected(stage):
                p = subprocess.run([exe, "--host-test"], cwd=cwd, capture_output=True, timeout=12)
                self.assertEqual(p.returncode, 1)
                self.assertLess(len(p.stdout), 4096)
                self.assertEqual(p.stdout.count(b"\n"), 1)
                with self.assertRaises(ValueError):
                    PROTOCOL["parse_av"](p.stdout)
                data = json.loads(p.stdout)
                self.assertEqual([data[k] for k in ("platform", "version", "t", "cpu_mc", "status")],
                                 ["macos", 11, 0, 0, "reader"])
                self.assertIs(data["ok"], False)
                row, = data["results"]
                self.assertEqual(PROTOCOL["_check_idr"](row), "reader")
                self.assertEqual(row["reader"]["status"], stage)
                self.assertEqual(row["reader"]["file_bytes"], 0)
                self.assertIsNone(row["vt"])
                self.assertEqual(row["vt_us"], 0)

            rejected("local_file")
            expected.symlink_to(original)
            rejected("local_file")
            expected.unlink()
            for raw in (movie[:-1], movie + b"X"):
                expected.write_bytes(raw)
                rejected("local_file")
            expected.write_bytes(movie[:-1] + bytes([movie[-1] ^ 1]))
            rejected("sha256")
            self.assertEqual(original.read_bytes(), movie)


if __name__ == "__main__":
    unittest.main()
