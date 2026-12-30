# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the iPadOS touch thread with a complete sleep/wake during one wait or read."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


WAITER = runpy.run_path(str(Path(__file__).with_name("test_ipados27_touch_wait.py")))
CASES = r"""
    // The caller can be a different thread and can finish both transitions
    // before the consumer next runs. A short wake IRQ can already be low.
    for (Phase at : {BeforeTimer, Timer, Block, Transfer}) {
        for (bool edge : {false, true}) {
            for (int result : {-5, 0}) {
                reset(false, true);
                bool interrupted = false;
                inject = [&](Phase p) {
                    if (p == at && !interrupted) {
                        interrupted = true;
                        if (p == Transfer) readResult = result;
                        std::thread([&] {
                            tb321fu_touch_set_sleep(true);
                            tb321fu_touch_set_sleep(true);
                            CHECK(touchSleeping());
                            tb321fu_touch_set_sleep(false);
                            tb321fu_touch_set_sleep(false);
                            CHECK(!touchSleeping());
                            if (edge) touchIrq(nullptr);
                        }).join();
                    } else if (p == Timer && interrupted && timers > 1) {
                        // With no new edge, cancellation must return to the
                        // idle wait rather than reading the old contact again.
                        CHECK(!edge && ms == 250 && !frames && lifts == 1);
                        touchIrq(nullptr);
                    } else if (p == Transfer) {
                        CHECK(interrupted && !frames && cancels == 1 && lifts == 1);
                        readResult = 0;
                    }
                };
                drive();
                CHECK(interrupted && cancels == 1 && lifts == 1 && !waits);
                CHECK(masks == 1 && unmasks == 1 && !gTouchAsleep && !polls);
                CHECK(reads == 1u + unsigned(at == Transfer) && frames == 1 && !timedOut);
                CHECK(timers == 1u + unsigned(!edge));
            }
        }
    }

    // A second sleep inside the cancellation callback cannot erase the
    // original lift or strand the consumer waiting for an already-seen wake.
    reset(false, true);
    inject = [](Phase p) {
        if ((p == Transfer && reads == 1) || (p == Cancel && cancels == 1)) {
            tb321fu_touch_set_sleep(true);
            tb321fu_touch_set_sleep(false);
            touchIrq(nullptr);
        }
    };
    drive(true);
    CHECK(lifts == 1 && cancels == 2 && reads == 2 && frames == 1 && !timers);
    CHECK(masks == 2 && unmasks == 2 && !gTouchAsleep);

    // IRQ attach failure or a latched storm: no line unmask, no stale frame,
    // and no recovery on an obsolete transport error.
    for (unsigned stage : {2u, 9u}) {
        reset(false, true);
        native_touch_irq_stats[0] = stage;
        inject = [](Phase p) {
            if (p != Transfer) return;
            if (reads == 1) {
                readResult = -5;
                tb321fu_touch_set_sleep(true);
                tb321fu_touch_set_sleep(false);
            } else {
                CHECK(lifts == 1 && cancels == 1);
                readResult = 0;
            }
        };
        drive(false, stage == 2);
        CHECK(!masks && !unmasks && reads == 2 && frames == 1 && !polls);
    }
}
"""


class TouchSleep26(unittest.TestCase):
    def test_cross_sleep_read(self):
        src = (WAITER["PACKAGE"] / "Tb321fuTouchProbe.cpp").read_text()

        def piece(start, end):
            first = src.index(start)
            return src[first:src.index(end, first)]

        events = piece("volatile uint32_t gIrqEvents", "void publishContacts(")
        active = piece("const auto irqActive =", "tb321fu_ramoops_flush();")
        loop = piece("for (;;) {\n            if (__atomic_load_n(&gTouchAsleep", "(void)tb_nvt_set_page(")
        poll = piece("                fromTimeout = false;\n            }", "    } while (0);").split("}", 1)[1]
        program = ("#include <thread>\n" + WAITER["STUBS"] + events + WAITER["WAITS"] + active + loop +
                   WAITER["END"] + poll + WAITER["CASES"].rsplit("}", 1)[0] + CASES)
        env = {key: value for key, value in os.environ.items() if key != "SDKROOT"}
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "touch-sleep"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-DTB321FU_IPADOS27=1",
                            "-Wall", "-Wextra", "-Werror", "-O1", "-pthread",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", str(exe)], input=program, env=env,
                           check=True, text=True, timeout=30)
            subprocess.run([str(exe)], cwd=work, env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
