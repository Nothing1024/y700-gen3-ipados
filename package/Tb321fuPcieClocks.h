// SPDX-License-Identifier: BSD-2-Clause-Patent
// The vote masks and offsets are independently extracted from gcc-pineapple.ko
// and tcsrcc-pineapple.ko by scripts/check-tb321fu-pcie.py.
#pragma once
#include <stdint.h>
namespace tb_pcie {
enum class Clock:unsigned {Ref,Main,Local};
constexpr uint32_t offFlag=1u<<31;
constexpr uint32_t clockMask(Clock id) {
    // Excludes PIPE (vote8 bit 4) which requires a ready PHY.
    return id==Clock::Ref?1u:id==Clock::Main?0x581000u:id==Clock::Local?0x6fu:0;
}
constexpr Clock ordering[3]={Clock::Ref,Clock::Main,Clock::Local};
constexpr bool branchSet(uint32_t word) {return word!=~0u && (word&offFlag)==0;}
constexpr bool sources(uint32_t mux,uint32_t aux,uint32_t rate,bool managed) {
    // The sequencer uses HID=1 after D3. Like HID=0 it selects
    // undivided XO. Only tolerate it on exit, never at initial handoff.
    return !aux && ((mux==2 && (rate==0x100000 || (managed && rate==0x100001))) ||
                     (managed && mux==0 && rate==0x100605));
}
struct Clocks {
    uint32_t before[3]{},after[3]{},on[3]{};
    unsigned changed=0,ready=0,restored=0,iterations=0,bad=0,active=0;
    int probe=0;
    template<class Bus> static bool checked(Bus &bus,Clock field,uint32_t wanted,uint32_t v) {
        const uint32_t mask=clockMask(field);
        if(!mask || ((wanted|v)&~mask) || wanted==v)return false;
        const uint32_t word=bus.read(field);
        if(word==~0u || (word&mask)!=wanted)return false;
        if(!bus.update(field,word,(word&~mask)|v))return false;
        const uint32_t read=bus.read(field);
        return read!=~0u && (read&mask)==v;
    }
    template<class Bus,class Probe> int run(Bus &bus,Probe &visit) {
        if(iterations||changed||bad||!bus.prepared())return 51;
        for(unsigned i=0;i<3;i++){
            auto word=bus.read(ordering[i]);
            if(word==~0u || (word&clockMask(ordering[i]))!=(i==1?0x400000u:0u))return 51;
            before[i]=word&clockMask(ordering[i]);
        }
        for(unsigned i=0;i<3;i++) {
            auto field=ordering[i];
            changed=i+1;
            if(!checked(bus,field,before[i],clockMask(field))) {bad=i+1;break;}
            on[i]=bus.read(field);
        }
        if(!bad) {
            for(unsigned i=0;i<100;++i) {
                ++iterations;
                active=bus.branches();
                if(active==~0u)break;
                if((active&0xc0)==0xc0 && !(active&0x800) && bus.stable()) {
                    ready=1;
                    break;
                }
                bus.delay();
            }
        }
        if(ready)probe=visit();
        bool rollback=true;
        for(unsigned j=changed;j;j--){
            const auto i=j-1;
            const auto field=ordering[i];
            const uint32_t mask=clockMask(field);
            uint32_t r=bus.read(field);
            if(r==~0u || ((r&mask)!=before[i] && !checked(bus,field,mask,before[i])))rollback=false;
        }
        for(unsigned i=0;i<3;i++){
            const auto word=bus.read(ordering[i]);
            after[i]=word&clockMask(ordering[i]);
            if(word==~0u || after[i]!=before[i])rollback=false;
        }
        restored=rollback && bus.stable();
        if(!restored)return 53;
        if(!ready)return 52;
        return probe;
    }
};
}
