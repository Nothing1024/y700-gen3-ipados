# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A single timed 720p packet, with explicit draining and optional asynchronous submission."""
from pathlib import Path
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

FIX = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_surface_native185.py")))
AV, CHECK, BUILD, SDK = [FIX[k] for k in ("AV", "CHECK", "BUILD", "SDK")]
BASE = dict(FIX["OPTIONS"], surface185=True)
DEFS = [*FIX["FIX"]["DEFS"], "-DTB_AV_SURFACE185=1"]
WAIT = "-DTB_AV_WAIT215=1"
ASYNC = "-DTB_AV_ASYNC215=1"


class WaitWorker(unittest.TestCase):
    def test_options_are_explicit_and_strict(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda p, **kw: kw):
            options = build("unused", **BASE)
            self.assertNotIn("async215", options)
            self.assertNotIn("wait215", options)
            self.assertEqual(build("unused", **BASE, wait215=True), dict(options, wait215=True))
            self.assertEqual(build("unused", **BASE, wait215=True, async215=True),
                             dict(options, wait215=True, async215=True))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "absent"
            for api in ("build", "build_executable"):
                for key in (*BASE, "wait215", "async215"):
                    values = [1, 0, None, "true", {}, []]
                    if key != "async215":
                        values.append(False)
                    for value in values:
                        opts = dict(BASE, wait215=True, async215=True) | {key: value}
                        with self.subTest(api=api, key=key, value=value), self.assertRaises(ValueError):
                            BUILD[api](out, **opts)
            for option, required in [("--wait215", "--surface185"), ("--async215", "--wait215")]:
                p = subprocess.run([sys.executable, "-B", AV / "build.py", "--host", "--output", out, option],
                                   capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 2)
                self.assertIn(f"{option} requires {required}".encode(), p.stderr)
            self.assertFalse(out.exists())

    @SDK
    def test_requires_surface_and_wait(self):
        for source in (CHECK / "HD97VT.m", AV / "TbAvHD89.m"):
            for options in ([WAIT, "-UTB_AV_SURFACE185"], [ASYNC], ["-DTB_AV_WAIT215=0"],
                            [WAIT, "-DTB_AV_ASYNC215=0"], [WAIT, ASYNC, "-UTB_AV_IDR101"]):
                with self.subTest(source=source.name, options=options):
                    cmd = ["xcrun", "--sdk", "macosx", "clang", "-fblocks", "-fobjc-arc", *DEFS,
                           *options, "-fsyntax-only", source]
                    p = subprocess.run(cmd, capture_output=True, timeout=30)
                    self.assertNotEqual(p.returncode, 0)
                    if "-UTB_AV_IDR101" in options and source.name == "TbAvHD89.m":
                        self.assertIn(b"Handoff counters require TB_AV_IDR101=1", p.stderr)
                    else:
                        self.assertIn(b"requires", p.stderr)

    @SDK
    def test_ipados_link_same_entry_and_first_packet(self):
        with tempfile.TemporaryDirectory() as temp:
            links = [s for f in ("Foundation", "AVFoundation", "CoreMedia", "CoreVideo",
                                 "CoreGraphics", "VideoToolbox") for s in ("-framework", f)]
            files = [AV / "TbAvHD89.m", *(CHECK / ("HD97" + s + ".m") for s in ("Reader", "VT", "Pixel"))]
            prior = None
            for version, defs in [(16, []), (17, [WAIT]), (18, [WAIT, ASYNC])]:
                out = Path(temp) / f"v{version}"
                cmd = ["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                       *DEFS, *defs, "-fobjc-arc", "-fblocks", "-O2", "-Wall", "-Wextra", "-Werror",
                       *files, *links, "-lz", "-Wl,-no_adhoc_codesign", "-o", out]
                subprocess.run(cmd, timeout=50, check=True)
                blob = out.read_bytes()
                symbols = set(subprocess.check_output(["xcrun", "nm", "-uj", out], timeout=12).splitlines())
                for token, threshold in [(FIX["TOKEN"], 16), (b"TB321FU_AV_WAIT_215", 17),
                                         (b"TB321FU_AV_ASYNC_215", 18), (b"callbacks_at_return", 17),
                                         (b"async_requested", 17)]:
                    self.assertEqual(blob.count(token + b"\0"), int(version >= threshold), token)
                self.assertIn(FIX["FIX"]["DIGEST"].encode() + b"\0", blob)
                self.assertIn(FIX["FIX"]["NAME"].encode() + b"\0", blob)
                self.assertIn(b"_VTDecompressionSessionDecodeFrameWithOutputHandler", symbols)
                wait = b"_VTDecompressionSessionWaitForAsynchronousFrames"
                self.assertEqual(wait in symbols, version >= 17)
                self.assertFalse({b"_VTDecompressionSessionDecodeFrame", b"_VTDecompressionSessionFinishDelayedFrames",
                                  b"_AVAudioSession", b"_UIApplicationMain"} & symbols)
                media = {s for s in symbols if s.startswith((b"_VT", b"_kVT", b"_CV", b"_kCV", b"_CM", b"_kCM"))}
                if prior is None:
                    prior = media
                else:
                    self.assertEqual(media, prior | {wait})

    @SDK
    def test_mac_early_stop_has_correct_version(self):
        with tempfile.TemporaryDirectory() as temp:
            for version in (17, 18):
                out = Path(temp) / str(version)
                BUILD["build_executable"](out, host=True, **BASE, wait215=True, async215=version == 18)
                p = subprocess.run([out, "--host-test"], cwd=temp, capture_output=True, timeout=12)
                self.assertEqual(p.returncode, 1)
                row = json.loads(p.stdout)
                self.assertEqual((row["platform"], row["version"], row["status"], row["ok"]),
                                 ("macos", version, "reader", False))
                self.assertIsNone(row["results"][0]["vt"])


if __name__ == "__main__":
    unittest.main()
