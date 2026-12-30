# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the passive CPU idle observer on synthetic snapshots, with no kernel or hardware."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
CHECKS = r"""
#include "Tb321fuGovWatch27.h"
#include <cassert>
using namespace tb321fu_gov27;
static_assert(__is_trivial(Watch), "static zero initialization");
using Counters = uint64_t[8];

static void check(const Watch &watch, unsigned ticks, uint64_t span, unsigned excess,
                  unsigned paired, uint64_t lower, unsigned pm, unsigned incomplete) {
    const auto &w = watch.window();
    assert(w.ticks == ticks && w.max_span_ticks == span && w.excess_ticks == excess);
    assert(w.paired_ticks == paired && w.max_lower_ticks == lower);
    assert(w.max_lower_permille == pm && w.incomplete_ticks == incomplete);
}

static void samples() {
    Watch a = {}, b = {};
    const Counters idle = {};
    a.observe(idle, 100, 5);  // no prior counters
    b.prime(idle);
    check(a, 0, 0, 0, 0, 0, 0, 0);
    Counters x = {};
    x[0] = 110; x[1] = 140; x[2] = 135;
    a.observe(x, 100, 40);
    check(a, 1, 40, 1, 0, 0, 0, 0);
    x[0] += 100; x[1] += 65; x[2] += 65;
    a.observe(x, 100, 5);  // 40 - 5 = 35, equal to dt - di
    check(a, 2, 40, 1, 1, 35, 350, 0);
    x[7] += 121;
    a.observe(x, 100, 21);
    x[7] += 3;
    a.observe(x, 20, 4);   // lower 17, but a larger ratio
    check(a, 4, 40, 2, 2, 35, 850, 0);
    assert(x[0] == 210 && x[1] == 205 && x[2] == 200 && x[7] == 124);
    check(b, 0, 0, 0, 0, 0, 0, 0);
    b.observe(idle, 20, 3);  // unchanged idle on a busy core is valid
    check(b, 1, 3, 0, 0, 0, 0, 0);
    a.prime(x);
    check(a, 0, 0, 0, 0, 0, 0, 0);
}

static void isolation() {
    Watch a = {};
    Counters x = {};
    a.prime(x);
    x[3] = 170;
    a.observe(x, 100, 70);
    a.reset();              // consume the report, preserve only the counters
    x[3] += 30;
    a.observe(x, 100, 0);
    check(a, 1, 0, 0, 0, 0, 0, 0);
    x[3] += 140;
    a.observe(x, 100, 40);
    a.observe(x, 0, UINT64_MAX);
    a.observe(x, 100, 0);  // zero dt broke the pair
    check(a, 3, 40, 1, 0, 0, 0, 0);
    a.reset();
    x[0] = x[1] = 150;
    a.observe(x, 100, 50);
    x[0] += 51; x[1] += 50;  // lower index won tie, 49 < required 50
    a.observe(x, 100, 0);
    a.observe(x, 100, 0);  // a missed pair cannot be used later
    check(a, 3, 50, 1, 0, 0, 0, 0);
    x[2] += 150;
    a.observe(x, 100, 50);
    a.observe(x, 100, 50); // strict E > S
    check(a, 5, 50, 2, 0, 0, 0, 0);
    a.reset();
    x[1] += 190;
    a.observe(x, 100, 90);
    x[1] += 40; x[4] += 130;
    a.observe(x, 100, 30); // pair the prior core, start another
    x[4] += 70;
    a.observe(x, 100, 0);
    check(a, 3, 90, 2, 2, 60, 600, 0);
}

static void incomplete() {
    Watch a = {};
    Counters x = {};
    a.prime(x);
    x[0] = x[1] = 150;
    a.observe(x, 100, 50);
    x[0] = UINT64_MAX; x[1] += 50; x[2] = UINT64_MAX;
    a.observe(x, 100, 0);  // tied winner offline, no substitution
    check(a, 2, 50, 1, 0, 0, 0, 1);
    x[0] = 600; x[3] = 140;
    a.observe(x, 100, 40); // returning and still missing both count once
    x[2] = 0; x[3] += 60;
    a.observe(x, 100, 0);  // another core returns, core 3 is valid
    check(a, 4, 50, 2, 1, 40, 400, 3);
    x[0] += 170;
    a.observe(x, 100, 70);
    x[0] = 3;
    a.observe(x, 100, 0); // idle counter rollback, discard pair
    x[0] += 100;
    a.observe(x, 100, 0);
    check(a, 7, 70, 3, 1, 40, 400, 4);
}

static void limits() {
    Watch a = {};
    Counters x = {};
    a.prime(x);
    const uint64_t start = UINT64_MAX - 4, end = 3;
    x[7] = 16;
    a.observe(x, end - start, 8);  // caller supplies unsigned absolute-clock delta
    x[7] += 8;
    a.observe(x, 16, 0);
    check(a, 2, 8, 1, 1, 8, 500, 0);
    a.reset();
    a.observe(x, UINT64_MAX, UINT64_MAX);
    check(a, 1, UINT64_MAX, 0, 0, 0, 0, 0);
    // Wide division is a host-test oracle only. No such dependency in the observer.
    for (unsigned i = 1; i <= 1000; ++i) {
        const uint64_t dt = UINT64_MAX - 2;
        const uint64_t edge = uint64_t((__uint128_t(dt) * i + 999) / 1000);
        for (unsigned sub = 0; sub < 2; ++sub) {
            const uint64_t lower = edge - sub;
            x[7] = 0;
            a.prime(x);
            x[7] = lower + 1;
            a.observe(x, 1, lower);
            a.observe(x, dt, 0);
            check(a, 2, lower, 1, 1, lower, i - sub, 0);
        }
    }
    x[7] = 0;
    a.prime(x);
    x[7] = UINT64_MAX - 1;
    a.observe(x, 1, UINT64_MAX - 2);
    a.observe(x, 7, 1);    // lower > dt, no unsigned subtraction wrap
    x[7] = 0;
    a.observe(x, 10, 0);
    check(a, 3, UINT64_MAX - 2, 1, 0, 0, 0, 1);
}

static void bounds() {
    // Prior idle interval ends late by e. Current read is late by s <= span.
    // On a continuous monotonic clock the idle delta cannot exceed the
    // interval between those reads. No inference about scheduling cause.
    for (unsigned e = 0; e <= 16; ++e) for (unsigned s = 0; s <= 16; ++s)
    for (unsigned tail = 0; tail < 3; ++tail) {
        const unsigned real = 16 + s - e, span = s + tail;
        for (unsigned di = 0; di <= real; ++di) {
            Watch a = {};
            Counters x = {};
            a.prime(x);
            x[7] = 16 + e;
            a.observe(x, 16, e);
            x[7] += di;
            a.observe(x, 16, span);
            const auto &w = a.window();
            assert(w.paired_ticks == unsigned(e > span));
            if (e > span) {
                assert(w.max_lower_ticks == e - span);
                assert(w.max_lower_ticks <= (16 - di) - (real - di));
                assert(w.max_lower_permille == (e - span) * 1000 / 16);
            }
        }
    }
}
int main() { samples(); isolation(); incomplete(); limits(); bounds(); }
"""

