// SPDX-License-Identifier: BSD-2-Clause-Patent
// SE14 internal loopback, four bytes packed as a single word. Only
// polling. Neither UART pins, radio power, DMA nor interrupts are used.
#pragma once
#include <stdint.h>
namespace tb_uart {
constexpr unsigned status=0x40,mc=0x600,sc=0x630,ms=0x610,ss=0x640;
constexpr unsigned txf=0x700,rxf=0x780,txs=0x800,rxs=0x804;
constexpr unsigned actM=1,actS=1<<12,cmd=1<<27,pattern=0x00100101,loop=0x22c;
// Sample 62135787 reports 0x41000 while the secondary command
// is active. Accept this exact additional bit only with S active.
// The idle state still requires zero. Never echo GENI_STATUS back.
constexpr unsigned commands(unsigned v){
    // Sample 75530244: secondary 0x41000, then both engines
    // 0x41041. Bit 6 is accepted only in this exact active pair.
    if(v==0x41041)return actM|actS;
    return v==0x41000 || v==0x41001 ? v&~0x40000u:v;
}
static_assert(commands(0x41000)==actS && commands(0x40000)!=0,"require receiver");
constexpr unsigned countMask=0x1ffffff;
// GENI_TX_FIFO_STATUS TX_FIFO_WC = GENMASK(27, 0). This applies to
// occupancy during a transfer only. Idle and teardown require raw zero.
constexpr unsigned txCount(unsigned statusWord){return statusWord&0x0fffffffu;}
constexpr bool trafficWrite(unsigned off,unsigned v){
    switch(off){
    case mc:case sc:return v==cmd;
    case mc+4:case sc+4:return v==4 || v==2;
    case txf:return v==pattern;
    case ms+8:case ss+8:return v && v!=~0u;
    default:return false;
    }
}
struct Exchange {
    struct StopTrace {
        unsigned seen=0,polls=0,hw=0,irq=0,rx=0;
    };
    unsigned step=0,sent=0,got=0,raw=0,received=0,m=0,s=0,hw=0,depth=0;
    unsigned polls=0,stale=0,abort=0,discard=0;
    unsigned wrx=0,wtx=0,unowned=0,before[8]{},snapshot=0;
    unsigned last=0,firstUnexpected=0;
    StopTrace rxCancel{},rxAbort{};
    bool ownS=false,ownM=false,closed=false;
    int result=0;
    template<class Port> bool idle(Port &p){
        return p.active() && !p.get(status) && !p.get(txs) && !p.get(rxs) && !p.get(ms) && !p.get(ss);
    }
    template<class Port> bool wait(Port &p,unsigned flag,bool on,unsigned budget=200){
        for(unsigned i=0;i<budget;i++){
            if(!p.active()){unowned=flag;return false;}
            ++polls;
            auto v=p.get(status);
            if(on){
                if(flag==actS)wrx=v;else wtx=v;
            }
            last=v;
            if(commands(v)&~(actM|actS)){if(!firstUnexpected)firstUnexpected=v;return false;}
            if(bool(v&flag)==on)return true;
            p.delay();
        }
        return false;
    }
    template<class Port> bool cancel(Port &p,bool main,unsigned budget=200){
        if(!budget || budget>2000 || (main && budget!=200))return false;
        const auto flag=main?actM:actS,reg=main?mc:sc;
        if(!p.active())return false;
        if(!(p.get(status)&flag))return true;
        if(!(main?ownM:ownS) || p.get(reg)!=cmd || !p.action(reg+4,4))return false;
        const unsigned cancelStart=polls;
        const bool stopped=wait(p,flag,false,budget);
        if(!main){
            rxCancel.seen=1;
            rxCancel.polls=polls-cancelStart;
            if(p.active()){
                rxCancel.hw=p.get(status);
                rxCancel.irq=p.get(ss);
                rxCancel.rx=p.get(rxs);
            }
        }
        if(stopped)return true;
        if(!p.active() || p.get(reg)!=cmd || !(p.get(status)&flag))return false;
        ++abort;
        const unsigned abortStart=polls;
        const bool forced=p.action(reg+4,2) && wait(p,flag,false);
        if(!main){
            rxAbort.seen=1;
            rxAbort.polls=polls-abortStart;
            if(p.active()){
                rxAbort.hw=p.get(status);
                rxAbort.irq=p.get(ss);
                rxAbort.rx=p.get(rxs);
            }
        }
        return forced;
    }
    template<class Port> bool clear(Port &p,unsigned reg){
        if(!p.active() || p.get(status))return false;
        auto v=p.get(reg);
        if(v && (v==~0u || !p.action(reg+8,v)))return false;
        return !p.get(reg);
    }
    template<class Port> bool finish(Port &p){
        bool first=cancel(p,true);
        if(!cancel(p,false) || !first || !p.active() || p.get(status) || p.get(txs))return false;
        auto left=p.get(rxs);
        if((left&countMask)>1 || ((left&countMask) && !ownS))return false;
        if(left&countMask){
            (void)p.get(rxf);++discard;
        }
        closed=clear(p,ss) && clear(p,ms) && idle(p);
        return closed;
    }
    template<class Port> int transfer(Port &p){
        if(step || !idle(p) || p.get(loop)!=1)return 61;
        step=1;ownS=true;
        if(!p.action(sc,cmd) || !wait(p,actS,true))return 62;
        if(commands(p.get(status))!=actS || (p.get(rxs)&countMask) || p.get(txs))return 63;
        step=2;ownM=true;
        if(!p.action(mc,cmd) || !wait(p,actM,true))return 64;
        if(commands(p.get(status))!=(actM|actS) || !p.action(txf,pattern))return 65;
        step=3;sent=4;
        for(unsigned i=0;i<500;++i){
            if(!p.active())return 66;
            ++stale;
            hw=p.get(status);m=p.get(ms);s=p.get(ss);raw=p.get(rxs);depth=p.get(txs);
            if((m&0x3300000e) || (s&0x03001e0e) || (raw&countMask)>1 || depth>1)return 67;
            if(commands(hw)==actS && !depth && (m&1) && (raw&countMask)==1)break;
            p.delay();
        }
        if(commands(hw)!=actS || depth || !(m&1) || (raw&countMask)!=1 || ((raw>>28)&7))return 68;
        step=4;
        if(!p.active() || (p.get(rxs)&countMask)!=1)return 69;
        received=p.get(rxf);got=4;
        return received==pattern && !(p.get(rxs)&countMask)?0:70;
    }
    template<class Port> int run(Port &p){
        if(step || result || closed)return 71;
        result=transfer(p);
        if(p.active() && (ownM || ownS)){
            constexpr unsigned fields[]={status,mc,sc,ms,ss,txs,rxs,0x258};
            for(unsigned i=0;i<8;++i)before[i]=p.get(fields[i]);
            snapshot=1;
        }
        if((ownM || ownS) && !finish(p))return 72;
        return result;
    }
};
}
