// SPDX-License-Identifier: BSD-2-Clause-Patent
// First-page survey after SBL. No ring, transfer or MHI control writes.
// Linux drivers/bus/mhi/common.h supplies the field locations.
#pragma once
#include <stdint.h>
namespace tb_mhi {
constexpr unsigned len=0,version=8,cfg=0x10,channels=0x18,events=0x20,ctrl=0x38,state=0x48;
constexpr unsigned bhie=0x224;
constexpr unsigned contexts[]={0x58,0x5c,0x60,0x64,0x68,0x6c,0x80,0x84,0x88,0x8c,0x98,0x9c,0xa0,0xa4};
struct Ready {
    uint32_t polls=0,status=0,control=0,channel=0,event=0,configuration=0,protocol=0,occupied=0;
    uint32_t tx[5]{},raw[14]{},changed=0,filled=0,invalid=0;
    template<class Port> int read(Port &p){
        if(polls || !p.clean())return 141;
        for(;polls<250;){
            ++polls;
            if(!p.ready() || p.read(40)!=1 || p.read(48))return 142;
            control=p.win.get(ctrl);
            status=p.win.get(state);
            if((status&4) || control==~0u || status==~0u)return 143;
            if(!(control&2) && (status&1))break;
            p.wait();
        }
        if((control&2) || !(status&1))return 144;
        channel=p.win.get(channels);
        event=p.win.get(events);
        configuration=p.win.get(cfg);
        protocol=p.win.get(version);
        unsigned bit=1;
        for(unsigned i=0;i<14;++i){
            raw[i]=p.win.get(contexts[i]);
            if(raw[i])occupied|=bit;
            if(raw[i]==0xdeadbeef)filled|=bit;
            if(raw[i]==~0u)invalid|=bit;
            bit<<=1;
        }
        constexpr unsigned offsets[]={0x2c,0x30,0x34,0x3c,0x44};
        for(unsigned i=0;i<5;i++)tx[i]=p.win.get(bhie+offsets[i]);
        p.wait();
        if(!p.ready() || p.read(40)!=1 || p.read(48))return 145;
        for(unsigned i=0;i<14;++i)if(p.win.get(contexts[i])!=raw[i])changed|=1u<<i;
        for(unsigned i=0;i<5;++i)if(p.win.get(bhie+offsets[i])!=tx[i])changed|=1u<<(i+14);
        if(changed || invalid || protocol!=p.win.get(version) || p.win.get(len)!=0x100 ||
            channel!=p.win.get(channels) || event!=p.win.get(events) ||
            configuration!=p.win.get(cfg) || status!=p.win.get(state) ||
            control!=p.win.get(ctrl) || !p.clean())return 145;
        return 0;
    }
};
}
