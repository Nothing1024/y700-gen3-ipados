// SPDX-License-Identifier: BSD-2-Clause-Patent
// Single bounded QCA in-band sleep observation. Firmware without completed
// NVM setup need not speak IBS. Never initiate on silence or on H4 data.
#pragma once
#include "Tb321fuBtLoop.h"
#if TB321FU_BT_IBS!=1 || TB321FU_BT!=11 || TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || TB321FU_BT_LIMITS || TB321FU_BT_INFO
#error IBS requires a dedicated post-patch window without LE limits
#endif
namespace tb_bt_ibs {
constexpr unsigned slot=12;
constexpr unsigned wake=0xfd,ack=0xfc,sleep=0xfe;
constexpr unsigned listenMs=2500,ackMs=100,idleMs=2000,limitMs=5000;
constexpr unsigned maxWakes=4;
struct Window {
    tb_uart::Exchange engine{};
    unsigned peerWake=0,peerAck=0,peerSleep=0,hostWake=0,hostAck=0,hostSleep=0;
    unsigned start=0,elapsed=0,woke=0,confirmed=0,delayMs=0,polls=0,ctsHigh=0;
    unsigned changed=0,restored=0,flow=0;
    bool peerIdle=false,started=false,closed=false;
    int result=-1;
    bool pending()const{return hostWake && !peerAck;}
    bool timely(unsigned at)const{
        return at<limitMs && (!pending() || at-woke<ackMs) && (hostWake || at<listenMs);
    }
    // Called only at a verified H4 boundary and with exactly one valid
    // FIFO byte. Never try to resynchronize within non-control data.
    bool observe(unsigned token,unsigned at){
        if(!timely(at) || hostSleep || hostAck!=peerWake)return false;
        switch(token){
        case wake:
            if(peerWake==maxWakes)return false;
            ++peerWake;peerIdle=false;return true;
        case ack:
            if(!pending())return false;
            ++peerAck;confirmed=at;delayMs=at-woke;return true;
        case sleep:
            if(peerIdle || peerSleep>maxWakes)return false;
            ++peerSleep;peerIdle=true;return true;
        default:return false;
        }
    }
    // The controller and the host may request wake independently. A peer
    // wake always has priority, even while waiting for its ACK to our wake.
    unsigned next(unsigned at)const{
        if(!started || closed || hostSleep || !timely(at))return 0;
        if(peerWake==hostAck+1 && peerWake<=maxWakes)return ack;
        if(hostAck!=peerWake)return 0;
        if(!hostWake && peerSleep && peerIdle)return wake;
        if(hostWake && peerAck && at-confirmed>=idleMs)return sleep;
        return 0;
    }
    bool sent(unsigned token,unsigned at){
        if(token==ack && peerWake==hostAck+1){++hostAck;return true;}
        if(token==wake && !hostWake && peerSleep && peerIdle){++hostWake;woke=at;return true;}
        if(token==sleep && peerAck && !hostSleep && at-confirmed>=idleMs){++hostSleep;return true;}
        return false;
    }
    template<class Port> int sample(Port &p){
        using namespace tb_uart;
        if(!engine.idle(p) || !p.held() || !p.cts() || p.get(0x270)!=5)return 171;
        engine.ownS=true;
        if(!p.action(sc,cmd) || !engine.wait(p,actS,true) || p.get(rxs) || p.get(txs) || !p.flow(true))return 172;
        start=p.now();started=true;
        while(++polls<=limitMs+1){
            elapsed=p.now()-start;
            if(elapsed>=limitMs || !p.listening())return 173;
            if(!p.cts())++ctsHigh;
            const unsigned raw=p.get(rxs);
            if(!timely(elapsed)){
                if(pending())return 174;
                return raw || peerWake!=hostAck || peerIdle?175:0;
            }
            if(raw){
                if(raw!=0x90000001u || !p.listening() || p.get(rxs)!=raw)return 176;
                const unsigned token=p.get(rxf)&255;
                if(!p.listening() || p.get(rxs) || !observe(token,p.now()-start))return 177;
            }
            const unsigned token=next(p.now()-start);
            if(token){
                if(!p.send(token,*this,engine) || !sent(token,p.now()-start))return 178;
                if(hostSleep)return 0;
            }
            if(!p.get(rxs))p.rest();
        }
        return 179;
    }
    template<class Port> bool close(Port &p){
        using namespace tb_uart;
        if(!p.active())return false;
        const bool blocked=!p.receiving || p.flow(false);
        flow=p.flowWrites;
        const bool main=engine.cancel(p,true);
        if(!engine.cancel(p,false) || !main || !p.active() || p.get(status) || p.get(txs))return false;
        // Never report success after any extra RX. Drain only the stopped,
        // owned FIFO (SE14 capacity 48 words). Do not log payload bytes.
        unsigned n=p.get(rxs)&countMask;
        if(n>48 || (n && !engine.ownS))return false;
        for(unsigned i=0;i<n;++i){
            if(!p.active() || (p.get(rxs)&countMask)!=n-i)return false;
            (void)p.get(rxf);++engine.discard;
        }
        if(!engine.clear(p,ss) || !engine.clear(p,ms) || !engine.idle(p) || !blocked || !p.held())return false;
        if(changed){
            // A transient failure is still a failed diagnostic. Retry
            // only the identical idle restore, with all guards rechecked.
            if(!p.restore()){
                if(!p.restore())return false;
                if(!result)result=185;
            }
            ++restored;
        }
        closed=engine.idle(p) && p.held() && p.get(0x270)==5;
        return closed;
    }
    template<class Port> int run(Port &p){
        if(started || result!=-1 || closed || engine.ownS)return 170;
        result=sample(p);
        if(started)elapsed=p.now()-start;
        if(engine.ownS && !close(p))return result=180;
        if(!result && (!closed || flow!=2 || engine.abort || engine.discard || elapsed>=limitMs ||
           hostWake!=peerAck || hostSleep!=hostWake || hostAck!=peerWake ||
           changed!=unsigned(hostWake || hostAck) || changed!=restored))return result=181;
        return result;
    }
};
}
