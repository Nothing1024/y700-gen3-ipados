# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the governor's real GPU frame sampling code without XNU headers."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CPU = Path(__file__).resolve().parents[1] / "package" / "Tb321fuCpuFreq.cpp"


class CpuFreqGpuTests(unittest.TestCase):
    def test_gpu_battery_cap_range(self):
        # Exercise the actual code generated for both the 24A446 and legacy paths.
        build = CPU.parents[1] / "scripts/build-tb321fu-adreno750.py"
        parsed = ast.parse(build.read_text())
        assignments = {n.targets[0].id: n.value for n in ast.walk(parsed)
                       if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
        caps = []
        for target in (True, False):
            env = {"is_ipados27_target": lambda: target, "old_irq_anchor": ""}
            for name in ("batt_valid", "gpu_dcvs_block"):
                env[name] = eval(compile(ast.Expression(assignments[name]), str(build), "eval"), env)
            code = env["gpu_dcvs_block"]
            lo = code.index("uint32_t effCap = tCap;")
            hi = code.index("__atomic_store_n(&s.capLvl", lo)
            caps.append(code[lo:hi])
        source = r"""
#include <stdint.h>
#include <assert.h>
static uint32_t current(int32_t battMc, uint32_t tCap=12u, uint32_t lpm=0) {
    CURRENT
    return effCap;
}
static uint32_t older(int32_t battMc, uint32_t tCap=12u, uint32_t lpm=0) {
    OLDER
    return effCap;
}
int main() {
    assert(current(INT32_MIN)==12 && current(45499)==12);
    assert(current(45500)==9 && current(46999)==9 && current(47000)==5);
    assert(current(48999)==5 && current(49000)==1 && current(89999)==1);
    assert(current(90000)==1 && current(90001)==12);
    assert(current(46000,2)==2 && current(46000,12,1)==4);
    assert(older(89999)==1 && older(90000)==12);
}
""".replace("CURRENT", caps[0]).replace("OLDER", caps[1])
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "gpu.cpp").write_text(source)
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "gpu.cpp", "-o", "gpu"], cwd=tmp, env=env, check=True)
            subprocess.run(["./gpu"], cwd=tmp, env=env, check=True)

    def test_optional_submit_counter(self):
        cpu = CPU.read_text()
        self.assertFalse("native_adreno_method_stats" in cpu,
                         "The governor must not index the driver's version-dependent method table")
        declaration = next(line for line in cpu.splitlines() if
                           "extern " in line and "native_adreno_submit_count" in line)
        self.assertIn("weak_import", declaration)
        start = cpu.index("uint32_t submits =")
        init = cpu[start:cpu.index(";", start) + 1]
        start = cpu.index("uint32_t submitDelta =")
        sample = cpu[start:cpu.index("if (framing)", start)]
        harness = r"""
#include <stdint.h>
#include <assert.h>
#ifndef __APPLE__
#define weak_import weak
#endif
extern "C" { DECLARATION }
extern uint32_t counters[];
int main() {
    uint64_t frameAbs = 100, frameEnd = 0, gInputBoostEnd = 0;
    counters[5] = UINT32_MAX - 1;
    INIT
    auto tick = [&](uint64_t t, uint32_t expected, bool active) {
        SAMPLE
        assert(submitDelta == expected && framing == active);
    };
    tick(1, 0, false);
    ++counters[19];
    tick(2, ROWS ? 1 : 0, false);
    ++counters[5];
    ++counters[ROWS == 22 ? 21 : 19];
    tick(3, ROWS ? 2 : 0, ROWS != 0); // wrap through UINT32_MAX
    tick(102, 0, ROWS != 0);
    tick(103, 0, false);
    gInputBoostEnd = 105;
    tick(104, 0, true);
    tick(105, 0, false);
}
""".replace("DECLARATION", declaration).replace("INIT", init).replace("SAMPLE", sample)
        driver = r"""
#include <stdint.h>
uint32_t counters[ROWS ? ROWS : 20];
#if ROWS
extern "C" uint32_t native_adreno_submit_count() {
    uint32_t count = counters[5] + counters[19];
#if ROWS == 22
    count += counters[21];
#endif
    return count;
}
#endif
"""
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "cpu.cpp").write_text(harness)
            Path(tmp, "driver.cpp").write_text(driver)
            for rows in (20, 22, 0):
                with self.subTest(rows=rows):
                    flags = []
                    if not rows and sys.platform == "darwin":
                        # No XNU weak-import resolver is present in a host executable.
                        flags.append("-Wl,-U,_native_adreno_submit_count")
                    subprocess.run(
                        [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                         f"-DROWS={rows}", *flags, "cpu.cpp", "driver.cpp", "-o", "sample"],
                        cwd=tmp, env=env, check=True,
                    )
                    subprocess.run(["./sample"], cwd=tmp, env=env, check=True)


if __name__ == "__main__":
    unittest.main()
