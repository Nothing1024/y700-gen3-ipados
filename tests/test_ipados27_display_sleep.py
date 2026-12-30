# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the actual display power transition with a fake backlight worker."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r"""
#include <cassert>
#include "Tb321fuPowerProto.h"
#include "Tb321fuBacklightRequest.h"
using namespace tb321fupower;
static TbSleepState gSleep;
static struct {uint64_t target; uint32_t sleepActive,failed,powerRevision,powerWaiting;} ui;
static struct {unsigned mode;} stats{3};
static int32_t tb321fu_bl_stage_live = 4, native_buttons_stats[10];
static unsigned requests, masks, blocks, clears;
static bool touchOff;
static unsigned level = 900;
enum Mode { Immediate, RegisterRace, AfterBlock, Timeout, Error, LostKey, HeldKey };
static Mode mode;
static void hardware(){
    if(mode == Error) ui.failed = 1;
    else if(mode != Timeout) {
        ui.sleepActive = tb321fu_bl27::asleep(ui.target);
        ui.powerRevision = ui.target >> 32;
    }
    if(mode == LostKey) native_buttons_stats[0] = -9;
    if(mode == HeldKey) native_buttons_stats[3] = 1;
}
uint32_t tb321fu_bl_get_level() {return level;}
void tb321fu_bl_set_sleep(bool off){
    ++requests;
    tb321fu_bl27::setSleep(&ui.target,off);
    if(mode == Immediate) hardware();
}
void tb321fu_touch_set_sleep(bool off){++masks; touchOff=off;}
using event_t = void *;
enum {THREAD_UNINT, THREAD_AWAKENED, THREAD_CONTINUE_NULL};
static int current_thread(){return 1;}
static void assert_wait_timeout(event_t e,int,unsigned n,unsigned scale){
    assert(e == &ui.sleepActive && uint64_t(n)*scale == 200000000);
    if(mode == RegisterRace)hardware();
}
static void clear_wait(int,int){++clears;}
static void thread_block(int){++blocks; hardware();}
// METHODS
static void reset(){
    ui={};gSleep={};mode=Immediate;
    native_buttons_stats[0]=3; native_buttons_stats[3]=0;
    requests=masks=clears=blocks=0; touchOff=false;
}
int main(){
    for (Mode kind: {Immediate, RegisterRace, AfterBlock}) {
        reset(); mode=kind;
        assert(!changeDisplayPower(true));
        assert(gSleep.savedBacklight==level && gSleep.sleepCount==1 && touchOff);
        assert(!changeDisplayPower(true) && masks==1 && requests==1);
        assert(!changeDisplayPower(false) && !touchOff && !ui.sleepActive);
        assert(!changeDisplayPower(false) && masks==2 && requests==2);
        assert(gSleep.wakeCount==1 && gSleep.phase==TB_SLEEP_AWAKE);
        assert(blocks==(kind==AfterBlock?2u:0u) && clears==(kind==RegisterRace?2u:0u));
    }
    for(Mode kind: {Timeout,Error,LostKey,HeldKey}) {
        reset();mode=kind;
        assert(changeDisplayPower(true)<0 && !touchOff && !masks && !gSleep.sleepCount);
        assert(!tb321fu_bl27::asleep(ui.target));
    }
    reset();native_buttons_stats[0]=-9;
    assert(changeDisplayPower(true)<0 && !requests);
    reset();native_buttons_stats[3]=1;
    assert(changeDisplayPower(true)<0 && !requests);
    reset();tb321fu_bl_stage_live=-43;
    assert(changeDisplayPower(true)<0 && !touchOff);
    reset();tb321fu_bl_stage_live=3;
    assert(!changeDisplayPower(true) && touchOff);
    mode=Timeout;
    assert(changeDisplayPower(false)<0 && !touchOff && !gSleep.wakeCount);
    mode=AfterBlock;
    assert(!changeDisplayPower(false) && gSleep.wakeCount==1);
}
"""


class DisplaySleep(unittest.TestCase):
    def test_worker_ack_and_wake_source(self):
        bl = (ROOT / "package/Tb321fuBacklight.cpp").read_text()
        power = (ROOT / "package/Tb321fuPowerIdle.cpp").read_text()
        helper = bl[bl.index('extern "C" bool tb321fu_bl27_wait_for_power('):].split("\n#endif", 1)[0]
        coordinator = power[power.index("static bool wakeButtonsReady()"):].split("\n#endif", 1)[0]
        self.assertGreaterEqual(bl.count("thread_wakeup((event_t)&ui.sleepActive)"), 3)
        source = SOURCE.replace("// METHODS", helper + "\n" + coordinator)
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "sleep"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-Wno-pointer-bool-conversion", "-include", "initializer_list",
                            "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-Ipackage", "-x", "c++", "-", "-o", exe], env=env, cwd=ROOT,
                           input=source.encode(), check=True)
            subprocess.run([exe], env=env, check=True, timeout=15)
