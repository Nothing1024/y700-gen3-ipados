# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay preempted GPU deadline publishers without GPU or kernel access."""
import ast
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "scripts/build-tb321fu-adreno750.py"


def generated(target, path=SOURCE):
    # Only evaluate the expressions emitting the two code blocks.
    nodes = {n.targets[0].id: n.value for n in ast.walk(ast.parse(path.read_text()))
             if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    env = {"is_ipados27_target": lambda: target, "old_irq_anchor": ""}
    for key in ("boost_update", "dcvs_externs", "batt_valid", "gpu_dcvs_block"):
        if key in nodes:
            env[key] = eval(compile(ast.Expression(nodes[key]), str(path), "eval"), env)
    s = env["dcvs_externs"]
    return s[s.index("static volatile uint64_t gGpuInputBoostUntilUs"):
             s.index("static inline void tb321fu_gpu_note_cold_submit")], env["gpu_dcvs_block"]


STUBS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
using event_t = volatile uint32_t *;
using Request = void (*)();
static unsigned wakes;
static void thread_wakeup(event_t) { ++wakes; }
static uint64_t us, pauseUs;
static uint64_t boardTicks() { return us * 19200 / 1000; }
static Request interrupt;
static void preempt() {
    if (!interrupt) return;
    Request other = interrupt;
    interrupt = nullptr;
    us += pauseUs;
    other();
}
"""

CASES = r"""
static uint32_t wanted(uint64_t nowUs, uint32_t tCap, int32_t battMc, unsigned lpm) {
    const uint32_t level = 1, pct = 0, submitDelta = 0;
    unsigned idleMs = 0, stepMs = 200;
    // CAP
    // ACTIVE
    // TARGET
    return target;
}

static void reset() {
    assert(gGpuColdSubmitLastWakeUs == 0);
    us = 1000000;
    gGpuInputBoostUntilUs = gGpuInputLastWakeUs = gGpuFrameLastWakeUs = gGpuDisplayLastWakeUs = 0;
    gGpuDcvsCurLvlMirror = 1;
    gGpuDcvsBoostFloor = 10;
    gGpuDcvsIfpcCollapsed = gGpuDcvsWakePending = gGpuInputBoosts = wakes = 0;
}

int main() {
    const Request source[] = {tb321fu_gpu_input_boost, tb321fu_gpu_note_ui_frame,
                              tb321fu_gpu_note_display_wait};
    const uint64_t length[] = {600000, 320000, 400000};
    const uint64_t delays[] = {0, 5, 1000, 80000, 200000, 280000, 300000, 610000};
    unsigned lost = 0, cases = 0;
    for (unsigned a=0; a<3; ++a) for (unsigned b=0; b<3; ++b) {
        if (a == b) continue;
        for (uint64_t gap : delays) {
            reset();
            interrupt = source[b];
            pauseUs = gap;
            source[a]();
            const uint64_t t1 = 1000000 + length[a], t2 = us + length[b];
            const uint64_t both = t1 > t2 ? t1 : t2;
            const uint64_t actual = __atomic_load_n(&gGpuInputBoostUntilUs, __ATOMIC_ACQUIRE);
            assert(!interrupt && wakes == 2 && gGpuDcvsWakePending == 1);
            assert(gGpuInputBoosts == unsigned(a == 0 || b == 0));
            assert(actual == (NEW_PATH ? both : t1));
            lost += actual < both;
            ++cases;
        }
    }
    printf("24A446=%u cases=%u shortened=%u\n", NEW_PATH, cases, lost);
    assert(NEW_PATH ? !lost : lost > 0);

    reset();
    interrupt = source[0];
    pauseUs = 1000;
    source[1]();
    assert(gGpuInputBoostUntilUs == (NEW_PATH ? 1601000u : 1320000u));
    assert(wanted(1400000, 12, 30000, 0) == (NEW_PATH ? 10u : 1u));
    assert(wanted(1400000, 12, 49000, 0) == 1u);
    assert(wanted(1400000, 12, 30000, 1) == (NEW_PATH ? 4u : 1u));
    assert(wanted(1400000, 1, 30000, 0) == 1u);
    assert(wanted(1601000, 12, 30000, 0) == 1u);

    // Serialized updates, suppressed requests and wake spacing.
    reset();
    source[0]();
    us += 5000;
    source[0]();
    assert(wakes == 1 && gGpuInputBoosts == 2);
    source[1]();
    source[2]();
    assert(gGpuInputBoostUntilUs == 1605000 && wakes == 3);
    us = 1300000;
    source[1]();
    assert(gGpuInputBoostUntilUs == 1620000 && wakes == 4);
    gGpuDcvsCurLvlMirror = 9;
    source[2]();
    assert(gGpuInputBoostUntilUs == 1620000 && wakes == 4);
    gGpuDcvsIfpcCollapsed = 1;
    source[2]();
    assert(gGpuInputBoostUntilUs == 1700000 && wakes == 5);
}
"""


def harness(target, path=SOURCE):
    pubs, worker = generated(target, path)
    marked = []
    for line in pubs.splitlines():
        if "(&gGpuInputBoostUntilUs," in line and "__ATOMIC_RELEASE" in line:
            marked.append("    preempt();")
        marked.append(line)
    assert marked.count("    preempt();") == 3

    def block(a, b):
        start = worker.index(a)
        return worker[start:worker.index(b, start)]

    code = CASES.replace("// CAP", block("uint32_t effCap = tCap;", "__atomic_store_n(&s.capLvl"))
    code = code.replace("// ACTIVE", block("const uint64_t boostUntil =", "if (__atomic_load_n(&Nt01Hwsched::gGpuIfpcActive"))
    code = code.replace("// TARGET", block("const bool heavyGpu =", "const bool isUp ="))
    return STUBS + "\n".join(marked) + code.replace("NEW_PATH", "1u" if target else "0u")


class GpuDeadlineTests(unittest.TestCase):
    def test_legacy_and_ipados27(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        for target in (False, True):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as work:
                exe = Path(work) / "boost"
                subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall",
                                "-Wextra", "-Werror", "-fsanitize=address,undefined",
                                "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(exe)],
                               input=harness(target), text=True, env=env, cwd=work, check=True)
                subprocess.run([str(exe)], cwd=work, env=env, timeout=10, check=True)


if __name__ == "__main__":
    unittest.main()
