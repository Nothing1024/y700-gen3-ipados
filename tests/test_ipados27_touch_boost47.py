# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic pause after mailbox unlock and inside the first boost callback."""
from pathlib import Path
import runpy
import unittest

MODEL = runpy.run_path(str(Path(__file__).with_name("test_ipados27_interaction25.py")))

PRE = r"""
#include <cassert>
#include <cstdint>
#include <initializer_list>
#include <thread>
using event_t = volatile uint32_t *;
enum { TB_TOUCH_INTID = 42 };
static volatile uint32_t native_touch_irq_stats[4] = {1};
static int mask(unsigned, bool) { return 0; }
static auto armcpu_spi_mask = mask;
static void thread_wakeup(event_t) {}
"""

CASES = r"""
static unsigned cpu, gpu;
static bool duringCpu, quickWake;
static void transition() {
    std::thread([] {
        tb321fu_touch_set_sleep(true);
        if (quickWake) tb321fu_touch_set_sleep(false);
    }).join();
}
static void cpuBoost() { ++cpu; if (duringCpu) transition(); }
static void gpuBoost() { ++gpu; }
static void (*cpuFn)() = cpuBoost, (*gpuFn)() = gpuBoost;
#define tb321fu_cpufreq_input_boost (*cpuFn)
#define tb321fu_gpu_input_boost (*gpuFn)
static void afterUnlock(unsigned cnt) {
    // BOOST
}
int main() {
    unsigned failures=0;
    for (bool wake : {false,true}) for (bool inside : {false,true}) {
        for (unsigned count : {0u,1u,5u}) {
            gTouchAsleep=0;
            quickWake=wake; duringCpu=false; cpu=gpu=0;
            afterUnlock(count);
            failures += cpu!=(count>0) || gpu!=(count>0);
            cpu=gpu=0; duringCpu=inside;
            if (!inside) transition();
            afterUnlock(count);
#if TB321FU_IPADOS27
            failures += cpu!=(inside && count>0) || gpu!=0;
            tb321fu_touch_set_sleep(false);
            if (count) {
                failures += !tb321fu_ipados27_touch_blocked();
                afterUnlock(1);
                failures += cpu!=inside || gpu!=0;
            }
            // ACK
#else
            failures += cpu!=(count>0) || gpu!=(count>0);
            tb321fu_touch_set_sleep(false);
#endif
            cpu=gpu=0; duringCpu=false;
            afterUnlock(1);
            failures += cpu!=1 || gpu!=1;
        }
    }
    return failures!=0;
}
"""


class TouchBoost47(unittest.TestCase):
    def test_cancelled_before_boost(self):
        src = (MODEL["PACKAGE"] / "Tb321fuTouchProbe.cpp").read_text()
        block = MODEL["block"]
        state = block(src, "volatile uint32_t gIrqEvents", "void touchIrq(void *)")
        pub = block(src, "void publishContacts(", "bool stage1Snapshot(")
        boosts = pub.split("IOLockUnlock(gMailboxLock);", 1)[1].split("const bool screenActive", 1)[0]
        ack = block(src, "__atomic_fetch_and(&gTouchAsleep, ~kTouchCancelPending", "#endif")
        for ipad in (0, 1):
            with self.subTest(ipados=ipad):
                body = CASES.replace("// BOOST", boosts).replace("// ACK", ack)
                MODEL["run_cpp"](f"#define TB321FU_IPADOS27 {ipad}\n" + PRE + state + body)


if __name__ == "__main__":
    unittest.main()
