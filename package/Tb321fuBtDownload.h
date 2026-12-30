// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the signed stock RAM patch is staged. No NVM, Reset, baud change,
// discovery, address, pairing or non-volatile write commands.
#pragma once
#include "Tb321fuBtLoop.h"
#include "Tb321fuBtSoc.h"
#include "Tb321fuBtRamPatch.h"

namespace tb_bt_patch {
// Only a fresh response on this very activation is eligible. Re-parse
// the raw H4 reply rather than trusting previously decoded fields.
inline bool identity(tb_bt_version::Version v, unsigned patch) {
    return (patch==0x43fb || patch==version) && v.parse() &&
           v.bytes[3]==1 && v.bytes[8]==12 && v.product==0x19 &&
           v.patch==patch && v.rom==0x200 && v.soc==0x40170200;
}
struct Download {
    tb_uart::Exchange engine{};
    unsigned completed=0, sent=0, written=0, received=0, cycles=0, waited=0;
    unsigned start=0, elapsed=0, length=5, main=0, sub=0, raw=0, state=0, depth=0;
    unsigned change=0, restored=0, highest=0;
    unsigned char reply[sizeof(ack)]{};
    bool running=false, released=false, acknowledged=false, closed=false;
    int result=0;

    template<class Port> bool within(Port &p) {
        elapsed=p.now()-start;
        return elapsed<48000 && p.active();
    }
    template<class Port> bool line(Port &p) {
        using namespace tb_uart;
        state=p.get(status); main=p.get(ms); sub=p.get(ss);
        depth=p.get(txs); raw=p.get(rxs);
        if(commands(state)==(actS|actM))depth=txCount(depth);
        if(depth>highest)highest=depth;
        const auto flags=commands(state);
        return (flags==actS || flags==(actM|actS)) && depth<=32 &&
               !(main&0x3300000e) && !(sub&0x03001e0e);
    }
    // Only the final, shorter segment generates a reply. Earlier
    // inbound bytes stop all further writes, including on a short FIFO.
    template<class Port> bool receive(Port &p) {
        using namespace tb_uart;
        unsigned n=raw&countMask;
        if(!n)return raw==0;
        if(completed!=frames || (raw&0x0e000000) || n>2)return false;
        const unsigned tail=(raw>>28)&7;
        if(tail>3 || (tail && !(raw>>31)))return false;
        const unsigned total=4*n-(tail?4-tail:0);
        if(received>sizeof(reply) || total>sizeof(reply)-received)return false;
        for(unsigned i=0;i<n;++i){
            if(!within(p) || (p.get(rxs)&countMask)<n-i)return false;
            const auto word=p.get(rxf);
            const unsigned valid=i==n-1 && tail ? tail : 4;
            for(unsigned j=0;j<valid;++j)reply[received++]=uint8_t(word>>(j*8));
        }
        return true;
    }
    // Data deassert can precede the last two FIFO words. Poll in 10 us steps
    // while that exact transition remains latched so the 8-byte ACK is read
    // and RX is closed immediately without sleeping on the timer wheel.
    unsigned deferred=0,stopPolls=0;
    bool finalTransition()const{
        return main==(1u<<22) && !(sub&~0x08000100u) && state==0x41000 &&
            completed==frames && sent==wire && written==(frames-1)*63+45 &&
            !received && !depth;
    }
    bool finalStatus()const{
        return (!deferred && !main) ||
            (finalTransition() && (raw==2 || raw==0x80000002u));
    }
    template<class Port> int segment(Port &p,const Frame &f) {
        using namespace tb_uart;
        if(!within(p) || !line(p) || commands(state)!=actS || main || raw || depth)return 132;
        if(f.count!=length){
            if(completed!=frames-1 || !p.resize(length,f.count))return 133;
            length=f.count;++change;
        }
        unsigned quiet=0;
        while(!p.cts()){
            if(!within(p) || ++quiet>100 || p.get(rxs))return 134;
            ++waited;p.rest();
        }
        engine.ownM=true;
        if(!p.action(mc,cmd) || !engine.wait(p,actM,true))return 135;
        unsigned word=0;
        for(unsigned tick=0;tick<160;tick++){
            ++cycles;
            if(!within(p) || !line(p))return 136;
            if(raw && (completed!=frames-1 || word!=f.words()))return 137;
            if(commands(state)==actS && !depth && (main&1)){
                if(word!=f.words() || main==~0u || !p.action(ms+8,main) || p.get(ms))return 138;
                ++completed;
                sent+=f.count;
                return 0;
            }
            for(unsigned batch=0;word<f.words() && batch<24;++batch){
                if(!within(p) || p.get(rxs) || commands(p.get(status))!=(actS|actM))return 139;
                if(!p.cts() || txCount(p.get(txs))>=24)break;
                if(!p.emit(f,word))return 140;
                ++word;++written;
            }
            p.rest();
        }
        return 141;
    }
    template<class Port> int send(Port &p,const unsigned char *image) {
        using namespace tb_uart;
        if(!p.resize(5,249))return 128;
        length=249;++change;
        engine.ownS=true;
        if(!p.action(sc,cmd) || !engine.wait(p,actS,true) || !p.cts())return 129;
        released=true;
        if(!p.flow(true))return 130;
        for(unsigned i=0;i<frames;i++){
            Frame f{};
            if(i!=completed || !f.open(image,size,i))return 131;
            int rc=segment(p,f);
            if(rc)return rc;
        }
        for(unsigned tick=0;tick<2000;tick++){
            if(!within(p) || !line(p) || commands(state)!=actS || depth)return 142;
            if((!raw || raw==1) && finalTransition() && deferred<500){
                ++deferred;
                p.delay();
                continue;
            }
            if(!finalStatus() || !receive(p))return 142;
            if(received==sizeof(reply)){
                acknowledged=within(p) && !p.get(rxs) && !p.get(txs) && commands(p.get(status))==actS &&
                             !(p.get(ss)&0x03001e0e) && p.get(ms)==main &&
                             finalAck(completed,sent,reply,received);
                return acknowledged?0:143;
            }
            p.rest();
        }
        return 144;
    }
    template<class Port> bool close(Port &p) {
        using namespace tb_uart;
        if(!p.active())return false;
        const bool blocked=!released || p.flow(false);
        const bool ended=engine.cancel(p,true);
        // Wait longer for the already-owned RX stop only after the
        // entire ACK has matched. The TX, failure and abort limits stay
        // unchanged. An abort still rules out all further queries.
        const unsigned polls=engine.polls;
        const bool stop=engine.cancel(p,false,acknowledged && blocked && ended ? 2000u : 200u);
        stopPolls=engine.polls-polls;
        if(!stop || !ended || !p.active() || p.get(status) || p.get(txs))return false;
        unsigned n=p.get(rxs)&countMask;
        if(n>48 || (n && !engine.ownS))return false;
        for(unsigned j=0;j<n;++j){
            if(!p.active() || (p.get(rxs)&countMask)!=n-j)return false;
            (void)p.get(rxf);++engine.discard;
        }
        if(!engine.clear(p,ss) || !engine.clear(p,ms) || !engine.idle(p))return false;
        if(length!=5){
            if(!p.resize(length,5))return false;
            ++restored;
        }
        closed=blocked && p.held() && p.get(0x270)==5;
        return closed;
    }
    template<class Port> int run(Port &p, const tb_bt_version::Version &v,
                                 const unsigned char *image, unsigned n) {
        if(running || result || completed || closed || sent || acknowledged)return 125;
        if(!identity(v,0x43fb) || !header(image,n))return result=126;
        if(!engine.idle(p) || !p.held() || !p.cts() || p.get(0x270)!=5)return result=127;
        running=true;
        start=p.now();
        result=send(p,image);
        elapsed=p.now()-start;
        if(!close(p))return 145;
        return result;
    }
};
}
