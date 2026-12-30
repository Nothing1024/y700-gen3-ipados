# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic late sleep around HID preparation, ID reuse and empty lifts."""
from pathlib import Path
import runpy
import unittest

REUSE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_touch_reuse29.py")))

PRE = r"""
#include <thread>
#include <initializer_list>
enum { TB_TOUCH_INTID = 42 };
using event_t = volatile uint32_t *;
static volatile uint32_t native_touch_irq_stats[4] = {1};
static int mask(unsigned, bool) { return 0; }
static auto armcpu_spi_mask = mask;
static void thread_wakeup(event_t) {}
// POWER
static bool inGateWait, preparing, inSubmit, wakeNow, repeatOnLift, firePending;
static unsigned stale, errors, allocated, attempts, multi, peak, tips;
static void standby(bool wake) {
    tb321fu_touch_set_sleep(true);
    if (wake) tb321fu_touch_set_sleep(false);
    assert(touchSleeping()!=wake);
    assert(__atomic_load_n(&gTouchAsleep,__ATOMIC_ACQUIRE)&kTouchCancelPending);
}
static void transition(bool &hook) {
    if (!hook) return;
    hook=false;
    std::thread([]{ standby(wakeNow); }).join();
}
"""

CASES = r"""
enum Phase { Gate, Partial, Buffer, Supplement, SupplementFailed, InFlight, OrdinaryLift };

static void check(Phase at, bool wake, bool errorOnLift, bool fallback) {
    constexpr unsigned A=1, B=2, C=4;
    NativeHidInput d;
    if (fallback) d.touchReportBuf=nullptr;
    live=starts=lifts=accepted=native_touch_hid_reports=mustStay=stale=rejectAttempt=0;
    state={};
    native_touch_seq=0xfffffffau;
    gTouchAsleep=0;
    touchDelivery={0,0,0,0,0,0,tb321fu_hid27::noRetry};
    wakeNow=wake;
    inGateWait=preparing=inSubmit=repeatOnLift=false;
    memset(edge::native_touch_hid_multi,0,sizeof edge::native_touch_hid_multi);
    attempts=multi=peak=tips=0;
    points(d,A|B);
    const uint32_t prior=d.lastSeq;
    mustStay=at==OrdinaryLift ? 0:B;
    if (at==Supplement || at==SupplementFailed) {
        // A lifts and B continues. After a failed HID report, A returns and
        // C joins. Sleep is requested in the callback finishing the old set.
        points(d,B,0,true);
        if (at==SupplementFailed) rejectAttempt=native_touch_hid_reports+1;
        inSubmit=true;
        points(d,A|B|C,A|C);
    } else {
        inGateWait=at==Gate || at==Partial || at==OrdinaryLift;
        preparing=at==Buffer;
        inSubmit=at==InFlight;
        if (at==OrdinaryLift) points(d,0,0,errorOnLift);
        else if (at==Partial) points(d,B|C,C);
        else points(d,A|B|C,C);
    }
    assert(!inGateWait && !preparing && !inSubmit && !allocated);
    // An already entered submission can finish. It must then be lifted.
    const unsigned target=at==InFlight ? 3 : 2;
    if (starts!=target || stale) {
        ++errors;
        std::printf("phase=%d woke=%u lift_error=%u fallback=%u extra_starts=%u stale_submits=%u\n",
                    int(at),unsigned(wake),unsigned(errorOnLift),unsigned(fallback),starts-target,stale);
    }
    if (!stale && at!=InFlight && at!=OrdinaryLift) {
        assert(d.lastSeq==prior && touchDelivery.peak==2 && touchDelivery.multi==1);
        assert(touchDelivery.bottom==0);
        assert(touchDelivery.submitted==1u+unsigned(at==Supplement));
        assert(touchDelivery.failed==unsigned(at==Supplement)+2u*unsigned(at==SupplementFailed));
        assert(touchDelivery.pendingRelease==tb321fu_hid27::noRetry);
    }
    mustStay=0;
    // The touch consumer is the only writer allowed to acknowledge pending.
    // Re-enter once from the cancellation report and preserve the second latch.
    repeatOnLift=wake && at!=OrdinaryLift;
    sleepCancel(d,errorOnLift);
    assert(!repeatOnLift);
    if (wake && at!=OrdinaryLift) {
        assert(gTouchAsleep==kTouchCancelPending);
        sleepCancel(d,false);
    }
    uint32_t oldTicket=touchDelivery.pendingRelease;
    if (errorOnLift) {
        assert(d.clock.ms==8 && oldTicket!=tb321fu_hid27::noRetry);
        d.fail=false;
        d.timerFired();
        assert(d.clock.ms==1000);
    }
    assert(!live && lifts==starts && !allocated);
    if (!wake) tb321fu_touch_set_sleep(false);
    assert(gTouchAsleep==0);
    const auto count=accepted;
    points(d,A|C,A|C);
    if (errorOnLift) d.touchSend(oldTicket);
    d.timerFired();
    assert(live==(A|C) && accepted==count+1);
    points(d,0);
    assert(!live && lifts==starts && !allocated);
    assert(native_touch_hid_reports==attempts);
    assert(edge::native_touch_hid_multi[0]==multi && edge::native_touch_hid_multi[1]==peak);
    assert(edge::native_touch_hid_multi[2]==tips);
    assert(touchDelivery.submitted==accepted && touchDelivery.releases==lifts);
    assert(touchDelivery.pendingRelease==tb321fu_hid27::noRetry);
    assert(touchDelivery.failed==unsigned(errorOnLift)+unsigned(at==Supplement)+2u*unsigned(at==SupplementFailed));
}
// All old IDs departed. An old timer can acquire the gate while the next
// frame is pending, and an empty supplement must still reach the sink.
static void lostFinal(bool wake, bool fallback, bool loseSupplement) {
    constexpr unsigned A=1,B=2,C=4;
    NativeHidInput d;
    if (fallback) d.touchReportBuf=nullptr;
    live=starts=lifts=accepted=native_touch_hid_reports=mustStay=stale=rejectAttempt=0;
    state={};
    native_touch_seq=gTouchAsleep=0;
    touchDelivery={0,0,0,0,0,0,tb321fu_hid27::noRetry};
    wakeNow=wake;
    points(d,A|B);
    points(d,0,0,true);
    const uint32_t old=touchDelivery.pendingRelease;
    assert(old!=tb321fu_hid27::noRetry && d.clock.ms==8);
    if (loseSupplement) rejectAttempt=native_touch_hid_reports+1;
    inGateWait=firePending=true;
    points(d,A|C,A|C);
    if (stale || starts!=2) ++errors;
    if (!stale) assert(live==(loseSupplement ? A|B : 0));
    assert(!firePending && d.clock.ms==1000);
    sleepCancel(d,false);
    if (!wake) tb321fu_touch_set_sleep(false);
    assert(!live && !gTouchAsleep && !allocated);
    points(d,A|C,A|C);
    const unsigned before=accepted;
    d.touchSend(old);
    d.timerFired();
    assert(accepted==before && live==(A|C));
    points(d,0);
    assert(!live && starts==lifts && !allocated);
}

int main(){
    (void)wrong;
    for(auto phase:{Gate,Partial,Buffer,Supplement,SupplementFailed,InFlight,OrdinaryLift})
        for(bool wake:{false,true})
            for(bool error:{false,true})
                for(bool fallback:{false,true}) {
                    check(phase,wake,error,fallback);
                    ++cases;
                }
    for(bool wake:{false,true})
        for(bool fallback:{false,true})
            for(bool lose:{false,true}) {
                lostFinal(wake,fallback,lose);
                ++cases;
            }
    std::printf("sleep_boundary_cases=%u stale=%u\n",cases,errors);
    return errors!=0;
}
"""


