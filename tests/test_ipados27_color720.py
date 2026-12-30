# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host-only BT.709 row regression. Use --benchmark for the separate optimized timing run."""
import csv
import io
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INC = ROOT / "tools/tb321fu-check27"
SRC = Path(__file__).with_suffix(".c")
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
APPLE = sys.platform == "darwin" and shutil.which("xcrun")
HOST = ["xcrun", "--sdk", "macosx", "clang"] if APPLE else ["clang"]
FLAGS = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-I", INC]
WRAPPER = r"""
#if !defined(__aarch64__) || !defined(__ARM_NEON)
#error Arm64 NEON expected
#endif
#include "TbColor720.h"
void convert(const uint8_t *y, const uint8_t *u, const uint8_t *v, uint8_t *p, unsigned w) {
    tb_color720_row(y, u, v, p, w);
}
"""


def run(args, *, source=None):
    return subprocess.run(args, input=source, text=True, capture_output=True,
                          check=True, env=ENV, timeout=90)


@unittest.skipUnless(APPLE or shutil.which("clang"), "requires clang")
class Color720(unittest.TestCase):
    def test_exhaustive_bounds_and_sanitizers(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "rows"
            for scalar in (0, 1):
                with self.subTest(force_scalar=bool(scalar)):
                    run([*HOST, *FLAGS, "-O2", "-fno-vectorize", "-fno-slp-vectorize",
                         "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                         f"-DTB720_SCALAR={scalar}", SRC, "-o", exe])
                    self.assertIn("16777216 triples x both parities", run([exe]).stdout)

    def test_release_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "release"
            run([*HOST, *FLAGS, "-O3", SRC, "-o", exe])
            self.assertIn("private guard pages passed", run([exe]).stdout)

    @unittest.skipUnless(APPLE, "requires the iPhoneOS SDK")
    def test_unsigned_arm64e_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / "row.o"
            run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                 *FLAGS, "-O3", "-x", "c", "-", "-c", "-o", obj], source=WRAPPER)
            self.assertIn("arm64e", run(["file", obj]).stdout)
            self.assertNotIn("LC_CODE_SIGNATURE", run(["xcrun", "otool", "-l", obj]).stdout)
            asm = run(["xcrun", "otool", "-tvV", obj]).stdout
            self.assertIn("srsra", asm)
            self.assertIn("st4", asm)


def benchmark():
    if platform.machine().lower() not in ("arm64", "aarch64"):
        raise RuntimeError("Benchmark requires a native Arm64 host")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "bench"
        log = run([*HOST, *FLAGS, "-O3", "-DTB720_BENCH=1", "-Rpass=loop-vectorize",
                   SRC, "-o", exe]).stderr
        source = SRC.read_text().splitlines()
        line = next(i for i, s in enumerate(source, 1) if "i < w/2;" in s)
        result = re.search(rf"{re.escape(SRC.name)}:{line}:\d+:.*vectorized loop.*", log)
        if not result:
            raise RuntimeError("No Clang vectorization report for old_row. Refusing misleading timings.")
        print(run([*HOST, "--version"]).stdout.splitlines()[0], file=sys.stderr)
        print(result.group(0), file=sys.stderr)
        timings = run([exe]).stdout
    print(timings, end="")
    parsed = list(csv.DictReader(io.StringIO(timings)))
    for height in (1, 720):
        for offset in (0, 1):
            group = [r for r in parsed if int(r["rows"]) == height and int(r["unaligned"]) == offset]
            if len(group) != 9:
                raise ValueError("Missing benchmark repetitions")
            old, new = (statistics.median(float(r[f"{key}_ns_per_row"]) for r in group)
                        for key in ("old", "new"))
            print(f"rows={height} unaligned={offset} median_ns_per_row={old:.3f}/{new:.3f}"
                  f" speedup={old/new:.3f}x", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["--benchmark"]:
        benchmark()
    else:
        unittest.main()
