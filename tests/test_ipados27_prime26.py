# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the P-cluster active-map choice after applying the board's scheduler hunks."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


PATCHES = Path(__file__).resolve().parents[1] / "patches/xnu-12377/ipados"
SOURCE = r"""
#include <cassert>
#include <climits>
#include <cstdint>
#define __AMP__ 1
constexpr int BASEPRI_RTQUEUES = 97;
constexpr int sheng_edge_prime_cpu = 7;
struct Processor { int cpu_id, current_pri; };
using processor_t = Processor *;
constexpr processor_t PROCESSOR_NULL = nullptr;
using integer_t = int;
static Processor cores[8];
static processor_t processor_array[8];
static int lsb_first(uint64_t m) { return m ? __builtin_ctzll(m) : -1; }
static int lsb_next(uint64_t m, int n) { return n == 63 ? -1 : lsb_first(m & (~0ULL << (n+1))); }
static uint64_t bit_ror64(uint64_t m, unsigned n) { return (m >> n) | (m << (64-n)); }
// HOT
static processor_t choose(uint64_t active_map, uint32_t thread_prime_role, bool prime_reserved) {
    struct { int sched_pri; } foreground{47}, *thread = &foreground;
    struct { int last_chosen; } cluster{0}, *pset = &cluster;
    const bool pset_has_prime = true;
    const uint64_t prime_bit = 1ULL << sheng_edge_prime_cpu;
    int cpuid = 0, lowest_priority = INT_MAX;
    processor_t processor = nullptr, lp_processor = nullptr;
    // ACTIVE
    }
    return lp_processor;
}
int main() {
    for (int i = 0; i < 8; ++i) {
        cores[i] = {i, 50};
        processor_array[i] = &cores[i];
    }
    cores[7].current_pri = 32;
    cores[2].current_pri = 10;
    // No idle P core. Normally a foreground arrival preempts Prime before
    // comparing priorities. A hot Prime should receive no such preference.
    assert(choose(0xfc, 1, false) == &cores[7]);
    tb321fu_prime_hot = 1;
    assert(tb321fu_prim_prime_hot());
    assert(choose(0xfc, 1, false) == &cores[2]);
    assert(choose(0xfc, 0, false) == &cores[2]);
    assert(choose(0xfc, 1, true) == &cores[2]);
    assert(choose(0x80, 1, false) == &cores[7]);
    cores[2].current_pri = 45;
    assert(choose(0xfc, 1, false) == &cores[7]); // still a valid normal fallback
    tb321fu_prime_hot = 0;
    cores[2].current_pri = 10;
    assert(choose(0xfc, 1, false) == &cores[7]);
    assert(choose(0xfc, 1, true) == &cores[2]);
    cores[7].current_pri = BASEPRI_RTQUEUES;
    assert(choose(0xfc, 1, false) == &cores[2]);
}
"""


def lines(text, markers):
    return "\n".join(line[1:] for line in text.splitlines() if line and line[0] in markers)


class Prime26(unittest.TestCase):
    def test_hot_foreground_falls_back_to_lowest_priority(self):
        edge = (PATCHES / "sheng-edge-prime-cpu.patch").read_text()
        rail = (PATCHES / "tb321fu-ipados27-lse-and-d3-rail.patch").read_text()
        helper = rail[rail.index("+volatile uint32_t tb321fu_prime_hot ="):].split("\n ", 1)[0]
        # Take the actual final choose_processor hunk, including the ordinary
        # priority comparison. Apply only matching hunks with full context.
        active = lines(edge.rsplit("@@ choose_processor(", 1)[1].split("diff --git", 1)[0], " +")
        for hunk in re.split(r"^@@ .*? @@ .*?$", rail, flags=re.M)[1:]:
            old = lines(hunk, " -")
            if old in active:
                self.assertEqual(active.count(old), 1)
                active = active.replace(old, lines(hunk, " +"))
        active = active[active.index("#if __AMP__"):]
        source = SOURCE.replace("// HOT", lines(helper, "+")).replace("// ACTIVE", active)
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "prime"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c++",
                            "-", "-o", str(exe)], input=source, text=True, env=env, check=True, timeout=30)
            subprocess.run([str(exe)], cwd=tmp, env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
