# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic 360p row regression. Run --benchmark for an alternating NEON comparison."""
import csv
import io
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().with_suffix(".c")
INC = SRC.parents[1] / "tools/tb321fu-check27"
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
APPLE = sys.platform == "darwin" and shutil.which("xcrun")
HOST = ["xcrun", "--sdk", "macosx", "clang"] if APPLE else ["clang"]
FLAGS = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-I", INC]
WRAPPER = r"""
#if !defined(__aarch64__) || !defined(__ARM_NEON)
#error Arm64 NEON expected
#endif
#include "TbColor27.h"
void convert(const uint8_t *a, const uint8_t *b, const uint8_t *u, const uint8_t *v,
             uint8_t *out, unsigned width) {
    tb_color27_row(a, b, u, v, out, width);
}
"""


def run(args, *, source=None):
    return subprocess.run(args, input=source, text=True, check=True, stdout=subprocess.PIPE,
                          env=ENV, timeout=90).stdout


@unittest.skipUnless(APPLE or shutil.which("clang"), "requires clang")
class Color360(unittest.TestCase):
    def test_full_domain_and_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "sanitized"
            for scalar in (0, 1):
                with self.subTest(force_scalar=bool(scalar)):
                    run([*HOST, *FLAGS, "-O2", "-fno-vectorize", "-fno-slp-vectorize",
                         "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                         f"-DTB360_SCALAR={scalar}", SRC, "-o", exe])
                    self.assertIn("16777216 YUV triples", run([exe]))

    def test_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "release"
            run([*HOST, *FLAGS, "-O3", SRC, "-o", exe])
            self.assertIn("guarded rows passed", run([exe]))

    @unittest.skipUnless(APPLE, "requires the iPhoneOS SDK")
    def test_unsigned_arm64e(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / "row.o"
            run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64e-apple-ios27.0",
                 *FLAGS, "-O3", "-x", "c", "-", "-c", "-o", obj], source=WRAPPER)
            self.assertIn("arm64e", run(["file", obj]))
            self.assertNotIn("LC_CODE_SIGNATURE", run(["xcrun", "otool", "-l", obj]))
            asm = run(["xcrun", "otool", "-tvV", obj])
            for op in ("srsra", "sqxtun", "st4"):
                self.assertIn(op, asm)


def benchmark(optimization):
    if platform.machine().lower() not in ("arm64", "aarch64"):
        raise RuntimeError("The paired NEON comparison needs a native Arm64 host")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "bench"
        run([*HOST, *FLAGS, optimization, "-DTB360_BENCH=1", SRC, "-o", exe])
        print(run([*HOST, "--version"]).splitlines()[0], file=sys.stderr)
        print(optimization, file=sys.stderr)
        timings = run([exe])
    print(timings, end="")
    parsed = list(csv.DictReader(io.StringIO(timings)))
    for height in (1, 360):
        for offset in (0, 1):
            group = [r for r in parsed if int(r["rows"]) == height and int(r["unaligned"]) == offset]
            if len(group) != 12:
                raise ValueError("Missing timing pairs")
            old, new = (statistics.median(float(r[f"{key}_neon_ns"]) for r in group)
                        for key in ("original", "candidate"))
            wins = sum(float(r["candidate_neon_ns"]) < float(r["original_neon_ns"]) for r in group)
            print(f"rows={height} unaligned={offset} median_ns_per_row={old:.3f}/{new:.3f}"
                  f" time_saved={100*(1-new/old):.2f}% wins={wins}/12", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--benchmark"]:
        if len(sys.argv) > 3 or (len(sys.argv) == 3 and sys.argv[2] not in ("-O2", "-O3", "-Os")):
            raise SystemExit("usage: --benchmark [-O2|-O3|-Os]")
        benchmark(sys.argv[2] if len(sys.argv) == 3 else "-O3")
    else:
        unittest.main()
