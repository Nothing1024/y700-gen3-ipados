# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real TSENS publisher with simulated registers, boot arguments and trips."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'package'
HOST = r"""
#include "PadThermal.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
// GLOBALS
using thread_call_t=void*;
unsigned gTm[]={0,1,2}, gOver[3], gValidMask[3], gDieCritStreak, gStarted;
uint8_t gBusy;
bool gHaltEnabled;
uint64_t ticks;
uint64_t mach_continuous_time() {return ticks;}
uint64_t mach_absolute_time() {return ticks;}
void absolutetime_to_nanoseconds(uint64_t t,uint64_t *ns){*ns=t;}
unsigned reads, die, pack, stores, parsed, started, published;
int setting;
bool enabled;
uint32_t raw[3][PAD_THERMAL_MAX_SENSORS];

uint32_t rd(unsigned c,unsigned offset) {
    ++reads;
    if (reads==1) tb321fu_thermal_sample(); // re-entry while busy must do nothing
    return raw[c][(offset-PAD_THERMAL_TM_STATUS)/4];
}
void triggerCriticalHalt(const char *why,int32_t) {
    assert(!stores && gBusy);
    if (!strcmp(why,"battery-54C")) ++pack;
    else ++die;
}
bool PE_parse_boot_argn(const char *key,unsigned *value,size_t n) {
    if (strcmp(key,"tb-th")) return false;
    assert(n==sizeof(unsigned) && !tb321fu_thermal_stage && !parsed++);
    *value=setting<0?1u:unsigned(setting);
    return setting>=0; // even a failed parse writing 1 must not enable it
}
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
extern "C" void read_runs(uint32_t *);
void checkStore(volatile uint32_t *out,uint32_t value,int order) {
    assert(enabled && stores<10 && out==tb321fu_thermal_runs+stores);
    assert(order==__ATOMIC_RELEASE && gBusy && (tb321fu_thermal_sequence&1));
    assert(tb321fu_thermal_samples==published);
    ++stores;
    __atomic_store_n(out,value,__ATOMIC_RELEASE);
}
struct Expected {
    unsigned valid,hot,starts,current,longest;
    void step(int state) {
        if (state>=0) ++valid;
        if (state==1) {
            ++hot;
            if (++current==1) ++starts;
            if (current>longest) longest=current;
        } else current=0;
    }
    void check(const uint32_t *p) {
        assert(p[0]==valid && p[1]==hot && p[2]==starts && p[3]==current && p[4]==longest);
    }
} cpu,gpu;
#endif
// CONSTANTS
// PUBLISHER
volatile int32_t tb321fu_battery_temp_mc=PAD_THERMAL_NONE;

using thread_t=int;
constexpr int THREAD_NULL=0,KERN_SUCCESS=0;
void thread_deallocate(int) {}
void *thread_call_allocate(int,void*) {return nullptr;}
constexpr int criticalHaltCb=0;
void thermalWorker(void *,int) {
    // SETUP
}
int kernel_thread_start(void (*fn)(void*,int),void *arg,int*) {
    ++started;
    fn(arg,0);
    return KERN_SUCCESS;
}
// START

void fill(unsigned hotGroup=PAD_TG_CPU_D2,unsigned omit=PAD_THERMAL_GROUPS,
          unsigned gpuTenths=800,unsigned cpuTenths=950,unsigned flag=0) {
    for(unsigned c=0;c<3;++c)for(unsigned s=0;s<pad_thermal_sensor_count[c];++s) {
        const unsigned g=pad_thermal_group_of[c][s];
        unsigned t=g==PAD_TG_GPU?gpuTenths:g==hotGroup?cpuTenths:350;
        raw[c][s]=g==omit?UINT32_MAX:(PAD_THERMAL_STATUS_VALID|t|flag);
    }
}
void check(int c,int g) {
    ++published;
    assert(reads==44*published && !gBusy && tb321fu_thermal_samples==published);
    assert(tb321fu_thermal_stage==2 && started==1);
#if defined(TB321FU_IPADOS27)
    assert(tb321fu_thermal_sequence==2*published);
#endif
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    assert(parsed==1 && stores==(enabled?10u:0u));
    if(enabled){cpu.step(c);gpu.step(g);}
    uint32_t v[10];
    read_runs(v);
    cpu.check(v); gpu.check(v+5);
#else
    (void)c; (void)g;
    assert(!parsed && !stores);
#endif
    stores=0;
}
void sample(int c,int g) {tb321fu_thermal_sample();check(c,g);}
int main(int argc,char **argv) {
    assert(argc==2);
    setting=atoi(argv[1]);
    enabled=setting==1;
    fill();
    tb321fu_thermal_sample();
    assert(!reads && !stores && !parsed);
    tb321fu_thermal_start();
    check(1,1);
    setting=enabled?0:1;
    tb321fu_thermal_start();
    sample(1,1);
    for (unsigned i=PAD_TG_CPU_D0;i<=PAD_TG_CPUSS;i++) {
        fill(i,i,799); sample(-1,0);
        fill((i+1)%5,i); sample(-1,1); // another valid hot CPU group cannot rescue a gap
        fill(i,PAD_TG_GPU); sample(1,-1);
        fill(i,PAD_TG_MODEM,800,949); sample(0,1);
        fill(i,PAD_TG_OTHER); sample(1,1);
    }
    fill(PAD_TG_MODEM,PAD_THERMAL_GROUPS,1501,1050); sample(0,-1);
    fill(PAD_TG_CPUSS,PAD_THERMAL_GROUPS,799,1501); sample(-1,0);
    fill(PAD_TG_CPU_D0,PAD_THERMAL_GROUPS,800,1120);
    sample(1,1);sample(1,1);assert(!die);sample(1,1);assert(die==1);
    fill();sample(1,1);
    fill(PAD_TG_OTHER,PAD_THERMAL_GROUPS,799,400,8u<<PAD_THERMAL_STATUS_FLAGS_SHIFT);
    sample(0,0);sample(0,0);assert(die==1);sample(0,0);assert(die==2);
#if defined(TB321FU_IPADOS27)
    fill();
    for(unsigned i=0;i<=3;i++) {
        ticks=1+10000000000ULL*i;
        assert(tb321fu_thermal_battery_sample(54000,ticks));
        sample(1,1);assert(pack==(i==3));
    }
#endif
}
"""


