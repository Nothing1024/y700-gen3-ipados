# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay synthetic idle-counter observations without a kernel or device."""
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
#include <initializer_list>
using namespace tb321fu_gov27;
using Idle = uint64_t[8];
constexpr uint64_t U = UINT64_MAX;
static_assert(__is_trivial(Watch) && __is_trivial(Window));

static void empty(const Window &v) {
    assert(!v.ticks && !v.max_span_ticks && !v.incomplete_ticks && !v.paired_ticks);
    assert(!v.max_lower_ticks && !v.max_lower_permille && !v.excess_ticks);
    assert(!v.unavailable_mask && !v.regressed_mask && !v.first_incomplete);
    assert(!v.excess_mask && !v.outside_ticks && !v.outside_mask);
    assert(!v.max_regressed_ticks && !v.max_excess_ticks && !v.max_outside_ticks);
}

static void transitions() {
    Watch a = {};
    Idle x = {};
    a.observe(x, 1, U); // Establish a baseline only.
    const Window &v = a.window();
    empty(v);
    x[0] = 150; x[5] = 100; x[6] = 50; x[7] = 100;
    a.observe(x, 100, 50);  // Equal to this span. Not outside.
    assert(v.excess_mask == 1 && v.max_excess_ticks == 50 && !v.outside_ticks);
    x[0] += 55; x[1] = 119; x[2] = 119; x[3] = 110;
    x[5] = U; x[6] = 21; x[7] = 60;
    a.observe(x, 100, 10);  // A valid pair can coexist with other bad cores.
    assert(v.paired_ticks == 1 && v.max_lower_ticks == 40 && v.max_lower_permille == 400);
    assert(v.first_incomplete == 2 && v.incomplete_ticks == 1);
    assert(v.regressed_mask == 0xc0 && v.unavailable_mask == 0x20);
    assert(v.excess_ticks == 2 && v.excess_mask == 15 && v.max_excess_ticks == 50);
    assert(v.outside_ticks == 1 && v.outside_mask == 6 && v.max_outside_ticks == 9);
    assert(v.max_regressed_ticks == 40);
    // Equal excess on cores 1 and 2. Only core 2 could pair, but core 1 won.
    x[1] += 82; x[2] += 81; x[5] = 3; x[6] = U; x[7] += 111;
    a.observe(x, 100, 0);
    assert(v.paired_ticks == 1 && v.incomplete_ticks == 2 && v.first_incomplete == 2);
    assert(v.unavailable_mask == 0x60 && v.regressed_mask == 0xc0);
    assert(v.outside_ticks == 2 && v.outside_mask == 0x86 && v.max_outside_ticks == 11);
    assert(v.excess_mask == 0x8f && v.max_excess_ticks == 50 && v.max_regressed_ticks == 40);
    a.reset();
    empty(v);
    x[6] = 1;
    a.observe(x, 100, 0);  // Prior missing counter persists across publication, pair does not.
    assert(v.unavailable_mask == 0x40 && !v.regressed_mask && v.first_incomplete == 1);
    assert(!v.max_regressed_ticks && !v.paired_ticks && v.incomplete_ticks == 1);
    a.prime(x);
    empty(v);
    x[5] = U;
    a.observe(x, 0, U);  // Direct zero-dt call rebaselines without counting.
    empty(v);
    a.observe(x, 1, 0);
    assert(v.unavailable_mask == 0x20 && !v.regressed_mask && v.incomplete_ticks == 1);
    assert(x[5] == U && x[6] == 1 && x[7] == 171);
}

