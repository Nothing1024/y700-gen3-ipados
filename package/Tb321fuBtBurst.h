// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise both FIFO watermarks without a powered radio, DMA or external
// pin changes. A 249-byte loopback crosses both FIFOs and ends mid-word.
#pragma once
#include "Tb321fuBtLoop.h"
namespace tb_uart {
constexpr unsigned trialBytes=249,trialWords=(trialBytes+3)/4;
constexpr unsigned trialByte(unsigned n){
    return n<trialBytes?(0xa5+73*n)&0xff:0;
}
constexpr unsigned trialWord(unsigned w){
    if(w>=trialWords)return 0;
    unsigned n=w*4;
    return trialByte(n)|(trialByte(n+1)<<8)|(trialByte(n+2)<<16)|(trialByte(n+3)<<24);
}
struct Burst:Exchange {
    unsigned txTags=0;
    unsigned push=0,pop=0,cycles=0,txPeak=0,rxPeak=0,worst=0,badAt=0,tail=0;
    template<class P> bool take(P &p,unsigned n){
        unsigned count=n&countMask;
        if(count>48 || (n&0x0e000000))return false;
        unsigned partial=(n>>28)&7;
        if(partial>3 || (partial && !(n>>31)))return false;
        unsigned valid=count*4;
        if(count && partial)valid-=4-partial;
        if(got>sent || sent>trialBytes || valid>trialBytes-got || valid>sent-got)return false;
        if(count>rxPeak)rxPeak=count;
        for(unsigned j=0;j<count;++j){
            if(!p.active() || (p.get(rxs)&countMask)<count-j)return false;
            const unsigned value=p.get(rxf);
            unsigned width=j==count-1 && partial?partial:4;
            if(width<4)tail=width;
            ++pop;
            for(unsigned k=0;k<width;++k){
                if(((value>>(8*k))&255)!=trialByte(got)){
                    badAt=got+1;return false;
                }
                ++got;
            }
        }
        return true;
    }
    template<class P> int send(P &p){
        if(step || !idle(p) || p.get(loop)!=1 || p.get(0x270)!=trialBytes)return 110;
        step=1;ownS=true;
        if(!p.action(sc,cmd) || !wait(p,actS,true))return 111;
        if(commands(p.get(status))!=actS || p.get(txs) || p.get(rxs))return 112;
        step=2;ownM=true;
        if(!p.action(mc,cmd) || !wait(p,actM,true))return 113;
        if(commands(p.get(status))!=(actM|actS))return 114;
        step=3;
        for(;cycles<128;){
            ++cycles;
            if(!p.active())return 115;
            hw=p.get(status);m=p.get(ms);s=p.get(ss);depth=p.get(txs);raw=p.get(rxs);
            txTags|=depth>>28;depth=txCount(depth);
            unsigned f=commands(hw);
            if((m&0x3300000e) || (s&0x03001e0e) || depth>32 ||
               (f!=actS && f!=(actM|actS)))return 116;
            if(depth>txPeak)txPeak=depth;
            if(raw && !take(p,raw))return 117;
            if(f==actS && !depth && (m&1) && sent==trialBytes && got==trialBytes){
                step=4;
                return push==trialWords && pop>=trialWords && tail==1 && !p.get(rxs)?0:118;
            }
            unsigned batch=0;
            while(push<trialWords && batch<24){
                if(!p.active() || commands(p.get(status))!=(actM|actS))return 119;
                unsigned pending=p.get(txs);
                txTags|=pending>>28;pending=txCount(pending);
                if(pending>32)return 120;
                if(pending>=24)break;
                if(!p.emit(push,trialWord(push)))return 121;
                ++push;++batch;
                sent=push==trialWords?trialBytes:push*4;
            }
            if(batch>worst)worst=batch;
            p.rest();
        }
        return 122;
    }
    template<class P> bool close(P &p){
        bool main=cancel(p,true);
        if(!cancel(p,false) || !main || !p.active() || p.get(status) || p.get(txs))return false;
        unsigned n=p.get(rxs)&countMask;
        if(n>48 || (n && !ownS))return false;
        for(unsigned i=0;i<n;++i){
            if(!p.active() || (p.get(rxs)&countMask)!=n-i)return false;
            (void)p.get(rxf);++discard;
        }
        closed=clear(p,ss) && clear(p,ms) && idle(p);
        return closed;
    }
    template<class P> int run(P &p){
        if(step || result || closed || push || pop)return 123;
        result=send(p);
        if(p.active() && (ownM || ownS)){
            constexpr unsigned offsets[]={status,mc,sc,ms,ss,txs,rxs,0x258};
            for(unsigned i=0;i<8;i++)before[i]=p.get(offsets[i]);
            snapshot=1;
        }
        if((ownM || ownS) && !close(p))return 124;
        return result;
    }
};
}
