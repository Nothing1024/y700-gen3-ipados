// SPDX-License-Identifier: BSD-2-Clause-Patent
// Linux drivers/bus/mhi/host/pm.c: software event write pointers,
// event doorbells, then READY -> M0. The command/transfer doorbells,
// MSI and the reset bit are intentionally not used.
#pragma once
#include "Tb321fuMhiSetup.h"
#include "Tb321fuMhiEvents.h"
namespace tb_mhi {
constexpr unsigned request=0x200,erbase=0x700;
constexpr unsigned wakeOffsets[]={erbase+4,erbase,erbase+12,erbase+8,ctrl};
constexpr unsigned wakeValues[]={0,tb_mhi_mem::posted(tb_mhi_mem::control),0,tb_mhi_mem::posted(tb_mhi_mem::data),request};
static_assert(wakeValues[1]==0x987081f0 && wakeValues[3]==0x9870aff0 && ctrl==0x38,"MHI ER0, ER1, M0");
inline bool enableAllowed(unsigned index,unsigned off,unsigned val){
    return index<5 && wakeOffsets[index]==off && wakeValues[index]==val;
}
struct Wake {
    unsigned writes=0,polls=0,seen=0,last=0,control=0,ee=0,failed=0;
    template<class P> int run(P &p){
        if(polls || writes || failed || !p.valid(false) || !p.clean())return 150;
        for(unsigned i=0;i<5;++i){
            if(!p.valid(false) || !p.put(i,wakeOffsets[i],wakeValues[i])){failed=i+1;return 151;}
            ++writes;
        }
        while(polls<250){
            ++polls;
            p.wait();
            if(!p.valid(true))return 152;
            last=p.get(state);
            control=p.get(ctrl);
            ee=p.get(0x128);
            if(ee!=1 || (control & ~request) || (last!=0x101 && last!=0x200 && last!=0x201))return 153;
            if((last&0xff00)==request){
                ++seen;
                if(seen>=2)return p.valid(true)?0:154;
            }else if(seen)return 155;
        }
        return 156;
    }
};
}
