// SPDX-License-Identifier: BSD-2-Clause-Patent
// A single, timed D0 request for PCIe0 in a cold, unowned CRM. DTB 6 and
// crm.ko define two performance resources, 16 BW nodes and five power states.
// No channel-1 voter, BW, global state, SW vote or IRQ write is supported.
#pragma once
#include "Tb321fuPcieCrmData.h"
namespace tb_pcie {
enum class CrmRegion:unsigned { Request, Sequencer, Status };
constexpr auto cr=CrmRegion::Request,seq=CrmRegion::Sequencer,live=CrmRegion::Status;
constexpr uint32_t d0=4; // Three speed entries in DT plus the L1SS level
constexpr uint32_t perfMap[]={0x200,0x240,0x280,0x800,0x840};
constexpr uint32_t bandwidthMap[]={0x2c0,0x340,0x880,0x900,0x980};
constexpr unsigned programLength=20;
constexpr unsigned programOffset(unsigned i) {return i<13?i*4:0x1000+(i-13)*4;}
constexpr uint32_t instruction(unsigned i) {return i<13?stateCode[i]:i<20?stateBranches[i-13]:0;}
constexpr bool writable(CrmRegion region,unsigned off,uint32_t v) {
    if(region==cr) {
        if(off==0x1020)return v==1 || v==2;
        return (off==0x200 || off==0x240) && (!v || v==d0);
    }
    if(region!=seq)return false;
    if(off==0x1090)return v<=1;
    for(unsigned i=0;i<programLength;++i)
        if(programOffset(i)==off)return instruction(i) && (!v || v==instruction(i));
    return false;
}
struct Crm {
    unsigned stage=0,words=0,perf=0,restored=0,channel=0,original=0,up=0,down=0,requested=0;
    unsigned bad=0,raw=0,checks=0;
    unsigned transient=0,switches=0,first=0,acknowledged=0;
    unsigned released=0,preDrop=~0u;
    int probe=0;
    template<class Bus> bool is(Bus &b,CrmRegion reg,unsigned off,uint32_t wanted) {
        ++checks;
        const uint32_t value=b.read(reg,off);
        if(value==wanted)return true;
        if(!bad){bad=((unsigned(reg)+1)<<16)|off;raw=value;}
        return false;
    }
    template<class Bus> bool idle(Bus &b) {
        return b.stopped() && is(b,cr,0,0x10000) && is(b,cr,4,0x1228225) &&
            is(b,cr,8,0x40108128) && is(b,cr,12,1) && is(b,cr,0x1004,0) && is(b,cr,0x1024,0) &&
            is(b,seq,0x1040,0) && is(b,seq,0x1048,0);
    }
    template<class Bus> bool resources(Bus &b,unsigned allowed) {
        for(auto base:perfMap)for(unsigned i=0;i<4;i++){
            const uint32_t off=base+4*i;
            if(!i && (base==0x200 || base==0x240)) {
                uint32_t v=b.read(cr,off);
                if(allowed==2 && (v==0 || v==d0))continue;
                if(v==(allowed==1?d0:0))continue;
                if(!bad){bad=0x10000|off;raw=v;}return false;
            }
            if(!is(b,cr,off,0))return false;
        }
        for(auto base:bandwidthMap)for(unsigned i=0;i<32;i++)
            if(!is(b,cr,base+4*i,0))return false;
        return true;
    }
    template<class Bus> bool program(Bus &b,bool exact) {
        for(unsigned i=0;i<programLength;++i){
            unsigned v=b.read(seq,programOffset(i));
            if(v==instruction(i) || (!exact && !v))continue;
            if(!bad){bad=0x20000|programOffset(i);raw=v;}return false;
        }
        return true;
    }
    template<class Bus> bool set(Bus &b,CrmRegion reg,unsigned off,unsigned old,unsigned v) {
        if(!writable(reg,off,v) || !idle(b) || !is(b,reg,off,old))return false;
        return b.write(reg,off,old,v) && is(b,reg,off,v);
    }
    template<class Bus> bool select(Bus &b,unsigned old,unsigned next) {
        if(!is(b,cr,0x1000,old) || !set(b,cr,0x1020,old,next))return false;
        for(unsigned i=0;i<100;++i) {
            uint32_t v=b.read(cr,0x1000);
            if(!switches++)first=v;
            if(v==~0u)break;
            // A cold switch on TB321FU returns 0x40000000 before
            // CH0_CHN_BUSY. Never accept that as an acknowledgement.
            if(v&~3u)++transient;
            b.delay();
            if(v==next && b.read(cr,0x1000)==next){
                channel=next;++acknowledged;
                return is(b,cr,0x1020,next);
            }
        }
        return false;
    }
    template<class Bus> bool wait(Bus &b,unsigned wanted,unsigned &polls) {
        for(unsigned i=0;i<1000;++i) {
            ++polls;
            const auto v=b.read(live,12);
            if(v==wanted)return true;
            if(v>5)return false;
            b.delay();
        }
        return false;
    }
    template<class Bus> bool prepare(Bus &b) {
        if(stage)return false;
        stage=1;
        if(!idle(b) || !is(b,cr,0x1000,0) || !is(b,cr,0x1020,0) ||
           !is(b,seq,0x1090,0) || !is(b,live,12,0) || !is(b,live,4,0) ||
           (b.read(live,0x1a0)&(1u<<31)) || !resources(b,0))return false;
        unsigned exact=0,empty=0;
        for(unsigned i=0;i<programLength;++i){
            const auto val=b.read(seq,programOffset(i));
            exact+=val==instruction(i);
            empty+=!val;
        }
        if(empty!=programLength && exact!=programLength)return false;
        original=exact==programLength;
        return idle(b) && is(b,cr,0x1000,0) && is(b,cr,0x1020,0);
    }
    template<class Bus> bool enable(Bus &b) {
        stage=2;
        if(!original)for(unsigned i=0;i<programLength;++i) {
            if(!instruction(i))continue;
            words=i+1;
            if(!set(b,seq,programOffset(i),0,instruction(i)))return false;
        }
        stage=3;
        if(!program(b,true) || !set(b,seq,0x1090,0,1))return false;
        stage=4;
        if(!resources(b,0) || !set(b,cr,0x200,0,d0) || !set(b,cr,0x240,0,d0) ||
           !resources(b,1))return false;
        stage=5;
        if(!select(b,0,1))return false;
        stage=6;
        if(!wait(b,d0,up))return false;
        perf=b.read(live,12);
        return perf==d0 && idle(b) && is(b,cr,0x1000,1) && is(b,cr,0x1020,1);
    }
    template<class Bus> bool restore(Bus &b) {
        if(!idle(b) || !resources(b,2) || !program(b,original))return false;
        unsigned current=b.read(cr,0x1020);
        if(current>1 || !is(b,cr,0x1000,current))return false;
        // The active bank must contain only zeros before the domains can
        // drop. Do not touch the previous bank while the sequencer is busy.
        if(current && !select(b,1,2))return false;
        requested=current?2:0;
        preDrop=b.read(live,12);
        if((preDrop && preDrop!=d0) || !resources(b,2))return false;
        return is(b,cr,0x1000,requested) && is(b,cr,0x1020,requested);
    }
    template<class Bus> bool finish(Bus &b) {
        if(!released || restored || !idle(b) || !resources(b,2) || !program(b,original) ||
           !is(b,cr,0x1000,requested) || !is(b,cr,0x1020,requested) || !wait(b,0,down) ||
           !is(b,live,4,0) || (b.read(live,0x1a0)&(1u<<31)))return false;
        // Only clear the two requests we made in the now inactive bank 0.
        // A cold channel selection has no inverse. Leave the empty bank 1
        // selected until reset instead of publishing a third selection.
        for(unsigned i=2;i;i--){
            const auto off=perfMap[i-1];
            if(b.read(cr,off)!=0 && !set(b,cr,off,d0,0))return false;
        }
        if(!resources(b,0))return false;
        if(b.read(seq,0x1090) && !set(b,seq,0x1090,1,0))return false;
        if(!original)for(unsigned j=words;j;j--) {
            const auto i=j-1;
            if(b.read(seq,programOffset(i)) && !set(b,seq,programOffset(i),instruction(i),0))return false;
        }
        for(unsigned i=0;i<programLength;++i)
            if(!is(b,seq,programOffset(i),original?instruction(i):0))return false;
        return idle(b) && is(b,seq,0x1090,0) && is(b,live,12,0) && resources(b,0);
    }
    template<class Bus,class Probe> int run(Bus &b,Probe &visit,bool defer=false) {
        if(!prepare(b))return 61;
        bool active=enable(b);
        if(active){stage=7;probe=visit();}
        released=restore(b);
        if(!released)return 63;
        if(!defer){
            restored=finish(b);
            if(!restored)return 63;
        }
        if(!active)return 62;
        return probe;
    }
};
}
