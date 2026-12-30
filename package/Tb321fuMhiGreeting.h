// SPDX-License-Identifier: BSD-2-Clause-Patent
// Publish a fixed set of IPCR receive buffers followed by one host
// HELLO. Ownership is checked before each high/low write. The only
// device-written word read during DMA is ER1's producer pointer.
#pragma once
#include "Tb321fuMhiPackets.h"
namespace tb_mhi_ipc {
struct Exchange {
    unsigned writes=0,polls=0,same=0,observed=0;
    bool started=false,stopped=false;
    template<class P> int run(P &p){
        if(started || stopped || writes || polls || !p.ready() || !p.prepare() || !p.ready())return 181;
        started=true;
        int code=p.enable()?0:182;
        for(unsigned i=0;!code && i<4;i++){
            const unsigned ch=i<2;
            unsigned off=doorbell(ch)+(i%2?0:4),v=i%2?advance(ch):0;
            if(!p.active() || !grant(i,off,v) || !p.push(i,off,v))code=183;
            else ++writes;
        }
        while(!code && polls<100){
            p.delay();
            ++polls;
            if(!p.active()){code=184;break;}
            unsigned next=p.progress();
            if(next<iova[data] || next>iova[data]+maxEvents*16 || (next&15) || next<observed){
                code=185;break;
            }
            same=observed==next?same+1:0;
            observed=next;
            if(next>=iova[data]+32 && same>=4)break;
        }
        stopped=p.disable();
        if(!stopped)return 186;
        if(!p.inspect())return code?code:187;
        return code;
    }
};
}
