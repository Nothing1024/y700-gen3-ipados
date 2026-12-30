// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the timed direct desktop samples these counters. No register reads.
#pragma once
#include <stdint.h>

namespace tb_perf {
struct Point {
    uint64_t tick;
    uint32_t cpu[8][4];  // XNU user, system, idle, nice
    uint32_t valid, touch, flips, waits, waitUs, ge8ms;

    // Differences are taken before computing the fraction. Missing CPU
    // accounting is distinct from an entirely idle core.
    int busyPermille(const Point &start,unsigned i) const {
        if(i>=8 || !(valid & start.valid & (1u<<i)) || tick<=start.tick)return -1;
        uint64_t busy=uint64_t(cpu[i][0]-start.cpu[i][0])+(cpu[i][1]-start.cpu[i][1]);
        uint64_t total=busy+(cpu[i][2]-start.cpu[i][2]);
        if(!total || total>UINT32_MAX)return -1;
        return int((busy*1000+total/2)/total);
    }
};

template<class Lookup,class Read>
static void take(Point &s,uint64_t tick, unsigned touch,const volatile uint32_t *direct,
                 int maxCpu,Lookup lookup,Read read) {
    s={};
    s.tick=tick;
    s.touch=touch;
    s.flips=direct[0];
    s.waits=direct[9];
    s.waitUs=direct[10];
    s.ge8ms=direct[13];
    if(maxCpu!=7)return;
    for(int i=0;i<8;++i) {
        auto proc=lookup(i);
        if(!proc)continue;
        read(proc,s.cpu[i]); // processor_cpu_load_info adds to its output.
        s.valid|=1u<<i;
    }
}

struct Windows {
    Point p[3];
    static bool due(unsigned t) {return t==60 || t==90 || t==120;}
    template<class Lookup,class Read>
    void sample(unsigned t,uint64_t tick,unsigned touch,const volatile uint32_t *direct,
                int maxCpu,Lookup lookup,Read read) {
        if(due(t))take(p[(t-60)/30],tick,touch,direct,maxCpu,lookup,read);
    }
};

// The existing 5-second watchdog cadence is the only clock source here.
// Use the first six consecutive intervals with the same touch presence,
// independently of the flip count or wait duration. No touch coordinates.
struct Activity {
    struct Period {unsigned start;Point begin,end;};
    Point ring[7]{};
    Period idle{},active{};
    unsigned mask[4]{},count=0,history=0;
    bool bad=false;
    static bool due(unsigned t) {return t>=45 && t<=545 && !(t%5);}
    void observe(unsigned t,const Point &p) {
        if(bad || !due(t) || t!=45+5*count || !p.tick) {bad=true;return;}
        if(count) {
            const Point &prev=ring[(count-1)%7];
            if(p.tick<=prev.tick) {bad=true;return;}
            const unsigned i=count-1;
            const unsigned touched=p.touch!=prev.touch;
            mask[i/32]|=touched<<(i%32);
            history=((history<<1)|touched)&63;
            if(count>=6 && (history==0 || history==63)) {
                Period &period=history?active:idle;
                if(!period.start) {
                    period.start=t-30;
                    period.begin=ring[(count-6)%7];
                    period.end=p;
                }
            }
        }
        ring[count%7]=p;
        ++count;
    }
    bool valid() const {return !bad && count==101;}
};
static_assert(sizeof(Activity)<=2048,"bounded five second history");
} // namespace tb_perf
