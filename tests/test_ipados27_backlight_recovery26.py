# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drive the real backlight loop, sleep coordinator and in-memory GENI bus."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
BUS=runpy.run_path(str(ROOT/'tests/test_ipados27_backlight.py'))['RUNTIME_BUS_SOURCE']
HOST=r"""
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include "Tb321fuBacklightRequest.h"
#include "Tb321fuPowerProto.h"
using namespace tb321fupower;
#define CHECK(x) do {if (!(x)) {std::fprintf(stderr,"line %d failed %s\n", __LINE__, #x);std::exit(81);}} while (0)
static FakeBus f;
static struct { TbBlBus bus; } engine;
// STRUCTS
int32_t tb321fu_bl_stage_live=4,native_buttons_stats[10]={3};
uint32_t tb321fu_bl_writes_live,tb321fu_bl_shown_live;
uint32_t shown,lastSleep;
uint64_t last;
TbSleepState gSleep;
bool touchOff,worker,immediate;
void tb321fu_touch_set_sleep(bool value) {touchOff=value;}
enum {THREAD_UNINT, THREAD_AWAKENED, THREAD_CONTINUE_NULL};
using event_t=void*;
struct Idle {};
void pump();
void IOSleep(unsigned) {}
int current_thread(){return 1;}
void assert_wait(event_t p,int){CHECK(worker && p==&ui.target);}
void clear_wait(int,int){}
void assert_wait_timeout(event_t p,int,unsigned t,unsigned scale){
    CHECK(!worker && p==&ui.sleepActive && t*scale==200000000u);
}
void thread_block(int) {if(worker) throw Idle{}; pump();}
void thread_wakeup(event_t p) {if(p==&ui.target && immediate)pump();}
void runWorker(){
    unsigned loops=0;
    // LOOP
void pump() {
    CHECK(!worker);worker=true;
    try {runWorker();CHECK(false);} catch(Idle) {worker=false;}
}
// SLEEP
// POWER
unsigned level(){return ((unsigned)f.ktz[TB_BL_HI]<<3)|(f.ktz[TB_BL_LO]&7u);}
bool on(){return f.ktz[TB_BL_ENABLE]&TB_BL_ON;}
void reset() {
    f={}; ui={}; gSleep={}; engine={}; stats={}; stats.mode=3;
    last=lastSleep=tb321fu_bl_writes_live=0;touchOff=false;
    // BUS_INIT
    shown=ui.shown=tb321fu_bl_shown_live=lvl;
    pump();
}
int main() {
    for(bool now:{false,true}) {
        immediate=now;
        for(unsigned skip:{0u,1u,2u})for(bool viaSlider:{false,true}) {
            reset();
            CHECK(changeDisplayPower(true)==0 && touchOff && !on());
            f.skip=skip;f.failNextWrite=2;
            const int rc=changeDisplayPower(false);
            CHECK(rc<0 && !touchOff && !gSleep.wakeCount && !ui.failed);
            CHECK(!ui.applied && !tb321fu_bl_writes_live && stats.err==1);
            CHECK(ui.shown==1380 && tb321fu_bl_shown_live==1380);
            const unsigned n=f.writes;
            for(int j=0;j<128;j++)pump();
            CHECK(f.writes==n); // no polling or retry storm
            if(viaSlider){tb321fu_bl27::setAwakeLevel(&ui.target,915,0);pump();}
            CHECK(changeDisplayPower(false)==0 && gSleep.wakeCount==1);
            CHECK(on() && level()==(viaSlider?915u:1380u) && ui.shown==level());
            CHECK(!ui.sleepActive && ui.applied==1 && tb321fu_bl_writes_live==1);
        }
        reset();f.skip=2;f.failNextWrite=2; // zero succeeded, disable failed
        CHECK(changeDisplayPower(true)<0 && !touchOff && !gSleep.sleepCount);
        pump();
        CHECK(on() && level()==1380 && !ui.sleepActive);

        reset();tb321fu_bl_set_sleep(true);pump();
        tb321fu_bl27::setAwakeLevel(&ui.target,915,0);
        f.failNextWrite=2;pump();
        CHECK(!on() && !ui.applied && ui.shown==1380);
        tb321fu_bl_set_sleep(false);pump();
        CHECK(on() && level()==915 && ui.shown==915 && ui.applied==1);

        reset();tb321fu_bl_set_sleep(true);pump();
        f.skip=2;f.failNextWrite=2;
        tb321fu_bl27::setAwakeLevel(&ui.target,915,0);pump();
        CHECK(!ui.applied && ui.shown==1380);
        tb321fu_bl27::setAwakeLevel(&ui.target,1400,0);pump();
        CHECK(on() && level()==1400 && ui.applied==1);

        reset();f.skip=2;f.failNextWrite=2;
        tb321fu_bl_set_sleep(true);pump();
        CHECK(on() && !level());
        tb321fu_bl_set_sleep(true);pump();
        CHECK(!on() && ui.sleepActive==1);
        tb321fu_bl_set_sleep(false);pump();
        CHECK(on() && level()==1380 && !ui.sleepActive);

        reset();f.failNextWrite=1;
        CHECK(!changeDisplayPower(true) && !on());
        CHECK(!changeDisplayPower(false) && on() && level()==1380);
        CHECK(!stats.err && ui.applied==1);
    }
}
"""


