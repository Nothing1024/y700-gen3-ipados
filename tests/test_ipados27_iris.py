# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use host stubs only. The local Iris inputs never leave the build workspace."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IRIS = ROOT / ".cache/QcomIris-work"


class IrisTest(unittest.TestCase):
    @unittest.skipUnless((IRIS / "tests/media_host.cpp").is_file(), "local Iris host harness absent")
    def test_staged_media(self):
        for enabled in (False, True):
            with self.subTest(fixture=enabled):
                self.check_staged_media(enabled)

    def check_staged_media(self, enabled):
        builder = (ROOT / "scripts/build-tb321fu-ipados27.py").read_text()
        block = builder[builder.index("def iris_replace("):builder.index("iris_probe_src.write_text(iris_probe_text)")]
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            args = {"IRIS_WORK": IRIS, "KITS": ROOT / "package", "IRIS_OUT": temp,
                    "require": self.assertTrue, "fixture_flags": ("-DTB321FU_VT_FIXTURE=1",) if enabled else ()}
            exec(block, args)
            self.assertIn("tb321fu_ipados27_iris_begin(trace, seconds);", args["iris_probe_text"])
            self.assertEqual("tb321fu_vt_fixture_arm();" in args["iris_probe_text"], enabled)
            self.assertEqual("f->timestamp, f->data_offset);" in args["iris_text"], enabled)
            self.assertEqual("b.plane.data_offset = offset;" in args["iris_text"], enabled)
            with self.assertRaises(AssertionError):
                args["iris_replace"]("abc abc", "abc", "x")
            stub = (IRIS / "tests/media_host.cpp").read_text().split("/* ---- the client ---- */")[0]
            for field in ("queuedIn", "queuedOut"):
                stub = args["iris_replace"](stub, f"++asked.{field};", f"if(failQueue)return -5; ++asked.{field};")
            (temp / "standins.h").write_text("static bool failQueue;\n" + stub)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            cmd = ["clang++", "-std=gnu++20", "-Wall", "-Werror", "-Wno-unused-function", "-O1",
                   "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", tmp, "-I", "package"]
            for directory in ("tests/kernel-stub", "include", "src", "shim", "kernel",
                              "deps/linux/drivers/media/platform/qcom/iris"):
                cmd.extend(["-I", str(IRIS / directory)])
            exe = temp / "iris-test"
            subprocess.run(cmd + ["tests/test-ipados27-iris.cpp", "-o", exe], cwd=ROOT, env=env, check=True)
            subprocess.run([exe], env=env, check=True, timeout=20)
