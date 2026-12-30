# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the DPU standby votes in memory with independent wire-word expectations."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def function(source, declaration):
    start = source.index(declaration)
    return source[start:source.index('\n}', start) + 2]


def source(pkg):
    power = (pkg / 'Tb321fuDpuPower.cpp').read_text()
    vote = (pkg / 'PadRpmhVote.cpp').read_text()
    # Include only the operating-point table, arithmetic and decision logic.
    # All resource IDs, locking and transports belong to this host fixture.
    pure = '\n'.join((
        power[power.index('struct MdpOpp {'):power.index('struct MmioWin {')],
        function(vote, 'extern "C" uint32_t opd2404_rpmh_arc_index('),
        function(vote, 'extern "C" uint32_t opd2404_rpmh_encode_bcm('),
        function(power, 'static bool voteDpuRpmh('),
        function(power, 'static bool voteDisplayDdrFloor('),
        function(power, 'extern "C" void tb321fu_dpu_power_set_standby('),
    ))
    return HOST.replace('// INSERT DECISIONS', pure)


HOST = r'''
#include <cassert>
#include <cstring>
#include <initializer_list>
#include "PadRpmhVote.h"
#include "Tb321fuDpuRefresh.h"

struct IOLock { bool held; };
static IOLock mutex, *gStandbyLock;
static uint32_t gReady, gInStandby, gStandbyCount, gAwakeMmKbps, gCurOpp;
static uint32_t gActivePanelHz, gDdrFloorOk, gActiveDdrKbps, gDdrFloorRequested, gDdrWakeRetry;
#define IOLog(...) ((void)0)
static Opd2404RpmhInfo gMmcx, gMx, gMm0, gMm1, gMc0, gSh0, gSh1, gAcv;
static volatile uint32_t off;
static volatile uint32_t *panel;
#define native_legacy_panel_off (*panel)
static bool enabled, cancelAtLock, cx, fullGroup;
static uint32_t nextDirection, nextCount;
static unsigned locks;
static void PE_parse_boot_argn(const char *key,unsigned *out,unsigned n) {
    assert(!mutex.held && !strcmp(key,"tb-dpu-standby") && n==sizeof(*out));
    *out=enabled;
}
static void IOLockLock(IOLock *p) {
    assert(p==&mutex && !p->held);
    p->held=true;
    ++locks;
    if(cancelAtLock)off=0; // wake won before the worker acquired the lock
}
static void IOLockUnlock(IOLock *p) {
    assert(p==&mutex && p->held);
    assert(gInStandby==nextDirection && gStandbyCount==nextCount);
    p->held=false;
}

// Deliberately distinct resource IDs and ARC level indices. A 2 MB/s
// vote unit makes the expected AB and IB fields hand-checkable.
static Opd2404RpmhInfo info(unsigned id,unsigned width=64,unsigned vcd=1) {
    Opd2404RpmhInfo r{};
    r.address=id; r.unit=2000000; r.width=width; r.vcd=vcd;
    r.level_count=4; r.levels[1]=64; r.levels[2]=128; r.levels[3]=256;
    return r;
}
extern "C" bool opd2404_rpmh_lookup(const char *key,Opd2404RpmhInfo *out) {
    assert(mutex.held && !strcmp(key,"cx.lvl"));
    *out=info(3); out->levels[1]=256; return cx;
}
extern "C" unsigned opd2404_rpmh_lookup_vcd_bcms(uint8_t vcd,Opd2404RpmhInfo *out,unsigned cap) {
    assert(mutex.held && vcd==4 && cap==4);
    if(!fullGroup)return 0; // take the two explicit MM resources
    out[0]=gMm1; out[1]=info(10); out[2]=gMm0; out[3]=info(11);
    return 4;
}
struct Words { unsigned mmAb,mmIb,mcAb,mcIb,shAb,shIb,acv; };
static constexpr Words sleepVote{3000,6000,2800,5200,1400,2600,0x40000000};
static constexpr Words low{2750,5500,2750,5500,1375,2750,0x40000000};
static constexpr Words mid{7250,7250,7500,7500,3750,3750,0x60000008};
static constexpr Words high{13500,13500,9000,9000,4500,4500,0x60000008};
static constexpr Words fallback{2250,4500,1250,2500,625,1250,0x40000000};
static unsigned word(unsigned ab,unsigned ib) {return 0x60000000u | (ab<<14) | ib;}
static Words expected;
static const char *order,*failures;
static bool expectSh1,expectAcv;
static uint32_t previous;
static bool record(char op,const uint32_t *a,const uint32_t *v,unsigned n) {
    assert(mutex.held && gInStandby==previous && *order && *order++==op);
    if(op=='A') {
        assert(n==(cx?3u:2u) && a[0]==1 && a[1]==2 && v[0]==3 && v[1]==2);
        if(cx)assert(a[2]==3 && v[2]==1);
    } else if(op=='M' || op=='m') {
        assert(v[0]==word(expected.mmAb,expected.mmIb));
        if(fullGroup) {
            assert(n==4 && a[0]==5 && a[1]==10 && a[2]==4 && a[3]==11);
            assert(v[1]==0x20000001 && v[2]==v[0] && v[3]==0x60000001);
        } else assert(n==2 && a[0]==4 && a[1]==5 && v[1]==v[0]);
    } else {
        assert(n==2u+expectSh1+expectAcv);
        assert(a[0]==6 && v[0]==word(expected.mcAb,expected.mcIb));
        if(expectSh1)assert(a[1]==7 && v[1]==0x20000001u);
        unsigned i=1u+expectSh1;
        assert(a[i]==8 && v[i]==word(expected.shAb,expected.shIb));
        if(expectAcv)assert(a[i+1]==9 && v[i+1]==expected.acv);
    }
    return !strchr(failures,op);
}
extern "C" bool opd2404_rpmh_send(unsigned client,const uint32_t *a,const uint32_t *v,unsigned n) {
    assert(client==OPD2404_RPMH_CLIENT_DPU && n>=2 && n<=4);
    return record(a[0]==1?'A':a[0]!=6?'M':'D',a,v,n);
}
static bool voteDispRscBcm(const uint32_t *a,const uint32_t *v,unsigned n) {
    assert(n>=2 && n<=4);
    return record(a[0]!=6?'m':'d',a,v,n);
}

// INSERT DECISIONS

static void reset(bool asleep=false) {
    gStandbyLock=&mutex; gReady=gDdrFloorOk=off=1; panel=&off;
    gDdrFloorRequested=gDdrWakeRetry=0;
    gInStandby=asleep; gStandbyCount=7; gCurOpp=3;
    gActivePanelHz=165; gAwakeMmKbps=27000000; gActiveDdrKbps=9000000;
    gMmcx=info(1); gMx=info(2); gMx.levels[2]=256;
    gMm0=info(4,64,4); gMm1=info(5,64,4);
    gMc0=info(6,8); gSh1=info(7); gSh0=info(8,16); gAcv=info(9);
    expectSh1=expectAcv=cx=enabled=true; cancelAtLock=fullGroup=false;
    locks=0;
}
static void check(bool enter,bool changed,const char *ops,const char *fault="",Words wake=high) {
    previous=gInStandby;
    const auto count=gStandbyCount;
    const auto before=locks;
    nextDirection=changed?unsigned(enter):previous;
    nextCount=count+unsigned(enter && changed);
    order=ops; failures=fault; expected=enter?sleepVote:wake;
    tb321fu_dpu_power_set_standby(enter);
    assert(!*order && !mutex.held);
    assert(locks==before+unsigned(gReady && gStandbyLock && enabled));
    assert(gInStandby==nextDirection && gStandbyCount==nextCount);
}
int main() {
    reset(); gReady=0; check(true,false,"");
    reset(); gStandbyLock=nullptr; check(true,false,"");
    reset(); enabled=false; check(true,false,"");
    reset(); cancelAtLock=true; check(true,false,"");
    reset(); off=0; check(true,false,"");
    reset(); panel=nullptr; check(true,true,"AMmDd");
    reset(true); gReady=0; check(false,false,"");
    reset(true); enabled=false; check(false,false,"");
    reset(); gStandbyCount=UINT32_MAX; check(true,true,"AMmDd");

    for(unsigned hz:{0u,30u,60u,90u,120u,143u,144u,165u}) {
        reset();
        gActivePanelHz=hz;
        expectSh1=hz==144 || hz==165;
        const auto wake=hz==165?high:hz==144?mid:low;
        gAwakeMmKbps=hz==165?27000000:hz==144?14500000:11000000;
        gActiveDdrKbps=hz==165?9000000:hz==144?7500000:5500000;
        check(false,false,"");
        check(true,true,"AMmDd"); check(true,false,"");
        off=0;
        check(false,true,"AMmDd","",wake); check(false,false,"");
    }
    reset(true); gActivePanelHz=0; expectSh1=false; gAwakeMmKbps=gActiveDdrKbps=0;
    check(false,true,"AMmDd","",fallback);

    reset(true); gAwakeMmKbps=0;
    check(false,true,"AMmDd","",{2250,4500,9000,9000,4500,4500,0x60000008});
    reset(true); gActiveDdrKbps=0;
    check(false,true,"AMmDd","",{13500,13500,2500,2500,1250,1250,0x60000008});

    // The state tracks requested direction, even on failure. MM mirror
    // follows failed MM sends, DDR mirror requires a successful DDR send.
    struct Fault {const char *fail,*ops;};
    constexpr Fault faults[]={{"A","ADd"},{"M","AMmDd"},{"m","AMmDd"},
                              {"D","AMmD"},{"d","AMmDd"},{"AD","AD"}};
    for(bool enter:{true,false}) {
        for(auto f:faults) {
            reset(!enter);
            check(enter,true,f.ops,f.fail);
            check(enter,false,"");
        }
        for(auto *p:{&gMmcx,&gMx,&gMm0,&gMm1}) {
            reset(!enter); p->address=0; check(enter,true,"Dd");
        }
        for(auto *p:{&gMc0,&gSh0}) {
            reset(!enter); p->address=0; check(enter,true,"AMm");
        }
        reset(!enter); gDdrFloorOk=0; check(enter,true,"AMm");
        reset(!enter); gMc0.address=gMx.address=0; check(enter,true,"");
        reset(!enter); fullGroup=true; check(enter,true,"AMmDd");
        reset(!enter); cx=false; check(enter,true,"AMmDd");
        reset(!enter); expectAcv=false; gAcv.address=0; check(enter,true,"AMmDd");
        reset(!enter); expectSh1=false; gSh1.address=0; check(enter,true,"AMmDd");
        reset(!enter); expectSh1=false; gSh1.vcd=2; check(enter,true,"AMmDd");
    }
}
'''


class DpuStandby88(unittest.TestCase):
    def test_vote_sequence_and_payload(self):
        package = Path(__file__).resolve().parents[1] / 'package'
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'standby'
            subprocess.run([env.get('CXX', 'clang++'), '-std=c++17', '-O1',
                            '-DTB321FU_IPADOS27=1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-const-variable', '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-I', str(package),
                            '-x', 'c++', '-', '-o', str(exe)],
                           input=source(package), text=True, check=True, env=env,
                           cwd=tmp, timeout=30)
            subprocess.run([str(exe)], check=True, env=env, cwd=tmp, timeout=5)


if __name__ == '__main__':
    unittest.main()
