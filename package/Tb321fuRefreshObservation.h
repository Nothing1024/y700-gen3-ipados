// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed profile 4 only. Registry IDs are monotonic across client lifetimes.
// Keep no IOUserClient pointers or call arguments. Classify scalar inputs
// only on previously opened display clients and only for selector 72.
#pragma once
#include <stdint.h>

namespace tb_refresh {
struct Calls {
    unsigned ok=0, failed=0, lastError=0;
    void record(unsigned result) {
        if(result)__atomic_store_n(&lastError,result,__ATOMIC_RELAXED);
        __atomic_add_fetch(result?&failed:&ok,1u,__ATOMIC_RELEASE);
    }
    Calls read()const {
        return {__atomic_load_n(&ok,__ATOMIC_ACQUIRE), __atomic_load_n(&failed,__ATOMIC_ACQUIRE),
                __atomic_load_n(&lastError,__ATOMIC_RELAXED)};
    }
};

struct DisplayClients {
    static constexpr unsigned slots=128, probes=8;
    // Pinned iPadOS 21H461. Selector 72 is shared by enable and disable
    // for several notification types. Selector 73 changes frame information.
    enum Kind : unsigned { Ignore, Wait, FrameChange, VsyncOn, VsyncOff,
                           FrameOn, FrameOff, Other, Unknown, End };
    struct Snapshot {
        Calls all{};
        Calls types[End]{};
    };
    uint64_t ids[slots]={};
    unsigned tracked=0, repeated=0, missing=0;
    unsigned last72=0;
    Calls calls[End]{};
    static bool enabled(unsigned profile,unsigned seconds,unsigned hz) {
        return profile==4 && seconds==600 && hz==120;
    }
    void opened(uint64_t id) {
        for(unsigned i=0;id && i<probes;++i) {
            uint64_t old=0;
            if(__atomic_compare_exchange_n(&ids[(id+i)%slots],&old,id,false,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE)){
                __atomic_add_fetch(&tracked,1u,__ATOMIC_RELAXED);
                return;
            }
            if(old==id){
                __atomic_add_fetch(&repeated,1u,__ATOMIC_RELAXED);
                return;
            }
        }
        __atomic_add_fetch(&missing,1u,__ATOMIC_RELAXED);
    }
    bool contains(uint64_t id)const {
        if(!id)return false;
        for(unsigned i=0;i<probes;++i) {
            const auto owner=__atomic_load_n(&ids[(id+i)%slots],__ATOMIC_ACQUIRE);
            if(!owner)return false;
            if(owner==id)return true;
        }
        return false;
    }
    Kind classify(uint64_t id,unsigned selector,const uint64_t *input,unsigned count)const {
        if(!contains(id))return Ignore;
        if(selector==6)return Wait;
        if(selector==73)return FrameChange;
        if(selector!=72)return Ignore;
        // Kernel-owned scalar array, never follow a pointer supplied by the caller.
        if(!input || count!=4 || input[3] || bool(input[0])!=bool(input[1]))return Unknown;
        if(input[2]==5)return input[0]?VsyncOn:VsyncOff;
        if(input[2]==3)return input[0]?FrameOn:FrameOff;
        return Other;
    }
    void returned(unsigned kind,unsigned result) {
        if(kind<=Ignore || kind>=End)return;
        if(kind>=VsyncOn && result)__atomic_store_n(&last72,result,__ATOMIC_RELAXED);
        calls[kind].record(result);
    }
    Snapshot read()const {
        Snapshot s{};
        for(unsigned i=Wait;i<End;++i){
            s.types[i]=calls[i].read();
            if(i<VsyncOn)continue;
            s.all.ok+=s.types[i].ok;
            s.all.failed+=s.types[i].failed;
        }
        if(s.all.failed)s.all.lastError=__atomic_load_n(&last72,__ATOMIC_RELAXED);
        return s;
    }
};
}
