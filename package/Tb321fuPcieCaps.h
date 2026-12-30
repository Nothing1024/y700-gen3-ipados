// SPDX-License-Identifier: BSD-2-Clause-Patent
// Read only conventional PCI capability headers of the single endpoint.
#pragma once
#include <stdint.h>
namespace tb_wlan_boot {
struct Caps {
    uint32_t msi=0,msix=0,pcie=0,headers=0,request=~0u;
    uint64_t seen=0;
    template<class Config> bool pending(Config &ep){
        if(!pcie || pcie>0xf4)return true;
        request=ep.config(pcie+8);
        return (request&(1u<<21))!=0;
    }
    template<class Config> bool quiet(Config &ep) const {
        if(!msi || !pcie)return false;
        const auto m=ep.config(msi);
        if((m&0x100ff)!=5)return false;
        if(msix && (ep.config(msix)&0x800000ffu)!=0x11)return false;
        return pcie && (ep.config(pcie)&0xff)==0x10;
    }
    template<class Config> bool read(Config &ep){
        if(seen)return false;
        const unsigned c=ep.config(4);
        if(c==~0u || !(c&(1u<<20)) || (c&7)!=2)return false;
        unsigned next=ep.config(0x34)&255;
        while(next){
            if(next<0x40 || (next&3) || headers>=48 || (seen&(1ull<<(next/4))))return false;
            seen|=1ull<<(next/4);++headers;
            const unsigned header=ep.config(next);
            if(header==~0u || !header)return false;
            switch(header&255){
            case 0x05:if(msi || (header&0x10000))return false;msi=next;break;
            case 0x11:if(msix || (header&0x80000000))return false;msix=next;break;
            case 0x10:if(pcie || next>0xf4)return false;pcie=next;break;
            default:break;
            }
            next=(header>>8)&255;
        }
        return quiet(ep) && !pending(ep);
    }
};
}

