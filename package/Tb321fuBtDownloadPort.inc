// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone Hamilton firmware transport. No generic host-supplied data.
// The image and the transfer word are checked again at the FIFO boundary.
extern "C" const unsigned char tb321fu_hamilton_patch[tb_bt_patch::size];

struct BtPatchPort:BtLocalPort {
    const tb_bt_patch::Download &transfer;
    unsigned launched=0,pushed=0;
    bool pending=false;
    BtPatchPort(BtMux &mux,const tb_bt_patch::Download &t):BtLocalPort(mux),transfer(t){}
    unsigned now()const{
        uint64_t ticks;
        __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(ticks)::"memory");
        return (unsigned)(ticks/19200);
    }
    void rest(){IOSleep(1);}
    void put(unsigned reg,unsigned val){
        pins.fifo.base[reg/4]=val;
        __asm__ volatile("dsb sy" ::: "memory");
    }
    bool resize(unsigned from,unsigned to){
        using namespace tb_uart;
        if(!active() || length!=from || get(0x270)!=from ||
           get(txs) || get(rxs) || get(ms) || pending)return false;
        const auto flags=commands(get(status));
        if(to==5){
            if(flags || receiving || (from!=249 && from!=178))return false;
        }else if(to==249){
            if(from!=5 || launched || flags || !held() || !cts())return false;
        }else if(to==178){
            if(from!=249 || launched!=tb_bt_patch::frames-1 || flags!=actS ||
               !receiving || pins.io(1) || get(sc)!=cmd)return false;
        }else return false;
        put(0x270,to);
        length=to;
        return active() && get(0x270)==to;
    }
    bool action(unsigned reg,unsigned val){
        using namespace tb_uart;
        if(reg==txf || !trafficWrite(reg,val) || !active())return false;
        const unsigned flags=commands(get(status));
        if(reg==mc){
            if(!receiving || !sequence || pending || !cts() || pins.io(1) ||
               flags!=actS || get(sc)!=cmd || get(ms) || get(txs) || get(rxs) ||
               launched>=tb_bt_patch::frames || transfer.completed!=launched ||
               length!=tb_bt_patch::amount(launched)+6 || (get(ss)&0x03001e0e))return false;
            ++sequence;++launched;pushed=0;pending=true;
            put(reg,val);
            return true;
        }
        if(reg==ms+8 && flags==actS){
            if(!pending || !receiving || get(ms)!=val || !(val&1) ||
               (val&0x3300000e) || get(txs) || pushed!=(length+3)/4)return false;
            put(reg,val);
            pending=false;
            return true;
        }
        if(reg==sc && (length!=249 || launched || !transfer.running))return false;
        const bool ok=BtLocalPort::action(reg,val);
        if(ok && (reg==mc+4 || reg==sc+4))pending=false;
        return ok;
    }
    bool emit(const tb_bt_patch::Frame &f,unsigned index){
        using namespace tb_uart;
        uint32_t word;
        if(!pending || !launched || launched>tb_bt_patch::frames || !receiving ||
           transfer.completed!=launched-1 || pushed!=index || length!=f.count ||
           f.data!=tb321fu_hamilton_patch || f.offset!=(launched-1)*tb_bt_patch::chunk ||
           !f.word(index,word) || !cts() || pins.io(1) || get(rxs) || txCount(get(txs))>=24 ||
           get(mc)!=cmd || get(sc)!=cmd || (get(ms)&0x3300000e) || (get(ss)&0x03001e0e) ||
           commands(get(status))!=(actM|actS))return false;
        put(txf,word);
        ++pushed;
        return true;
    }
};
tb_bt_patch::Download btTransfer{};
tb_bt_version::Local btPatched{};
static int loadPatch(BtMux &pins){
    if(!btLocal.ready || !btLocal.tx.closed || btLocal.tx.discard || btLocal.tx.abort ||
       btSequence!=4 || btFlows!=2 || pins.fifo.param!=0x20302864u)return 146;
    BtPatchPort port(pins,btTransfer);
    int result=btTransfer.run(port,btLocal.rx.id,tb321fu_hamilton_patch,tb_bt_patch::size);
    if(result)return result;
    if(!btTransfer.acknowledged || !btTransfer.closed || btTransfer.engine.discard ||
       btTransfer.engine.abort || btTransfer.change!=2 || btTransfer.restored!=1 ||
       port.launched!=tb_bt_patch::frames || port.flowWrites!=2)return 147;
    // No HCI Reset or NVM transmission. Query the same volatile controller.
    IOSleep(20);
    BtLocalPort again(pins);
    result=btPatched.run(again);
    if(result || !btPatched.ready || !btPatched.tx.closed || btPatched.tx.abort ||
       btPatched.tx.discard || again.sequence!=4 || again.flowWrites!=2)return 148;
    return tb_bt_patch::identity(btPatched.rx.id,tb_bt_patch::version)?0:149;
}
static void reportPatch(){
    const auto &d=btTransfer;
    const auto &v=btPatched.rx.id;
    printf("[TB321FU-BT-PATCH] rc=%d frames=%u sent=%u words=%u ack=%u/%u length=%u/%u elapsed=%u closed=%u abort=%u discard=%u\n",
           d.result,d.completed,d.sent,d.written,d.received,d.acknowledged,d.change,d.restored,
           d.elapsed,d.closed,d.engine.abort,d.engine.discard);
    printf("[TB321FU-BT-STREAM] cycles=%u wait=%u peak=%u flags=%x irq=%x/%x fifo=%x/%x resp=%x/%x/%x/%x/%x/%x/%x/%x\n",
           d.cycles,d.waited,d.highest,d.state,d.main,d.sub,d.depth,d.raw,d.reply[0],d.reply[1],
           d.reply[2],d.reply[3],d.reply[4],d.reply[5],d.reply[6],d.reply[7]);
    printf("[TB321FU-BT-AFTER] rc=%d ok=%u closed=%u sent=%u got=%u prod=%x rom=%x patch=%x soc=%x extra=%x\n",
           btPatched.tx.result,btPatched.ready,btPatched.tx.closed,btPatched.tx.sent,btPatched.tx.got,
           v.product,v.rom,v.patch,v.soc,v.bytes[8]);
}
