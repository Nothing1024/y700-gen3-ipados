# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only aggregate the return of each original synchronization. No real device or surface."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IRIS = ROOT / ".cache/QcomIris-work"
if not (IRIS / "kernel/IrisMedia.cpp").is_file() and (ROOT.parent / "refs/UniXNU-sheng/drivers/QcomIris").is_dir():
    subprocess.run([sys.executable, str(ROOT / "scripts/prepare-tb321fu-kernel-deps.py"), "--only-iris"], check=True)
PACKAGE = ROOT / "package"
BUILDER = (ROOT / "scripts/build-tb321fu-ipados27.py").read_text()
MODULE = ROOT / "scripts/tb321fu_ipados27_vtsync.py"
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}


class VtSync271Tests(unittest.TestCase):
    def test_explicit_lab_only(self):
        # Use the same switch checks as the builder, without invoking a kernel build.
        start = BUILDER.index("vt_fixture = os.environ")
        checks = BUILDER[start:BUILDER.index("diag_obj = compile_cpp(", start)]
        def require(ok, message):
            if not ok:
                raise ValueError(message)
        from types import SimpleNamespace
        for mode in (None, "0", "1", "2", "yes", ""):
            for fixture in ("0", "1", "sequence"):
                for lab in ("0", "1"):
                    with self.subTest(sync=mode, fixture=fixture, lab=lab):
                        opts = {"TB321FU_IPADOS27_VT_FIXTURE":fixture, "TB321FU_IPADOS27_HEVC_MAIN_LAB":lab}
                        if mode is not None:
                            opts["TB321FU_IPADOS27_VT_SYNC271"] = mode
                        args = {"os":SimpleNamespace(environ=opts), "require":require}
                        if (lab == "1" and fixture != "0" or mode not in (None, "0", "1")
                                or mode == "1" and lab != "1"):
                            with self.assertRaises(ValueError):
                                exec(checks, args)
                            continue
                        exec(checks, args)
                        self.assertEqual(args["sync271_flags"], ("-DTB321FU_VT_SYNC271=1",) if mode == "1" else ())
                        self.assertEqual(bool(args["fixture_flags"]), fixture != "0")
        for part in ("Tb321fuMetalCounters.h", "Tb321fuGpuTrace.inc", "Tb321fuVtSync271.h",
                     "Tb321fuVtSync271.inc", MODULE.name):
            self.assertIn(part, BUILDER)
        self.assertIn("*sync271_sources", BUILDER)
        self.assertIn('TB_LEAF_TEXT("vtsync27", "S,tb321fu_vtsync27"', (PACKAGE / "Tb321fuDiagSysctl.cpp").read_text())

    def test_linkage(self):
        # The media and VT sites are separate translation units. The diagnostic
        # implementation must live at file scope, outside the anonymous namespace.
        diag = (PACKAGE / "Tb321fuDiagSysctl.cpp").read_text()
        impl = '#include "iris33/Tb321fuVtSync271.inc"'
        self.assertEqual(diag.count(impl), 1)
        self.assertLess(diag.index("}  // namespace"), diag.index(impl))
        self.assertLess(diag.index(impl), diag.index("tb321fu_diag_sysctl_init(void)"))

    def test_gate_and_counting(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "sync"
            subprocess.run(["clang++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-DTB321FU_VT_SYNC271=1", "-I", PACKAGE / "iris33",
                            ROOT / "tests/ipados27_vt_sync271.cpp", "-o", exe], env=ENV, check=True)
            subprocess.run([exe], env=ENV, check=True, timeout=20)

    def test_media_queue(self):
        sync = runpy.run_path(str(MODULE))
        # Use the existing complete queue replay. It includes held buffers, retries,
        # failed input submissions, encoder sessions and capture slot re-use.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            args = dict(IRIS_WORK=IRIS, KITS=PACKAGE, IRIS_OUT=out,
                        require=self.assertTrue, fixture_flags=())
            exec(BUILDER[BUILDER.index("def iris_replace("):BUILDER.index("iris_probe_src.write_text")], args)
            old = args["iris_text"]
            staged = sync["stage_media"](old)
            with self.assertRaises(ValueError):
                sync["stage_media"](staged)
            with self.assertRaises(ValueError):
                sync["stage_media"](old + "\nif (!input) cacheSync(memory, need);")
            (out / "IrisMedia.cpp").write_text(staged)
            stub = (IRIS / "tests/media_host.cpp").read_text().split("/* ---- the client ---- */")[0]
            for field in ("queuedIn", "queuedOut"):
                stub = args["iris_replace"](stub, f"++asked.{field};", f"if(failQueue)return -5; ++asked.{field};")
            (out / "standins.h").write_text("static bool failQueue;\n" + stub)
            original = (ROOT / "tests/test-ipados27-iris.cpp").read_text()
            harness = original + r"""
static unsigned records[12];
void tb_sync271::note(tb_sync271::Site site, tb_sync271::Result result) {
    ++records[3*unsigned(site)+unsigned(result)];
}
struct SyncCheck {
    ~SyncCheck() {
        // Failed QBUF already performed its sync. Repeated output does not re-map.
        CHECK(records[0]==2 && records[6]==1);
        for (unsigned i=0; i<12; ++i) if (i!=0 && i!=6) CHECK(!records[i]);
    }
} syncCheck;
"""
            exe = out / "replay"
            cmd = ["clang++", "-std=gnu++20", "-Wall", "-Werror", "-Wno-unused-function", "-O1",
                   "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-DTB321FU_VT_SYNC271=1",
                   "-I", out, "-I", PACKAGE, "-I", PACKAGE / "iris33"]
            for folder in ("tests/kernel-stub", "include", "src", "shim", "kernel",
                           "deps/linux/drivers/media/platform/qcom/iris"):
                cmd.extend(["-I", IRIS / folder])
            subprocess.run(cmd + ["-x", "c++", "-", "-o", exe], cwd=tmp, env=ENV, input=harness.encode(), check=True)
            subprocess.run([exe], cwd=tmp, env=ENV, check=True, timeout=20)


if __name__ == "__main__":
    unittest.main()
