# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host TSENS and battery checks with simulated time, registers and replies."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
STUBS = r"""
#include "PadThermal.h"
#include <cassert>
#include <cstring>
volatile uint32_t tb321fu_thermal_stage, tb321fu_thermal_samples, tb321fu_thermal_over_crit;
volatile uint32_t tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS], tb321fu_thermal_peak[PAD_THERMAL_GROUPS];
volatile uint8_t gBusy;
uint32_t gTm[PAD_THERMAL_CONTROLLERS], gValidMask[PAD_THERMAL_CONTROLLERS];
uint32_t gOver[PAD_THERMAL_CONTROLLERS], gDieCritStreak, reads;
using thread_call_t = void *;
uint64_t ticks;
void (*interleave)();
uint64_t mach_continuous_time() {
    if (interleave) {
        auto callback=interleave;
        interleave=nullptr;
        callback();
    }
    return ticks;
}
void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t * 2; }
unsigned packTrips, dieTrips;
void triggerCriticalHalt(const char *why, int32_t mc) {
    if (!strcmp(why,"battery-54C")) {
        assert(mc>=54000 && mc<=90000);
        ++packTrips;
    } else ++dieTrips;
}
uint32_t status = PAD_THERMAL_STATUS_VALID | 350u;
uint32_t rd(uint32_t, uint32_t) { ++reads; return status; }
"""
CASES = r"""
volatile int32_t tb321fu_battery_temp_mc = PAD_THERMAL_NONE;
int main() {
    const uint32_t unavailable[] = {0, 0x10, 0x11, 0x12, 3, UINT32_MAX};
    for (uint32_t stage : unavailable) {
        tb321fu_thermal_stage = stage;
        tb321fu_thermal_sample();
        if (reads || gBusy || tb321fu_thermal_samples || tb321fu_thermal_sequence ||
            tb321fu_thermal_stage != stage) return 1;
    }
    tb321fu_thermal_stage = 1;
    for (unsigned i = 1; i <= 2; ++i) {
        tb321fu_thermal_sample();
        if (reads != i * 44 || gBusy || tb321fu_thermal_samples != i || tb321fu_thermal_sequence != i * 2 ||
            tb321fu_thermal_stage != 2 || tb321fu_thermal_now[PAD_TG_GPU] != 35000) return 2;
    }
}
"""

