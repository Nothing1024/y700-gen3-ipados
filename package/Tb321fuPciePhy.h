// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only PCIe0. Sequence, completion bit and slave window from dtb_6.dts.
// No command write to the PCI bus. Reset is held at the endpoint.
#pragma once
#include "Tb321fuPciePhyData.h"
namespace tb_pcie {
enum class PhyReg:unsigned { Core, Block, Mux, Pipe, Parf, Pcs, Root };
struct ParfSetting {unsigned off,clear,apply;};
constexpr ParfSetting setup[]={
    {0x1000,~0u,4}, {0x20,1u<<5,0}, {0x40,1,0}, {0x350,~0u,0},
    {0,~0u,0x365e}, {0x174,0,1u<<4}, {0x22c,~0u,0},
    {0x358,~0u,0x4000000}, {0x1a8,0,1u<<31}
};
constexpr unsigned setupCount=sizeof(setup)/sizeof(setup[0]);
constexpr uint32_t nextValue(unsigned i,uint32_t v){return (v&~setup[i].clear)|setup[i].apply;}
constexpr unsigned pipeMask=1u<<4;
constexpr unsigned rootId=0x011317cb;
constexpr bool validSequence() {
    if(phySequence[0].offset!=0x240 || phySequence[0].value!=3 ||
       phySequence[113].offset!=0x200 || phySequence[113].value!=0 ||
       phySequence[114].offset!=0x244 || phySequence[114].value!=3)return false;
    for(const auto &step:phySequence)if((step.offset&3) || step.offset>=0x2000)return false;
    return true;
}
static_assert(validSequence(),"Kirby sequence length and final operations");
struct Phy {
    uint32_t original[setupCount]{},status=~0u,root=~0u,command=~0u,link=~0u,pipe=~0u;
    unsigned stage=0,written=0,steps=0,restored=0,ready=0,polls=0,bad=0,value=0;
    int probe=0;
    unsigned oldMux=~0u;
    bool muxed=false,voted=false;
    template<class Bus> bool set(Bus &b,PhyReg id,unsigned off,unsigned from,unsigned to) {
        unsigned word=b.read(id,off);
        if(word==from && from!=~0u && to!=~0u && (from==to ||
             (b.put(id,off,from,to) && (word=b.read(id,off))==to)))return true;
        if(!bad){bad=((unsigned(id)+1)<<16)|off;value=word;}
        return false;
    }
    template<class Bus> bool pulse(Bus &b,PhyReg id) {
        bool asserted=set(b,id,0,0,1);
        b.delay();
        bool released=b.read(id,0)==0 || set(b,id,0,1,0);
        b.delay();
        return asserted && released && b.stopped();
    }
    template<class Bus> bool config(Bus &b) {
        stage=1;
        if(!pulse(b,PhyReg::Core) || !pulse(b,PhyReg::Block))return false;
        stage=2;
        for(unsigned i=0;i<setupCount;++i) {
            unsigned off=setup[i].off;
            unsigned old=b.read(PhyReg::Parf,off);
            if(old==~0u || !b.stopped())return false;
            original[i]=old;written=i+1;
            if(!set(b,PhyReg::Parf,off,old,nextValue(i,old)))return false;
        }
        stage=3;
        for(const auto &s:phySequence) {
            if(!b.stopped())return false;
            ++steps;
            if(!b.step(steps-1,s.offset,s.value))return false;
        }
        b.delay();
        stage=4;
        if(b.read(PhyReg::Mux,0)!=oldMux)return false;
        muxed=oldMux==2;
        if(muxed && !set(b,PhyReg::Mux,0,2,0))return false;
        voted=true;
        if(!set(b,PhyReg::Pipe,0,0,pipeMask))return false;
        stage=5;
        for(unsigned attempt=0;attempt<=10;++attempt){
            ++polls;
            status=b.read(PhyReg::Pcs,0x214);
            pipe=b.pipeStatus();
            if(status==~0u || pipe==~0u)return false;
            if(!(status&0x40) && !(pipe&(1u<<31))){
                stage=6;
                if(!b.stopped())return false;
                root=b.read(PhyReg::Root,0);
                if(root!=rootId)return false;
                command=b.read(PhyReg::Root,4);
                link=b.read(PhyReg::Root,0x80);
                return command!=~0u && !(command&4) && link!=~0u && !(link&(1u<<29));
            }
            if(attempt<10)b.delay();
        }
        return false;
    }
    template<class Bus> bool restore(Bus &b) {
        bool ok=true;
        if(voted && b.read(PhyReg::Pipe,0) && !set(b,PhyReg::Pipe,0,pipeMask,0))return false;
        if(muxed && b.read(PhyReg::Mux,0)!=2 && !set(b,PhyReg::Mux,0,0,2))return false;
        if(steps) {
            // Stop PCS and assert soft reset before taking the PHY offline.
            ok=b.stop(0x244,0);
            ok=b.stop(0x200,1) && ok;
            ok=b.stop(0x240,0) && ok;
        }
        for(unsigned j=written;j;j--){
            const unsigned i=j-1,off=setup[i].off,prior=original[i];
            if(b.read(PhyReg::Parf,off)!=prior)ok=set(b,PhyReg::Parf,off,nextValue(i,prior),prior) && ok;
        }
        return ok && b.ready() && b.read(PhyReg::Mux,0)==oldMux;
    }
    template<class Bus,class Probe> int run(Bus &b,Probe &visit) {
        if(stage || !b.ready() || b.read(PhyReg::Core,0) || b.read(PhyReg::Block,0) ||
           b.read(PhyReg::Pipe,0) || b.pipeStatus()!=0x80000000)return 71;
        oldMux=b.read(PhyReg::Mux,0);
        if(oldMux!=0 && oldMux!=2)return 71;
        ready=config(b);
        if(ready){stage=7;probe=visit();}
        restored=restore(b);
        if(!restored)return 73;
        return ready?probe:72;
    }
};
}
