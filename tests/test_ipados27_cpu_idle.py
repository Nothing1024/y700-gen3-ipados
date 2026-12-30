# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the board sampler and XNU patch using simulated processor counters."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/xnu-12377/ipados/zzye-sheng-cpu-idle.patch"
XNU = r"""
#include <assert.h>
#include <stdint.h>
#include <stdatomic.h>
#define __arm64__ 1
#define SCHED_TEST_HARNESS 0
#define os_atomic_load(p, order) atomic_load_explicit(p, memory_order_##order)
#define PROCESSOR_NULL ((processor_t)0)
struct recount_usage { int unused; };
typedef struct processor { uint64_t pr_recount; } *processor_t;
static struct processor cores[8];
_Atomic uint64_t ml_cpu_up_processors;
int max_id = 7, absent = -1, drop = -1;
int ml_get_max_cpu_number(void) { return max_id; }
processor_t cpu_to_processor(int n) {
    assert(n >= 0 && n <= max_id && n < 8);
    return n == absent ? PROCESSOR_NULL : &cores[n];
}
void recount_processor_usage(uint64_t *p, struct recount_usage *u, uint64_t *idle) {
    (void)u;
    *idle = *p;
    if (drop >= 0) ml_cpu_up_processors &= ~(1ULL << drop);
}
void online(uint64_t bits) { ml_cpu_up_processors = bits; }
void set_idle(int n, uint64_t value) { cores[n].pr_recount = value; }
"""
BOARD = r"""
#include "Tb321fuCpuIdle27.h"
#include <cassert>
extern "C" {
    extern int max_id, absent, drop;
    void online(uint64_t);
    void set_idle(int, uint64_t);
    uint64_t sheng_cpu_idle_mach(int);
    uint64_t sheng_cpu_online_idle_mach(int);
}
using namespace tb321fu_idle27;
int main() {
    const unsigned domain[] = {0, 0, 3, 3, 3, 1, 1, 2};
    uint64_t last[8], busy[4], sum;
    const auto read = sheng_cpu_online_idle_mach;
    auto tick = [&](uint64_t dt = 1000, Reader reader = sheng_cpu_online_idle_mach) {
        for (auto &x : busy) x = 0;
        sum = 0;
        return sample(reader, domain, last, dt, busy, sum);
    };
    prime(nullptr, last);
    assert(tick(1000, nullptr) == 0 && sum == 0);
    online(UINT64_MAX);
    max_id = 3;
    assert(read(-1) == unavailable && read(64) == unavailable && read(4) == unavailable);
    assert(sheng_cpu_idle_mach(7) == 0);
    prime(read, last);
    assert(tick() == 0x9 && busy[0] == 1000 && busy[3] == 1000 && sum == 2000);
    max_id = 7;
    absent = 7;
    // An absent processor cannot overload the Prime domain or its bus.
    prime(read, last);
    for (int c = 0; c < 8; ++c) set_idle(c, 1000);
    assert(tick() == 0xb && sum == 0 && busy[2] == 0);
    absent = -1;
    online(0x7f);
    assert(tick() == 0xb && sum == 5000 && busy[2] == 0);
    online(0xff);
    assert(tick() == 0xb && sum == 5000);  // re-prime
    assert(tick() == 0xf && sum == 6000);  // no idle progress is genuine load
    drop = 7;
    assert(read(7) == unavailable);         // offlined during recount
    drop = -1;
    online(0xff);
    set_idle(5, 500);                      // rollback leaves cpu6 active
    assert(tick() == 0xd && busy[1] == 1000 && sum == 5000);
    assert(tick() == 0xf && sum == 6000);

    uint64_t counters[8] = {};
    for (int c = 0; c < 8; ++c) set_idle(c, 0);
    prime(read, last);
    assert(tick(0) == 0);
    // Match the original integer governor for full load, idle, partially
    // busy cores and inter-CPU sampling skew (idle delta above dt).
    for (unsigned n = 0; n < 1024; ++n) {
        uint64_t expected[4] = {}, p = 0;
        for (int c = 0; c < 8; ++c) {
            const uint64_t di = (n + 227u * c) % 1024u;
            set_idle(c, counters[c] += di);
            const uint64_t load = di >= 1000 ? 0 : 1000 - di;
            const unsigned d = domain[c];
            if (load > expected[d]) expected[d] = load;
            if (d) p += load;
        }
        assert(tick() == 0xf && sum == p);
        for (unsigned d = 0; d < 4; ++d) assert(busy[d] == expected[d]);
    }
}
"""


class CpuIdleTests(unittest.TestCase):
    def test_online_idle_sample(self):
        added = "\n".join(line[1:] for line in PATCH.read_text().splitlines()
                          if line.startswith("+") and not line.startswith("+++"))
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        flags = ["-Wall", "-Wextra", "-Werror"]
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "xnu.c").write_text(XNU + added + "\n")
            Path(tmp, "board.cpp").write_text(BOARD)
            subprocess.run([env.get("CC", "clang"), "-std=c11", *flags, "-c", "xnu.c"],
                           cwd=tmp, env=env, check=True)
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", *flags,
                            "-I", str(ROOT / "package"), "board.cpp", "xnu.o", "-o", "idle"],
                           cwd=tmp, env=env, check=True)
            subprocess.run(["./idle"], cwd=tmp, env=env, check=True)


if __name__ == "__main__":
    unittest.main()
