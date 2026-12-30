// SPDX-License-Identifier: BSD-2-Clause-Patent
// Observations only. Never schedule a reset or modify a timeout.
#pragma once
#include <stdint.h>
namespace tb_timing {
constexpr uint64_t hz=19200000,ticksMs=hz/1000;
// Per-core independent timestamps. A secondary can enter its own
// initialization before the CPU_ON caller resumes. Zero means unobserved.
struct CoreTimes {
    uint64_t ticks[8][5];
    void record(unsigned cpu,unsigned phase,uint64_t tick) {
        if(!cpu || cpu>7 || phase>=5 || !tick)return;
        uint64_t empty=0;
        __atomic_compare_exchange_n(&ticks[cpu][phase],&empty,tick,false,__ATOMIC_RELEASE,__ATOMIC_RELAXED);
    }
    uint64_t read(unsigned cpu,unsigned phase)const {
        return cpu && cpu<=7 && phase<5?__atomic_load_n(&ticks[cpu][phase],__ATOMIC_ACQUIRE):0;
    }
};
// Snapshot at 15 s, before any timed hardware trial or live profile 4. Returning
// from processor_start does not establish that a secondary reached initCPU.
struct CoreStart {
    unsigned request=0,edge=0,running=0,seen=0,started=0,timer=0,returned=0,psci=0,failed=0;
    bool ready()const{
        return request==1 && edge==1 && running==7 && seen==0xff && started==0xfe &&
               returned==0xfe && !psci && !failed && (timer&1) && (timer&0xfe);
    }
};
struct Watch {
    uint64_t first=0,last=0,peak=0,period=0,errors=0;
    unsigned previous[8]{},timer=0,ever=0,at=0,samples=0,invalid=0;
    void begin(uint64_t now,uint64_t clock,uint64_t result){
        if(first || !now || clock!=hz)++invalid;
        first=last=now;errors=result;
    }
    void note(uint64_t now,unsigned t,uint64_t result,const volatile uint32_t *perCpu){
        if(!first || now<last || !t || t>3600 || t!=(samples+1)*5 || !perCpu){++invalid;return;}
        period=now-last;
        if(period>peak){peak=period;at=t;}
        last=now;++samples;
        errors|=result;
        timer=0;
        for(unsigned n=0;n<8;++n){
            unsigned v=perCpu[n];
            if(v!=previous[n])timer|=1u<<n;
            previous[n]=v;
        }
        ever|=timer;
    }
    uint64_t realMs()const{return (last-first)/ticksMs;}
    uint64_t peakMs()const{return peak/ticksMs;}
    uint64_t gapMs()const{return period/ticksMs;}
    bool late()const{return gapMs()>=5500 || errors || invalid;}
};
}