def replay(src):
    def block(a,b):
        p=src.index(a)
        return src[p:src.index(b,p)]
    public=src.index('} // namespace')
    sampler=src[src.index('#if defined(TB321FU_IPADOS27)',public):src.index('extern "C" void tb321fu_thermal_start(void)')]
    constants=block('uint64_t gBattCritStartNs','void criticalHaltCb')
    return (HOST.replace('// GLOBALS',block('extern "C" {','namespace {'))
            .replace('// CONSTANTS',constants.replace('__atomic_store_n(out','checkStore(out'))
            .replace('// PUBLISHER',sampler)
            .replace('// SETUP',block('unsigned haltArg','tb321fu_thermal_level_start();'))
            .replace('// START',block('extern "C" void tb321fu_thermal_start(void)','extern "C" unsigned tb321fu_thermal_report')))


class ThermalRuns(unittest.TestCase):
    def test_gated_publisher(self):
        src=(PACKAGE/'PadThermal.cpp').read_text()
        env={k:v for k,v in os.environ.items() if k!='SDKROOT'}
        flags=['-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',PACKAGE]
        with tempfile.TemporaryDirectory() as tmp:
            def run(cmd,source=None):
                subprocess.run(cmd,input=source,text=True,check=True,env=env,cwd=tmp,timeout=30)
            run([env.get('CC','clang'),'-std=c11','-DTB321FU_IPADOS27=1',*flags,'-x','c','-','-c','-o','reader.o'],r"""
#include "PadThermal.h"
void read_runs(uint32_t *v) {
    _Static_assert(sizeof(tb321fu_thermal_runs)==40,"count");
    for(unsigned i=0;i<10;i++) v[i]=__atomic_load_n(tb321fu_thermal_runs+i,__ATOMIC_ACQUIRE);
}""")
            for target in (None,0,1):
                with self.subTest(target=target):
                    defs=[] if target is None else [f'-DTB321FU_IPADOS27={target}']
                    extra=['reader.o'] if target else []
                    run([env.get('CXX','clang++'),'-std=c++17',*flags,*defs,*extra,'-x','c++','-','-o','replay'],replay(src))
                    for arg in ('-1','0','2','1'):
                        run(['./replay',arg])


if __name__=='__main__':
    unittest.main()
