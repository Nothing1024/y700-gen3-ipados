# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the IRQ/coarse-timer race on the FP16 scanout path."""
import ast
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GOP = (ROOT.parent / 'refs/UniXNU/drivers/GopFramebuffer' if (ROOT.parent / 'refs/UniXNU/drivers/GopFramebuffer').is_dir() else ROOT.parent / 'refs-ipados27/UniXNU/drivers/GopFramebuffer')


class DisplayTiming25(unittest.TestCase):
    @staticmethod
    def generated():
        tree = ast.parse((ROOT / 'scripts/build-tb321fu-ipados27.py').read_text())
        patches = {node.args[0].value.strip(): node.args[1].value
                   for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Name) and node.func.id == 'display_once'
                   and all(isinstance(arg, ast.Constant) for arg in node.args)}
        irq = next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
                   and getattr(node.targets[0], 'id', '') == 'new_hwvb_latch')

        def patch(prefix):
            result, = [v for k, v in patches.items() if k.startswith(prefix)]
            return result

        return patch, irq

    def compile_and_run(self, source):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'timing'
            subprocess.run(
                ['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                 '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                 '-Ipackage', '-I', str(GOP), '-x', 'c++', '-', '-o', exe],
                input=source, text=True, env=env, cwd=ROOT, check=True)
            subprocess.run([exe], env=env, check=True, timeout=10)

    def test_irq_age_and_second_period(self):
        self.compile_and_run(r'''
#include "Tb321fuFp16Timing.h"
#include <cassert>
#include <initializer_list>
int main() {
    using namespace tb_vb25;
    constexpr uint64_t poll=3600, p=200000, t=4*p, irq=t+2*p;
    for (bool enabled : {true,false}) {
        for (uint64_t age=0;age<=2*p;age+=11) {
            bool coarse=true;
            bool fresh=relock(enabled, t, irq, irq+age, p, poll, coarse);
            assert(fresh==(enabled && age<=poll));
            assert(coarse!=fresh);
        }
        // The existing one-period deadline, including its 150 us tolerance,
        // is unchanged. The extra cycle needs an exact hardware anchor.
        for (uint64_t cycle=1;cycle<=3;++cycle) {
            for (uint64_t age=0;age<p;age+=17) {
                for (uint64_t skew : {uint64_t{0},uint64_t{1},poll,poll+1}) {
                    const uint64_t now=t+(cycle-1)*p+age;
                    const uint64_t old=t+cycle*p-2*poll;
                    uint64_t d=old;
                    bool ok=combine(enabled,d,2*poll,poll,p,t,now,t-skew);
                    bool first=(cycle==1 && skew<=poll && age+skew<p);
                    bool second=(cycle==2 && enabled && skew==0);
                    assert(ok==((first||second) && now<old));
                    assert(d==(ok?old+2*poll:old));
                }
            }
        }
    }
    bool coarse=true;
    assert(!relock(true,irq,irq,irq+1,p,poll,coarse));
    assert(!relock(true,t,0,irq+1,p,poll,coarse));
    assert(!relock(true,t,irq,irq-1,p,poll,coarse));
    assert(!relock(true,t,irq,irq+1,0,poll,coarse));
    assert(!relock(true,t,irq,irq+1,p,0,coarse));
    assert(!relock(true,t,irq,irq+1,p,UINT64_MAX,coarse));
    assert(coarse);
    uint64_t d=UINT64_MAX-2*poll+1, a=UINT64_MAX-2*p+1;
    assert(!combine(true,d,2*poll,poll,p,a,a+p+1,a));
    assert(d==UINT64_MAX-2*poll+1);
    d=t+2*p-2*poll;
    assert(!combine(true,d,2*poll,poll,p,0,t+p,0));
    assert(!combine(true,d,2*poll,poll,p,t,t-1,t));
    assert(!combine(true,d,2*poll-1,poll,p,t,t+p,t));
    assert(!combine(true,d,2*poll,poll,UINT64_MAX,t,t+p,t));
    assert(!combine(true,d,2*poll,poll,p,t,t+p,t+1));
    assert(d==t+2*p-2*poll);
}
''')

    @unittest.skipUnless((GOP / 'NativeLatchSchedule.h').is_file(),
                         'requires the resolved UniXNU GopFramebuffer checkout')
    def test_real_latch_scheduler(self):
        # Pull the actual injected branches from the builder. Stub only the
        # work-loop timer, the hardware-confirmed bit, and the frame release.
        patch, irq = self.generated()

        source = r'''
#include "Tb321fuFp16Timing.h"
#include "NativeLatchSchedule.h"
#include "Tb321fuRepeat25.h"
#include <cassert>
#include <initializer_list>
namespace tb_video {
bool blocked=false, timedOut=false;
bool enabled() { return true; }
bool repeatEnabled() { return false; }
}
void absolutetime_to_nanoseconds(uint64_t, uint64_t *) { assert(false); }
struct Display {
    uint32_t gTbDpuIrqHits=0, gTbDpuIrqEnabled=1, gTbDpuIrqStorm=0;
    uint32_t gTbDpuIrqEmpty=0, gTbDpuHasLatch=1, tb321fu_vblank_relocks=0;
    bool gopVsyncPll=true, gopLatch2Stage=true, backendActive=false, directBoot=false;
    bool tbVblank25=true, latchCoarseWake=true, latchRequest=true;
    bool tbObserveRepeat25=false,tbShortRetry25=false;
    bool tbEdgePhase25=false, primary=true, directOn=true, traceGpuComplete=true, gPanelBlanked=false, vsyncArmed=false;
    struct { bool issued=false; } tbRepeat;
    uint64_t retryEdge=0, tbRetryEdge25=0, gTbDpuVblankAbs=0;
    uint32_t native_legacy_panel_off=0;
    static constexpr int kIOReturnSuccess=0;
    bool tbFirstIrqWait25(uint64_t,uint64_t) { assert(false);return false; }
    tb_repeat25::Trace tbRepeatTrace25={};
    bool late=false, pending=false, confirmed=true, retired=false;
    uint64_t latchStart=0, latchNow=0, vsyncInterval=200000, latchPollAbs=3600;
    uint64_t vsyncPllAnchor=0, ns=0;
    unsigned overshoots=0;
    struct Timer {
        void cancelTimeout() {}
        int setTimeoutUS(unsigned) {return 0;}
    } timer, *latchTimer=&timer;
    bool tbConfirmed(bool, uint64_t) { return confirmed; }
    void armLatchTimer(bool) {}
    void hardware(uint64_t hwTs) {
        vsyncPllAnchor=hwTs;
        @IRQ@
    }
    @TICK@
        (void)fromTimer;
        @GUARD@
        @FINISH@
            ++overshoots;
        }
        retired=true;
    }
};
int main() {
    using namespace native_latch;
    constexpr uint64_t p=200000,t=4*p,irq=t+2*p,start=t+p+8000;
    const Config cfg{true,true,p,7200,3600};
    for (bool enabled : {false,true}) {
        for (bool fromIrq : {false,true}) {
            auto plan=planArm(cfg,t,start,true);
            assert(plan.coarseWake && plan.mode==Mode::CoarseWakeAt);
            for(unsigned fault=0; fault<=6; ++fault) {
                Display d;
                d.tbVblank25=enabled;
                d.vsyncPllAnchor=t;
                d.latchCoarseWake=plan.coarseWake;
                d.latchStart=start;
                d.latchNow=irq+1200;
                d.pending=fault==1;
                d.confirmed=fault!=2;
                d.gTbDpuIrqStorm=fault==3;
                d.gTbDpuIrqEnabled=fault!=4;
                d.gTbDpuIrqEmpty=fault==5;
                d.gTbDpuHasLatch=fault!=6;
                if(fromIrq)d.hardware(irq);else d.latchTick();
                bool expected=enabled && fromIrq && !fault;
                assert(d.tb321fu_vblank_relocks==unsigned(expected));
                assert(d.retired==(!d.pending && d.confirmed));
                if(!d.retired)continue;
                assert(d.overshoots==unsigned(!expected));
                assert(d.vsyncPllAnchor==(expected?irq:0));
                auto next=planArm(cfg,d.vsyncPllAnchor,d.latchNow+200,true);
                assert(next.coarseWake==expected);
                if(expected)assert(next.deadline==irq+p-cfg.leadAbs);
            }
        }
    }
}
'''
        self.compile_and_run(source.replace('@IRQ@', irq)
                             .replace('@TICK@', patch('void latchTick()'))
                             .replace('@GUARD@', patch('if(pending && !late)'))
                             .replace('@FINISH@', patch('if(native_latch::finishLatch(')))

    def repeat_fixture(self):
        # Combine the actual generated latch guards with the existing full
        # FP16 host fixture. Its original tests also run with observation off.
        patch, irq = self.generated()
        self.assertIn('latchTick(hwTs)', irq)
        self.assertIn('latchTick(0,true)', patch('static void latchFired'))
        src = (ROOT / 'tests/test-ipados27-fp16-display.cpp').read_text()
        src = src.replace('static unsigned mode =', '''#include "Tb321fuRepeat25.h"
static unsigned liveArg=1, deadlineArg=95, captureArg=0, retryArg=0, phaseArg=0, vbArg=0;
static unsigned mode =''')
        src = src.replace('    assert(n == sizeof(unsigned));', '''
    assert(n == sizeof(unsigned));
    if(!strcmp(key,"tb-live")){*static_cast<unsigned *>(out)=liveArg;return;}
    if(!strcmp(key,"tb-rr")){*static_cast<unsigned *>(out)=retryArg;return;}
    if(!strcmp(key,"tb-ep")){*static_cast<unsigned *>(out)=phaseArg;return;}
    if(!strcmp(key,"tb-vb")){*static_cast<unsigned *>(out)=vbArg;return;}
    if(!strcmp(key,"autoreset")){*static_cast<unsigned *>(out)=deadlineArg;return;}
    if(!strcmp(key,"tb321fu-capture-sec")){*static_cast<unsigned *>(out)=captureArg;return;}''')
        src = src.replace('assert(first && irq);', 'if(!first){delay=150;return;}assert(irq);')
        injected = patch('void flip(uint32_t').split('    void flip(')[0]
        src = src.replace('#include "Tb321fuFp16Display.inc"', injected + '''
    unsigned delay=0, arms=0;
    uint64_t latchPollAbs=150000, vsyncInterval=8333333, gTbDpuVblankAbs=0;
    uint32_t gTbDpuIrqEnabled=1, gTbDpuIrqStorm=0, gTbDpuIrqEmpty=0, gTbDpuHasLatch=1;
    bool rejectShort=false, vsyncArmed=false;
    static constexpr int kIOReturnSuccess=0;
    @START@
    }
    @TICK@
        const uint64_t latchNow=now,ns=latchNow-latchStart;
        delay=arms=0;
        struct Timer {
            Display *d;
            int setTimeoutUS(unsigned val) {
                d->delay=val;
                ++d->arms;
                return d->rejectShort && val==1000 ? -1 : 0;
            }
        } timer{this};
        auto *latchTimer=&timer;
        @POWER@
        bool pending=(flush&3)!=0, late=ns>=50000000;
        @GUARD@
        (void)retryEdge;
    }
'''.replace('@START@', patch('void startDirect()'))
   .replace('@TICK@', patch('void latchTick()'))
   .replace('@POWER@', patch('const uint32_t flush='))
   .replace('@GUARD@', patch('if(pending && !late)')))
        if platform.machine().lower() not in ('arm64', 'aarch64'):
            for name in ('Tb321fuFp16Display.inc', 'Tb321fuDisplayPerf27.h'):
                src = src.replace('#include "' + name + '"', (ROOT / 'package' / name).read_text())
            src = src.replace('__asm__ volatile("dsb sy" ::: "memory");',
                              '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
            src = src.replace('__asm__ volatile("mrs %0, cntfrq_el0":"=r"(freq));', 'freq=0;')
        self.assertEqual(src.count('    repeatQueuedBlank();'), 1)
        return src.replace('    repeatQueuedBlank();', '    repeatQueuedBlank();\n    traceScenarios();')

    def test_live_repeat_observation(self):
        src = self.repeat_fixture()
        self.compile_and_run(src.replace('int main() {', r'''
static void expect(unsigned irq,unsigned wait,unsigned irqWait,unsigned ok) {
    uint32_t n[4];
    tb321fu_ipados27_repeat_stats(n);
    assert(n[0]==irq && n[1]==wait && n[2]==irqWait && n[3]==ok);
}
static void traceScenarios() {
    for(unsigned i=0;i<19;++i) {
        memset(tb_repeat25::counts,0,sizeof(tb_repeat25::counts));
        Display d;
        firstFrame(d);
        liveArg=i==1 ? 0 : 1;
        deadlineArg=i==2 ? 74 : (i==3 ? 96 : (i==4 ? 75 : 95));
        captureArg=i==5 ? 99 : 0;
        d.startDirect();
        assert(!d.tbShortRetry25);
        bool active=i!=1 && i!=2 && i!=3 && i!=5;
        assert(d.tbObserveRepeat25==active);
        assert(d.present(0) && frameReads==2);
        reg(flush)=0;
        now+=5000000;
        if(i==4)++reg(leftFrame);                 // only one link advanced
        if(i==6)reg(rightFrame)+=2;              // invalid skew
        if(i==7)d.snapshotPin.busy=true;
        if(i==8)noCounter=true;
        if(i==9)dma[0]=0;
        if(i==10)reg(flush)=3;
        if(i==11)now+=50000000;
        if(i==12)asleep=true;
        if(i==13)d.latchTick(0,true);           // timer leading IRQ
        else d.latchTick(i==14 ? d.latchStart : now-5000);
        assert(!repeatConfirmed && d.latchRequest && d.tbRepeat.issued);
        assert(d.delay==(i==10 ? 150u : (i==11 || i==12 ? 16000u : 2000u)));
        if(i>=6 && i<=12) {
            expect(i<=9,0,0,0);
            continue;
        }
        assert(frameReads==3);
        bool irq=active && i!=13 && i!=14;
        expect(irq,active,irq,0);
        now+=2000000;
        if(i==15) {
            reg(flush)=3; d.latchTick(0,true); reg(flush)=0;
            assert(d.delay==150);
        }
        if(i==16)++d.tbRepeat.seq,++d.taken;    // another generation
        if(i==17) {
            d.latchTick(0,true);
            assert(d.delay==2000);
            now+=2000000;
        }
        if(i!=4)++reg(leftFrame);
        ++reg(rightFrame);
        if(i==18)d.latchTick(now-100);          // IRQ wins over timer
        else d.latchTick(0,true);
        assert(!d.delay && repeatConfirmed==1 && !d.tbRepeat.issued);
        assert(frameReads==(i==17 ? 5u : 4u));
        expect(irq+(i==18),active+(i==17),irq,irq && i<15);
    }
    for(auto &v:tb_repeat25::counts)v=65534;
    tb_repeat25::Trace trace{};
    for(unsigned n=0;n<3;++n) {
        trace.begin(3,false,true);trace.frames(0,1);trace.finish(false);
        trace.begin(3,true,false);trace.finish(true);
    }
    expect(65535,65535,65535,65535);
}
int main() {
'''))

    def test_first_irq_wait_only(self):
        self.compile_and_run(self.repeat_fixture().replace('int main() {', r'''
static void traceScenarios() {
    for(unsigned i=0;i<32;++i) {
        memset(tb_repeat25::counts,0,sizeof(tb_repeat25::counts));
        Display d;
        firstFrame(d);
        liveArg=i==3 ? 0 : 1;
        deadlineArg=i==4 ? 96 : 95;
        retryArg=i==5 ? 2 : (i==6 ? 0 : 1);
        d.startDirect();
        assert(d.tbShortRetry25==(i<3 || i>6));
        assert(d.present(0) && frameReads==2);
        reg(flush)=0;
        now+=5000000;
        if(i==1)++reg(leftFrame);
        if(i==2)++reg(rightFrame);
        if(i==7)reg(rightFrame)+=2;
        if(i==8)d.gTbDpuIrqEnabled=0;
        if(i==9)d.gTbDpuIrqEmpty=1;
        if(i==10)d.gTbDpuIrqStorm=1;
        if(i==11)d.gTbDpuHasLatch=0;
        if(i==12)d.gPanelBlanked=true;
        if(i==13)native_legacy_panel_off=1;
        if(i==14)d.traceGpuComplete=false;
        if(i==15)noCounter=true;
        if(i==16)d.snapshotPin.busy=true;
        if(i==17)d.wrongHead=true;
        if(i==18)dma[0]=0;
        if(i==19)d.rejectShort=true;
        if(i==20)now+=50000000;
        if(i==21)asleep=true;
        if(i==22)d.latchPollAbs=0;
        if(i==23)d.vsyncInterval=0;
        if(i==24)d.tbRepeat.valid=false;
        if(i==25)blocked=true;
        if(i==26)++d.tbRepeat.seq;
        uint64_t irq=now-150000;
        if(i==27)--irq;
        if(i==28)irq=now+1;
        if(i==29)irq=d.latchStart;
        d.gTbDpuVblankAbs=irq+(i==30);
        if(i==31)d.latchTick(0,true);
        else d.latchTick(irq);
        assert(!repeatConfirmed && d.latchRequest && d.tbRepeat.issued && d.transferred);
        assert(d.delay==(i<3 ? 1000u : (i==20 || i==21 ? 16000u : 2000u)));
        assert(d.arms==(i==19 ? 2u : 1u));
        assert(tb321fu_ipados27_short_retries()==unsigned(i<3));
        if(i>=3 && i!=8 && i!=19 && i!=21 && i!=27 && i!=31)continue;
        // An intervening timer, IRQ, failed arm, suspend or fault spends
        // this generation's only chance, even if the IRQ becomes healthy.
        d.gTbDpuIrqEnabled=1;d.rejectShort=false;asleep=false;
        now+=1000000;
        d.latchTick(0,true);
        assert(d.delay==2000 && d.arms==1 && !repeatConfirmed && d.tbRepeat.issued);
        now+=100000;
        d.gTbDpuVblankAbs=now-1;
        d.latchTick(d.gTbDpuVblankAbs);
        assert(d.delay==2000 && d.arms==1 && !repeatConfirmed && d.tbRepeat.issued);
        if(i!=1)++reg(leftFrame);
        if(i!=2)++reg(rightFrame);
        now+=2000000;
        d.latchTick(0,true);
        assert(!d.delay && !d.arms && repeatConfirmed==1 && !d.tbRepeat.issued);
        assert(tb321fu_ipados27_short_retries()==unsigned(i<3));
        if(i<3)assert(frameReads==6); // no additional hardware reads
        // The next generation can use one shorter retry, with normal
        // queue bookkeeping and no manual reset of the per-display trace.
        d.takenRequest=nullptr;d.pendingSlot=-1;d.latchRequest=nullptr;d.transferred=false;
        assert(d.present(0));
        reg(flush)=0;
        now+=5000000;d.gTbDpuVblankAbs=now;
        d.latchTick(now);
        assert(d.delay==1000 && d.arms==1 && repeatConfirmed==1);
        ++reg(leftFrame);++reg(rightFrame);
        now+=1000000;
        d.latchTick(0,true);
        assert(!d.delay && repeatConfirmed==2 && !d.tbRepeat.issued);
        uint32_t counts[4];
        const auto shorter=tb321fu_ipados27_short_retries();
        tb321fu_ipados27_repeat_stats(counts);
        assert(shorter==1u+(i<3) && shorter<=counts[2] && counts[3]==2);
    }
    tb_repeat25::counts[tb_repeat25::ShortRetries]=65534;
    tb_repeat25::add(tb_repeat25::ShortRetries);
    tb_repeat25::add(tb_repeat25::ShortRetries);
    assert(tb321fu_ipados27_short_retries()==65535);
}
int main() {
'''))

    @unittest.skipUnless((GOP / 'NativeLatchSchedule.h').is_file(),
                         'requires the resolved UniXNU GopFramebuffer checkout')
    def test_half_rate_poll_count(self):
        # 24 MHz timebase, 120 Hz panel, one refresh gated. Sweep the
        # submission phase and ±50 us error in the predicted second edge,
        # with 20 us IRQ dispatch latency or a completely missing IRQ.
        self.compile_and_run(r'''
#include "NativeLatchSchedule.h"
#include "Tb321fuFp16Timing.h"
#include <cassert>
#include <initializer_list>
using namespace native_latch;
constexpr uint64_t p=200000, poll=3600, anchor=4*p;
constexpr Config cfg{true,true,p,2*poll,poll};
struct Sample { unsigned callbacks; uint64_t seen; };
Sample sample(bool enabled,uint64_t now,uint64_t hw,uint64_t irq) {
    auto plan=planArm(cfg,anchor,now,true);
    if(plan.mode==Mode::CoarseWakeAt)
        tb_vb25::combine(enabled,plan.deadline,cfg.leadAbs,poll,p,anchor,now,anchor);
    uint64_t t=plan.deadline;
    unsigned callbacks=0;
    while(t<irq) {
        ++callbacks;
        if(t>=hw)break;
        t=planArm(cfg,anchor,t,false).deadline;
    }
    return {callbacks,t<irq?t:irq};
}
int main() {
    for(bool missed : {false,true}) {
        unsigned before=0,after=0,count=0;
        for(uint64_t age=1;age<p;age+=73) {
            const auto now=anchor+p+age;
            for(int delta=-1200;delta<=1200;delta+=120) {
                const uint64_t hw=anchor+2*p+delta;
                if(hw<=now)continue;
                const auto irq=missed?UINT64_MAX:hw+480;
                auto old=sample(false,now,hw,irq), next=sample(true,now,hw,irq);
                assert(next.seen>=hw && next.seen<=old.seen);
                assert(next.callbacks<=old.callbacks);
                ++count;
                before+=old.callbacks;
                after+=next.callbacks;
            }
        }
        assert(count==57452 && after*2<before);
    }
}
''')


if __name__ == '__main__':
    unittest.main()
