// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mode 4 changes only the SE14 source and restores it. Mode 5 adds
// internal loopback while the port is isolated from the external pins.
#include "Tb321fuBtRate.h"
#if TB321FU_BT>=5
#include "Tb321fuBtConfig.h"
#if TB321FU_BT==10
#include "Tb321fuBtBurst.h"
#endif
#if TB321FU_BT>=6 && TB321FU_BT!=10
#include "Tb321fuBtLines.h"
#if TB321FU_BT>=8
#include "Tb321fuBtLocal.h"
#if TB321FU_BT_INFO || TB321FU_BT_POST
#include "Tb321fuBtInfo.h"
#endif
#if TB321FU_BT==11
#include "Tb321fuBtDownload.h"
#endif
#endif
#endif
#endif
namespace {
struct BtSource {
    BtClockPort &se;
    OSSharedPtr<IOMemoryMap> hold;
    volatile uint32_t *clk=nullptr;
    explicit BtSource(BtClockPort &owner):se(owner){}
    bool open(){
        constexpr uint64_t addr=tb_bt::baseClock&~4095ull;
        if(clk || !se.isolated())return false;
        IODeviceMemory *m=IODeviceMemory::withRange(addr,4096);
        if(!m)return false;
        hold=OSSharedPtr<IOMemoryMap>(m->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        m->release();
        if(!hold || hold->getPhysicalAddress()!=addr || hold->getLength()!=4096)return false;
        clk=reinterpret_cast<volatile uint32_t *>(hold->getVirtualAddress());
        return clk!=nullptr;
    }
    unsigned get(unsigned off)const{
        return !clk || off<0x760 || off>0x770 || (off&3)?~0u:clk[off/4];
    }
    bool safe()const{
        if(!clk || !se.shared() || se.vote()!=(tb_bt::coldVote|tb_bt::seVote) ||
           se.branch()!=0x4000 || (get(0x760)&~(tb_bt_rate::pendingMask|1u)))return false;
        return se.serial.get(0x68)==0x206 && se.serial.get(0x6c)==0x206 &&
            !se.serial.get(0x40) && !se.serial.get(0x258) &&
            !se.serial.get(0x800) && !se.serial.get(0x804) &&
            !se.serial.get(0x610) && !se.serial.get(0x640) && !se.serial.get(0xc3c) &&
            !se.serial.get(0xd3c) && !se.serial.get(0xc40) && !se.serial.get(0xd40);
    }
    bool put(unsigned off,unsigned before,unsigned val)const{
        if(!tb_bt_rate::permitted(off,val) || !safe() || (get(0x760)&1) || get(off)!=before)return false;
        clk[off/4]=val;
        __asm__ volatile("dsb sy" ::: "memory");
        return off==0x760 || get(off)==val;
    }
    void wait()const{IODelay(10);}
};
tb_bt_rate::Rate btSourceTest{};
unsigned btRateFinal[5]{};
constexpr unsigned btConfigOffsets[]={
    0x24,0x28,0x22c,0x240,0x254,0x2ac,0xe18,
    0x25c,0x260,0x264,0x268,0x26c,0x270,0x2a4,0x80c,
    0x280,0x284,0x288,0x28c,0x294,0x2a8,0x810,0x814
};
unsigned btConfig[23]{},btDifferences=0,btUnknown=0;
static_assert(sizeof(btConfigOffsets)==sizeof(btConfig),"UART survey");
static void snapshotBt(BtClockPort &port,bool first){
    for(unsigned i=0;i<23;++i){
        auto value=port.serial.get(btConfigOffsets[i]);
        if(first)btConfig[i]=value;
        if(value==~0u)btUnknown|=1u<<i;
        if(btConfig[i]!=value)btDifferences|=1u<<i;
    }
}
#if TB321FU_BT>=5
#include "Tb321fuBtLoopPort.inc"
#endif
static int btTestRate(BtClockPort &port){
    BtSource root{port};
    if(!root.open())return 41;
    auto visit=[&](){
        IODelay(250);
        if(!root.safe() || !port.isolated() || !btSourceTest.verify(root,true))return 44;
#if TB321FU_BT>=5
        return loopSE14(root);
#else
        return 0;
#endif
    };
    snapshotBt(port,true);
    int rc=btSourceTest.run(root,visit);
    snapshotBt(port,false);
    for(unsigned i=0;i<5;++i)btRateFinal[i]=root.get(0x760+4*i);
    return rc;
}
static void btReportRate(){
#if TB321FU_BT>=5
    reportSE14();
#endif
    const auto &a=btConfig;
    printf("[TB321FU-BT-SE] out=%x cgc=%x loop=%x pins=%x gran=%x rfr=%x gsi=%x unknown=%x changed=%x\n",
           a[0],a[1],a[2],a[3],a[4],a[5],a[6],btUnknown,btDifferences);
    printf("[TB321FU-BT-FIFO] tx=%x/%x/%x/%x/%x/%x/%x/%x rx=%x/%x/%x/%x/%x/%x/%x/%x\n",
           a[7],a[8],a[9],a[10],a[11],a[12],a[13],a[14],a[15],a[16],a[17],a[18],a[19],a[20],a[21],a[22]);
    auto &r=btSourceTest;
    printf("[TB321FU-BT-PENDING] set=%x/%x/%x/%x undo=%x/%x/%x/%x\n",
        r.staged[0][0],r.staged[0][1],r.staged[0][2],r.staged[0][3],
        r.staged[1][0],r.staged[1][1],r.staged[1][2],r.staged[1][3]);
    printf("[TB321FU-BT-RATE] applied=%u undo=%u updates=%u polls=%u/%u bad=%u live=%x/%x/%x/%x final=%x/%x/%x/%x/%x restored=%u probe=%d\n",
           r.applied,r.undo,r.updates,r.polls[0],r.polls[1],r.bad,r.got[0],r.got[1],r.got[2],r.got[3],
           btRateFinal[0],btRateFinal[1],btRateFinal[2],btRateFinal[3],btRateFinal[4],r.restored,r.probe);
}
}
