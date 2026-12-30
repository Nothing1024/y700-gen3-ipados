// SPDX-License-Identifier: BSD-2-Clause-Patent
// Powered UART tests. Keep pins in the bootloader state until the
// UART is idle and manual RFR blocks incoming data. Only mux words.
struct BtMux {
    BtFifo &fifo;
    OSSharedPtr<IOMemoryMap> map[4];
    volatile uint32_t *reg[4]{};
    explicit BtMux(BtFifo &f):fifo(f){}
    bool open(){
        using namespace tb_bt_lines;
        if(!fifo.safe() || !fifo.root.se.isolated())return false;
        for(unsigned i=0;i<lanes;++i){
            IODeviceMemory *m=IODeviceMemory::withRange(page[i],4096);
            if(!m)return false;
            map[i]=OSSharedPtr<IOMemoryMap>(m->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
            m->release();
            if(!map[i] || map[i]->getLength()!=4096 || map[i]->getPhysicalAddress()!=page[i])return false;
            reg[i]=reinterpret_cast<volatile uint32_t *>(map[i]->getVirtualAddress());
            if(!reg[i])return false;
        }
        return bound();
    }
    unsigned cfg(unsigned i)const{return i<4 && reg[i]?reg[i][0]:~0u;}
    unsigned io(unsigned i)const{return i<4 && reg[i]?reg[i][1]:~0u;}
    bool bound()const{return tb_bt_en::wirePower() && fifo.active();}
    bool held()const{
        return bound() && !fifo.get(0x40) && !fifo.get(0xe1c) && !fifo.get(0x22c) &&
               !fifo.get(0x25c) && !fifo.get(0x258) && tb_uart::latched(0x2ac,0x80000002,fifo.get(0x2ac)) &&
               fifo.get(0x48)==0x41 && fifo.get(0x4c)==0x41;
    }
    bool mux(unsigned i,unsigned before,unsigned value){
        using namespace tb_bt_lines;
        if(!permitted(i,value) || !bound() || before==value || cfg(i)!=before || !permitted(i,before))return false;
        if(value!=reset && (!held() || io(i)>1))return false;
        reg[i][0]=value;
        __asm__ volatile("dsb sy" ::: "memory");
        return cfg(i)==value;
    }
    void settle(){IODelay(250);}
};
tb_bt_lines::Lines btSignals{};
unsigned btLineCfg=0,btLineStatus=0,btLineIos=0,btLineIosAgain=0;
#if TB321FU_BT>=8
#include "Tb321fuBtLocalPort.inc"
#endif
static int checkLines(BtFifo &fifo){
    BtMux pins{fifo};
    if(!pins.open() || !pins.held())return 83;
    auto check=[&](){
        for(unsigned i=0;i<4;++i)btLineCfg|=pins.cfg(i)<<(4*i);
        btLineStatus=fifo.get(0x40);
        if(!pins.held() || !btSignals.match(pins,4))return 84;
        btLineIos=fifo.get(0x908);
        pins.settle();
        if(!pins.held() || !btSignals.match(pins,4))return 85;
        btLineIosAgain=fifo.get(0x908);
        if(btLineIos!=btLineIosAgain || btLineIos==~0u || (btLineIos&3)!=1)return 86;
#if TB321FU_BT>=8
        return readLocal(pins);
#else
        return 0;
#endif
    };
    return btSignals.run(pins,check);
}
static void reportLines(){
#if TB321FU_BT>=8
    reportLocal();
#endif
    const auto &p=btSignals;
    printf("[TB321FU-BT-LINES] set=%u undo=%u first=%x live=%x final=%x cfg=%x status=%x bad=%u/%x restored=%u ios=%x/%x\n",
           p.set,p.dropped,p.first,p.live,p.final,btLineCfg,btLineStatus,p.bad,p.actual,p.restored,btLineIos,btLineIosAgain);
}
