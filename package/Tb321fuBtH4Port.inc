// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuBtH4.h"
struct BtH4Port:BtLocalPort {
    explicit BtH4Port(BtMux &mux):BtLocalPort(mux,1){}
    unsigned now()const{
        uint64_t ticks;
        __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(ticks)::"memory");
        return unsigned(ticks/19200);
    }
    void rest(){IOSleep(1);}
    bool action(unsigned reg,unsigned val){
        if(reg==tb_uart::mc || reg==tb_uart::txf)return false;
        return BtLocalPort::action(reg,val);
    }
    bool listening()const{
        using namespace tb_uart;
        return active() && length==4 && receiving && flowWrites==1 && !pins.io(1) &&
               get(sc)==cmd && commands(get(status))==actS && !get(txs) &&
               !(get(ms)&~0x08400000u) && !(get(ss)&0x03001e0e);
    }
    // Derive every word here. No caller-selected opcode, address or payload.
    bool send(tb_bt_h4::Channel &state,tb_uart::Exchange &engine,unsigned epoch){
        using namespace tb_uart;
        const unsigned word=state.next();
        if(!word || sequence!=state.issued+1 || sequence>tb_bt_h4::total || !engine.ownS ||
           !listening() || !cts() || get(rxs) || now()-epoch>=tb_bt_h4::limit)return false;
        ++sequence;
        engine.ownM=true;
        put(mc,cmd);
        if(!engine.wait(*this,actM,true) || !cts() || pins.io(1) || !receiving ||
           commands(get(status))!=(actM|actS) || get(txs) || get(rxs) || get(sc)!=cmd || get(mc)!=cmd ||
           (get(ms)&0x3300000e) || (get(ss)&0x03001e0e) || word!=state.next() ||
           now()-epoch>=tb_bt_h4::limit)return false;
        put(txf,word);
        if(!state.sent(word))return false;
        for(unsigned i=0;i<200;++i){
            if(!active() || !receiving || pins.io(1) || get(sc)!=cmd)return false;
            const unsigned flags=commands(get(status)),irq=get(ms),depth=get(txs);
            if((flags!=actS && flags!=(actM|actS)) || (irq&0x3300000e) ||
               (get(ss)&0x03001e0e) || txCount(depth)>1)return false;
            if(flags==actS && !depth && (irq&1)){
                if(get(ms)!=irq)return false;
                put(ms+8,irq);
                return listening();
            }
            delay();
        }
        return false;
    }
private:
    void put(unsigned reg,unsigned val){
        pins.fifo.base[reg/4]=val;
        __asm__ volatile("dsb sy" ::: "memory");
    }
};
tb_bt_h4::Session btH4{};
static int runH4(BtMux &pins){
    if(!btPatched.ready || !btPatched.tx.closed || btPatched.tx.abort || btPatched.tx.discard ||
       !tb_bt_patch::identity(btPatched.rx.id,tb_bt_patch::version) ||
       !btTransfer.closed || !btTransfer.acknowledged || pins.fifo.param!=0x20302864u)return 190;
    BtH4Port port(pins);
    return btH4.run(port,btInfo);
}
static void reportH4(){
    const auto &s=btH4;
    const auto &c=s.channel;
    printf("[TB321FU-BT-H4] rc=%d done=%u sent=%u got=%u idle=%u/%u elapsed=%u "
           "credit=%u/%u/%u events=%u/%u polls=%u/%u naps=%u starts=%u flow=%u "
           "abort=%u discard=%u closed=%u\n",s.result,c.done,4*c.issued,c.got,s.atIdle,s.idleMs,
           s.elapsed,c.initial,c.minimum,c.available,c.cc,c.cs,s.polls,s.peak,s.naps,s.starts,
           s.flow,s.engine.abort,s.engine.discard,s.closed);
}
