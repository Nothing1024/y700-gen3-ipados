# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the board GET loop and publication gate with a synchronous fake transport."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PKG = Path(__file__).resolve().parents[1] / "package"

HOST = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "Tb321fuBatteryGet.h"
#include "Tb321fuPowerProto.h"

using wait_result_t = int;
struct ShengAdspChannel {};
struct IOSimpleLock { bool held; } lock;
void IOSimpleLockLock(IOSimpleLock *p) { assert(!p->held); p->held=true; }
void IOSimpleLockUnlock(IOSimpleLock *p) { assert(p->held); p->held=false; }
int current_thread() { return 1; }
void thread_set_thread_name(int, const char *) {}
void thread_terminate(int) { abort(); }
void IOSleep(unsigned);
uint64_t mach_continuous_time() { return 123; }
constexpr int PAD_THERMAL_NONE=INT32_MIN;
int32_t tb321fu_battery_temp_mc=PAD_THERMAL_NONE;
bool tb321fu_thermal_battery_sample(int, uint64_t) { assert(lock.held); return true; }
unsigned tb321fu_smc_calls_count() { return 0; }
bool sendBatterySet(unsigned, uint32_t, uint32_t, uint32_t) { abort(); }
int compact=-1;
void tb321fu_ipados27_power_battery(const Tb321fuBatteryReading *r) {
    assert(lock.held);
    compact=tb321fu_battery_percent(r)<0 ? -1 : r->values[TbStatus];
}
// DRIVER CALLBACKS

enum Result { Ok, Fail, Down, Reconnect, ReconnectFail };
struct Round {
    int status, online, stage;
    unsigned sleep;
    Result result=Ok;
};
constexpr bool mobile=TB321FU_IPADOS27;
constexpr int recovered=mobile?4:3;
// An online value of -1 omits the USB reply, leaving the real GET to time out.
const Round rounds[]={
    {1,1,3,2000}, {1,1,-4,10000,Fail}, // Allocation alone cannot qualify the link.
    {1,-1,-3,2000}, {1,1,3,2000}, {1,1,4,10000},
    {3,-1,-3,2000}, {3,1,recovered,2000},
    {4,-1,-3,2000}, {4,1,recovered,2000},
    {2,-1,-3,2000}, {2,0,recovered,2000},
    {1,0,-3,2000}, // Inconsistent charging without USB must never be published.
    {1,1,mobile?-4:3,2000,Fail}, {1,-1,-3,2000}, {1,1,recovered,2000},
    {1,1,4,10000},
#if TB321FU_IPADOS27
    {1,1,2,10000,Down}, // Return success while the link is down.
    {3,1,3,2000}, {3,1,2,10000,ReconnectFail},
    {4,1,3,2000}, {4,-1,-3,2000}, {4,1,3,2000}, {4,1,4,10000},
    {2,0,2,10000,Reconnect}, // Return success after a new link came up.
    {2,0,3,2000}, {2,-1,-3,2000}, {2,0,3,2000}, {2,0,4,10000},
    {1,-1,-3,2000}, {1,1,4,2000},
#endif
};
unsigned step, calls, expectedCalls, timeouts;
int successes, failures, lastStatus, lastOnline;

