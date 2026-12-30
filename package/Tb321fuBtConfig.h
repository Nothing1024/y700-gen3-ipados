// SPDX-License-Identifier: BSD-2-Clause-Patent
// One UART experiment. Block interrupt output first and restore it last.
// Do not enable DMA, change pad ownership or perform a wrapper reset.
#pragma once
#include "Tb321fuBtLoop.h"
#if TB321FU_BT_FAST
#include "Tb321fuBtRate.h"
#endif
namespace tb_uart {
constexpr unsigned offsets[]={
    0xe1c,loop,0x48,0x4c,0x254,0x25c,0x260,0x264,0x268,0x26c,0x2a4,
    0x280,0x284,0x288,0x28c,0x294,0x2a8,0x810,0x814,0x270
#if defined(TB321FU_BT) && TB321FU_BT>=6 && TB321FU_BT!=10
    ,0x2ac
#endif
};
constexpr unsigned desired[]={
#if defined(TB321FU_BT) && TB321FU_BT>=6 && TB321FU_BT!=10
    0,0,0x41,0x41,0,0,0x4380e,0xc3e0e,8,0,0,
    0,0x4380e,0xc3e0e,8,160,0,2,46,
#if (TB321FU_BT==9 || TB321FU_BT==11)
    5,
#elif TB321FU_BT==8
    4,
#else
    0,
#endif
    0x80000002
#else
#if TB321FU_BT_FAST
    0,1,tb_bt_rate::uartCfg,tb_bt_rate::uartCfg,0,2,0x4380e,0xc3e0e,8,0,0,
#else
    0,1,0x41,0x41,0,2,0x4380e,0xc3e0e,8,0,0,
#endif
    0,0x4380e,0xc3e0e,8,160,0,2,46,
#if defined(TB321FU_BT) && TB321FU_BT==10
    249
#else
    4
#endif
#endif
};
constexpr unsigned inherited[]={
    0xf,0,0x11,0,0,0,0x81c06,0x4010,0,0,1,
    0,0x81c06,0x4010,0,0,1,0,46,0
#if defined(TB321FU_BT) && TB321FU_BT>=6 && TB321FU_BT!=10
    ,0
#endif
};
constexpr unsigned fields=sizeof(offsets)/sizeof(*offsets);
static_assert((fields==20 || fields==21) && sizeof(offsets)==sizeof(inherited) && sizeof(offsets)==sizeof(desired),"UART inventory");
constexpr bool allowed(unsigned off,unsigned value){
    for(unsigned i=0;i<fields;i++)if(offsets[i]==off)return value==desired[i] || value==inherited[i];
    return false;
}
// Manual RFR has direction command bits. On the SE14 firmware
// they can clear on readback while manual mode remains asserted.
// This alone does not verify the line. Check the pad before use.
constexpr bool latched(unsigned reg,unsigned request,unsigned observed){
    if(request==observed)return true;
#if defined(TB321FU_BT) && (TB321FU_BT==6 || TB321FU_BT>=8)
    if(reg==0x2ac && request==0x80000002 && observed==0x80000000)return true;
#else
    (void)reg;
#endif
    return false;
}
struct Config {
    unsigned touched=0,writes=0,undone=0,bad=0,seen=0,actual=0;
    bool restored=false;
    template<class Port> bool match(Port &p,unsigned n){
        if(n>fields || !p.safe())return false;
        for(unsigned i=0;i<fields;i++){
            auto v=p.get(offsets[i]);
            if(!latched(offsets[i],i<n?desired[i]:inherited[i],v)){bad=i+1;actual=v;return false;}
        }
        return p.safe();
    }
    template<class Port> bool begin(Port &p){
        if(seen || touched || writes || restored || !match(p,0))return false;
        seen=fields;
        for(unsigned i=0;i<fields;i++){
            if(!p.safe() || p.get(offsets[i])!=inherited[i]){bad=i+1;return false;}
            touched=i+1;
            if(desired[i]==inherited[i])continue;
            if(!p.change(offsets[i],inherited[i],desired[i]) || !latched(offsets[i],desired[i],p.get(offsets[i]))){
                bad=i+1;actual=p.get(offsets[i]);return false;
            }
            ++writes;
        }
        return match(p,fields);
    }
    template<class Port> bool undo(Port &p){
        if(!touched || restored || !p.safe())return false;
        for(unsigned i=touched;i>0;){
            --i;
            if(!p.safe())return false;
            auto v=p.get(offsets[i]);
            if(v!=inherited[i]){
                if(!latched(offsets[i],desired[i],v) || !p.change(offsets[i],v,inherited[i])){
                    bad=i+1;actual=v;return false;
                }
                ++undone;
            }
            if(p.get(offsets[i])!=inherited[i]){bad=i+1;return false;}
        }
        restored=match(p,0);
        return restored;
    }
    template<class Port> int run(Port &p,Exchange &test){
        bool started=begin(p);
        int result=started?test.run(p):73;
        if(touched && !undo(p))return 74;
        return result;
    }
};
}