static void limits() {
    Watch a = {};
    Idle x = {U-1, 0, U, 0};
    a.prime(x);
    x[0] = 0; x[1] = U-1; x[2] = 0; x[3] = U;
    a.observe(x, 1, 0);
    const Window &v = a.window();
    assert(v.max_regressed_ticks == U-1 && v.regressed_mask == 1 && v.unavailable_mask == 12);
    assert(v.max_excess_ticks == U-2 && v.max_outside_ticks == U-2 && v.outside_mask == 2);
    a.reset();
    x[0] = U-1; x[3] = 0;
    a.observe(x, U-2, U); // dt + span would wrap, actual excess is just one.
    assert(v.excess_mask == 1 && v.max_excess_ticks == 1 && !v.outside_ticks);
    assert(v.unavailable_mask == 8 && !v.regressed_mask && !v.max_regressed_ticks);
    a.prime(x);
    // Test-only setup of the last representable sampling round.
    auto &w = const_cast<Window &>(a.window());
    w.ticks = w.excess_ticks = w.outside_ticks = UINT32_MAX - 1;
    w.excess_mask = w.outside_mask = 2;
    w.max_excess_ticks = w.max_outside_ticks = 1;
    x[0] = 1; x[2] = 5;
    a.observe(x, 1, 0);
    assert(v.first_incomplete == UINT32_MAX && v.incomplete_ticks == 1);
    assert(v.excess_ticks == UINT32_MAX && v.outside_ticks == UINT32_MAX);
    assert(v.max_regressed_ticks == U-2 && v.outside_mask == 6);
    x[1] = U; x[4] = 999;
    a.observe(x, 10, U); // The saturated window freezes but saves the next baseline.
    assert(v.ticks == UINT32_MAX && v.max_span_ticks == 0 && v.outside_mask == 6);
    assert(v.first_incomplete == UINT32_MAX && !v.unavailable_mask && v.max_excess_ticks == 4);
    a.reset();
    empty(v);
    x[1] = 0;
    a.observe(x, 1, 0);
    assert(v.unavailable_mask == 2 && !v.regressed_mask && !v.excess_ticks);
}

// Independent wide arithmetic is confined to this host oracle.
static void exhaustive() {
    constexpr uint64_t values[] = {0, 1, 2, 3, 8, 9, U-3, U-2, U-1, U};
    constexpr uint64_t periods[] = {1, 3, 7, U-3, U-1, U};
    constexpr uint64_t spans[] = {0, 1, 2, 7, U-2, U};
    for (auto a : values) for (auto b : values) for (auto c : values) for (auto d : values)
    for (auto dt : periods) for (auto span : spans) {
        const Idle start = {a,0,0,0,0,0,0,c}, end = {b,0,0,0,0,0,0,d};
        Watch watch = {};
        watch.prime(start);
        watch.observe(end, dt, span);
        const auto &v = watch.window();
        unsigned missing = 0, regressed = 0, excess = 0, outside = 0;
        uint64_t drop = 0, e = 0, beyond = 0;
        for (unsigned i : {0u, 7u}) {
            unsigned bit = 1u << i;
            if (start[i] == U || end[i] == U) { missing |= bit; continue; }
            const __int128_t delta = __int128_t(end[i]) - start[i];
            if (delta < 0) {
                regressed |= bit;
                if (-delta > drop) drop = uint64_t(-delta);
            }
            if (delta > dt) {
                excess |= bit;
                if (delta - dt > e) e = uint64_t(delta - dt);
            }
            if (delta > __int128_t(dt) + span) {
                outside |= bit;
                if (delta - dt - span > beyond) beyond = uint64_t(delta - dt - span);
            }
        }
        assert(v.ticks == 1 && v.max_span_ticks == span && !v.paired_ticks);
        assert(v.unavailable_mask == missing && v.regressed_mask == regressed);
        assert(v.incomplete_ticks == unsigned(bool(missing | regressed)));
        assert(v.first_incomplete == v.incomplete_ticks && v.max_regressed_ticks == drop);
        assert(v.excess_mask == excess && v.outside_mask == outside);
        assert(v.excess_ticks == unsigned(bool(excess)) && v.max_excess_ticks == e);
        assert(v.outside_ticks == unsigned(bool(outside)) && v.max_outside_ticks == beyond);
    }
}

