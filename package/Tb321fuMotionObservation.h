// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bounded motion reports. One producer per array. No locks on the HID path.
#pragma once
#include <stdint.h>
namespace tb_motion {
struct EventSample {
    unsigned sequence=0,when=0,bits=0,checked=0,drivers=0,clients=0,queues=0;
    int age=-1,enqueued=-1,dropped=-1,type=-1;
    int eventAge=-1,notifications=-1,empty=-1;
    uint64_t clientReg=0;
    char creator[64]{};
    // Snapshot of published counters only. Equality is not an acknowledgement
    // from a UI client, and missing fields must not look like an empty queue.
    void queue(int head,int tail,int count) {
        empty=(head<0 || tail<0)?-1:int(head==tail);
        notifications=count;
    }
    void finish() {
        if(drivers!=1)age=-1;
        if(clients!=1){
            enqueued=dropped=type=eventAge=-1;
            clientReg=0;creator[0]=0;
        }
        if(clients!=1 || queues!=1)notifications=empty=-1;
    }
};
struct Observation {
    static constexpr unsigned limit=32;
    struct Submission {unsigned ms,bits;};
    uint64_t epoch=0;
    Submission reports[limit]{};
    EventSample observed[limit]{};
    unsigned sent=0,read=0,extra=0,missed=0;
    unsigned elapsed(uint64_t ticks)const{
        const uint64_t origin=__atomic_load_n(&epoch,__ATOMIC_ACQUIRE);
        if(!origin || ticks<=origin || ticks-origin>=19200000ULL*610)return 0;
        return unsigned((ticks-origin)/19200);
    }
    void push(uint64_t ticks,unsigned bits) {
        const unsigned ms=elapsed(ticks);
        if(!ms || !bits || bits&~0x7eu || bits&(bits-1))return;
        const unsigned i=__atomic_load_n(&sent,__ATOMIC_RELAXED);
        if(i==limit){__atomic_add_fetch(&extra,1u,__ATOMIC_RELAXED);return;}
        reports[i]={ms,bits};
        __atomic_store_n(&sent,i+1,__ATOMIC_RELEASE);
    }
    unsigned size()const{return __atomic_load_n(&sent,__ATOMIC_ACQUIRE);}
    unsigned count()const{return __atomic_load_n(&read,__ATOMIC_ACQUIRE);}
    bool pending(unsigned last,unsigned at,EventSample &s)const {
        const unsigned n=size();
        if(!n || n<=last || count()>=limit)return false;
        const auto &report=reports[n-1];
        if(at<report.ms+80)return false;
        s.sequence=n;s.when=report.ms;s.bits=report.bits;s.checked=at;
        return true;
    }
    bool save(unsigned last,const EventSample &s) {
        const unsigned n=count();
        if(n>=limit || !s.sequence || s.sequence<=last || s.sequence!=size())return false;
        observed[n]=s;
        __atomic_add_fetch(&missed,s.sequence-last-1,__ATOMIC_RELAXED);
        __atomic_store_n(&read,n+1,__ATOMIC_RELEASE);
        return true;
    }
};
}
