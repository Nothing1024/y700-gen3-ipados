# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the actual CPU, L3 and DDR vote logic on simulated level tables."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CapTest(unittest.TestCase):
    def test_unavailable_domain_invalidates_full_window(self):
        driver = (ROOT / "package/Tb321fuCpuFreq.cpp").read_text()
        tick = driver[driver.index("const uint32_t actualKHz ="):driver.index(
            "__atomic_store_n(&tb321fu_cpu_speed_limit_pct, effectiveSpeedLimitPct")]
        finish = driver[driver.index("if (winNs >= 5000000000ull)"):].split(
            "winNs = 0;", 1)[0] + "winNs = 0; }"
        code = r"""
#include <cassert>
#include <cstdint>
enum { kDomains=4 };
unsigned publications;
static void publishGovernorWindow(int, uint64_t, uint64_t) { assert(false); }
void tb321fu_ipados27_power_cpu(uint32_t *mhz, uint32_t *busy) {
    for(unsigned d=0;d<kDomains;++d) {
        bool missing = publications==0 && d!=0;
        assert(mhz[d]==(missing ? 0u : 1000u) && busy[d]==(missing ? 0u : 50u));
    }
    ++publications;
}
int main(){
    const bool observeGovernor=false;
    const int watch=0;
    const uint64_t t=0;
    uint32_t validWindow=15;
    uint64_t winNs=0, khzNs[4]={}, busyNs[4]={}, busy[]={500,500,500,500};
    uint32_t changes[4]={}, gGovChanges[4], gGovMeanMHz[4], gGovMeanBusy[4], cur[4]={};
    struct {uint32_t khz[1];} l{{1000000}};
    for(unsigned i=0;i<10;++i) {
        uint64_t ns=1000000000ull;
        winNs+=ns;
        uint32_t integrated=0;
        if(i==3)validWindow &= ~8u; // CPU sample dropped for domain 3
        for(unsigned d=0;d<4;++d) {
            if(i==1 && d==1)continue; // EPSS unavailable
            if(i==4 && d==2)continue; // no usable level
            uint32_t stateKHz = i%2 ? 1000000 : 0;
            // TICK
        // FINISH
    }
    assert(publications==2 && !winNs && validWindow==15 && !gGovChanges[0]);
}
""".replace("// TICK", tick).replace("// FINISH", finish)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "window"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-DTB321FU_IPADOS27=1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", exe],
                           input=code.encode(), env=env, check=True)
            subprocess.run([exe], check=True, timeout=15, env=env)

    def test_caps_precede_demand_hysteresis(self):
        driver = (ROOT / "package/Tb321fuCpuFreq.cpp").read_text()

        def part(start, end):
            i = driver.index(start)
            return driver[i:driver.index(end, i)]

        pieces = [
            part("const bool firstVote =", "unsigned want = l.count"),
            part("bool clampedDown =", "const uint32_t actualKHz"),
            part("if (gL3Enable && gL3.va &&", "// Dynamic CPU LPDDR"),
            part("unsigned wantDdr =", "if (winNs >="),
        ]
        code = r"""
#include <cassert>
#include <cstdint>
struct Levels {
    unsigned count = 10;
    unsigned khz[10] = {100,200,300,400,500,600,700,800,900,1000};
};
struct Window {unsigned usableRows = 10, va = 1, preKHz = 0, dcvsCtrl = 0;};
static unsigned rd32(unsigned,unsigned) {return 1;}
static void buildLevels(Window &, Levels &, bool) { assert(false); }
enum { kRegDomainState=1, kXoKHz=1, kRegEnable=1, kRegDcvsCtrl=1, PAD_THERMAL_NONE=-999999 };
template<bool kImmediateCeilings>
void run(bool fresh, bool crit, bool lpm, int battMc, int otherMc, unsigned load, unsigned capPct,
         unsigned expectedCpu, unsigned expectedL3, unsigned expectedDdr) {
    Levels l, gL3Levels;
    Window w, gL3;
    unsigned cur[1]={9}, changes[1]={}, down[1]={}, downHold=3, curL3=9, downL3=0, downDdr=0;
    unsigned cpuCalls=0, l3Calls=0, kDomainCpus[1]={2};
    bool ready[1]={!fresh}, l3Ready=!fresh, gL3Enable=true, gDdrEnable=true;
    bool touchActive=false, multiCoreHeavy=false;
    int maxCpuTempMc=35000;
    unsigned ewmaBusy[1]={load},busPBusy=load;
    struct {bool ready; unsigned curLevel;} gDdr{true,9};
    auto setDomainLevel=[&](unsigned d,unsigned at){assert(cur[d]==at); ++cpuCalls;};
    auto setL3Level=[&](unsigned at){assert(curL3==at); ++l3Calls;};
    auto setCpuDdrLevel=[&](unsigned at){gDdr.curLevel=at;};
    auto IOLockUnlock=[](int){};
    int gLock=0;
    for(unsigned d=0;d<1;++d) {
        // INIT
        unsigned want=load ? 9 : 0;
        // CPU
    }
    // CACHE
    // DDR
    assert(cur[0]==expectedCpu && curL3==expectedL3 && gDdr.curLevel==expectedDdr);
    if(fresh && kImmediateCeilings) assert(cpuCalls==1 && l3Calls==1);
}
int main(){
    for (bool fresh : {true,false}) {
        run<true>(fresh,true,false,30000,35000,1000,1,0,0,0);
        run<true>(fresh,false,true,30000,35000,1000,60,5,5,4);
        run<true>(fresh,false,false,49000,35000,1000,35,2,3,2);
        run<true>(fresh,false,false,30000,100000,1000,45,3,4,4);
        run<true>(fresh,false,false,49000,35000,0,35,0,0,0);
        run<true>(fresh,false,false,30000,35000,1000,100,9,9,9);
    }
    // No limit exceeded: first low-load sample must not trigger an early drop.
    run<true>(false,false,false,30000,35000,0,100,9,9,9);
    // Ensure that the iPadOS branch alone opts into immediate ceilings.
    run<false>(false,false,false,49000,35000,0,35,9,9,9);
}
"""
        for tag, piece in zip(("INIT", "CPU", "CACHE", "DDR"), pieces):
            code = code.replace("// " + tag, piece)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "caps"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["clang++", "-include", "initializer_list", "-std=c++17", "-Wall",
                            "-Wextra", "-Werror", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", exe],
                           input=code.encode(), env=env, check=True)
            subprocess.run([exe], check=True, timeout=15, env=env)
