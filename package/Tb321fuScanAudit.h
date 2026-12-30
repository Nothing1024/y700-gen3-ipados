// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>
namespace tb_scan {
// Call once per retired request on the display work loop. A second flip
// of the same memory is not a return. Count it only after both pipes
// confirmed the same mapped address and no other page was handed back.
struct Audit {
    uint32_t starts=0,replacements=0,repeats=0,blanks=0,errors=0;
    uint32_t lastAddress=0,snapshotRows=0,snapshotFaults=0,released=0;
    const void *last=nullptr;
    bool active=false;
    void begin() {
        *this={};
        active=true;
    }
    void event(const void *before,const void *after,const void *returned,
               const void *blank,uint32_t address,bool confirmed) {
        if(!active)return;
        if(!after || !confirmed || before!=last || !blank)++errors;
        const bool had=before && before!=blank, has=after && after!=blank;
        if(has!=bool(address) || (before && before!=after ? before : nullptr)!=returned)++errors;
        if(has) {
            if(!had)++starts;
            else if(before==after) {
                if(lastAddress!=address)++errors;
                ++repeats;
            } else {
                if(lastAddress==address)++errors;
                ++replacements;
            }
        } else if(had)++blanks;
        last=after;
        lastAddress=address;
    }
    bool balanced(uint32_t flips,uint32_t returns) const {
        return active && starts && !errors && uint64_t(starts)+replacements+repeats==flips &&
            starts==uint64_t(blanks)+(lastAddress?1u:0u) && uint64_t(replacements)+blanks==returns;
    }
};

// Read-only observations after the timed return to the boot framebuffer.
// Require both counters to keep advancing in *each* interval. An idle
// desktop need not submit a swap, so count compositor work separately.
struct Recovery {
    static constexpr uint32_t samples=10;
    uint32_t count=0,frames[2]={},previous[2]={};
    uint64_t first=0,latest=0;
    bool add(uint64_t tick,uint32_t left,uint32_t right) {
        if(count>=samples)return false;
        if(count) {
            if(tick<=latest || tick-latest>4*19200000ull)return false;
            const uint32_t a=left-previous[0], b=right-previous[1];
            const uint64_t dt=tick-latest;
            if(dt<2900*19200ull || a>500 || b>500 || a>b+1 || b>a+1)return false;
            const uint32_t delta[]={a,b};
            for(uint32_t n:delta) {
                const uint64_t scaled=uint64_t(n)*19200000;
                if(scaled<118*dt || scaled>122*dt)return false;
            }
            frames[0]+=a;
            frames[1]+=b;
        } else first=tick;
        previous[0]=left; previous[1]=right; latest=tick;
        ++count;
        return true;
    }
};
} // namespace tb_scan
