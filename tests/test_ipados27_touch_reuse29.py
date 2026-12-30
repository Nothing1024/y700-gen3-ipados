# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay complete synthetic point sets in memory, including lost HID lifts."""
from pathlib import Path
import runpy
import unittest

MODEL = runpy.run_path(str(Path(__file__).with_name("test_ipados27_interaction25.py")))
PACKAGE = MODEL["PACKAGE"]
block = MODEL["block"]

CASES = r"""
#include "Tb321fuTouchBoard.h"
#include "Tb321fuNvtProtocol.h"
#include <cstdio>
// DECODE

static unsigned live, starts, lifts, accepted, wrong, cases;
static unsigned latestX[11], beginById[11], endById[11], mustStay;
static tb_nvt_pt_state state;
static void accept(const uint8_t *r) {
    assert(r[0]==3 && r[61] && r[61]<=10);
    unsigned seen=0, next=0;
    for (unsigned i=0; i<r[61]; ++i) {
        auto *f=r+1+i*6;
        unsigned id=f[1], x=f[2]+256u*f[3];
        assert(id>=1 && id<=10);
        unsigned bit=1u<<(id-1);
        assert(!(seen&bit));
        seen|=bit;
        if (f[0]==3) {
            if (!(live&bit)) { ++starts; ++beginById[id]; }
            latestX[id]=x;
            next|=bit;
        } else {
            assert(f[0]==2 && (live&bit) && x==latestX[id]);
            ++lifts; ++endById[id];
        }
    }
    assert((live&~seen)==0 && (mustStay&next)==mustStay);
    live=next;
    ++accepted;
}

// Slots on the wire need not be sorted. Use the real decoder and producer.
static void points(NativeHidInput &d, unsigned mask, unsigned newSet=0, bool fail=false, bool defer=false, unsigned motion=0) {
    uint8_t frame[109]={};
    unsigned n=0;
    for (unsigned id=10; id>0; --id) {
        unsigned bit=1u<<(id-1);
        if (!(mask&bit)) continue;
        unsigned x=(newSet&bit ? 14000 : 1000)+id+motion, y=newSet&bit ? 25500 : 1000;
        uint8_t *p=frame+1+6*n++;
        p[0]=uint8_t((id<<3) | (state.mask&bit ? 2u:1u));
        p[1]=x>>8; p[2]=x; p[3]=y>>8; p[4]=y;
    }
    for (unsigned i=1; i<65; ++i) frame[65]-=frame[i];
    tb_nvt_pt_changes c{};
    assert(tb_nvt_decode_point_109(frame,16000,25600,&state,&c)==TB_NVT_DEC_OK);
    assert(state.mask==mask);
    unsigned orient=0;
    const auto &st=state;
    // CONTACTS
    assert(cnt==n);
    for (unsigned i=0;i<n;++i) {
        native_touch_ids[i]=ids[i]; native_touch_xs[i]=xs[i]; native_touch_ys[i]=ys[i];
    }
    if (defer) {
        // The timer may acquire the gate after publish and before touchNotify.
        d.fail=fail;
        native_touch_count=n;
        native_touch_seq+=2;
        d.timerFired();
        d.touchSend();
    } else d.frame(n,fail);
}

enum Timing { Direct, TimerSuccess, TimerError, TimerSeesNew, RetryNext };
static void check(unsigned initial, unsigned dropped, unsigned later, Timing at, bool loss) {
    ++cases;
    NativeHidInput d;
    live=starts=lifts=accepted=native_touch_hid_reports=0;
    native_touch_seq=0xfffffffa;
    state={};
    touchDelivery={0,0,0,0,0,0,tb321fu_hid27::noRetry};
    const unsigned held=initial&~dropped;
    memset(beginById,0,sizeof beginById);
    memset(endById,0,sizeof endById);
    points(d,initial);
    mustStay=held&later;
    points(d,held,0,loss);
    if (at==TimerSuccess || at==TimerError) {
        d.fail=at==TimerError;
        d.timerFired();
    }
    const unsigned fresh=later&~held;
    points(d,later,fresh,at==RetryNext,at==TimerSeesNew);
    if (at==RetryNext) points(d,later,fresh);
    unsigned checkpoint=accepted;
    d.timerFired();
    assert(checkpoint==accepted && live==later);
    mustStay=0;
    points(d,0);
    bool identity=true;
    for (unsigned id=1;id<=10;++id) {
        unsigned bit=1u<<(id-1);
        unsigned expected=unsigned(bool(initial&bit))+unsigned(bool(fresh&bit));
        identity &= beginById[id]==expected && endById[id]==expected;
    }
    unsigned expected=__builtin_popcount(initial)+__builtin_popcount(fresh);
    bool boundary=loss && at!=TimerSuccess && (later&dropped);
    unsigned count=4u-unsigned(loss && at!=TimerSuccess)+unsigned(boundary);
    if (!identity || starts!=expected || lifts!=expected || touchDelivery.bottom!=unsigned(__builtin_popcount(fresh))
        || live || accepted!=count) {
        if (wrong<4) fprintf(stderr,"timing=%d initial=%u held=%u accepted=%u expected=%u starts=%u lifts=%u expected_each=%u\n",
                             int(at),unsigned(__builtin_popcount(initial)),unsigned(__builtin_popcount(held)),
                             accepted,count,starts,lifts,expected);
        ++wrong;
    }
    assert(touchDelivery.submitted==accepted && touchDelivery.releases==lifts);
    assert(touchDelivery.failed==unsigned(loss)+unsigned(at==TimerError || at==RetryNext));
    assert(touchDelivery.pendingRelease==tb321fu_hid27::noRetry);
}

static void sleepCancel(NativeHidInput &d, bool fail) {
    auto &ptState=state;
    struct Session { unsigned orient; } device{}, *s=&device;
    auto publishContacts=[&](const tb_nvt_pt_state &st, unsigned, void *, void *, void *) {
        assert(!st.mask);
        d.frame(0,fail);
    };
    // CANCEL
}

static void boundaries() {
    NativeHidInput d;
    native_touch_seq=0;
    touchDelivery={0,0,0,0,0,0,tb321fu_hid27::noRetry};
    live=starts=lifts=accepted=native_touch_hid_reports=0;
    constexpr unsigned A=1, B=2, C=4;
    points(d,A|B);
    mustStay=B;
    points(d,B,0,true);
    // B moves throughout. A returns while C first appears. The supplement
    // succeeds, then submission of the new frame fails once.
    rejectAttempt=native_touch_hid_reports+2;
    points(d,A|B|C,A|C,false,false,100);
    assert(live==B && starts==2 && lifts==1 && latestX[2]==1102*32767/16000);
    points(d,A|B|C,A|C,false,false,200);
    assert(live==(A|B|C) && starts==4 && lifts==1);
    // A second, independent departure and reuse cannot end B or C.
    mustStay=B|C;
    points(d,B|C,C,true);
    points(d,A|B|C,C,false,false,300);
    assert(live==(A|B|C) && starts==5 && lifts==2);
    mustStay=0;
    sleepCancel(d,true);
    const auto ticket=touchDelivery.pendingRelease;
    assert(ticket!=tb321fu_hid27::noRetry);
    d.timerFired();  // also fails
    assert(live==(A|B|C) && touchDelivery.pendingRelease==tb321fu_hid27::noRetry);
    points(d,B|C,B|C);
    assert(live==(B|C) && starts==7 && lifts==5);
    const unsigned before=accepted;
    d.touchSend(ticket); // even an obsolete callback cannot lift the new B/C
    d.timerFired();
    assert(accepted==before && live==(B|C));
    sleepCancel(d,false);
    sleepCancel(d,false);
    assert(!live && starts==7 && lifts==7 && accepted==before+1);
    points(d,B|C,B|C);
    points(d,0);
    assert(!live && starts==9 && lifts==9);
}
int main() {
    for (unsigned i=0;i<10;++i) {
        const unsigned bit=1u<<i, other=1u<<((i+1)%10);
        check(bit,bit,bit,Direct,true);
        check(1023,bit,1023,Direct,true);
        check(bit,bit,bit,TimerSeesNew,true);
        check(bit,bit,bit,TimerError,true);
        check(bit,bit,bit,TimerSuccess,true);
        check(bit,bit,other,Direct,true);
        check(1023,bit,1023,RetryNext,true);
        check(1023,bit,1023,Direct,false);
        check(1023u^other,bit,1023,Direct,true);
    }
    check(1023,1023,1023,Direct,true);
    check(1023,0x155,1023,Direct,true);
    printf("cases=%u mismatched=%u\n",cases,wrong);
    if (wrong) return 1;
    boundaries();
    puts("continuous IDs, failed new frame, sleep and obsolete timer passed");
    return 0;
}
"""


