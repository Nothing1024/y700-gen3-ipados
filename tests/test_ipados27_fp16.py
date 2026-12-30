"""Exercise the FP16 scanout template against a simulated register bank."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Fp16ScanoutTest(unittest.TestCase):
    def test_transactions(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "test-fp16")
            subprocess.run(
                ["clang++", "-std=c++14", "-O1", "-Wall", "-Wextra", "-Werror",
                 "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                 "-Ipackage", "tests/test-ipados27-fp16.cpp", "-o", exe],
                cwd=ROOT, env=env, check=True)
            subprocess.run([exe], env=env, check=True)


if __name__ == "__main__":
    unittest.main()
