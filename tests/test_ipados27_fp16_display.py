"""Exercise the actual board display entry points without a kernel or device."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Fp16DisplayTest(unittest.TestCase):
    def test_board_display(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "fp16-display")
            if platform.machine().lower() not in ("arm64", "aarch64"):
                # Keep non-Arm hosts usable by substituting only Arm assembly
                # in temporary copies. The performance counter is never called.
                for name in ("Tb321fuFp16Display.inc", "Tb321fuDisplayPerf27.h"):
                    source = (ROOT / "package" / name).read_text()
                    source = source.replace('__asm__ volatile("dsb sy" ::: "memory");',
                                            '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
                    source = source.replace('__asm__ volatile("mrs %0, cntfrq_el0":"=r"(freq));',
                                            'freq = 0;')
                    (Path(tmp) / name).write_text(source)
            subprocess.run(
                ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O1",
                 "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                 "-I", tmp, "-Ipackage", "tests/test-ipados27-fp16-display.cpp", "-o", exe],
                cwd=ROOT, env=env, check=True)
            subprocess.run([exe], env=env, check=True)


if __name__ == "__main__":
    unittest.main()
