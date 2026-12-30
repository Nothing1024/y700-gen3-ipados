// SPDX-License-Identifier: BSD-2-Clause-Patent
// WCN7850 boot host interface: one immutable 512 KiB boot slice.
// No command rings, status interrupts, host-provided buffers or flash.
#pragma once
#include <stdint.h>
namespace tb_wlan_boot {
constexpr unsigned first=0x98000000, length=0x80000;
constexpr unsigned addressLow=8,addressHigh=12,bytes=16,kick=24,environment=40,status=44,error=48;
constexpr unsigned transferId=0x14c321;
constexpr bool legal(unsigned offset,unsigned v) {
    return (offset==status && !v) || (offset==addressHigh && !v) || (offset==addressLow && v==first) ||
           (offset==bytes && v==length) || (offset==kick && v==transferId);
}
struct Transfer {
    unsigned step=0,loads=0,attempts=0,seen=0,code=0,last=0,ee=0;
    bool started=false,success=false;
    template<class Port> int run(Port &p){
        if(step || !p.ready() || !p.clean() || p.read(environment) || p.read(status) || p.read(error))return 131;
        step=1;
        constexpr unsigned off[]={status,addressHigh,addressLow,bytes,kick};
        constexpr unsigned val[]={0,0,first,length,transferId};
        for(unsigned i=0;i<5;i++){
            if(!p.ready() || !legal(off[i],val[i]))return 132;
            if(i==4 && (!p.clean() || p.read(environment) || p.read(status) || p.read(error)))return 133;
            if(!p.set(off[i],val[i]))return 134;
            ++loads;
            if(i<4 && (!p.ready() || p.read(off[i])!=val[i]))return 135;
        }
        step=2;started=true;
        // Poll the completion status and execution environment independently.
        // A completed transfer does not establish that the SBL started.
        for(unsigned i=0;i<750;i++){
            ++attempts;
            p.wait();
            if(!p.ready())return 136;
            last=p.read(status);ee=p.read(environment);code=p.read(error);
            if(last==~0u || ee==~0u || code==~0u)return 137;
            seen|=1u<<(last>>30);
            if((last>>30)==3 || code || ee>1)return 138;
            if((last>>30)==2)success=true;
            if(success && ee==1){
                step=3;
                return p.clean()?0:139;
            }
        }
        return 140;
    }
};
struct Permit {
    unsigned step=0,host=0,device=0;
    bool active=false,released=false;
    template<class Port> bool start(Port &p){
        if(step || !p.idle() || !p.safe())return false;
        host=p.command(false);device=p.command(true);
        if(host!=2 || device!=2)return false;
        step=1;
        if(!p.change(false,host,host|4) || p.command(false)!=(host|4) ||
           p.command(true)!=device || !p.safe())return false;
        step=2;
        if(!p.change(true,device,device|4) || !p.active() || !p.safe())return false;
        active=true;
        return true;
    }
    template<class Port> bool stop(Port &p){
        if(released || !step)return false;
        // Always close the downstream endpoint first. If the link disappears
        // the root must still block inbound traffic before any mapping clears.
        if(step==2 && p.command(true)==(device|4))p.change(true,device|4,device);
        if(p.command(false)==(host|4))p.change(false,host|4,host);
        if(p.command(false)!=host || p.command(true)!=device || !p.idle())return false;
        released=true;active=false;
        return true;
    }
};
}