static void coherent() {
    // Cumulative idle cannot grow faster than elapsed time. With a common
    // clock and true read instants inside each span, no outside bit is legal.
    for (unsigned before = 0; before <= 16; ++before)
    for (unsigned after = 0; after <= 16; ++after)
    for (unsigned di = 0; di <= 16 + after - before; ++di) {
        Watch w = {};
        Idle x = {};
        w.prime(x);
        x[5] = 16 + before;
        w.observe(x, 16, before);
        x[5] += di;
        w.observe(x, 16, after);
        assert(!w.window().outside_ticks && !w.window().outside_mask && !w.window().max_outside_ticks);
    }
    // A single observed decrease followed by catch-up, as distinct from
    // an unavailable reading which marks both adjacent comparisons.
    for (unsigned subset = 1; subset <= 3; ++subset) {
        Watch w = {};
        Idle x = {};
        x[5] = x[6] = 200;
        w.prime(x);
        for (unsigned i = 5; i <= 6; ++i) x[i] = (subset & (1u << (i-5))) ? 199 : 300;
        w.observe(x, 100, 4);
        x[5] = x[6] = 400;
        w.observe(x, 100, 4);
        const auto &v = w.window();
        assert(v.first_incomplete == 1 && v.incomplete_ticks == 1 && !v.unavailable_mask);
        assert(v.regressed_mask == (subset << 5) && v.max_regressed_ticks == 1);
        assert(v.excess_mask == v.regressed_mask && v.max_excess_ticks == 101);
        assert(v.outside_mask == v.excess_mask && v.max_outside_ticks == 97 && v.outside_ticks == 1);
    }
}
int main() { transitions(); limits(); exhaustive(); coherent(); }
"""

PROBE = r"""
#include "Tb321fuGovWatch27.h"
extern "C" uint64_t counters(const uint64_t (&idle)[8], unsigned op, uint64_t dt, uint64_t span) {
    static tb321fu_gov27::Watch w = {};
    if (!op) w.prime(idle);
    else if (op == 1) w.observe(idle, dt, span);
    else w.reset();
    const auto &r = w.window();
    return r.max_regressed_ticks + r.max_excess_ticks + r.max_outside_ticks +
           r.unavailable_mask + r.regressed_mask + r.first_incomplete +
           r.excess_mask + r.outside_ticks + r.outside_mask +
           r.max_span_ticks + r.max_lower_ticks + r.ticks + r.excess_ticks +
           r.paired_ticks + r.max_lower_permille + r.incomplete_ticks;
}
"""
FLAGS = ["-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(PACKAGE), "-x", "c++", "-"]
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}


class GovernorCoherence(unittest.TestCase):
    def test_counters(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "coherence"
            subprocess.run([ENV.get("CXX", "clang++"), *FLAGS, "-O2", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-o", exe],
                           input=CHECKS, text=True, env=ENV, check=True, timeout=60)
            subprocess.run([exe], check=True, env=ENV, timeout=15)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple toolchain")
    def test_arm64e(self):
        with tempfile.TemporaryDirectory() as work:
            obj = Path(work) / "counters.o"
            subprocess.run(["xcrun", "--sdk", "iphoneos", "clang++", *FLAGS, "-Oz",
                            "-target", "arm64e-apple-ios27.0", "-mkernel", "-ffreestanding",
                            "-fno-builtin", "-fno-exceptions", "-fno-rtti", "-mgeneral-regs-only",
                            "-Wframe-larger-than=512", "-c", "-o", obj],
                           input=PROBE, text=True, env=ENV, check=True, timeout=60)
            self.assertEqual(subprocess.check_output(["nm", "-u", obj], text=True, env=ENV).strip(), "")
            names = subprocess.check_output(["nm", obj], text=True, env=ENV)
            for name in ("__GLOBAL__sub_I", "__cxa_guard", "_ZGV", "__udivti3", "__divti3"):
                self.assertNotIn(name, names)


if __name__ == "__main__":
    unittest.main()
