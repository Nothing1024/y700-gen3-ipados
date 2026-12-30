# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check battery current publication on a host registry that can reject one key."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "package"
HOST = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#include "Tb321fuBatteryGet.h"
// CONTAINERS

constexpr auto kIOPMPSAmperageKey="Amperage", kIOPMPSCycleCountKey="CycleCount";
constexpr auto kIOPMPSTimeRemainingKey="TimeRemaining";
using IOReturn=int;
enum { kIOReturnSuccess, kIOReturnError, kIOReturnNoMemory, kIOReturnBadArgument };
bool sampleService, linked;
unsigned verifiedRound, guard;
struct { unsigned rounds,down; } counts;
void IOSimpleLockLock(unsigned) { assert(false); }
void IOSimpleLockUnlock(unsigned) { assert(false); }

struct OSDictionary : Dictionary {
    static OSDictionary *withCapacity(unsigned n) { assert(n==9); return new OSDictionary; }
    bool setObject(const OSSymbol *key, OSObject *value) {
        Dictionary::setObject(key,value);
        return true;
    }
    void release() { delete this; }
};

struct Tb321fuBattery : OSObject {
    OSDictionary held, visible, *properties=&held;
    bool registrationRequested=false, settingsChangedSinceUpdate=false;
    unsigned notifications=0, actions=0, failures=0;
    uint64_t instantBits=0;
    const char *failAlias=nullptr;
    bool failIterator=false;
    bool rejectAlias(const char *name) {
        if (!failAlias || strcmp(name,failAlias)) return false;
        failAlias=nullptr;
        return true;
    }
    enum { Standard=1, Instant=2 };
    OSSymbol installed{"BatteryInstalled"}, external{"ExternalConnected"}, charging{"IsCharging"},
             current{"CurrentCapacity"}, maximum{"MaxCapacity"}, voltage{"Voltage"}, time{kIOPMPSTimeRemainingKey};
    const OSSymbol *batteryInstalledKey=&installed, *externalConnectedKey=&external, *chargingKey=&charging,
                   *currentCapacityKey=&current, *maxCapacityKey=&maximum, *voltageKey=&voltage, *timeRemainingKey=&time;
    template <typename F>
    IOReturn runPropertyAction(F f,OSObject *self,void *arg) {
        ++actions;
        return f(self,arg,nullptr,nullptr,nullptr);
    }
    // SETTERS
    void setAmperage(int ma) { setNumber("Amperage",uint32_t(ma)); }
    void setCycleCount(unsigned n) { setNumber("CycleCount",n); }
    void setExternalChargeCapable(bool b) { setFlag("ExternalChargeCapable",b); }
    void setAdapterInfo(int n) { setNumber("AdapterInfo",n); }
    bool setProperty(const OSSymbol *k,OSObject *v) { return visible.setObject(k,v); }
    bool setProperty(const char *k,OSObject *v) {
        if (rejectAlias(k)) return false;
        visible.flags[k]=v;
        return true;
    }
    bool setProperty(const char *k,uint64_t v,unsigned bits) {
        if (!strcmp(k,"InstantAmperage")) {
            assert(bits==64);
            if (failures&Instant) { failures&=~Instant; return false; }
            instantBits=v;
        }
        visible.nums[k].value=uint32_t(v);
        return true;
    }
    OSObject *getProperty(const char *k) { return visible.getObject(k); }
    OSObject *getProperty(const OSSymbol *k) { return visible.getObject(k); }
    void removeProperty(const char *k) { visible.removeObject(k); }
    void removeProperty(const OSSymbol *k) { removeProperty(k->text); }
    void updateStatus() {
        if (!settingsChangedSinceUpdate || failIterator) return;
        for (auto &p:held.nums) {
            if (p.first=="Amperage" && (failures&Standard)) {
                failures&=~Standard;
                continue; // Failed write leaves the previous registry value intact.
            }
            if (!rejectAlias(p.first.c_str())) visible.nums[p.first]=p.second;
        }
        for (auto &p:held.flags) {
            if (!rejectAlias(p.first.c_str())) visible.flags[p.first]=p.second;
        }
        // This is what a synchronous client sees before publish() verifies
        // the registry. A missing optional value must not say the opposite.
        auto *external=getProperty("ExternalConnected");
        for (auto *key:{"AppleRawExternalConnected","ExternalChargeCapable"}) {
            auto *alias=getProperty(key);
            assert(!alias || alias==external);
        }
        assert(!getProperty("AdapterInfo") || matches("AdapterInfo",external==kOSBooleanTrue));
        ++notifications;
        settingsChangedSinceUpdate=false;
    }
    void registerService(unsigned flags) { assert(flags==kIOServiceSynchronous); }
    unsigned getState() { return kIOServiceRegisteredState; }
    // BOARD
};

