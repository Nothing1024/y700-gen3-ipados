# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A repeated manual sleep must not report an old worker acknowledgement."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

REPLAY = runpy.run_path(str(Path(__file__).with_name("test_ipados27_backlight_recovery26.py")))
CASES = r"""
void duplicate(bool ok) {
    const auto target = ui.target;
    const auto writes = f.writes;
    const auto mask = touchOff;
    CHECK((changeDisplayPower(true) == 0) == ok);
    CHECK(ui.target == target && f.writes == writes && touchOff == mask);
    CHECK(gSleep.sleepCount == 1 && !gSleep.wakeCount);
}
void enter() {
    reset();
    CHECK(!changeDisplayPower(true) && touchOff && !on());
    duplicate(true);
}
void recover() {
    CHECK(!changeDisplayPower(false) && !touchOff && on() && gSleep.wakeCount == 1);
}
int main() {
    for (bool offAgain : {false, true}) {
        enter();
        delayed = true;
        CHECK(changeDisplayPower(false) < 0 && !touchOff);
        delayed = false;
        duplicate(false);  // Wake is queued. The acknowledged OFF is stale.
        if (offAgain) tb321fu_bl_set_sleep(true);
        pump();
        CHECK(on() != offAgain);
        duplicate(false);  // Even a later lamp-only OFF cannot undo touch wake.
        recover();
    }

    enter();
    f.skip = 2; f.failNextWrite = 2;
    CHECK(changeDisplayPower(false) < 0 && !touchOff);
    CHECK(ui.sleepActive == tb321fu_bl27::powerUnknown);
    duplicate(false);
    tb321fu_bl27::setAwakeLevel(&ui.target, 915, 0);
    pump();
    CHECK(on() && level() == 915);
    duplicate(false);
    recover();

    enter();
    tb321fu_bl27::setAwakeLevel(&ui.target, 915, 0);
    tb321fu_bl_set_sleep(true);
    duplicate(false);  // Same direction but not yet the acknowledged revision.
    pump();
    duplicate(true);
    tb321fu_bl27::setAwakeLevel(&ui.target, 915, 0);
    pump();
    CHECK(on() && level() == 915);
    duplicate(false);
    f.skip = 2; f.failNextWrite = 2;
    tb321fu_bl_set_sleep(true);
    pump();
    CHECK(ui.sleepActive == tb321fu_bl27::powerUnknown);
    duplicate(false);
    recover();
}
"""


class ManualSleep(unittest.TestCase):
    def test_duplicate_requires_current_ack(self):
        src = REPLAY["unit"]().split("int main()")[0]
        src = src.replace("void thread_block(int) {if(worker) throw Idle{}; pump();}",
                          "static bool delayed;\n"
                          "void thread_block(int) {if(worker) throw Idle{}; if(!delayed) pump();}")
        with tempfile.TemporaryDirectory() as tmp:
            REPLAY["build"](tmp, src + CASES)
            subprocess.run(["./replay"], cwd=tmp, check=True, timeout=15)
