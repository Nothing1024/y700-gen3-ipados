// SPDX-License-Identifier: BSD-2-Clause-Patent
// Internal UART only. A single page covers the control and FIFO ports.
// The DMA interface at +0x2004 is deliberately outside this mapping.
struct BtFifo {
    BtSource &root;
    OSSharedPtr<IOMemoryMap> hold;
    volatile uint32_t *base=nullptr;
    unsigned param=0;
    explicit BtFifo(BtSource &owner):root(owner){}
    bool open(){
        constexpr uint64_t addr=0x898000;
        if(base || !root.se.isolated() || !root.safe())return false;
        IODeviceMemory *m=IODeviceMemory::withRange(addr,4096);
        if(!m)return false;
        hold=OSSharedPtr<IOMemoryMap>(m->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        m->release();
        if(!hold || hold->getPhysicalAddress()!=addr || hold->getLength()!=4096)return false;
        base=reinterpret_cast<volatile uint32_t *>(hold->getVirtualAddress());
        if(!base)return false;
        param=get(0xe24);
        return ((param>>16)&255)>=4 && ((param>>24)&63)==32 && safe();
    }
    unsigned get(unsigned o)const{return !base || (o&3) || o>=4096?~0u:base[o/4];}
    bool active()const{
        using namespace tb_bt_rate;
        if(!base || !root.se.shared() || root.se.vote()!=(tb_bt::coldVote|tb_bt::seVote) ||
           root.se.branch()!=0x4000 || root.get(command))return false;
        for(unsigned i=0;i<4;i++)if(root.get(locations[i])!=target[i])return false;
        return get(0xe24)==param && get(0xe28)==0x20304800 && get(0xe2c)==0x1c8 &&
            get(0x68)==0x206 && get(0x6c)==0x206 && get(0x7c)==0 && get(0x258)==0 &&
            !get(0xc3c) && !get(0xd3c) && !get(0xc40) && !get(0xd40) && !get(0xe18) &&
            get(0x614)==0x33c0007e && get(0x644)==0x3001e36;
    }
    bool safe()const{return active() && root.safe();}
    bool change(unsigned o,unsigned before,unsigned v){
        if(!tb_uart::allowed(o,v) || !safe() || get(o)!=before)return false;
        base[o/4]=v;
        __asm__ volatile("dsb sy" ::: "memory");
        return tb_uart::latched(o,v,get(o));
    }
#if TB321FU_BT==10
    unsigned emitted=0;
    bool emit(unsigned i,unsigned value){
        using namespace tb_uart;
        if(i!=emitted || i>=trialWords || value!=trialWord(i) || !active() ||
           !root.se.isolated() || commands(get(status))!=(actM|actS) ||
           txCount(get(txs))>=24 || get(loop)!=1 || param!=0x20302864u)return false;
        for(unsigned j=0;j<fields;j++)if(get(offsets[j])!=desired[j])return false;
        base[txf/4]=value;
        __asm__ volatile("dsb sy":::"memory");
        ++emitted;
        return true;
    }
#if TB321FU_BT_FAST
    // 3.2 Mbaud is 3.2 bytes per 10 us at 8N1. Drain the loopback
    // between bounded bursts without a millisecond scheduler delay.
    void rest(){delay();}
#else
    void rest(){IOSleep(1);}
#endif
#endif
    bool action(unsigned o,unsigned v){
#if TB321FU_BT==10
        if(o==tb_uart::txf)return false;
#endif
        using namespace tb_uart;
        if(!trafficWrite(o,v) || !active() || get(0xe1c) || get(loop)!=1)return false;
        if(o==txf || o==mc || o==sc){
            if(!root.se.isolated() || commands(get(status))!=(o==txf?actM|actS:(o==mc?actS:0u)))return false;
            for(unsigned i=0;i<fields;i++)if(get(offsets[i])!=desired[i])return false;
        }
        if((o==ms+8 || o==ss+8) && (get(status) || v!=get(o-8)))return false;
        if((o==mc+4 || o==sc+4) && (get(o-4)!=cmd || !(get(status)&(o==mc+4?actM:actS))))return false;
        base[o/4]=v;
        __asm__ volatile("dsb sy" ::: "memory");
        return true;
    }
    void delay(){IODelay(10);}
};
#if TB321FU_BT==7
#include "Tb321fuBtFlowPort.inc"
#else
#if TB321FU_BT>=6 && TB321FU_BT!=10
#include "Tb321fuBtLinePort.inc"
#endif
struct BtResult {
    tb_uart::Config config{};
#if TB321FU_BT==10
    tb_uart::Burst tx{};
#if TB321FU_BT_FAST
    unsigned master=0,secondary=0,offMaster=0,offSecondary=0,isolated=0,ticks=0;
    static uint64_t counter(){
        uint64_t value;
        __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(value)::"memory");
        return value;
    }
    int fast(BtFifo &fifo){
        if(!config.begin(fifo))return 73;
        master=fifo.get(0x48);secondary=fifo.get(0x4c);
        isolated=fifo.root.se.isolated() && fifo.get(tb_uart::loop)==1 && fifo.safe();
        if(!isolated || master!=tb_bt_rate::uartCfg || secondary!=master)return 182;
        const uint64_t start=counter();
        const int rc=tx.run(fifo);
        const uint64_t delta=counter()-start;
        if(delta && delta<=19200000)ticks=unsigned(delta);
        if(rc)return rc;
        if(!ticks || !fifo.root.se.isolated() || !fifo.safe() || fifo.get(tb_uart::loop)!=1 ||
           fifo.get(0x48)!=master || fifo.get(0x4c)!=secondary)return 183;
        return 0;
    }
#endif
#else
    tb_uart::Exchange tx{};
#endif
    unsigned param=0,handoff=0,finish=0,am=0,as=0,after=0,txs=0,rxs=0;
    int result=-1;
};
BtResult btFifoResult{};
static int loopSE14(BtSource &root){
    auto &b=btFifoResult;
    BtFifo fifo{root};
    bool ok=fifo.open();
    b.param=fifo.param;
    if(!ok || btUnknown || btDifferences)return 75;
    b.handoff=root.se.isolated();
    if(!b.handoff)return 76;
#if TB321FU_BT>=6 && TB321FU_BT!=10
    b.result=b.config.begin(fifo)?checkLines(fifo):73;
    if(b.config.touched && !b.config.undo(fifo))return 74;
#else
#if TB321FU_BT==10
    if(b.param!=0x20302864u)return 125;
#if TB321FU_BT_FAST
    b.result=b.fast(fifo);
#else
    b.result=b.config.begin(fifo)?b.tx.run(fifo):73;
#endif
    if(b.config.touched && !b.config.undo(fifo))return 74;
#if TB321FU_BT_FAST
    b.offMaster=fifo.get(0x48);b.offSecondary=fifo.get(0x4c);
    if(b.offMaster!=0x11 || b.offSecondary || fifo.get(tb_uart::loop))return 184;
#endif
#else
    b.result=b.config.run(fifo,b.tx);
#endif
#endif
    b.after=fifo.get(tb_uart::status);b.am=fifo.get(tb_uart::ms);b.as=fifo.get(tb_uart::ss);
    b.txs=fifo.get(tb_uart::txs);b.rxs=fifo.get(tb_uart::rxs);
    b.finish=root.se.isolated() && root.safe() && !b.after && !b.am && !b.as && !b.txs && !b.rxs;
    if(!b.finish)return 77;
    return b.result;
}
static void reportSE14(){
    auto &b=btFifoResult;
    auto &c=b.config;
#if TB321FU_BT>=6 && TB321FU_BT!=10
    reportLines();
    printf("[TB321FU-BT-SERIAL] param=%x result=%d seen=%u change=%u/%u bad=%u/%x restored=%u quiet=%u/%u status=%x irq=%x/%x fifo=%x/%x\n",
        b.param,b.result,c.seen,c.writes,c.undone,c.bad,c.actual,c.restored,b.handoff,b.finish,b.after,b.am,b.as,b.txs,b.rxs);
#else
    auto &t=b.tx;
    printf("[TB321FU-BT-SEQ] rx=%x tx=%x unexpected=%x last=%x lost=%x sample=%u hw=%x cmd=%x/%x irq=%x/%x fifo=%x/%x dma=%x\n",
        t.wrx,t.wtx,t.firstUnexpected,t.last,t.unowned,t.snapshot,t.before[0],t.before[1],t.before[2],
        t.before[3],t.before[4],t.before[5],t.before[6],t.before[7]);
    printf("[TB321FU-BT-LOOP] param=%x result=%d seen=%u change=%u/%u bad=%u/%x restored=%u quiet=%u/%u status=%x irq=%x/%x fifo=%x/%x\n",
        b.param,b.result,c.seen,c.writes,c.undone,c.bad,c.actual,c.restored,b.handoff,b.finish,b.after,b.am,b.as,b.txs,b.rxs);
#if TB321FU_BT==10
    printf("[TB321FU-BT-BURST] rc=%d step=%u bytes=%u/%u words=%u/%u tail=%u ticks=%u max=%u/%u batch=%u irq=%x/%x raw=%x bad=%u abort=%u discard=%u closed=%u tags=%x\n",
        t.result,t.step,t.sent,t.got,t.push,t.pop,t.tail,t.cycles,t.txPeak,t.rxPeak,t.worst,t.m,t.s,t.raw,t.badAt,t.abort,t.discard,t.closed,t.txTags);
#if TB321FU_BT_FAST
    printf("[TB321FU-BT-FAST] root=%u divider=%u baud=%u cfg=%x/%x isolated=%u restored=%x/%x ticks=%u\n",
           tb_bt_rate::clock,tb_bt_rate::divide,tb_bt_rate::baud,b.master,b.secondary,
           b.isolated,b.offMaster,b.offSecondary,b.ticks);
#endif
#else
    printf("[TB321FU-BT-ECHO] rc=%d step=%u sent=%u got=%u sample=%x hw=%x irq=%x/%x fifo=%x/%x polls=%u/%u abort=%u discard=%u closed=%u\n",
        t.result,t.step,t.sent,t.got,t.received,t.hw,t.m,t.s,t.depth,t.raw,t.polls,t.stale,t.abort,t.discard,t.closed);
#endif
#endif
}
#endif
