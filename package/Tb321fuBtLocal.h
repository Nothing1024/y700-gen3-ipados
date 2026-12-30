// SPDX-License-Identifier: BSD-2-Clause-Patent
// One read-only H4 version command. Requires verified UART pins,
// a quiet chip, no DMA and manual receive flow control held.
#pragma once
#include "Tb321fuBtReceive.h"
#if TB321FU_BT_IBS
#include "Tb321fuBtIbs.h"
#endif
#if TB321FU_BT_LIMITS && (TB321FU_BT_LIMITS!=1 || TB321FU_BT!=11 || TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || TB321FU_BT_INFO)
#error LE limits require the isolated Hamilton post-patch local profile
#endif
namespace tb_bt_version {
template<class Reader,unsigned word> struct LocalRead {
    static constexpr unsigned completeBytes=Reader::completeBytes;
    static constexpr unsigned fifoWords=Reader::fifoWords;
    tb_uart::Exchange tx{};
    Reader rx{};
    bool released=false,ready=false;
    unsigned wait=0;
#if defined(TB321FU_BT) && (TB321FU_BT==9 || TB321FU_BT==11)
    static_assert(request==0x01fc0001 && query==0x19,"fixed SoC request");
#if TB321FU_BT_POST
    static_assert((word==request && completeBytes==21) ||
                  (word==0x00100301 && completeBytes==15) || (word==0x00100501 && completeBytes==14) ||
                  (word==0x00100201 && completeBytes==71) || (word==0x00200301 && completeBytes==15) ||
#if TB321FU_BT_LIMITS
                  (word==0x00201c01 && completeBytes==15) || (word==0x00200f01 && completeBytes==8) ||
                  (word==0x00202a01 && completeBytes==8) || (word==0x00202f01 && completeBytes==15) ||
                  (word==0x00203a01 && completeBytes==9) || (word==0x00203b01 && completeBytes==8) ||
#endif
                  (word==0x00200201 && completeBytes==10),"post-patch local queries only");
#else
    static_assert(word==request && completeBytes==21,"SoC version only");
#endif
    static constexpr unsigned txWords=word==request?2:1;
#else
    static_assert(request==tb_uart::pattern,"local chip version only");
    static constexpr unsigned txWords=1;
#endif
    template<class Port> int read(Port &p){
        using namespace tb_uart;
        if(tx.step || !tx.idle(p) || !p.held() || !p.cts())return 91;
        tx.step=1;tx.ownS=true;
        if(!p.action(sc,cmd) || !tx.wait(p,actS,true) || !p.cts())return 92;
        if(commands(p.get(status))!=actS || p.get(rxs) || p.get(txs))return 93;
        released=true;
        if(!p.flow(true))return 94;
        p.delay();
        if(!p.active() || !p.cts() || p.get(rxs) || p.get(txs))return 95;
        tx.step=2;tx.ownM=true;
        if(!p.action(mc,cmd) || !tx.wait(p,actM,true) || !p.cts())return 96;
        if(commands(p.get(status))!=(actM|actS) || p.get(rxs) || !p.action(txf,word))return 97;
        tx.sent=4;
#if defined(TB321FU_BT) && (TB321FU_BT==9 || TB321FU_BT==11)
        if(word==request){
            if(!p.active() || !p.cts() || commands(p.get(status))!=(actM|actS) || p.get(rxs) ||
               !p.action(txf,query))return 106;
            tx.sent=5;
        }
#endif
        tx.step=3;
        for(;wait<1200;){
            ++wait;
            if(!p.active())return 98;
            tx.hw=p.get(status);tx.m=p.get(ms);tx.s=p.get(ss);tx.depth=p.get(txs);tx.raw=p.get(rxs);
            auto flags=commands(tx.hw);
            if((tx.m&0x3300000e) || (tx.s&0x03001e0e) ||
                (flags!=actS && flags!=(actM|actS)) || tx.depth>txWords)return 99;
            if((tx.raw&countMask) && !rx.take(p))return 100;
            tx.got=rx.id.used;
            if(flags==actS && !tx.depth && (tx.m&1) && tx.got==completeBytes){
                tx.step=4;
                if(!p.flow(false))return 101;
                released=false;
                ready=rx.parsed(p);
                return ready?0:102;
            }
            p.delay();
        }
        return 103;
    }
    template<class Port> bool cleanup(Port &p){
        using namespace tb_uart;
        if(!p.active())return false;
        bool blocked=!released || p.flow(false);
        bool done=tx.cancel(p,true);
        if(!tx.cancel(p,false) || !done || !p.active() || p.get(status) || p.get(txs))return false;
        auto queued=p.get(rxs)&countMask;
        if(queued>fifoWords || (queued && !tx.ownS))return false;
        for(unsigned i=0;i<queued;++i){
            if(!p.active() || (p.get(rxs)&countMask)!=queued-i)return false;
            (void)p.get(rxf);++tx.discard;
        }
        tx.closed=blocked && tx.clear(p,ss) && tx.clear(p,ms) && tx.idle(p) && p.held();
        return tx.closed;
    }
    template<class Port> int run(Port &p){
        if(tx.step || tx.result || tx.closed)return 104;
        tx.result=read(p);
        if(tx.ownS && !cleanup(p))return 105;
        if(!tx.result && (!ready || !tx.closed || tx.discard || tx.abort))return 106;
        return tx.result;
    }
};
using Local=LocalRead<Receive,request>;
}
