# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the timed APC1 experiment with the governor's real cap logic."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


DRIVER = Path(__file__).resolve().parents[1] / "package" / "Tb321fuCpuFreq.cpp"


def replay():
    src = DRIVER.read_text()

    def between(start, end, after=0):
        i = src.index(start, after)
        return src[i:src.index(end, i)]

    start = src.index("void governorThread(")
    helpers = src[src.rindex("#if defined(TB321FU_IPADOS27)", 0, start):start]
    setup = between("#if defined(TB321FU_IPADOS27)", "// gStarted", start)
    gate = between("#if defined(TB321FU_IPADOS27)", "IOLockLock(gLock);",
                   src.index("uint32_t effectiveSpeedLimitPct ="))
    policy = between("unsigned capPct = 100u;", "if (d > 0 && capPct")
    return (HARNESS.replace("// HELPERS", helpers).replace("// SETUP", setup)
            .replace("// GATE", gate).replace("// POLICY", policy))


HARNESS = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <initializer_list>
constexpr unsigned kDomains = 4;
constexpr int PAD_THERMAL_NONE = INT32_MIN;
volatile uint32_t tb321fu_autoreset_deadline_sec = 95, tb321fu_autoreset_elapsed_sec;
const char *args;
const char *PE_boot_args() { return args; }
// HELPERS
bool boot(const char *line) {
    args = line;
    // SETUP
#if TB321FU_IPADOS27
    return coolingTrial;
#else
    return false;
#endif
}

unsigned cap(bool coolingTrial, unsigned d, int a, int b, bool multiCoreHeavy = true,
             int battMc = PAD_THERMAL_NONE, bool lpm = false, bool crit = false) {
    const int domTempMc[] = {a, a, b, b};
    const int cpuss = a;
    const unsigned peak[] = {2265600, 2956800, 3302400, 3148800};
    struct { unsigned count, khz[1]; } l{1, {peak[d]}};
    // GATE
#if TB321FU_IPADOS27
    (void)integrated;
#else
    (void)coolingTrial;
#endif
    // POLICY
    return capPct;
}

int main() {
    assert(boot("other=1\ttb-g2=2  tb-mc-cool=1 ") == TB321FU_IPADOS27);
    assert(boot("tb-mc-cool=1 tb-g2=2") == TB321FU_IPADOS27);
    assert(!boot(nullptr));
    for (const char *line : {"", "tb-g2=2", "tb-mc-cool=1", "tb-mc-cool=1 tb-g2=1",
                             "tb-g2=2 tb-mc-cool", "tb-g2=2 tb-mc-cool=0",
                             "tb-g2=2 tb-mc-cool=10", "tb-g2=2 tb-mc-cool=1x",
                             "tb-g2=2 mytb-mc-cool=1", "tb-g2=2 tb-mc-cool=1 tb-mc-cool=0",
                             "tb-g2=2 tb-g2=2 tb-mc-cool=1"}) assert(!boot(line));
    const bool on = boot("tb-g2=2 tb-mc-cool=1");
    for (unsigned limit : {0u, 1u, 95u, 180u, 181u, UINT32_MAX}) {
        tb321fu_autoreset_deadline_sec = limit;
        tb321fu_autoreset_elapsed_sec = 0;
        assert(cap(on, 2, 85000, 71000) == (on && limit && limit <= 180 ? 84u : 100u));
        tb321fu_autoreset_elapsed_sec = limit;
        assert(cap(on, 2, 85000, 71000) == 100);
    }
    tb321fu_autoreset_elapsed_sec = 60;
    tb321fu_autoreset_deadline_sec = 95;
    assert(cap(on, 2, 85000, 71000) == (on ? 84u : 100u));
    tb321fu_autoreset_deadline_sec = 0;
    assert(cap(on, 2, 85000, 71000) == 100);
    tb321fu_autoreset_deadline_sec = 95;

    struct Step { unsigned d; int at; unsigned before, after; };
    for (Step s : {Step{1,86000,100,86}, {1,89000,86,80}, {1,92000,80,72},
                   {2,85000,100,84}, {2,88000,84,76}, {2,91000,76,68}}) {
        const int threshold = s.at + (on ? 0 : 2000);
        assert(cap(on, s.d, 0, threshold - 1) == s.before);
        assert(cap(on, s.d, threshold, 0) == s.after);
        assert(cap(false, s.d, 0, s.at + 1999) == s.before);
        assert(cap(false, s.d, s.at + 2000, 0) == s.after);
    }
    // Sweep every 0.1 C sensor code. Only three 2 C bands on each APC1
    // domain may change. Either sensor group can own the shared hotspot.
    for (unsigned d = 0; d < kDomains; ++d) {
        unsigned changes = 0, prev = 100;
        for (int t = 0; t < 150000; t += 100) {
            const unsigned old = cap(false, d, t, 0);
            const unsigned now = cap(on, d, t, 0);
            assert(now <= old && now <= prev);
            prev = now;
            changes += now != old;
            if (d == 1 || d == 2) {
                assert(cap(on, d, 0, t) == now);
                const bool advance = on && t < (d == 1 ? 94000 : 93000);
                assert(now == cap(false, d, t + (advance ? 2000 : 0), 0));
            } else {
                assert(now == old && cap(on, d, 0, t) == cap(false, d, 0, t));
            }
            assert(cap(on, d, t, t, false) == cap(false, d, t, t, false));
            assert(cap(on, d, t, t, true, 49000, true, true) == 1);
            for (int pack : {30000,45500,47000,49000}) {
                for (bool lpm : {false, true}) {
                    unsigned existing = cap(false, d, t, 0, true, pack, lpm);
                    assert(cap(on, d, t, 0, true, pack, lpm) == (now < existing ? now : existing));
                }
            }
        }
        assert(changes == (on && (d == 1 || d == 2) ? 60u : 0u));
    }
}
"""


class ThermalTrial(unittest.TestCase):
    def test_timed_apc1_ladder(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "thermal"
            for ipados in (0, 1):
                with self.subTest(ipados=ipados):
                    subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall",
                                    "-Wextra", "-Werror", "-fsanitize=address,undefined",
                                    "-fno-sanitize-recover=all", f"-DTB321FU_IPADOS27={ipados}",
                                    "-x", "c++", "-", "-o", exe], input=replay(), text=True,
                                   cwd=tmp, env=env, check=True, timeout=30)
                    subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
