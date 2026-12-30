# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the bounded Metal counter fixture with synthetic messages only."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NUMBERS = r"""
#include "Tb321fuMetalCounters.h"
#include <cassert>
#include <cstring>

static void check(const char *text, unsigned n, unsigned consumed, unsigned expected = 0) {
    char *data = new char[n];
    memcpy(data, text, n);  // Deliberately no trailing NUL beyond the supplied range.
    tb_metal::Reader r{data, data + n};
    unsigned value = 0x5a5a5a5au;
    assert(r.number(value) == (consumed != 0));
    assert(r.p == data + consumed && r.end == data + n);
    assert(value == (consumed ? expected : 0x5a5a5a5au));
    delete[] data;
}

int main() {
    check("", 0, 0);
    check("-1", 2, 0);
    check("+1", 2, 0);
    check("000", 3, 3);
    check("42/7", 4, 2, 42);
    check("31\0x", 4, 2, 31);
    check("4294967295", 10, 10, UINT32_MAX);
    check("4294967296", 9, 9, 429496729u);
    check("4294967296", 10, 0);
    check("0004294967296,", 14, 0);
}
"""


class MetalCounters267(unittest.TestCase):
    def compile_and_run(self, source, text=None):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "counters"
            cmd = ["clang++", "-std=c++17", "-Os", "-Wall", "-Wextra", "-Werror",
                   "-pthread", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                   "-fno-omit-frame-pointer", "-I", ROOT / "package", *source, "-o", exe]
            subprocess.run(cmd, input=text, text=True, check=True, cwd=tmp, env=env, timeout=30)
            return subprocess.check_output([exe], text=True, cwd=tmp, env=env, timeout=10)

    def test_four_writers_and_bounded_messages(self):
        output = self.compile_and_run([ROOT / "tests/test-metal-counters.cpp"])
        self.assertIn("4 concurrent writers", output)
        self.assertNotIn("snapshot ", output)

    def test_decimal_bounds_and_cursor(self):
        self.compile_and_run(["-x", "c++", "-"], NUMBERS)


if __name__ == "__main__":
    unittest.main()