def unit(root=ROOT):
    src=(root/'package/Tb321fuBacklight.cpp').read_text()
    idle=(root/'package/Tb321fuPowerIdle.cpp').read_text()
    def part(text,start,stop):
        index=text.index(start)
        return text[index:text.index(stop,index)]
    bus=BUS.split('int main()')[0].replace('int failNextWrite;', 'int failNextWrite; unsigned skip,writes;')
    bus=bus.replace('if (f->failNextWrite > 0) {','++f->writes; if (f->skip) --f->skip; else if (f->failNextWrite > 0) {')
    init=part(BUS,'    f.reg[GENI_FW_REVISION','    // Transient').replace('TbBlBus bus = {};','TbBlBus &bus = engine.bus;')
    loop=part(src,'    while (true) {\n        const uint64_t request','static void displayWorker(')
    loop=loop.replace('while (true) {','while (true) { CHECK(++loops<8);',1)
    return bus+(HOST.replace('// STRUCTS',part(src,'struct Report {','uint32_t ioRead('))
                .replace('// LOOP',loop).replace('// BUS_INIT',init)
                .replace('// SLEEP',part(src,'extern "C" uint32_t tb321fu_bl_get_level','extern "C" void tb321fu_bl_report'))
                .replace('// POWER',part(idle,'static bool wakeButtonsReady()', '\n#endif')))


def build(work,src,root=ROOT):
    env={k:v for k,v in os.environ.items() if k!='SDKROOT'}
    flags=['-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all']
    geni=root.parent/'refs/UniXNU-sheng/package'
    subprocess.run([env.get('CC','clang'),'-std=c11',*flags,'-c',geni/'GeniI2c.c','-o','bus.o'],
                   cwd=work,env=env,check=True,timeout=30)
    subprocess.run([env.get('CXX','clang++'),'-std=c++17',*flags,'-Wno-pointer-bool-conversion',
                    '-DTB321FU_IPADOS27=1','-I',geni,'-I',root/'package','bus.o','-x','c++','-','-o','replay'],
                   input=src,cwd=work,text=True,env=env,check=True,timeout=30)


class BacklightRecovery(unittest.TestCase):
    def test_runtime_power_failure(self):
        with tempfile.TemporaryDirectory() as work:
            build(work,unit())
            subprocess.run(['./replay'],cwd=work,check=True,timeout=15)


if __name__=='__main__':
    unittest.main()
