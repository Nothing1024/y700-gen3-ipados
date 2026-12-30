// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed time points in the physical direction endpoint. No callbacks, queues,
// I/O, dynamic allocation or output on the paths being timed.
#pragma once
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
#include <stdint.h>
#endif
namespace tb_motion {
struct Startup {
    enum Step : unsigned {MatchBegin,MatchEnd,AttachBegin,AttachEnd,StartBegin,StartEnd,
                          Registered,ReportBegin,ReportEnd,Count};
    unsigned ms[Count]{};
    unsigned failed{};
    void first(Step where,unsigned elapsed) {
        if(unsigned(where)>=Count || !elapsed || elapsed>190000) {
            __atomic_store_n(&failed,1u,__ATOMIC_RELEASE);
            return;
        }
        unsigned zero=0;
        __atomic_compare_exchange_n(&ms[where],&zero,elapsed,false,__ATOMIC_RELEASE,__ATOMIC_RELAXED);
    }
    void recordResult(bool ok) {
        if(!ok)__atomic_store_n(&failed,1u,__ATOMIC_RELEASE);
    }
    unsigned get(Step where) const {
        return unsigned(where)<Count ? __atomic_load_n(&ms[where],__ATOMIC_ACQUIRE) : 0;
    }
    unsigned errors() const{return __atomic_load_n(&failed,__ATOMIC_ACQUIRE);}
};
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
// One monitor and one direction work loop. No registry objects cross threads.
struct OrientationReady {
    enum : unsigned { limitMs=3000, maxChecks=30, noClock=~1u, timeout=~0u };
    unsigned probes=0, verdict=0, started=0, sampleGeneration=0;
    uint64_t sampleTicks=0;

    static bool within(unsigned registered,unsigned now) {
        return registered && now>=registered && now-registered<limitMs;
    }
    unsigned checks() const { return __atomic_load_n(&probes,__ATOMIC_ACQUIRE); }
    unsigned decision() const { return __atomic_load_n(&verdict,__ATOMIC_ACQUIRE); }
    unsigned beginMs() const {
        const unsigned t=__atomic_load_n(&started,__ATOMIC_ACQUIRE);
        return t>=noClock?0:t;
    }
    // Only the observer may probe or publish. Publish at most one baseline.
    bool probe(unsigned registered,unsigned now) {
        if(!within(registered,now) || decision() || checks()>=maxChecks)return false;
        __atomic_add_fetch(&probes,1u,__ATOMIC_RELEASE);
        return true;
    }
    void publish(unsigned registered,unsigned now,unsigned generation,uint64_t ticks) {
        if(!within(registered,now) || !generation || (generation&1u) || !ticks || decision())return;
        sampleGeneration=generation;
        sampleTicks=ticks;
        unsigned zero=0;
        __atomic_compare_exchange_n(&verdict,&zero,now,false,__ATOMIC_RELEASE,__ATOMIC_RELAXED);
    }
    // The callback never waits on the observer. Its own clock controls expiry.
    bool enter(unsigned registered,unsigned now,unsigned &generation,uint64_t &last) {
        if(__atomic_load_n(&started,__ATOMIC_ACQUIRE))return true;
        unsigned result=decision();
        if(!result) {
            if(within(registered,now))return false;
            const unsigned fallback=registered && now>=registered?timeout:noClock;
            if(__atomic_compare_exchange_n(&verdict,&result,fallback,false,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE))
                result=fallback;
        }
        if(result<noClock) {
            // A publication can race the callback's earlier time sample.
            if(now && now<result && registered && now>=registered)return false;
            generation=sampleGeneration;
            last=sampleTicks;
        }
        __atomic_store_n(&started,now?now:noClock,__ATOMIC_RELEASE);
        return true;
    }
};
#endif
}
