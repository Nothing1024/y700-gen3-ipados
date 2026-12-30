# SPDX-License-Identifier: BSD-2-Clause-Patent
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
CXX = ["clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wsign-conversion",
       "-Wdeprecated-volatile",
       "-Ipackage", "-DTB321FU_IPADOS27=1", "package/Tb321fuDailyPower27.cpp"]


class DailyPowerTest(unittest.TestCase):
    def test_battery_get_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "battery")
            flags = ["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Ipackage",
                     "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                     "tests/test-battery.c", "-o", exe]
            subprocess.run(flags, cwd=ROOT, env=ENV, check=True)
            subprocess.run([exe], cwd=ROOT, env=ENV, check=True, timeout=30)

    def test_measurements_and_concurrent_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "daily-power")
            flags = ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                     "-pthread", "tests/test-ipados27-daily-power.cpp", "-o", exe]
            subprocess.run(CXX + flags, cwd=ROOT, env=ENV, check=True)
            subprocess.run([exe], cwd=ROOT, env=ENV, check=True, timeout=30)

    def test_arm64e_freestanding(self):
        flags = ["-target", "arm64e-apple-ios27.0", "-isysroot", "/", "-ffreestanding",
                 "-Wframe-larger-than=512", "-fno-exceptions", "-fno-rtti",
                 "-fno-stack-protector", "-mgeneral-regs-only", "-Os", "-S", "-o", "-"]
        asm = subprocess.run(CXX + flags, env=ENV, cwd=ROOT, check=True,
                             text=True, stdout=subprocess.PIPE).stdout
        self.assertIn("_tb321fu_ipados27_power_stats:", asm)
        self.assertIn("_tb321fu_thermal_now", asm)
        self.assertNotRegex(asm, r"(?m)^\s*bl\s+_(?:tb321fu|sheng|IO|PE_)")
        self.assertNotRegex(asm, r"(?m)^\s*(?:mrs|msr|wfi|wfe)\s")


if __name__ == "__main__":
    unittest.main()