FREESTANDING = r"""
#include "Tb321fuGovWatch27.h"
extern "C" uint64_t probe(const uint64_t (&v)[8], unsigned op, uint64_t dt, uint64_t span) {
    static tb321fu_gov27::Watch watch = {};
    if (op == 0) watch.prime(v);
    else if (op == 1) watch.observe(v, dt, span);
    else watch.reset();
    const auto &w = watch.window();
    return w.ticks + w.max_span_ticks + w.excess_ticks + w.paired_ticks +
           w.max_lower_ticks + w.max_lower_permille + w.incomplete_ticks;
}
"""
FLAGS = ["-std=c++17", "-I", str(PACKAGE), "-Wall", "-Wextra", "-Werror", "-x", "c++", "-"]
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}


class GovWatch(unittest.TestCase):
    def test_observation(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "watch"
            subprocess.run([ENV.get("CXX", "clang++"), *FLAGS, "-O2", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-o", exe],
                           input=CHECKS, text=True, env=ENV, check=True, timeout=60)
            subprocess.run([exe], check=True, env=ENV, timeout=10)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple toolchain")
    def test_freestanding_arm64e(self):
        with tempfile.TemporaryDirectory() as work:
            obj = Path(work) / "watch.o"
            subprocess.run(["xcrun", "--sdk", "iphoneos", "clang++", *FLAGS, "-Oz",
                            "-target", "arm64e-apple-ios27.0", "-mkernel", "-ffreestanding",
                            "-fno-builtin", "-fno-exceptions", "-fno-rtti", "-mgeneral-regs-only",
                            "-c", "-o", obj], input=FREESTANDING, text=True, env=ENV, check=True, timeout=60)
            undefined = subprocess.check_output(["nm", "-u", obj], text=True, env=ENV, timeout=10)
            self.assertEqual(undefined.strip(), "")
            symbols = subprocess.check_output(["nm", obj], text=True, env=ENV, timeout=10)
            for symbol in ("__GLOBAL__sub_I", "__cxa_guard", "_ZGV", "__udivti3", "__divti3"):
                self.assertNotIn(symbol, symbols)


if __name__ == "__main__":
    unittest.main()
