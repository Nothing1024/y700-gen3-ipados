// SPDX-License-Identifier: BSD-2-Clause-Patent
// Initial PCIe0 link training on TB321FU. Outbound CFG0 covers only one
// page for 01:00.0. The endpoint has a read-only mapping. No BAR, memory
// space, bus-master, interrupt, inbound translation or DMA setup here.
#pragma once
#include <stdint.h>
namespace tb_pcie {
enum class LinkReg:unsigned { Request, Width, Dynamic, Timer, Buses, Training,
    AtuKind,AtuControl,AtuStart,AtuHigh,AtuEnd,AtuTarget,AtuTargetHigh,AtuLimitHigh };
constexpr uint32_t atuEnabled=1u<<31, train=1u<<8, endpointId=0x110717cb;
constexpr unsigned atuIndex[8]={0,1,2,3,4,5,6,8};
constexpr LinkReg field(unsigned index){return LinkReg(unsigned(LinkReg::AtuKind)+index);}
constexpr unsigned width=0x1f00,directedChange=1u<<17;
constexpr uint32_t linkWord(LinkReg id,unsigned old) {
    switch(id) {
    case LinkReg::Request:return 7;
    case LinkReg::Width:return (old&~width)|0x100;
    case LinkReg::Dynamic:return (old&~1u)|0x100;
    case LinkReg::Timer:return old|0x20;
    case LinkReg::Buses:return (old&0xff000000u)|0x10100;
    case LinkReg::Training:return old|train;
    case LinkReg::AtuKind:return 4;
    case LinkReg::AtuControl:return atuEnabled;
    case LinkReg::AtuStart:return 0x60100000;
    case LinkReg::AtuHigh:return 0;
    case LinkReg::AtuEnd:return 0x60100fff;
    case LinkReg::AtuTarget:return 1u<<24;
    case LinkReg::AtuTargetHigh:return 0;
    case LinkReg::AtuLimitHigh:return 0;
    }
    return ~0u;
}
constexpr bool up(unsigned debug,unsigned link) {
    return debug!=~0u && link!=~0u && (debug&0x400) && (link&(1u<<29));
}
struct Link {
    uint32_t saved[14]{},debug=0,link=0,device=~0u,cmd=~0u,sub=~0u,cls=~0u;
    unsigned stage=0,bad=0,value=0,touched=0,release=0,polls=0,ready=0,restored=0,down=0;
    uint64_t states=0;
    int probe=0;
    template<class Bus> bool prepare(Bus &b){
        if(stage || !b.idle())return false;
        stage=1;
        for(unsigned i=0;i<14;i++){
            saved[i]=b.get(LinkReg(i));
            if(saved[i]==~0u)return false;
        }
        // Reject a live ATU mapping, an enumerated bus, active training,
        // a foreign pin mux, or any command permitting host memory access.
        return saved[0]==3 && !(saved[4]&0xffffff) && !saved[5] && !saved[7] &&
            b.root(0)==0x011317cb && (b.root(0x710)&0xa0)==0x20 &&
            !(b.root(4)&4) && !(b.root(0x80)&(1u<<29)) && b.idle();
    }
    template<class Bus> bool apply(Bus &b,LinkReg id,bool start=true) {
        const unsigned i=unsigned(id);
        if(i>=14)return false;
        const auto old=saved[i],newVal=linkWord(id,old);
        const auto expected=start?old:newVal,desired=start?newVal:old;
        const auto bit=1u<<i;
        if(!start && !(touched&bit))return true;
        if(start)touched|=bit;
        auto word=b.get(id);
        if(!start && word==desired)return true;
        if(word==expected && (expected==desired ||
           (b.set(id,expected,desired) && (word=b.get(id))==desired)))return true;
        if(!bad){bad=i+1;value=word;}
        return false;
    }
    template<class Bus> bool start(Bus &b) {
        stage=2;
        for(unsigned i=0;i<4;i++)if(!apply(b,LinkReg(i)))return false;
        stage=3;
        b.wait(100000);
        if(!b.low() || b.root(4)&4)return false;
        release=1;
        if(!b.reset(true))return false;
        b.wait(1000);
        if(!b.high() || !apply(b,LinkReg::Training))return false;
        stage=4;
        for(unsigned i=0;i<21;i++){
            ++polls;
            b.wait(5000);
            debug=b.root(0xf28);link=b.root(0x80);
            if(debug==~0u || link==~0u || !b.high())return false;
            states|=1ull<<((debug>>12)&63);
            if(up(debug,link))break;
        }
        if(!up(debug,link) || b.root(4)&4)return false;
        stage=5;
        if(!apply(b,LinkReg::Buses))return false;
        for(unsigned i=0;i<8;++i)if(i!=1 && !apply(b,field(i)))return false;
        if(!apply(b,LinkReg::AtuControl))return false;
        b.wait(100);
        if(!up(b.root(0xf28),b.root(0x80)) || !b.high())return false;
        stage=6;
        device=b.endpoint(0);
        if(device!=endpointId)return false;
        cmd=b.endpoint(4)&0xffff;
        if(cmd==0xffff || (cmd&7))return false;
        sub=b.endpoint(0x2c);
        cls=b.endpoint(8);
        return sub!=~0u && cls!=~0u && b.endpoint(0)==endpointId && (b.endpoint(4)&0xffff)==cmd;
    }
    template<class Bus> bool restore(Bus &b) {
        bool ok=true;
        // The endpoint command is readable only before PERST#. Both
        // functions must have stopped bus mastering and memory decoding
        // before the optional slow observation interval.
        const bool stopped=ready && b.high() && !(b.root(4)&7) && !(b.endpoint(4)&7);
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=20
        if(stopped)b.powerStatus(0);
#endif
        if(release){
            bool cleared=b.reset(false);
            b.wait(100);
            ok=cleared && b.low();
        }
        // Wait for the link-down indication with the training engine live.
        if(release)for(unsigned i=0;i<1000;++i){
            ++down;
            if(!(b.root(0x80)&(1u<<29)) && !(b.root(0xf28)&0x400))break;
            b.wait(100);
        }
        if(release && ok && stopped && down==1000){
            for(unsigned extra=0;extra<40;++extra){
                if(!b.low() || (b.root(4)&7)){ok=false;break;}
                if(!(b.root(0x80)&(1u<<29)) && !(b.root(0xf28)&0x400))break;
                b.wait(5000);++down;
            }
        }
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=20
        if(stopped && release && b.low())b.powerStatus(1);
#endif
        bool isolated=apply(b,LinkReg::AtuControl,false);
        if(isolated && !b.get(LinkReg::AtuControl)){
            for(unsigned j=8;j;j--)if(j!=2)ok=apply(b,field(j-1),false) && ok;
        }else ok=false;
        // The controller clears the directed speed-change request once
        // negotiation finishes. Never issue another request during teardown.
        if(stage>=4 && (saved[1]&directedChange) &&
           b.get(LinkReg::Width)==(linkWord(LinkReg::Width,saved[1])&~directedChange)){
            saved[1]&=~directedChange;
        }
        for(unsigned j=5;j>1;j--)ok=apply(b,LinkReg(j-1),false) && ok;
        // SW_CLR_FLUSH_MODE returns DBI and iATU to reset. Finish and check
        // those registers now. After acknowledgement only PARF, TLMM,
        // clocks and the PMIC are valid witnesses of the cold state.
        for(unsigned i=1;i<14;i++)if(i!=5 && b.get(LinkReg(i))!=saved[i])ok=false;
        if(release)ok=b.drain() && ok;
        ok=apply(b,LinkReg::Training,false) && ok;
        ok=apply(b,LinkReg::Request,false) && ok;
        return ok && b.get(LinkReg::Request)==saved[0] && b.get(LinkReg::Training)==saved[5] &&
            (release?b.parked():b.idle());
    }
    template<class Bus,class Probe> int run(Bus &b,Probe &visit) {
        if(!prepare(b))return 81;
        ready=start(b);
        if(ready){stage=7;probe=visit();}
        restored=restore(b);
        if(!restored)return 83;
        return ready?probe:82;
    }
};
}
