# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only fixed local pixels. The iOS binary is unsigned and never executed."""
from pathlib import Path
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
HERE = TESTS.parent / "tools/tb321fu-cv27"
TOOLS = runpy.run_path(str(HERE / "build.py"))
LIBS = ["-framework", "CoreFoundation", "-framework", "CoreVideo", "-framework", "VideoToolbox", "-lz"]


class TransferModes(unittest.TestCase):
    def test_exclusive_boolean(self):
        for value in (0, 1, 2, "", None, {}, []):
            with self.assertRaises(ValueError):
                TOOLS["build_executable"](None, host=True, transfer=value)
        for value in (True, None, 0):
            with self.assertRaises(ValueError):
                TOOLS["build_executable"](None, host=True, transfer=True, surface=value)
        with patch.dict(TOOLS["build"].__globals__, {"build_executable": lambda p, **k: k}):
            self.assertEqual(TOOLS["build"](Path(".")), {"surface": False})
            self.assertEqual(TOOLS["build"](Path("."), True), {"surface": True})
            self.assertEqual(TOOLS["build"](Path("."), transfer=True), {"surface": False, "transfer": True})


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple SDKs")
class TransferHost(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.t = Path(d.name)
        self.env = dict(os.environ, TMPDIR=d.name, CLANG_MODULE_CACHE_PATH=d.name)
        self.env.pop("SDKROOT", None)

    def command(self, *cmd, good=True):
        p = subprocess.run(cmd, cwd=self.t, env=self.env, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0 if good else 2, p.stderr[-1400:])
        return p.stdout

    def full(self, r):
        self.assertTrue(r["ok"])
        self.assertEqual([v["stage"] for v in r["rows"]], ["ok"] * 6)
        self.assertEqual([v["checked"] for v in r["rows"]], [0] * 4 + [1382400, 3686400])
        self.assertTrue(all(v["rc"] == 0 and v["errors"] == 0 for v in r["rows"]))
        self.assertEqual(r["rows"][4]["changed"], 0)
        self.assertLessEqual(r["rows"][5]["max_error"], 1)
        self.assertLess(r["elapsed_us"], 1000000)

    def test_ordinary_pixels_and_unsigned_link(self):
        p = self.t / "host"
        self.command(sys.executable, "-B", HERE/"build.py", "--host", "--transfer",
                     "--surface", "--output", p, good=False)
        self.assertFalse(p.exists())
        self.command(sys.executable, "-B", HERE/"build.py", "--host", "--transfer", "--output", p)
        self.assertFalse(self.command(p, "--timed-probe", good=False))
        line = self.command(p, "--host-test")
        r = json.loads(line)
        self.assertTrue(len(line) < 4096 and line.endswith(b"\n") and line.count(b"\n") == 1)
        self.assertEqual([r[k] for k in ("version", "probe", "platform", "t", "cpu_mc", "gpu_mc")],
                         [5, "transfer", "macos", 0, 0, 0])
        self.full(r)
        ios = self.t / "ios"
        self.command("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                     "-Wl,-no_adhoc_codesign", "-Wall", "-Wextra", "-Werror", "-O2",
                     "-DTB_CV_TRANSFER=1", "-DTB_CV_SELF=0", HERE/"TbCv27.c", HERE/"TbPixelTransfer27.c",
                     *LIBS, "-o", ios)
        self.assertEqual(self.command("xcrun", "lipo", "-archs", ios).strip(), b"arm64e")
        self.assertNotIn(b"LC_CODE_SIGNATURE", self.command("xcrun", "otool", "-l", ios))
        symbols = self.command("xcrun", "nm", "-u", ios)
        self.assertIn(b"_VTPixelTransferSessionTransferImage", symbols)
        self.assertIn(b"_CVPixelBufferPoolCreatePixelBuffer", symbols)
        for name in (b"_IOSurface", b"_VTDecompression", b"_AVAudio", b"_connect", b"_recv"):
            self.assertNotIn(name, symbols)

    def test_faults_and_stop_prefixes(self):
        p = self.t / "replay"
        self.command("xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                     "-fno-autolink", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                     "-I", HERE, TESTS/"ipados27_cv_transfer57.c", *LIBS, "-o", p)
        symbols = self.command("xcrun", "nm", "-u", p)
        for name in (b"_sysctlbyname", b"_socket", b"_bind", b"_listen", b"_connect"):
            self.assertNotIn(name, symbols)
        lines = self.command(p).splitlines(keepends=True)
        self.assertEqual(len(lines), 60)
        timed = [json.loads(line) for line in lines[45:]]
        self.assertEqual([r["t"] for r in timed], [45]*9+[50]*2+[55]*2+[0]*2)
        for result in timed[:13]:
            self.full(result)
        for result in timed[13:]:
            self.assertEqual((result["ok"], result["status"], result["rows"]), (False,"snapshot",[None]*6))
        lines=lines[:45]
        rows = []
        for line in lines:
            self.assertTrue(line.endswith(b"\n") and len(line) < 4096)
            r = json.loads(line)
            self.assertEqual((r["platform"], r["version"], r["probe"]), ("ipados", 5, "transfer"))
            self.assertEqual(r["ok"], r["status"] == "ok")
            full = [v for v in r["rows"] if v]
            self.assertEqual(r["rows"], full + [None]*(6-len(full)))
            self.assertLessEqual(sum(v["us"] for v in full), min(999999, r["elapsed_us"]))
            if r["ok"]:
                self.full(r)
            for i, v in enumerate(full):
                if i < 4 or v["stage"] not in ("pixels", "ok"):
                    self.assertEqual([v[k] for k in ("checked", "changed", "errors", "max_error")], [0]*4)
            rows.append(r)
        fail = ("allocate allocate layout session transfer pixels pixels source_changed pixels pixels read_unlock "
                "attributes pool allocate source source_layout source_lock source_unlock destination_layout "
                "write_lock write_unlock matrix session read_lock").split()
        self.assertEqual([v["stage"] for r in rows if r["status"]=="failed" for v in r["rows"]
                          if v["stage"]!="ok"], fail)
        self.assertEqual([i for i,r in enumerate(rows) if r["ok"]], [11,17])
        self.assertEqual(rows[0]["rows"][0]["rc"], -6662)
        self.assertEqual(rows[1]["rows"][2]["rc"], -6662)
        self.assertEqual(rows[5]["rows"][4]["errors"], 1382400)
        self.assertEqual(rows[6]["rows"][4]["errors"], 1)
        for i in (8,9): self.assertEqual(rows[i]["rows"][5]["errors"], 1)
        self.assertEqual(rows[9]["rows"][5]["max_error"], 1)  # alpha must match exactly
        self.assertEqual(rows[16]["status"], "timeout")
        self.assertGreaterEqual(rows[16]["elapsed_us"], 1000000)
        self.assertEqual([i for i,r in enumerate(rows) if r["status"]=="thermal"], [13,14,22,25,26,27,28])
        self.assertEqual({len([v for v in r["rows"] if v]) for r in rows if None in r["rows"]}, set(range(6)))
        for i in (12,18,23): self.assertEqual(rows[i]["t"], 0)
        for i in (13,22,25,26,27,28): self.assertEqual(rows[i]["t"], 55)
        for i in (31,32,40): self.assertEqual(rows[i]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
