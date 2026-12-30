// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only GCC QUPv3 wrapper 2 serial engine 6. The parent PLL is never
// programmed here. Update only this RCG, with the UART still idle.
#pragma once
#include <stdint.h>
namespace tb_bt_rate {
constexpr unsigned command=0x760, source=0x764,mreg=0x768,nreg=0x76c,dreg=0x770;
#if TB321FU_BT_FAST
#if TB321FU_BT_FAST!=1 || TB321FU_BT!=10 || defined(TB321FU_BT_POWER) || defined(TB321FU_WCN_POWER) || TB321FU_BT_INFO || TB321FU_BT_POST || TB321FU_BT_LE || TB321FU_BT_IBS || TB321FU_BT_LIMITS
#error Fast UART is limited to the isolated unpowered SE14 loopback
#endif
// gcc-pineapple.ko, ftbl_gcc_qupv3_wrap2_s6_clk_src[6]. Keep
// the existing 300 MHz parent, mux and 16x UART oversampling.
constexpr unsigned m=64,n=375,clock=51200000,baud=3200000,divide=1;
constexpr unsigned uartCfg=(divide<<4)|1;
static_assert(300000000ull*m==uint64_t(clock)*n && baud*16*divide==clock && uartCfg==0x11,
              "Hamilton high-rate loopback");
#else
constexpr unsigned m=384,n=15625,clock=7372800,baud=115200,divide=4;
static_assert(300000000ull*m==uint64_t(clock)*n && baud*16*divide==clock,"Kirby 115200 baud source");
#endif
constexpr unsigned locations[]={mreg,nreg,dreg,source};
constexpr unsigned target[]={m,~(n-m)&65535,~n&65535,0x102601};
constexpr unsigned initial[]={0,0,0,0x100000};
constexpr bool permitted(unsigned o,unsigned v){
    if(o==command)return v==1;
    for(unsigned i=0;i<4;i++)if(o==locations[i])return v==initial[i] || v==target[i];
    return false;
}
// CMD bits 7:4 describe pending CFG/M/N/D values. The observed first
// write to +8 reports bit 5. Treat the M/N pair as a group, not as
// authorization to change either register without comparing all four.
constexpr unsigned pendingMask=0xf0;
constexpr bool pendingOK(unsigned control,unsigned placed){
    unsigned mask=placed>=4?pendingMask:placed==3?0xe0u:placed?0x60u:0;
    return !(control&~mask);
}
struct Rate {
    unsigned applied=0,undo=0,updates=0,polls[2]{},bad=0,got[4]{},seen=0;
    unsigned staged[2][4]{};
    bool restored=false,dirty=false;
    template<class P> bool partial(P &p,unsigned n)const{
        if(n>4 || !p.safe() || !pendingOK(p.get(command),n))return false;
        for(unsigned i=0;i<4;i++)
            if(p.get(locations[i])!=(i<n?target[i]:initial[i]))return false;
        return pendingOK(p.get(command),n) && p.safe();
    }
    int probe=0;
    template<class P> bool verify(P &p,bool active){
        if(!p.safe() || p.get(command))return false;
        for(unsigned i=0;i<4;i++)if(p.get(locations[i])!=(active?target[i]:initial[i]))return false;
        return p.safe() && !p.get(command);
    }
    template<class P> bool latch(P &p,bool active){
        unsigned pending=p.get(command);
        if(!p.safe() || !pendingOK(pending,seen) || p.get(command)!=pending)return false;
        for(unsigned i=0;i<4;++i)
            if(p.get(locations[i])!=(active?target[i]:initial[i]))return false;
        if(!p.put(command,pending,1))return false;
        ++updates;
        for(unsigned i=0;i<200;i++){
            ++polls[active?0:1];
            p.wait();
            if(!p.get(command))return verify(p,active);
        }
        return false;
    }
    template<class P> bool start(P &p){
        if(dirty || applied || !verify(p,false))return false;
        for(unsigned i=0;i<4;i++){
            if(!partial(p,i))return false;
            dirty=true;seen=i+1;
            if(!p.put(locations[i],initial[i],target[i]) || p.get(locations[i])!=target[i]){
                bad=i+1;return false;
            }
            ++applied;staged[0][i]=p.get(command);
        }
        if(!latch(p,true))return false;
        for(unsigned i=0;i<4;i++)got[i]=p.get(locations[i]);
        return verify(p,true);
    }
    template<class P> bool stop(P &p){
        if(!dirty || restored || !p.safe() || !pendingOK(p.get(command),seen))return false;
        for(unsigned i=0;i<4;++i){
            auto v=p.get(locations[i]);
            if(v!=initial[i] && (i>=seen || v!=target[i]))return false;
        }
        for(unsigned i=0;i<seen;++i){
            const auto v=p.get(locations[i]);
            if(v!=initial[i]){
                if(v!=target[i] || !p.safe() || !pendingOK(p.get(command),seen) ||
                   !p.put(locations[i],v,initial[i]))return false;
                ++undo;staged[1][i]=p.get(command);
            }
            if(p.get(locations[i])!=initial[i])return false;
        }
        restored=latch(p,false);
        return restored;
    }
    template<class P,class Visit> int run(P &p,Visit &visit){
        bool ok=start(p);
        if(ok)probe=visit();
        if(dirty && !stop(p))return 43;
        return ok?probe:42;
    }
};
}
