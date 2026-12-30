// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only this port can switch to one byte. There is no host-provided
// payload, boot argument, callback, or write path from the local H4 port.
struct BtIbsPort:BtLocalPort {
    explicit BtIbsPort(BtMux &mux):BtLocalPort(mux,tb_bt_ibs::slot){length=5;}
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
        return active() && receiving && !pins.io(1) && get(sc)==cmd &&
               commands(get(status))==actS && !get(txs) &&
               !(get(ms)&~0x08400000u) && !(get(ss)&0x03001e0e);
    }
    bool restore(){
        using namespace tb_uart;
        if(!held() || length!=1 || get(ms) || get(ss) || get(txs) || get(rxs))return false;
        put(0x270,5);
        if(get(0x270)!=5)return false;
        length=5;
        return held() && get(0x270)==5;
    }
    bool send(unsigned token,tb_bt_ibs::Window &state,tb_uart::Exchange &engine){
        using namespace tb_uart;
        if((token!=tb_bt_ibs::ack && token!=tb_bt_ibs::wake && token!=tb_bt_ibs::sleep) ||
           sequence!=state.hostWake+state.hostAck+state.hostSleep+1 || sequence>tb_bt_ibs::maxWakes+2 ||
           !listening() || !cts() || get(rxs) || token!=state.next(now()-state.start))return false;
        if(length==5){
            if(state.changed || sequence!=1)return false;
            put(0x270,1);
            // A rejected length write leaves the original RX active.
            // Keep its five-byte view so the owner can still stop it.
            if(get(0x270)!=1)return false;
            length=1;
            ++state.changed;
        }
        if(length!=1 || !listening() || !cts() || get(rxs) || token!=state.next(now()-state.start))return false;
        engine.ownM=true;
        ++sequence;
        put(mc,cmd);
        if(!engine.wait(*this,actM,true) || !cts() || pins.io(1) || !receiving ||
           commands(get(status))!=(actM|actS) || get(txs) || get(rxs) || get(sc)!=cmd || get(mc)!=cmd ||
           (get(ms)&0x3300000e) || (get(ss)&0x03001e0e) || token!=state.next(now()-state.start))return false;
        put(txf,token);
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
tb_bt_ibs::Window btIbs{};
static int observeIbs(BtMux &pins){
    if(btPost.result || btPost.changed!=1 || btPost.restored!=1 || !btPatched.ready ||
       !btPatched.tx.closed || btPatched.tx.abort || btPatched.tx.discard ||
       !tb_bt_patch::identity(btPatched.rx.id,tb_bt_patch::version) ||
       !btInfo.leAllowed() || btInfo.leReads!=2 || pins.fifo.param!=0x20302864u)return 170;
    BtIbsPort port(pins);
    return btIbs.run(port);
}
static void reportIbs(){
    const auto &w=btIbs;
    printf("[TB321FU-BT-IBS] rc=%d elapsed=%u polls=%u peer=%u/%u/%u host=%u/%u/%u "
           "delay=%u cts=%u widths=%u/%u flow=%u abort=%u discard=%u closed=%u\n",
           w.result,w.elapsed,w.polls,w.peerWake,w.peerAck,w.peerSleep,w.hostWake,w.hostAck,w.hostSleep,
           w.delayMs,w.ctsHigh,w.changed,w.restored,w.flow,w.engine.abort,w.engine.discard,w.closed);
}
