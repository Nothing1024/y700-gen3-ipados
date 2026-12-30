// SPDX-License-Identifier: BSD-2-Clause-Patent
// SBL, before M0: configure only context starts, bounds and event count.
// No PCI interrupts, command doorbell, transfer channel or reset.
#pragma once
#include "Tb321fuMhiReady.h"
#include "Tb321fuMhiQueues.h"
#include "Tb321fuWcnVector.h"
namespace tb_mhi {
constexpr unsigned offsets[]={0x5c,0x58,0x64,0x60,0x6c,0x68,0x84,0x80,0x9c,0x98,0x8c,0x88,0xa4,0xa0,0x10};
constexpr unsigned nr=sizeof(offsets)/sizeof(*offsets);
constexpr unsigned eventCfg=0x20880, defaultCfg=0x2800880;
constexpr unsigned desired(unsigned index){
    switch(index){
    case 1:return tb_mhi_mem::iova[tb_mhi_mem::cc0];
    case 3:return tb_mhi_mem::iova[tb_mhi_mem::ec];
    case 5:return tb_mhi_mem::iova[tb_mhi_mem::cr];
    case 7:case 9:return tb_wlan_vector::base;
    case 11:case 13:return tb_mhi_mem::last;
    case 14:return eventCfg;
    default:return 0;
    }
}
constexpr bool allowed(unsigned off,unsigned v){
    for(unsigned i=0;i<nr;++i)if(off==offsets[i])return v==desired(i);
    return false;
}
static_assert((eventCfg&65535)==(defaultCfg&65535) && eventCfg>>16==2,"Keep 128 channels and 8 hardware channels");
// Do not treat old address words as reusable DMA targets. Accept only
// the cold SBL window, twice sampled, with all seven pairs outside the
// 36 bit address space and no live host or endpoint bus mastering.
inline bool unassigned(const Ready &r){
    if(!r.polls || r.polls>250 || r.configuration!=defaultCfg || r.status!=0x101 || r.control ||
       r.channel!=0x300 || r.event!=0x700 || r.protocol!=0x1000000 || r.occupied!=0x3fff ||
       r.invalid || r.filled || r.changed)return false;
    for(unsigned v:r.tx)if(v)return false;
    for(unsigned i=0;i<14;++i){
        if(!r.raw[i] || r.raw[i]==~0u || r.raw[i]==0xdeadbeef || ((i&1) && r.raw[i]<16))return false;
        for(unsigned j=0;j<i;++j)if(r.raw[i]==r.raw[j])return false;
    }
    return true;
}
inline unsigned initial(const Ready &r,unsigned i){
    if(i==14)return defaultCfg;
    for(unsigned j=0;j<14;j++)if(offsets[i]==contexts[j])return r.raw[j];
    return ~0u;
}
struct Configuration {
    unsigned writes=0,bad=0,observed=0,active=0;
    template<class P> bool check(P &p,const Ready &r,unsigned placed){
        if(!p.standby() || placed>nr)return false;
        for(unsigned i=0;i<nr;i++){
            unsigned expected=i<placed?desired(i):initial(r,i);
            if(p.get(offsets[i])!=expected){bad=i+1;return false;}
        }
        return p.standby();
    }
    template<class P> bool start(P &p,const Ready &r){
        if(observed || writes || !unassigned(r) || !p.standby() || !p.clean() || !check(p,r,0))return false;
        observed=nr;
        for(unsigned i=0;i<nr;i++){
            if(!check(p,r,i))return false;
            if(!p.put(offsets[i],initial(r,i),desired(i)) || p.get(offsets[i])!=desired(i)){
                bad=i+1;return false;
            }
            ++writes;
        }
        active=p.get(cfg);
        return check(p,r,nr) && p.clean();
    }
    // Never replay any original random value, including on partial error.
    // Leave both requesters off. RAM stays wired through PERST and reboot.
};
}
