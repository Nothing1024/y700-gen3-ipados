// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed direct desktop only. All events come from the display work loop.
// No per-frame log, pixel data, allocation, polling, or display controls.
#pragma once
#include <stdint.h>

namespace tb_frame {
struct Span {
    uint64_t first=0,last=0;
    unsigned confirmed=0,gaps[7]={},peak=0,streak=0,best=0;
    unsigned waits[5]={},waitUs=0,waitPeak=0,irq=0,timeout=0;
    static unsigned us(uint64_t dt) {return unsigned(dt*5/96);} // physical 19.2 MHz
    unsigned elapsed() const {return us(last-first);}
    bool confirm(uint64_t at) {
        if(!at || (last && (at<=last || at-first>19200000ull*31)))return false;
        if(last) {
            const unsigned gap=us(at-last);
            unsigned i=gap<6000?0:gap<11000?1:gap<15000?2:gap<20000?3:gap<30000?4:gap<50000?5:6;
            ++gaps[i];
            if(gap>peak)peak=gap;
            streak=i==1?streak+1:0;
            if(streak>best)best=streak;
        } else first=at;
        ++confirmed;
        last=at;
        return true;
    }
    bool wait(unsigned duration) {
        if(duration>=250000 || duration>UINT32_MAX-waitUs)return false;
        ++waits[duration<1000?0:duration<2000?1:duration<4000?2:duration<8000?3:4];
        waitUs+=duration;
        if(duration>waitPeak)waitPeak=duration;
        return true;
    }
};

struct Recorder {
    Span spans[2]{};
    unsigned active=0,writer=0,bad=0;
    void mark(unsigned elapsed) {
        unsigned expected=elapsed==60?0:elapsed==90?1:elapsed==120?2:4;
        if(expected>2 || !__atomic_compare_exchange_n(&active,&expected,expected+1,false,
                                                      __ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST))fail();
    }
    void fail() {__atomic_store_n(&bad,1u,__ATOMIC_SEQ_CST);}
    enum Event { Confirm, Wait, Irq, Timeout };
    void event(Event kind,uint64_t value=0) {
        unsigned which=__atomic_load_n(&active,__ATOMIC_SEQ_CST);
        if(which<1 || which>2)return;
        unsigned idle=0;
        if(!__atomic_compare_exchange_n(&writer,&idle,1u,false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST)) {
            fail();
            return;
        }
        auto &s=spans[which-1];
        switch(kind) {
            case Confirm: if(!s.confirm(value))fail(); break;
            case Wait: if(value>UINT32_MAX || !s.wait(unsigned(value)))fail(); break;
            case Irq: ++s.irq; break;
            case Timeout: ++s.timeout; break;
            default: fail(); break;
        }
        __atomic_store_n(&writer,0u,__ATOMIC_SEQ_CST);
    }
    bool finish() {
        unsigned idle=0;
        return __atomic_load_n(&active,__ATOMIC_SEQ_CST)==3 &&
               __atomic_compare_exchange_n(&writer,&idle,2u,false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST) &&
               !__atomic_load_n(&bad,__ATOMIC_SEQ_CST);
    }
};
static_assert(sizeof(Recorder)<=256,"bounded performance observations");
}
