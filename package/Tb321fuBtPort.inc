// SPDX-License-Identifier: BSD-2-Clause-Patent
// Cold UART tests without BT_EN, external pin changes, supplies or DMA.
// Only the internal loopback mode enables command and FIFO access.
#include "Tb321fuBtClock.h"
namespace {
struct BtClockPort {
    Page engine,bus,serial;
    OSSharedPtr<IOMemoryMap> map;
    volatile uint32_t *v=nullptr;
    bool open(){
        if(!engine.open(0x11e000) || !bus.open(0x123000))return false;
        IODeviceMemory *m=IODeviceMemory::withRange(0x152000,4096);
        if(!m)return false;
        map=OSSharedPtr<IOMemoryMap>(m->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        m->release();
        if(!map || map->getPhysicalAddress()!=0x152000 || map->getLength()!=4096)return false;
        v=reinterpret_cast<volatile uint32_t *>(map->getVirtualAddress());
        return v!=nullptr;
    }
    bool isolated()const{
        Snapshot now{};
        now.stage=now.read();
        if(now.stage!=1 || now.pin[8]!=1 || now.io[8] || now.gdscr!=0x22f801 ||
           now.phy!=0x222801 || now.collapse!=0x1f)return false;
#if TB321FU_BT>=6 && TB321FU_BT!=10
        if(!tb_bt_en::wirePower() || now.pin[0]!=1 || now.io[0] || now.pin[1]!=0x201 ||
           now.io[1]!=3 || now.pin[2]!=1 || now.io[2]!=1 || now.pin[3]!=1 || now.io[3]>1 ||
           !tb_bt_en::enabled(tb_bt_en::levels(now.pin+4,now.io+4)))return false;
#else
        for(unsigned i=0;i<4;++i)if(now.pin[i]!=1 || now.io[i])return false;
        for(unsigned i=0;i<4;++i)if(now.pin[4+i]!=1 || now.io[4+i]!=(1-(i&1)))return false;
#endif
        return true;
    }
    unsigned vote()const{return v[4];}
    unsigned branch()const{return engine.get(0x754);}
    unsigned cmd()const{return engine.get(0x760);}
    unsigned cfg()const{return engine.get(0x764);}
    bool shared()const{return !bus.get(0x28c) && !bus.get(0x290) && (vote()&15)==15;}
    bool select(bool on)const{
        constexpr unsigned mask=tb_bt::seVote;
        unsigned before=vote();
        if(before==~0u || bool(before&mask)==on || (on && (before!=tb_bt::coldVote || !isolated())))return false;
        unsigned next=before^mask;
        if(vote()!=before)return false;
        v[4]=next;
        __asm__ volatile("dsb sy" ::: "memory");
        return vote()==next;
    }
    void wait(){IODelay(10);}
};
}
#if TB321FU_BT>=4
#include "Tb321fuBtRatePort.inc"
#endif
namespace {
struct BtObservation {
    tb_wcn::StartGate gate{};
    tb_bt::Clock clock{};
    unsigned config[7]{},words[20]{},finalVote=~0u;
    int result=-1,first=0,later=0;
};
BtObservation btObs{};
void btClockSurvey(){
    auto &clk=btObs.clock;
    BtClockPort port{};
    if(!port.open())return;
    auto &data=btObs.words;
    auto sample=[&](){
        if(!clk.running(port) || !port.serial.open(0x898000))return 4;
        // Revision, sequencer state, source, FIFO sizes, IRQ and DMA
        // status. The RX FIFO data port must not be read here.
        constexpr unsigned fields[]={0x68,0x6c,0x40,0x48,0x4c,0x7c,0x258,0x800,0x804,0xe28,
                                     0xe2c,0x610,0x640,0x614,0x644,0xe1c,0xc3c,0xd3c,0xc40,0xd40};
        for(unsigned i=0;i<20;i++){
            if(!clk.running(port))return 5;
            data[i]=port.serial.get(fields[i]);
            if(data[i]==~0u)return 6;
        }
        if(data[2]&0x1001 || data[2]!=port.serial.get(0x40) ||
           data[0]!=port.serial.get(0x68) || !clk.running(port))return 7;
#if TB321FU_BT>=4
        return btTestRate(port);
#else
        return 0;
#endif
    };
    for(unsigned i=0;i<3;i++)btObs.config[i]=port.engine.get(0x768+4*i);
    btObs.config[3]=port.bus.get(0x294);btObs.config[4]=port.bus.get(0x2a4);
    btObs.config[5]=port.bus.get(0x28c);btObs.config[6]=port.bus.get(0x290);
    btObs.result=clk.run(port,sample);
    btObs.finalVote=port.vote();
}
void btClockReport(){
#if TB321FU_BT<6 || TB321FU_BT==10
    if(!btObs.first)return;
    const auto &boot=btObs.gate;
#else
    if(!btObs.clock.attempted)return;
#endif
    const auto &clk=btObs.clock;
    const auto &data=btObs.words;
    const auto &snapshot=btObs.config;
#if TB321FU_BT<6 || TB321FU_BT==10
    printf("[TB321FU-BT-START] t=20 result=%d reads=%llu/0\n",btObs.first,(unsigned long long)boot.first);
    if(btObs.later)printf("[TB321FU-BT-START] t=35 result=%d reads=%llu/%llu\n",btObs.later,
          (unsigned long long)boot.first,(unsigned long long)boot.second);
    if(!boot.when)return;
#endif
    printf("[TB321FU-BT-ROOT] mnd=%x/%x/%x core=%x/%x bus=%x/%x\n",
           snapshot[0],snapshot[1],snapshot[2],snapshot[3],snapshot[4],snapshot[5],snapshot[6]);
    printf("[TB321FU-BT-CLOCK] result=%d stage=%u votes=%x/%x on=%x/%x/%x off=%x checks=%u/%u restored=%u probe=%d\n",
       btObs.result,clk.stage,clk.prior,btObs.finalVote,clk.on,clk.cmd,clk.cfg,clk.off,clk.wake,clk.sleep,clk.restored,clk.probe);
    printf("[TB321FU-BT-UART] rev=%x/%x status=%x clk=%x/%x/%x dma=%x fifo=%x/%x params=%x/%x irq=%x/%x en=%x/%x/%x len=%x/%x errors=%x/%x\n",
       data[0],data[1],data[2],data[3],data[4],data[5],data[6],data[7],data[8],data[9],data[10],
       data[11],data[12],data[13],data[14],data[15],data[16],data[17],data[18],data[19]);
#if TB321FU_BT>=4
    btReportRate();
#endif
}
}

