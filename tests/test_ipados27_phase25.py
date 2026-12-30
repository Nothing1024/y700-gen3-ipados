# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay repeated-surface VBlank phase loss after a verified 2 ms retry."""
import unittest

if __package__:
    from . import test_ipados27_display25 as timing
else:
    import test_ipados27_display25 as timing


@unittest.skipUnless((timing.GOP / 'NativeLatchSchedule.h').is_file(),
                     'requires the resolved UniXNU GopFramebuffer checkout')
class RepeatPhase25(unittest.TestCase):
    def test_generated_retry_and_confirmation(self):
        # Use the real register, paired-counter, DMA and ownership guards,
        # then run the exact generated finishLatch call before mock retirement.
        fixture = timing.DisplayTiming25()
        patch, _ = fixture.generated()
        code = fixture.repeat_fixture()
        code = '''#include "NativeLatchSchedule.h"
#include "Tb321fuFp16Timing.h"
''' + code.replace('    unsigned delay=0, arms=0;', '''
    bool gopVsyncPll=true, gopLatch2Stage=true, latchCoarseWake=true, rejectRetry=false;
    uint64_t vsyncPllAnchor=0, confirmedAt=0;
    uint32_t tb321fu_vblank_relocks=0, overshoots=0;
    unsigned delay=0, arms=0;''')
        code = code.replace('++d->arms;', '''++d->arms;
                if(val==2000 && d->rejectRetry)return -1;''')
        self.assertEqual(code.count('(void)retryEdge;'), 1)
        code = code.replace('(void)retryEdge;', patch('if(native_latch::finishLatch(') + '''
            ++overshoots;
        }
        confirmedAt=latchNow;''')
        fixture.compile_and_run(code.replace('int main() {', r'''
static void defaults() {
    phaseArg=liveArg=1;
    deadlineArg=95;
    retryArg=vbArg=captureArg=0;
    memset(tb_repeat25::counts,0,sizeof(tb_repeat25::counts));
}
static void gates() {
    for(int i=0;i<=17;i++) {
        Display d;
        firstFrame(d);defaults();
        if(i==1)deadlineArg=75;
        if(i==2)captureArg=84;
        if(i==3)captureArg=74;
        if(i==4)deadlineArg=96;
        if(i==5)liveArg=0;
        if(i==6)gateProbe=1;
        if(i==7)gateProbe=0;
        if(i==8)mode=2;
        if(i==9)repeatArg=0;
        if(i==10)retryArg=1;
        if(i==11)vbArg=1;
        if(i==12)phaseArg=0;
        if(i==13)phaseArg=2;
        if(i==14)retryArg=2;
        if(i==15)vbArg=2;
        if(i==16)d.primary=false;
        if(i==17)half=3;
        d.startDirect();
        assert(d.tbEdgePhase25==(i<3));
        assert(d.tbShortRetry25==(i==10) && d.tbVblank25==(i==11));
    }
}
static void scenarios(bool coarse) {
    for(unsigned i=0;i<=38;i++) {
        Display d;
        firstFrame(d);defaults();
        phaseArg=i==4 ? 0 : 1;
        d.startDirect();
        assert(d.present(0) && frameReads==2);
        reg(flush)=0;
        now+=4000000;
        uint64_t edge=now-150000;
        if(i==1)++reg(leftFrame);
        if(i==2)++reg(rightFrame);
        if(i==5)--edge;
        if(i==6)edge=d.latchStart;
        if(i==7)d.rejectRetry=true;
        if(i==8)d.gTbDpuIrqEmpty=1;
        if(i==9)d.traceGpuComplete=false;
        if(i==10)reg(leftFrame)+=2;
        if(i==37)d.vsyncArmed=true;
        d.gTbDpuVblankAbs=d.vsyncPllAnchor=edge;
        d.latchCoarseWake=coarse;
        if(i==11)d.latchTick(0,true);else d.latchTick(edge);
        assert(d.delay==2000 && d.arms==1 && !d.confirmedAt && !d.tb321fu_vblank_relocks);
        assert(!repeatConfirmed && d.tbRepeat.issued && d.transferred && d.latchRequest);
        assert(d.tbRetryEdge25==(((i>=4 && i<=11) || i==37)?0:edge));
        now=edge+2150000;
        if(i==3)now=edge+2999999;
        if(i==12)now=edge+3000000;
        if(i==13)now=edge+1999999;
        if(i==14)++d.gTbDpuVblankAbs;
        if(i==15)++d.vsyncPllAnchor;
        if(i==16)d.gTbDpuIrqEnabled=0;
        if(i==17)d.gTbDpuIrqStorm=1;
        if(i==18)d.gTbDpuHasLatch=0;
        if(i==19)d.gopLatch2Stage=false;
        if(i==20)d.latchPollAbs=0;
        if(i==21)d.vsyncInterval=2*(now-edge);
        if(i==22)d.traceGpuComplete=false;
        if(i==23)++d.tbRepeatTrace25.queued;
        if(i==24)d.gTbDpuIrqEmpty=1;
        if(i==25)now+=50000000;
        if(i==26)d.snapshotPin.busy=true;
        if(i==27)dma[0]=0;
        if(i==28)reg(0x6014)^=1;
        if(i==29)d.wrongHead=true;
        if(i==30)d.gPanelBlanked=true;
        if(i==31)asleep=true;
        if(i==32)reg(flush)=3;
        if(i==33)++d.tbRepeat.seq;
        if(i==34)noCounter=true;
        d.vsyncArmed=i==38;
        if(i!=10 && i!=35)++reg(leftFrame);
        if(i!=35)++reg(rightFrame);
        if(i==36)d.latchTick(now-100);else d.latchTick(0,true);
        assert(!d.tbRetryEdge25 && !tb321fu_ipados27_short_retries());
        const bool recovered=i<4;
        assert(d.tb321fu_vblank_relocks==unsigned(recovered));
        if(i>=26 && i<=35 && i!=30) {
            assert(!d.confirmedAt && !repeatConfirmed && d.latchRequest && d.tbRepeat.issued);
            if(i==32 || i==35) {
                // An intervening tick spends the opportunity, even if a later
                // timer satisfies every condition inside the same time window.
                if(i==32)reg(flush)=0;
                if(i==35)++reg(leftFrame),++reg(rightFrame);
                now+=200000;
                d.latchTick(0,true);
                assert(d.confirmedAt==now && repeatConfirmed && !d.tb321fu_vblank_relocks);
            }
            continue;
        }
        assert(d.confirmedAt==now && !d.delay && repeatConfirmed==1 && !d.tbRepeat.issued);
        if(i!=25) {
            assert(d.vsyncPllAnchor==(recovered?edge:(coarse?0:now)));
            assert(d.overshoots==unsigned(coarse && !recovered));
        }
        if(recovered) {
            uint32_t counts[4];
            tb321fu_ipados27_repeat_stats(counts);
            assert(counts[2]==1 && counts[3]==1 && frameReads==4);
        }
    }
}
static void traceScenarios() {
    gates();scenarios(true);scenarios(false);
}
int main() {
'''))

    def test_repeat_poll_count(self):
        # 24 MHz timebase, ideal 120 Hz edges, 60 fps submissions. Include
        # the 2 ms verification timer in both runs. Real wakeups may drift.
        timing.DisplayTiming25().compile_and_run(r'''
#include "NativeLatchSchedule.h"
#include "Tb321fuFp16Timing.h"
#include <cassert>
using namespace native_latch;
constexpr Config cfg{true,true,200000,7200,3600};
unsigned simulate(unsigned leadUs,bool restore) {
    uint64_t anchor=0;
    unsigned callbacks=0;
    for(unsigned i=1;i<=98;i++) {
        uint64_t irq=2*i*cfg.vsyncInterval, start=irq-24*leadUs;
        auto p=planArm(cfg,anchor,start,true);
        if(p.mode==Mode::CoarseWakeAt &&
           tb_vb25::combine(false,p.deadline,cfg.leadAbs,cfg.pollAbs,cfg.vsyncInterval,
                            anchor,start,irq-2*cfg.vsyncInterval))p.coarseWake=false;
        while(p.deadline<irq) {
            ++callbacks;
            p=planArm(cfg,anchor,p.deadline,false);
        }
        anchor=irq;
        const uint64_t verified=irq+48000;
        ++callbacks;
        if(restore)assert(tb_vb25::retryPhase(start,irq,verified,anchor,irq,
                               cfg.vsyncInterval,cfg.pollAbs,2000000,p.coarseWake));
        finishLatch(true,false,false,restore?irq:verified,anchor,p.coarseWake);
        assert(restore==(anchor==irq));
    }
    return callbacks;
}
int main() {
    assert(simulate(4100,false)==1421 && simulate(4100,true)==319);
    assert(simulate(650,false)==294 && simulate(650,true)==296);
}
''')


if __name__ == '__main__':
    unittest.main()
