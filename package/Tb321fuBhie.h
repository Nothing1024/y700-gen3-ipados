// SPDX-License-Identifier: BSD-2-Clause-Patent
// One transfer of the pinned, original 6,377,536-byte Prc_Kirby AMSS
// image through a 13-entry read-only vector. No RDDM, reset or channel.
#pragma once
#include "Tb321fuMhiWake.h"
namespace tb_bhie {
using tb_mhi::bhie;
constexpr unsigned addrHi=bhie+0x30,addrLo=bhie+0x2c,byteCount=bhie+0x34,ring=bhie+0x3c,ack=bhie+0x44;
constexpr unsigned cookie=0x321785,done=0x80000000u|cookie;
constexpr unsigned off[]={addrHi,addrLo,byteCount,ring};
constexpr unsigned val[]={0,tb_wlan_vector::address,tb_wlan_vector::bytes,cookie};
static_assert(addrHi==0x254 && addrLo==0x250 && byteCount==0x258 && ring==0x260 && ack==0x268 &&
              val[1]==0x98620000 && val[2]==208 && cookie && cookie<(1u<<30),"BHIe scope");
constexpr bool allowed(unsigned i,unsigned o,unsigned v){
    return i<4 && off[i]==o && val[i]==v;
}
// The four BHI diagnostic words were populated together on sample
// 76367837. Treat the complete signature only as permission to keep
// observing the device after both image acknowledgements. It is not
// an EE transition. Never clear it or request a crash dump.
constexpr unsigned signature=0xcafecace;
template<class P> bool marker(P &p,unsigned code){
    if(!code)return true;
    if(code!=signature || p.get(ack)!=done || p.get(0x12c)!=0x8014c321)return false;
    for(unsigned i=0;i<2;++i){
        for(unsigned n=0;n<4;++n)if(p.get(0x130+n*4)!=signature)return false;
        if(p.get(ack)!=done || p.get(0x12c)!=0x8014c321)return false;
    }
    return true;
}
struct Transfer {
    unsigned writes=0,polls=0,seen=0,status=0,ee=0,state=0,error=0,ctrl=0,steady=0,failure=0;
    template<class P> bool cold(P &p,unsigned i){
        if(!p.valid(false) || p.get(ack))return false;
        for(unsigned k=0;k<4;++k)if(p.get(off[k])!=(k<i?val[k]:0))return false;
        return true;
    }
    template<class P> int send(P &p){
        if(writes || polls || failure || !cold(p,0) || !p.prepared())return 161;
        for(unsigned i=0;i<4;i++){
            if(!cold(p,i) || !p.put(i,off[i],val[i])){failure=i+1;return 162;}
            ++writes;
        }
        for(;polls<750;){
            ++polls;
            p.wait();
            if(!p.valid(true))return 163;
            status=p.get(ack);ee=p.get(0x128);error=p.get(0x130);
            state=p.get(tb_mhi::state);ctrl=p.get(tb_mhi::ctrl);
            seen|=1u<<(status>>30);
            if(status && status!=cookie && status!=done)return 164;
            if(!marker(p,error) || (ee!=1 && ee!=2) || (state!=0x200 && state!=0x201) || ctrl!=0x200)return 165;
            if(status==done && ee==2){
                if(++steady==2)return p.valid(true)?0:166;
            }else if(steady)return 167;
        }
        return 168;
    }
};
}
