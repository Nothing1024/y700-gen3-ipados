# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Same Main 720p file and synchronous VT API. No firmware, signer, window or device."""
from pathlib import Path
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

FIX = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_main720_native145.py")))
AV, CHECK, BUILD = [FIX[k] for k in ("AV", "CHECK", "BUILD")]
OPTIONS = dict(FIX["OPTIONS"], main720=True)
IMPORTS = {b"_CVPixelBufferGetIOSurface", b"_kCVPixelBufferIOSurfacePropertiesKey"}
TOKEN = b"TB321FU_AV_SURFACE_185"


SDK = unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires the Apple SDK")


class SurfaceWorker(unittest.TestCase):
    def test_disabled_and_invalid_inputs(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda p, **kw: kw):
            self.assertNotIn("surface185", build("tmp", **OPTIONS))
            self.assertIs(build("tmp", **OPTIONS, surface185=True)["surface185"], True)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "never"
            for method in ("build", "build_executable"):
                bad = [{"surface185": v} for v in (None, 0, 1, "yes", {}, [])]
                bad += [{k: v} for k in OPTIONS for v in (False, 1, None)]
                bad += [{"delivery": True}, {"sequence": True}]
                for delta in bad:
                    opts = dict(OPTIONS, surface185=True) | delta
                    with self.subTest(method=method, invalid=delta), self.assertRaises(ValueError):
                        BUILD[method](dest, **opts)
            self.assertFalse(dest.exists())
            p = subprocess.run([sys.executable, "-B", AV / "build.py", "--host", "--output", dest,
                                "--surface185"], capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"--surface185 requires --main720", p.stderr)
            self.assertFalse(dest.exists())

    @SDK
    def test_compiler_refuses_unbound_profile(self):
        for args in (["-UTB_AV_MAIN720145"], ["-UTB_AV_SHARED126"],
                     ["-UTB_AV_SURFACE185", "-DTB_AV_SURFACE185=0"],
                     ["-DCHECK27_DELIVERY_ACCESS168=15"], ["-DCHECK27_DELIVERY_MAIN720147=1"]):
            with self.subTest(args=args):
                cmd = ["xcrun", "--sdk", "macosx", "clang", "-fblocks", "-fobjc-arc",
                       *FIX["DEFS"], "-DTB_AV_SURFACE185=1", *args, "-fsyntax-only", CHECK / "HD97VT.m"]
                p = subprocess.run(cmd, capture_output=True, timeout=25)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b"requires", p.stderr)

    @SDK
    def test_unsigned_sdk_link_and_fixed_input(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            gates = runpy.run_path(str(Path(__file__).with_name("test_ipados27_hevc_gate145.py")))
            pair = gates["COMPARE"]["pair"]
            sdk = ["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0"]
            source = [AV / "TbAvHD89.m", *(CHECK / ("HD97" + s + ".m") for s in ("Reader", "VT", "Pixel"))]
            links = [arg for f in ("Foundation", "AVFoundation", "CoreMedia", "CoreVideo", "CoreGraphics",
                                    "VideoToolbox") for arg in ("-framework", f)]
            for enabled in (False, True):
                out = folder / ("surface" if enabled else "base")
                define = ["-DTB_AV_SURFACE185=1"] if enabled else []
                cmd = [*sdk, *FIX["DEFS"], *define, "-fobjc-arc", "-fblocks", "-O2", "-Wall", "-Wextra",
                       "-Werror", *source, *links, "-lz", "-Wl,-no_adhoc_codesign", "-o", out]
                subprocess.run(cmd, check=True, timeout=55)
                body = out.read_bytes()
                names = set(subprocess.check_output(["xcrun", "nm", "-uj", out], timeout=12).splitlines())
                self.assertEqual(pair.decoder_imports(body), names)
                for token in (TOKEN, b"surface_requested", b"has_surface"):
                    self.assertEqual(body.count(token + b"\0"), int(enabled))
                    self.assertIs(b"\0" + token + b"\0" in body, enabled)
                self.assertIn(FIX["DIGEST"].encode() + b"\0", body)
                self.assertIn(FIX["NAME"].encode() + b"\0", body)
                self.assertNotIn(b"tb321fu-av27-265-0be1a3eda669e1e8.mp4", body)
                self.assertIn(b"_VTDecompressionSessionDecodeFrameWithOutputHandler", names)
                self.assertFalse({b"_VTDecompressionSessionDecodeFrame", b"_UIApplicationMain",
                                  b"_VTDecompressionSessionWaitForAsynchronousFrames"} & names)
                if enabled:
                    self.assertEqual(names - baseline, IMPORTS)
                    self.assertFalse(baseline - names)
                else:
                    self.assertFalse(names & IMPORTS)
                    baseline = names

    @SDK
    def test_host_stops_at_bad_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "worker"
            BUILD["build_executable"](out, host=True, surface185=True, **OPTIONS)
            for payload, reason in ((None, "local_file"), (FIX["fixture"](), "sha256")):
                if payload is not None:
                    (out.parent / FIX["NAME"]).write_bytes(payload)
                job = subprocess.run([out, "--host-test"], capture_output=True, timeout=10)
                self.assertEqual(job.returncode, 1)
                row = json.loads(job.stdout)
                self.assertEqual((row["platform"], row["version"], row["status"], row["ok"]),
                                 ("macos", 16, "reader", False))
                one, = row["results"]
                self.assertEqual(one["reader"]["status"], reason)
                self.assertEqual(one["handoff"], [[None, None], [None, None]])
                self.assertIsNone(one["vt"])
                self.assertLess(len(job.stdout), 4096)


if __name__ == "__main__":
    unittest.main()