def source():
    driver=(REUSE["PACKAGE"]/"Tb321fuTouchProbe.cpp").read_text()
    block=REUSE["block"]
    power=block(driver,"volatile uint32_t gIrqEvents", "void touchIrq(void *)")
    text=REUSE["source"]()
    text=text.split("enum Timing",1)[0]+block(text,"static void sleepCancel(", "static void boundaries()")
    # Exercise the board's actual acknowledgement point and setter, while
    # the earlier HID-only tests deliberately model an always-awake producer.
    text=text.replace("static bool tb321fu_ipados27_touch_blocked() { return false; }","")
    text=text.replace("struct IOBufferMemoryDescriptor {",
                      PRE.replace("// POWER",power)+"\nstruct IOBufferMemoryDescriptor {")
    text=text.replace("if (ptState.mask != 0) {",
                      block(driver,"__atomic_fetch_and(&gTouchAsleep, ~kTouchCancelPending", "#endif")
                      +"if (ptState.mask != 0) {")
    text=text.replace("native_touch_seq += 2;", """native_touch_seq += 2;
        transition(inGateWait);
        if (firePending) { firePending=false; timerFired(); }""")
    text=text.replace("assert(size == sizeof(bytes));","assert(size == sizeof(bytes)); transition(preparing);")
    text=text.replace("((void)(buf))", "do { assert(buf && allocated); --allocated; delete buf; } while (0)")
    text=text.replace("withBytes(const void *, unsigned, int) { return nullptr; }", """withBytes(
            const void *data, unsigned size, int) {
        auto *out=new IOBufferMemoryDescriptor;
        ++allocated;
        out->writeBytes(0,data,size);
        transition(preparing);
        return out;
    }""")
    text=text.replace("assert(buf == &buffer && buf->bytes[0] == 3);", """assert(buf && buf->bytes[0]==3);
        ++attempts;
        unsigned down=0;
        for (unsigned i=0; i<buf->bytes[61]; ++i) down+=(buf->bytes[1+6*i]==3);
        multi+=down>=2;
        if (peak<down) peak=down;
        tips+=buf->bytes[61]-down;
        if (gTouchAsleep && down) ++stale;
        if (inSubmit) {
            inSubmit=false;
            standby(wakeNow);
        }
        if (repeatOnLift && buf->bytes[1]==2) {
            repeatOnLift=false;
            standby(true);
        }""")
    return text+CASES


class TouchBoundary(unittest.TestCase):
    def test_cancel_at_handoff(self):
        REUSE["MODEL"]["run_cpp"](source())


if __name__ == "__main__":
    unittest.main()