#if TB321FU_IPADOS27
int tb321fu_adsp_send_battery_get(ShengAdspChannel *, const uint8_t *frame, unsigned n, unsigned epoch) {
    assert(epoch==generation);
#else
int sheng_adsp_send(ShengAdspChannel *, const uint8_t *frame, unsigned n) {
#endif
    assert(!lock.held && n==TbMessage && wanted<TbFields);
    const Round &r=rounds[step];
    if (wanted==TbOnline && r.online<0) return 0;
    const int values[TbFields]={r.status,1,9900,4382999,r.online,2510,-1097999,52,6550000,6321000};
    uint8_t response[TbMessage];
    const uint32_t words[]={TbBatteryOwner,1u,tb321fu_battery_word(frame+8),
        tb321fu_battery_word(frame+16),uint32_t(values[wanted]),0u};
    for (unsigned j=0;j<n;++j) response[j]=uint8_t(words[j/4] >> ((j%4)*8));
    onMessage(nullptr,response,n);
    return 0;
}
struct IOService {
    static IOService *getPlatform() { static IOService p; return &p; }
};
struct Tb321fuBattery {
    bool init() { assert(!lock.held); return true; }
    bool attach(IOService *) { return true; }
    bool start(IOService *) { return true; }
    void detach(IOService *) {}
    void setName(const char *) {}
    enum Disposition { First, Grouped, Same };
    bool publish(const Tb321fuBatteryReading &r,unsigned pct,Disposition *kind=nullptr) {
        assert(!lock.held && pct==99 && tb321fu_battery_percent(&r)==99);
        ++calls;
        if (kind) *kind=Grouped;
        const Result result=rounds[step].result;
        if (result==Down || result==Reconnect || result==ReconnectFail) {
            onState(nullptr,0);
            if (result!=Down) onState(nullptr,1);
        }
        if (result==Fail || result==ReconnectFail) return false;
        lastStatus=r.values[TbStatus];
        lastOnline=r.values[TbOnline];
        return true;
    }
} service;
#define OSTypeAlloc(T) (&service)
#define OSSafeReleaseNULL(x) ((x)=nullptr)
// DRIVER WORKER

struct Stop {};
void IOSleep(unsigned ms) {
    assert(!lock.held);
    if (ms==5) return;
    if (ms==500) {
        assert(!linked && step && rounds[step-1].result==Down);
        onState(nullptr,1);
        return;
    }
    const Round &r=rounds[step];
    assert(ms==r.sleep && counts.rounds==step+1 && counts.sent==(step+1)*TbFields);
    if (r.online<0) ++timeouts;
    assert(counts.timeout==timeouts && !chgLimitCmdSent);
    if (r.stage==4 || r.stage==-4 || r.stage==2) ++expectedCalls;
    if (r.stage==4) {
        ++successes;
        assert(lastStatus==r.status && lastOnline==r.online);
    }
    if (r.stage==-4) ++failures;
    assert(calls==expectedCalls && counts.stage==r.stage);
    assert(counts.published==successes && counts.failedPublications==unsigned(failures));
#if TB321FU_BATTERY_SNAPSHOT
    assert(counts.snapshot.grouped==unsigned(successes));
#endif
    if (r.stage==2) {
        assert(linked==(r.result!=Down));
        assert(!counts.last.valid && counts.percent==-1 && compact==-1);
        for (int value:counts.last.values) assert(!value);
        char report[512]={};
        assert(tb321fu_battery_perf_report(report,sizeof report));
        assert(strstr(report,"stage=2 pct=-1 status=0") && strstr(report,"valid=0x0 "));
    } else {
        assert(counts.percent==(r.stage==-3?-1:99));
        if (mobile) assert(compact==(r.stage==-3?-1:r.status));
    }
    if (++step==sizeof(rounds)/sizeof(*rounds)) throw Stop{};
}
int main() {
    guard=&lock;
    mode=2;
    onState(nullptr,1);
    try { batteryWorker(nullptr,0); abort(); } catch (const Stop &) {}
    assert(!lock.held && successes>0 && failures>0 && timeouts>0);
}
"""


def translation_unit():
    code = (PKG / "Tb321fuBattery.cpp").read_text()

    def part(start, end):
        pos = code.index(start)
        return code[pos:code.index(end, pos)]

    def function(prefix):
        return part(prefix, "\n}") + "\n}\n"

    callbacks = (part("struct Stats {", "// A process name") + "\nunsigned verifiedRound;\n"
                 + function("void onState(") + function("void onMessage("))
    worker = (function("bool query(") + function("void batteryWorker(")
              + function('extern "C" unsigned tb321fu_battery_perf_report('))
    return HOST.replace("// DRIVER CALLBACKS", callbacks).replace("// DRIVER WORKER", worker)


class BatteryRecovery(unittest.TestCase):
    def check_worker(self, mobile, snapshot):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "test"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-fno-omit-frame-pointer", f"-DTB321FU_IPADOS27={int(mobile)}",
                            f"-DXNU_TARGET_OS_OSX={int(not mobile)}",
                            f"-DTB321FU_BATTERY_SNAPSHOT={int(snapshot)}", "-I", str(PKG),
                            "-x", "c++", "-", "-o", str(binary)], input=translation_unit(),
                           env=env, text=True, cwd=td, check=True, timeout=45)
            subprocess.run([str(binary)], env=env, cwd=td, check=True, timeout=10)

    def test_ipados27_recovery_and_stale_publication(self):
        self.check_worker(True, False)

    def test_ipados27_snapshot_counts_only_current_publications(self):
        self.check_worker(True, True)

    def test_macos_keeps_two_adjacent_rounds(self):
        self.check_worker(False, False)


if __name__ == "__main__":
    unittest.main()
