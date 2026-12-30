"""Run directly with --bench for optional 1600x2560 host CPU timings."""
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
CXX = ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-Ipackage"]


def run_host(benchmark=False):
    with tempfile.TemporaryDirectory() as tmp:
        exe = str(Path(tmp) / "blit")
        if benchmark:
            flags = ["-O3"]
            if platform.machine() in ("arm64", "aarch64"):
                flags.append("-mgeneral-regs-only")
        else:
            flags = ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        subprocess.run(CXX + flags + ["tests/test-ipados27-blit.cpp", "-o", exe],
                       env=ENV, cwd=ROOT, check=True)
        subprocess.run([exe] + (["--bench"] if benchmark else []), env=ENV, check=True)


class HalfBlitTest(unittest.TestCase):
    def test_host_reference_and_bounds(self):
        run_host()

    def test_arm64_gpr_only(self):
        wrapper = """
        #include "Tb321fuHalfBlit.h"
        extern "C" bool check(volatile void *d, uint64_t dl, uint64_t ds,
                              const void *s, uint64_t sl, uint64_t ss,
                              uint32_t w, uint32_t h, const uint8_t *lut) {
            return tb321fu::halfBlit(d, dl, ds, s, sl, ss, w, h, lut);
        }"""
        flags = ["-x", "c++", "-target", "arm64-apple-darwin", "-ffreestanding",
                 "-fno-exceptions", "-fno-rtti", "-mgeneral-regs-only", "-O2",
                 "-S", "-o", "-", "-"]
        asm = subprocess.run(CXX + flags, env=ENV, cwd=ROOT, check=True, input=wrapper,
                             text=True, stdout=subprocess.PIPE).stdout
        code = "\n".join(line.split(";")[0] for line in asm.splitlines())
        self.assertIn("_check:", code)
        self.assertRegex(code, r"\bldrb\b")
        self.assertNotRegex(code, r"(?i)\b[vqdsbhzp]\d+\b")
        self.assertNotRegex(code, r"(?m)^\s*bl(?:r)?\s")


if __name__ == "__main__":
    if sys.argv[1:] == ["--bench"]:
        run_host(benchmark=True)
    else:
        unittest.main()
