# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise v17 and fault cases on an isolated Mac rendering copy. No tablet I/O."""
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


BASE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame720_build26.py")))
TOOL, BUILD, SDK, ENV, WIRE = (BASE[k] for k in ("TOOL", "BUILD", "APPLE", "ENV", "WIRE"))
CACHE = BUILD["DECODER"]["LAB"]
FLAGS = dict(BASE["FLAGS"], stripes=True, single=True, yuv_gpu=True, nv12_prefetch=True)


class NV12Prefetch(unittest.TestCase):
    def test_requires_gpu_and_strict_bool(self):
        for k in FLAGS.keys() - {"nv12_prefetch"}:
            with self.subTest(k=k), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(FLAGS | {k: False}))
        for value in (0, 1, "yes", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(FLAGS | dict(nv12_prefetch=value)))
        for k in ("row_pair", "neon_pair", "color_pair"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(FLAGS | {k: True}))

    @unittest.skipUnless(SDK and (CACHE / "decoder-iphoneos-neon/receipt.json").exists(), "No iPhoneOS cache")
    def test_offline_device_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = BUILD["build_executable"](Path(tmp) / "device", **FLAGS)
            self.assertIn(b'"nv12_prefetch":true', exe.read_bytes())

    def check(self, exe, case=None, code=0):
        env = ENV if case is None else dict(ENV, PREFETCH_CASE=str(case))
        run = subprocess.run([exe, "--host-test"], capture_output=True, timeout=12, env=env)
        self.assertEqual(run.returncode, code, (run.stderr, run.stdout[-420:]))
        self.assertLessEqual(len(run.stdout), 4096)
        result = WIRE["_parse_stream"](run.stdout, host=True)
        self.assertEqual(result["version"], 17)
        self.assertIs(result["yuv_gpu"], True)
        self.assertIs(result["nv12_prefetch"], True)
        self.assertEqual(result["nv12_bytes"], [3572, 96242])
        for row in result["clips"]:
            self.assertLessEqual(row["prefetched"], 3*row["drawn"])
            self.assertLessEqual(row["notify_us"] + row["prefetch_us"], row["wait_us"])
        if not code:
            self.assertTrue(result["ok"])
            self.assertEqual([c["readback_crc32"] for c in result["clips"]], [0x4bd8b28b, 0x5add4727])
            self.assertEqual(sum(c["checked"] for c in result["clips"]), 221184000)
            self.assertFalse(any(c["mismatches"] for c in result["clips"]))
        return result

    @unittest.skipUnless(SDK and (CACHE / "decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_render_and_boundaries(self):
        build = BUILD["build_executable"]
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            self.check(build(temp / "real", host=True, **FLAGS))
            # The disposable copy lets us observe the same command once more
            # as pending, never the reverse. The real GPU still has to finish.
            code = (TOOL / "TbFrame27.c").read_text()
            metal = (TOOL / "TbFrameMetal27.m").read_text()
            guard = "return next > 0 && next < TbStripes && readback && dest == nv12_slot(next) &&"
            self.assertEqual(code.count(guard), 1)
            code = code.replace(guard, r"""
    static unsigned count;
    const unsigned p = count++;
    const int mode = atoi(getenv("PREFETCH_CASE"));
    if (p >= 180 || index != p/90 || frame != p/3%30 || next != 1+p%3 ||
        dest != nv12_slot(next) || dest == nv12_slot(next-1)) abort();
    if (mode == 1 && p == 0) return false;
    if (mode == 2 && p == 179) return false;
    if (mode == 3 && p == 3) workEnd = 0;
    """ + guard)
            marker = "MTLCommandBufferStatus status = cb.status;"
            self.assertEqual(metal.count(marker), 1)
            metal = metal.replace(marker, marker + r"""
        int mode = atoi(getenv("PREFETCH_CASE"));
        if (mode != 4 && info->ahead && !info->attempted && status == MTLCommandBufferStatusCompleted)
            status = MTLCommandBufferStatusScheduled;""")
            marker = "if (wake && info->ahead && !info->attempted)"
            self.assertEqual(metal.count(marker), 1)
            metal = metal.replace(marker, "if (mode != 4 && wake && info->ahead && !info->attempted)")
            (temp / "TbFrame27.c").write_text(code)
            (temp / "TbFrameMetal27.m").write_text(metal)
            for name in ("TbFrameMetal27.h", "TbFrameNV1227.h", "protocol.py"):
                shutil.copyfile(TOOL / name, temp / name)
            with patch.dict(build.__globals__, HERE=temp):
                exe = build(temp / "control", host=True, **FLAGS)
            for case, total in ((0, 90), (4, 0)):
                result = self.check(exe, case)
                self.assertEqual([r["prefetched"] for r in result["clips"]], [total]*2)
            for case, clip, n, extra, why in ((1, 0, 0, 1, "unpack"), (2, 1, 29, 3, "unpack"),
                                            (3, 0, 1, 0, "timeout")):
                result = self.check(exe, case, 1)
                row = result["clips"][clip]
                self.assertEqual((result["status"], row["drawn"], row["failed_frame"]), (why, n, n))
                self.assertEqual(row["checked"], (4*n + extra)*921600)
                self.assertEqual(row["prefetched"], n*3)


if __name__ == "__main__":
    unittest.main()
