# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay publication races inside the real iPadOS governor's temperature loads."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"

REPLAY = r"""
#include <cassert>
#include <cstdint>
#include "PadThermal.h"

constexpr unsigned kDomains = 4;
volatile uint32_t tb321fu_thermal_stage, tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];

struct Sample {
    int32_t d0, d1, d2, d3, cpuss, other;
};
constexpr Sample oldRail = {60000,92900,93000,70000,75000,80000};
constexpr Sample newRail = {60000,93000,92900,70000,75000,80000};
static unsigned loads, sequenceLoads;
static void (*afterLoad)(unsigned);

static void writeGroups(Sample s) {
    const int32_t next[] = {s.d0,s.d1,s.d2,s.d3,s.cpuss,110000,115000,s.other};
    for (unsigned g=0; g<PAD_THERMAL_GROUPS; ++g)
        __atomic_store_n(&tb321fu_thermal_now[g], next[g], __ATOMIC_RELEASE);
}
static void publish(Sample s) {
    __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_ACQ_REL);
    writeGroups(s);
    __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_RELEASE);
}
static int32_t observedLoad(volatile int32_t *p, int order) {
    assert(order == __ATOMIC_ACQUIRE);
    const int32_t v = __atomic_load_n(p, __ATOMIC_ACQUIRE);
    ++loads;
    assert(loads <= 12);
    if (afterLoad) afterLoad(loads);
    return v;
}
static uint32_t observedLoad(volatile uint32_t *p, int order) {
    assert(order == __ATOMIC_ACQUIRE);
    if (p == &tb321fu_thermal_sequence) ++sequenceLoads;
    else assert(p == &tb321fu_thermal_stage);
    return __atomic_load_n(p, __ATOMIC_ACQUIRE);
}
// READER

// The same cap calculation is used on a synthetic mixed tuple and on
// the two complete snapshots bracketing the publication.
static unsigned cap(const int32_t *domTempMc, unsigned d=2, int32_t cpuss=75000,
                    bool crit=false, int32_t battMc=30000, bool lpm=false) {
    const bool multiCoreHeavy = true, earlyApc1 = false;
    struct { unsigned count, khz[1]; } l{1, {2700000}};
    // POLICY
    return capPct;
}

static int32_t tick(GovernorThermals &thermal, unsigned expectedLoads, void (*hook)(unsigned)=nullptr) {
    loads=sequenceLoads=0;
    afterLoad=hook;
    int32_t lastMaxCpuTempMc = 0;
    // TICK
    assert(loads == expectedLoads && sequenceLoads == expectedLoads/3);
    assert(otherMc == thermal.other);
    return lastMaxCpuTempMc;
}
int main() {
    GovernorThermals state = {};
    publish(oldRail);
    assert(tick(state,0) == 0); // mapping not published
    tb321fu_thermal_stage=1;
    assert(tick(state,6) == 93000 && cap(state.domain) == 68);
    tb321fu_thermal_stage=2;
    const int32_t mixed[] = {60000,oldRail.d1,newRail.d2,70000};
    assert(cap(mixed) == 76);
    // Publish a new round immediately after D1. The old driver used
    // D1 from the previous round and D2 from the next round.
    tb321fu_thermal_sequence=UINT32_MAX-1;
    assert(tick(state,12,[](unsigned n){ if(n==2) publish(newRail); }) == 93000);
    assert(!tb321fu_thermal_sequence && state.domain[1]==93000 && state.domain[2]==92900);
    assert(cap(state.domain) == 68);
    // A preempted writer must never cause a spin or erase an old ceiling.
    ++tb321fu_thermal_sequence;
    writeGroups({78000,70000,70000,71000,96000,80000});
    assert(tick(state,12,[](unsigned n){
        if(n==6) writeGroups({50000,50000,97000,51000,55000,99000});
    }) == 97000);
    assert(state.domain[0]==78000 && state.domain[1]==93000 && state.domain[2]==97000);
    assert(state.domain[3]==71000 && state.cpuss==96000 && state.other==99000);
    assert(cap(state.domain)==55 && cap(state.domain,3,state.cpuss)==76);
    assert(cap(state.domain,2,state.cpuss,true)==1);
    assert(cap(state.domain,2,state.cpuss,false,49000)==35);
    ++tb321fu_thermal_sequence;
    // Conflict twice, even at both ends. Stale, missing and out-of-range
    // reads cannot mask a hotter previously seen sensor.
    assert(tick(state,12,[](unsigned n){
        if(n==1) publish({0,95000,0,0,0,150000});
        if(n==10) publish({0,0,0,0,PAD_THERMAL_NONE,0});
    }) == 97000);
    assert(state.domain[1]==95000 && state.domain[2]==97000);
    assert(state.cpuss==96000 && state.other==99000);
    tb321fu_thermal_stage=0x11;
    assert(tick(state,0)==97000);
    tb321fu_thermal_stage=2;
    // A complete cooler retry clears the temporary maxima immediately.
    assert(tick(state,12,[](unsigned n){
        if(n==6) publish({PAD_THERMAL_NONE,60000,68000,65000,72000,75000});
    }) == 72000);
    assert(state.domain[0]==0 && state.domain[1]==60000 && state.domain[2]==68000);
    assert(state.cpuss==72000 && state.other==75000 && cap(state.domain)==100);
    assert(tick(state,6)==72000);
}
"""


class GovernorThermalSnapshot(unittest.TestCase):
    def test_hotspot_moves_between_reads(self):
        source = (PACKAGE / "Tb321fuCpuFreq.cpp").read_text()

        def block(first, last):
            a = source.index(first)
            return source[a:source.index(last, a)]

        reader = block("struct GovernorThermals {", "#endif")
        policy = block("unsigned capPct = 100u;", "if (d > 0 && capPct")
        tick = block("readGovernorThermals(thermal);", "#else") + "lastMaxCpuTempMc = maxCpuTempMc;"
        program = (REPLAY.replace("// READER", reader.replace("__atomic_load_n(", "observedLoad("))
                   .replace("// POLICY", policy).replace("// TICK", tick))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "thermal-snapshot"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-DTB321FU_IPADOS27=1", "-I", PACKAGE, "-x", "c++",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-", "-o", exe],
                           cwd=work, input=program, text=True, env=env, check=True, timeout=30)
            subprocess.run([exe], cwd=work, check=True, env=env, timeout=10)


if __name__ == "__main__":
    unittest.main()