BATTERY = r"""
#include "Tb321fuBatteryGet.h"
constexpr uint64_t second = 500000000;
volatile int32_t tb321fu_battery_temp_mc = PAD_THERMAL_NONE;
using IOSimpleLock = int;
struct ShengAdspChannel {};
bool locked, currentTemp;
unsigned verifiedRound;
void IOSimpleLockLock(int *) { assert(!locked); locked=true; }
void IOSimpleLockUnlock(int *) { assert(locked); locked=false; }
void tb321fu_ipados27_power_battery(const Tb321fuBatteryReading *r) {
    assert(locked);
    currentTemp = r && (r->valid & (1u<<TbTemperature));
}
// CALLBACKS
void reply(uint64_t time, int mc100, uint64_t delay=0, bool badPack=false, bool reconnect=false) {
    const unsigned epoch=generation, consecutive=0;
    ticks=time;
    Tb321fuBatteryReading reading={{2,1,4900,3800000,0},31};
    if (badPack) reading.valid &= ~(1u<<TbVoltage);
    response=0;
    wanted=TbTemperature;
    if (mc100!=PAD_THERMAL_NONE) {
        const uint32_t frame[] = {TbBatteryOwner,1,TbBatteryGet,tb321fu_battery_property(TbTemperature),
                                  static_cast<uint32_t>(mc100),0};
        onMessage(nullptr,reinterpret_cast<const uint8_t *>(frame),sizeof(frame));
        assert(response==1 && temperatureReply==time);
        reading.values[TbTemperature]=answer;
        reading.valid|=1u<<TbTemperature;
    }
    ticks+=delay;
    if (reconnect) {onState(nullptr,0);onState(nullptr,1);}
    do {
        // ROUND
        IOSimpleLockUnlock(guard);
    } while (false);
    assert(!locked && !temperatureReply);
}
int main() {
    tb321fu_thermal_stage=2;
    onState(nullptr,1);
    reply(second,5400);
    assert(currentTemp && tb321fu_battery_temp_mc==54000);
    for (unsigned i=1;i<=60;++i) {
        ticks=i*second;
        tb321fu_thermal_sample();
    }
    assert(!packTrips && !dieTrips && reads==60*44);
    reply(61*second,5500);
    tb321fu_thermal_sample();
    assert(!packTrips); // long gap
    reply(71*second,5500);
    reply(81*second,2000,0,false,true); // an old generation's cool reply
    assert(!currentTemp && tb321fu_battery_temp_mc==55000);
    reply(91*second,5500);
    tb321fu_thermal_sample();
    assert(!packTrips);
    reply(101*second,5400);
    reply(111*second,PAD_THERMAL_NONE);
    assert(!currentTemp && tb321fu_battery_temp_mc==54000);
    reply(121*second,5400);
    tb321fu_thermal_sample();
    assert(!packTrips);
    reply(131*second,2000,0,true);
    assert(!currentTemp && tb321fu_battery_temp_mc==54000);
    reply(141*second,9001);
    assert(!currentTemp && tb321fu_battery_temp_mc==54000);
    reply(151*second,2000,5*second+1);
    assert(!currentTemp && tb321fu_battery_temp_mc==54000);
    reply(161*second,4550,5*second);
    onState(nullptr,0);
    assert(!currentTemp && tb321fu_battery_temp_mc==45500);
    onState(nullptr,1);
    reply(171*second,3000);
    assert(currentTemp && tb321fu_battery_temp_mc==30000);
    onState(nullptr,0);
    assert(!currentTemp && tb321fu_battery_temp_mc==PAD_THERMAL_NONE);
    onState(nullptr,1);

    reply(181*second,9000);
    reply(191*second,5400);
    reply(201*second,5399);
    reply(211*second,5400);
    reply(221*second,5400);
    reply(231*second,5400);
    ticks=241*second;
    tb321fu_thermal_sample();
    assert(!packTrips); // 30 seconds on the clock, only 20 observed
    reply(ticks,5400);
    tb321fu_thermal_sample();
    assert(packTrips==1);
    interleave=[](){onState(nullptr,0);};
    tb321fu_thermal_sample(); // invalidated during the read
    assert(packTrips==1 && !currentTemp && tb321fu_battery_temp_mc==54000);

    onState(nullptr,1);
    reply(251*second,5400);
    reply(271*second,5400);
    reply(281*second,5400);
    ticks+=20*second+1;
    tb321fu_thermal_sample();
    assert(packTrips==1); // expired before sampling
    reply(ticks,5400);
    reply(ticks,3000); // duplicate timestamp cannot remove an existing ceiling
    assert(!currentTemp && tb321fu_battery_temp_mc==54000);
    reply(300*second,5400);
    assert(!tb321fu_thermal_battery_sample(20000,ticks+1));
    assert(tb321fu_battery_temp_mc==54000);
    status=PAD_THERMAL_STATUS_VALID | 1120u;
    for (unsigned i=0;i<3;++i) tb321fu_thermal_sample();
    assert(dieTrips==1 && packTrips==1 && !gBusy && !(tb321fu_thermal_sequence&1));
}
"""


class ThermalSamplerTests(unittest.TestCase):
    def run_host(self, cases):
        # Compile the actual sampler without the IOKit mapping and worker code.
        driver = (PACKAGE / "PadThermal.cpp").read_text()
        constants = driver[driver.index('uint64_t gBattCritStartNs'):driver.index('void criticalHaltCb')]
        start = driver.index('#if defined(TB321FU_IPADOS27)', driver.index('} // namespace'))
        end = driver.index('extern "C" void tb321fu_thermal_start(void)', start)
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as workdir:
            exe = Path(workdir) / "thermal"
            subprocess.run(
                [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                 "-DTB321FU_IPADOS27=1", "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                input=STUBS + constants + driver[start:end] + cases, text=True, check=True, env=env,
            )
            subprocess.run([str(exe)], check=True, env=env, cwd=workdir, timeout=15)

    def test_no_access_before_all_controllers_are_mapped(self):
        self.run_host(CASES)

    def test_battery_critical_needs_continuous_fresh_same_channel_replies(self):
        driver = (PACKAGE / "Tb321fuBattery.cpp").read_text()
        parts = (driver[driver.index('struct Stats'):driver.index('tb321fupower::TbChargeLimitState')] +
                 driver[driver.index('void onState('):driver.index('bool sendBatterySet(')])
        start = driver.index('const int percent=tb321fu_battery_percent', driver.index('void batteryWorker('))
        end = driver.index('counts.stage=percent', start)
        self.run_host(BATTERY.replace('// CALLBACKS', parts).replace('// ROUND', driver[start:end]))


if __name__ == "__main__":
    unittest.main()
