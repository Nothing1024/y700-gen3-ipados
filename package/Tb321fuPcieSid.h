// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only 01:00.0 is present. DTB 6 maps this requester to 0x1401 on PCIe0.
// No DMA is enabled while the translation table is changing.
#pragma once
#include <stdint.h>
namespace tb_wlan_sid {
constexpr uint8_t crc(uint16_t requester){
    uint8_t x=0;
    for(int i=15;i>=0;i--){
        bool carry=((requester>>i)^(x>>7))&1;
        x=uint8_t((x<<1)^(carry?7:0));
    }
    return x;
}
constexpr unsigned rid=0x100, sid=0x1401, sidBase=0x1400;
constexpr unsigned index=crc(rid), offset=4*index, value=(rid<<16)|((sid-sidBase)<<8);
static_assert(index==0x15 && offset==0x54 && value==0x01000100,"PCIe0 route");
constexpr unsigned control=0xc00;
struct Entry {
    unsigned step=0,was=0,saved=0;
    bool installed=false,detached=false;
    template<class P> bool exact(P &p,unsigned cfg,bool active)const {
        if(!p.idle() || p.get(control)!=cfg)return false;
        for(unsigned i=0;i<256;i++){
            const auto prior=p.prior(i);
            if(prior==~0u || (prior && ((prior>>16)==rid || !(prior>>16))))return false;
            if(p.get(4*i)!=((active && i==index)?value:prior))return false;
        }
        return p.get(control)==cfg && p.idle();
    }
    template<class P> bool start(P &p){
        if(step || !p.idle())return false;
        was=p.get(control);
        if(was!=1 || !exact(p,was,false))return false;
        saved=p.prior(index);
        step=1;
        if(!p.put(offset,saved,value) || !exact(p,was,true))return false;
        step=2;
        if(!p.put(control,was,0) || !exact(p,0,true))return false;
        installed=true;
        return true;
    }
    template<class P> bool stop(P &p){
        if(!step || detached || !p.idle())return false;
        if(step==2 && exact(p,0,true) && !p.put(control,0,was))return false;
        if(exact(p,was,true) && !p.put(offset,value,saved))return false;
        if(!exact(p,was,false))return false;
        installed=false;detached=true;
        return true;
    }
};
}