def source():
    hid=(PACKAGE/"NativeHidInput.cpp").read_text()
    driver=(PACKAGE/"Tb321fuTouchProbe.cpp").read_text()
    protocol=(PACKAGE/"Tb321fuNvtProtocol.c").read_text()
    fields=block(hid,"uint32_t lastSeq=","// One finger set")
    send=block(hid,"void touchSend(uint32_t","    public:")
    send=send.split("#else",1)[0]+send.split("#endif",1)[1]
    send=send.replace('__asm__ volatile("dmb ish":::"memory");',"")
    tick=block(hid,"if(self->buttonsOnly){","if(!self->down && !hasEventDriver")
    replay=MODEL["HID_REPLAY"].split("int main()",1)[0]
    replay=replay.replace("struct NativeHidInput {","static unsigned rejectAttempt;\nstatic void accept(const uint8_t *);\nstruct NativeHidInput {")
    replay=replay.replace("return fail ?", "if (native_touch_hid_reports+1==rejectAttempt) return kIOReturnNoMemory;\n        if (!fail) accept(buf->bytes);\n        return fail ?")
    decoder=block(protocol,"int tb_nvt_decode_point_109(","\n}")+"\n}"
    contacts=block(driver,"int ids[TB_NVT_MAX_FINGERS], xs[","if (gMailboxLock)")
    sleep=driver[driver.index("// Clear the latch before callbacks"):]
    cancel=block(sleep,"if (ptState.mask != 0) {","if (&tb321fu_touch_screen_cancel)")
    return (replay.replace("FIELDS",fields).replace("SEND",send).replace("TICK",tick)
            + CASES.replace("// DECODE",decoder).replace("// CONTACTS",contacts).replace("// CANCEL",cancel))


class ReusedId(unittest.TestCase):
    def test_lost_lift(self):
        MODEL["run_cpp"](source())


if __name__ == "__main__":
    unittest.main()
