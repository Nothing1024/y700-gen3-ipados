// SPDX-License-Identifier: BSD-2-Clause-Patent
// Observe the manual RFR readback with all UART pins disconnected.
// No FIFO/command writes and no pin mux access.
struct BtFlow {
    static constexpr unsigned reg=0x2ac,enable=0x80000000;
    unsigned first=0,writes=0,live[3]{},settled[3]{},final=~0u;
    bool restored=false;
    int result=-1;
    bool valid(BtFifo &p){
        return p.safe() && tb_bt_en::wirePower() && p.root.se.isolated() &&
            p.get(tb_uart::loop)==0 && p.get(0xe1c)==15 && !p.get(0x25c) &&
            p.get(0x48)==0x11 && !p.get(0x4c);
    }
    bool put(BtFifo &p,unsigned value){
        if(!valid(p))return false;
        const unsigned prior=p.get(reg);
        if(!value){
            if(!writes || (prior!=enable && prior!=(enable|1) && prior!=(enable|2)))return false;
        }else{
            if(writes>=3 || value!=(enable|(writes==1?1u:2u)) ||
               prior!=(writes?settled[writes-1]:0))return false;
            ++writes;
        }
        p.base[reg/4]=value;
        __asm__ volatile("dsb sy" ::: "memory");
        return true;
    }
    int start(BtFifo &p){
        if(writes || !valid(p) || (first=p.get(reg)))return 87;
        for(unsigned i=0;i<3;++i){
            unsigned v=enable|(i==1?1u:2u);
            if(!put(p,v))return 88;
            live[i]=p.get(reg);
            IODelay(250);
            if(!valid(p))return 89;
            settled[i]=p.get(reg);
            if((live[i]!=enable && live[i]!=v) || (settled[i]!=enable && settled[i]!=v))return 90;
        }
        return 0;
    }
    int run(BtFifo &p){
        result=start(p);
        if(writes){
            bool ok=put(p,0);
            IODelay(250);
            final=p.get(reg);
            restored=ok && !final && valid(p);
            if(!restored)return 91;
        }
        return result;
    }
};
BtFlow btFlow{};
static int loopSE14(BtSource &root){
    BtFifo fifo{root};
    if(!fifo.open() || btUnknown || btDifferences)return 75;
    return btFlow.run(fifo);
}
static void reportSE14(){
    const auto &b=btFlow;
    printf("[TB321FU-BT-FLOW] rc=%d first=%x writes=%u live=%x/%x/%x settled=%x/%x/%x final=%x restored=%u\n",
           b.result,b.first,b.writes,b.live[0],b.live[1],b.live[2],b.settled[0],b.settled[1],b.settled[2],b.final,b.restored);
}