void exercise(unsigned fault) {
    Tb321fuBattery b;
    Tb321fuBatteryReading r={{1,1,9900,4376000,1,2630,310000,52,6550000,6321000},(1u<<TbFields)-1};
    auto poll=[&] {
        assert(b.publish(r,99));
        assert(b.matches("CurrentCapacity",99) && b.matches("Temperature",2630));
        assert(b.getProperty("ExternalConnected")==kOSBooleanTrue);
        assert(b.getProperty("AppleRawExternalConnected")==kOSBooleanTrue);
        assert(b.getProperty("IsCharging")==kOSBooleanTrue);
        assert(b.getProperty("FullyCharged")==kOSBooleanFalse);
    };
    poll();
    assert(b.matches("Amperage",310) && b.matches("InstantAmperage",310));
    r.values[TbCurrent]=0;
    for (unsigned i=0;i<3;++i) {
        b.failures=fault;
        poll();
        assert(!b.failures);
        if (fault&b.Standard) {
            assert(!b.getProperty("Amperage") && !b.held.getObject("Amperage"));
        } else assert(b.matches("Amperage",0));
        if (fault&b.Instant) assert(!b.getProperty("InstantAmperage"));
        else assert(b.matches("InstantAmperage",0));
        assert(b.settingsChangedSinceUpdate);
    }
    const unsigned before=b.notifications;
    poll(); // The input has not changed since the failure.
    assert(b.notifications==before+1 && !b.settingsChangedSinceUpdate);
    assert(b.matches("Amperage",0) && b.matches("InstantAmperage",0) && !b.instantBits);
    for (unsigned i=0;i<128;++i) poll();
    assert(b.notifications==before+1);
    r.valid&=~(1u<<TbCurrent);
    poll();
    assert(!b.getProperty("Amperage") && !b.getProperty("InstantAmperage"));
    assert(!b.settingsChangedSinceUpdate);
    r.valid|=1u<<TbCurrent;
    r.values[TbCurrent]=-1251999;
    poll();
    assert(b.matches("Amperage",uint32_t(-1251)) && b.instantBits==uint64_t(-1251));
    assert(bool(b.actions)==bool(TB321FU_BATTERY_SNAPSHOT));
}
void exerciseCable(const char *fail,int onlineStatus,bool plug) {
    Tb321fuBattery b;
    auto poll=[&](bool online) {
        Tb321fuBatteryReading r={{online?onlineStatus:2,1,9900,4376000,int(online),2630,0,
                                  52,6550000,6321000},(1u<<TbFields)-1};
        assert(b.publish(r,99));
        auto check=[&](const char *name,bool value) {
            assert(b.getProperty(name)==(value?kOSBooleanTrue:kOSBooleanFalse));
        };
        check("ExternalConnected",online);
        check("IsCharging",online && onlineStatus==1);
        check("FullyCharged",online && onlineStatus==4);
        assert(b.matches("CurrentCapacity",99) && b.matches("Amperage",0));
    };
    poll(!plug);
    for (unsigned i=0;i<3;++i) {
        b.failAlias=fail;
        poll(plug);
        assert(!b.failAlias && !b.getProperty(fail) && b.settingsChangedSinceUpdate);
    }
    const unsigned before=b.notifications;
    for (unsigned i=0;i<128;++i) {
        poll(plug);
        assert(b.getProperty("AppleRawExternalConnected")==b.getProperty("ExternalConnected"));
        assert(b.getProperty("ExternalChargeCapable")==b.getProperty("ExternalConnected"));
        assert(b.matches("AdapterInfo",plug));
        assert(b.notifications==before+1 && !b.settingsChangedSinceUpdate);
    }
}
void exerciseTimeRemaining() {
    Tb321fuBattery b;
    Tb321fuBatteryReading r={{1,1,9900,4376000,1,2630,0,52,6550000,6321000},(1u<<TbFields)-1};
    for (unsigned i=0;i<3;++i) {
        b.failAlias=kIOPMPSTimeRemainingKey;
        assert(b.publish(r,99)==!TB321FU_BATTERY_SNAPSHOT);
        assert(!b.failAlias && !b.getProperty(kIOPMPSTimeRemainingKey));
        assert(b.settingsChangedSinceUpdate);
        assert(b.getProperty("ExternalConnected")==kOSBooleanTrue);
        assert(b.getProperty("IsCharging")==kOSBooleanTrue);
    }
    const unsigned before=b.notifications;
    for (unsigned i=0;i<128;++i) {
        assert(b.publish(r,99));
        assert(b.matches(kIOPMPSTimeRemainingKey,0xffff));
        assert(b.notifications==before+1 && !b.settingsChangedSinceUpdate);
    }
}
void exerciseCycleCount(unsigned count,bool recover) {
    Tb321fuBattery b;
    Tb321fuBatteryReading r={{1,1,9900,4376000,1,2630,0,52,6550000,6321000},(1u<<TbFields)-1};
    if (recover) {
        assert(b.publish(r,99) && b.matches("CycleCount",52));
        r.valid&=~(1u<<TbCycleCount);
        assert(b.publish(r,99) && !b.getProperty("CycleCount"));
        r.valid|=1u<<TbCycleCount;
    }
    r.values[TbCycleCount]=int(count);
    b.failAlias="CycleCount";
    assert(b.publish(r,99) && !b.failAlias && !b.getProperty("CycleCount"));
    const unsigned before=b.notifications;
    for (unsigned i=0;i<128;++i) {
        assert(b.publish(r,99) && b.matches("CycleCount",count));
        assert(b.notifications==before+1 && !b.settingsChangedSinceUpdate);
    }
}
void exerciseInterruptedPublication(bool rising) {
    Tb321fuBattery b;
    Tb321fuBatteryReading low={{1,1,9900,4376000,1,2630,591000,52,6550000,6321000},(1u<<TbFields)-1};
    Tb321fuBatteryReading high=low;
    high.values[TbStatus]=4;
    high.values[TbCapacity]=10000;
    high.values[TbCurrent]=-1298000;
    const auto &prior=rising?low:high, &next=rising?high:low;
    assert(b.publish(prior,rising?99:100));
    const unsigned before=b.notifications;
    b.failIterator=true; // updateStatus returns without copying or notifying.
    for (unsigned i=0;i<3;++i) {
        assert(!b.publish(next,rising?100:99));
        assert(b.notifications==before && b.settingsChangedSinceUpdate);
        assert(b.matches("CurrentCapacity",rising?99:100));
        assert(!b.getProperty("AppleRawCurrentCapacity"));
        assert(b.matches("AppleRawMaxCapacity",6321) && b.matches("DesignCapacity",6550));
        assert(!b.getProperty("Amperage") || !b.getProperty("InstantAmperage"));
    }
    b.failIterator=false;
    for (unsigned i=0;i<128;++i) {
        assert(b.publish(next,rising?100:99));
        assert(b.notifications==before+1 && !b.settingsChangedSinceUpdate);
        assert(b.matches("AppleRawCurrentCapacity",rising?6321:6257));
        assert(b.matches("Amperage",uint32_t(rising?-1298:591)));
        assert(b.matches("InstantAmperage",uint32_t(rising?-1298:591)));
    }
}
int main() {
    for (bool rising:{false,true}) exerciseInterruptedPublication(rising);
    for (auto count:{0u,53u})
        for (bool recover:{false,true}) exerciseCycleCount(count,recover);
    exerciseTimeRemaining();
    for (auto *key:{"AppleRawExternalConnected","ExternalChargeCapable","AdapterInfo"})
        for (auto status:{1,3,4})
            for (bool plug:{false,true}) exerciseCable(key,status,plug);
    exercise(Tb321fuBattery::Standard);
    exercise(Tb321fuBattery::Instant);
    exercise(Tb321fuBattery::Standard|Tb321fuBattery::Instant);
}
"""


def unit():
    driver = (PKG / "Tb321fuBattery.cpp").read_text()
    mocks = (ROOT / "tests/test-round9-battery.cpp").read_text()

    def section(text, begin, end):
        start = text.index(begin)
        return text[start:text.index(end, start)]

    containers = section(mocks, "struct OSObject {", "struct OSSerialize {")
    setters = section(mocks, "void setFlag(", "void updateStatus()")
    snapshot = "#if defined(TB321FU_BATTERY_SNAPSHOT) && TB321FU_BATTERY_SNAPSHOT"
    board = (section(driver, "bool temperatureValid(", "void observe(")
             + section(driver, snapshot + "\n    // The worker", "public:\n    // The base class")
             + section(driver, snapshot + "\n    enum Disposition", "\n};\nOSDefineMetaClassAndStructors"))
    return (HOST.replace("// CONTAINERS", containers).replace("// SETTERS", setters)
            .replace("// BOARD", board))


class BatteryCurrent(unittest.TestCase):
    def test_failed_current_writes_and_identical_retry(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        for snapshot in (0, 1):
            with self.subTest(snapshot=snapshot), tempfile.TemporaryDirectory() as td:
                binary = Path(td) / "current"
                subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                                "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                "-fno-omit-frame-pointer", "-DTB321FU_IPADOS27=1",
                                f"-DTB321FU_BATTERY_SNAPSHOT={snapshot}", "-I", str(PKG),
                                "-x", "c++", "-", "-o", str(binary)], input=unit(), text=True,
                               cwd=td, env=env, check=True, timeout=30)
                subprocess.run([str(binary)], cwd=td, env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
