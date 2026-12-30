// SPDX-License-Identifier: BSD-2-Clause-Patent
// Prc_Kirby SE14 CTS, RTS, TX, RX. Mux only with BT powered, serial
// engine idle and flow held. Never write TLMM data or interrupt words.
#pragma once
#include <stdint.h>
namespace tb_bt_lines {
constexpr unsigned lanes=4,receive=3,transmit=2,cts=0,rts=1;
constexpr uint64_t page[lanes]={0xf118000,0xf119000,0xf11a000,0xf11b000};
constexpr unsigned reset=1,target[lanes]={4,5,7,4},order[lanes]={cts,receive,transmit,rts};
constexpr bool permitted(unsigned lane,unsigned value){
    return lane<lanes && (value==target[lane] || value==reset);
}
struct Lines {
    unsigned touched=0,set=0,dropped=0,bad=0,actual=0,first=0,live=0,final=0;
    bool restored=false;
    template<class Port> unsigned data(Port &port)const{
        unsigned mask=0;
        for(unsigned i=0;i<lanes;++i){
            unsigned v=port.io(i);
            if(v>1)return ~0u;
            mask|=v<<i;
        }
        return mask;
    }
    template<class Port> bool match(Port &p,unsigned count)const{
        if(count>lanes || !p.held())return false;
        for(unsigned n=0;n<lanes;n++){
            const unsigned i=order[n];
            if(p.cfg(i)!=(n<count?target[i]:reset) || p.io(i)>1)return false;
        }
        return p.held();
    }
    template<class Port> bool setup(Port &p){
        if(touched || restored || !match(p,0) || (first=data(p))!=12 || !p.bound())return false;
        for(unsigned n=0;n<lanes;++n){
            const auto i=order[n];
            if(!match(p,n) || !p.bound())return false;
            touched=n+1;
            if(!p.mux(i,reset,target[i]) || p.cfg(i)!=target[i]){
                bad=i+1;actual=p.cfg(i);return false;
            }
            ++set;
        }
        p.settle();live=data(p);
        return live<16 && match(p,lanes) && p.bound();
    }
    template<class Port> bool close(Port &p){
        if(!touched || restored || !p.bound())return false;
        for(unsigned n=touched;n;){
            auto i=order[--n];
            auto old=p.cfg(i);
            if(old!=reset){
                if(old!=target[i] || !p.bound() || !p.mux(i,old,reset) || p.cfg(i)!=reset){
                    bad=i+1;actual=p.cfg(i);return false;
                }
                ++dropped;
            }
        }
        p.settle();final=data(p);
        restored=final==first && match(p,0) && p.bound();
        return restored;
    }
    template<class Port,class Visit> int run(Port &p,Visit &visit){
        bool ok=setup(p);
        int rc=ok?visit():81;
        if(touched && !close(p))return 82;
        return rc;
    }
};
}
