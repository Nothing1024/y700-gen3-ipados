// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuBtPins.h"
namespace tb_bt_en {
struct Bus {
    OSSharedPtr<IOMemoryMap> map;
    volatile uint32_t *reg=nullptr;
    Page wlPage,swPage,ctrlPage;
    bool open(){
        if(reg || !wlPage.open(0xf110000) || !swPage.open(0xf112000) || !ctrlPage.open(0xf113000))return false;
        IODeviceMemory *m=IODeviceMemory::withRange(base,4096);
        if(!m)return false;
        map=OSSharedPtr<IOMemoryMap>(m->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        m->release();
        if(!map || map->getLength()!=4096 || map->getPhysicalAddress()!=base)return false;
        reg=reinterpret_cast<volatile uint32_t *>(map->getVirtualAddress());
        return reg!=nullptr;
    }
    unsigned cfg()const{return reg[0];}
    unsigned io()const{return reg[1];}
    unsigned sw()const{return swPage.get(4);}
    unsigned wl()const{return ctrlPage.get(4);}
    unsigned wlan()const{return wlPage.get(4);}
    bool observers()const{
        return reg && wlPage.get(0)==input && !wlan() && swPage.get(0)==input && ctrlPage.get(0)==input;
    }
    bool put(unsigned off,unsigned v){
        if(!reg || !permitted(off,v))return false;
        if(off==4){
            if(cfg()!=output || (v && (!observers() || sw() || wl() || io())))return false;
        }else{
            if(v==output && (cfg()!=input || io() || !observers() || sw() || wl()))return false;
            if(v==input && (cfg()!=output || (io()&2)))return false;
        }
        reg[off/4]=v;
        __asm__ volatile("dsb sy" ::: "memory");
        return off?(io()&2u)==v:cfg()==v;
    }
    void sleep(unsigned ms)const{IOSleep(ms);}
};
#if TB321FU_BT_POWER>=6
// The power worker is single use. The gates stay valid only while
// the one synchronous UART visit is inside the BT_EN hold interval.
static Bus *wireBus=nullptr;
static bool wirePower(){
    return wireBus && Switch{}.active(*wireBus);
}
}
#define TB321FU_BT TB321FU_BT_POWER
#include "Tb321fuBtPort.inc"
#undef TB321FU_BT
namespace tb_bt_en {
#endif
__attribute__((noinline)) static int enableTest(){
    Bus p{};
    if(!p.open())return 50;
    Switch tx{};
    auto visit=[&](){
        Snapshot on{};
        on.stage=on.read();
        unsigned lines=0;
        for(unsigned k=0;k<4;++k)lines|=on.io[4+k]<<(k*4);
        IOSleep(10);
        Snapshot verify{};verify.stage=verify.read();
        bool same=verify.stage==1 && verify.controllerOff(false) && tx.active(p);
        for(unsigned k=0;k<11;++k)if(on.pin[k]!=verify.pin[k] || on.io[k]!=verify.io[k])same=false;
        printf("[TB321FU-WCN-BTLINE] stage=%d mux=%x/%x/%x/%x data=%x/%x/%x/%x lines=%x stable=%u clk=%x/%x/%x\n",
               on.stage,on.pin[4],on.pin[5],on.pin[6],on.pin[7],on.io[4],on.io[5],on.io[6],on.io[7],
               lines,same,on.clk,on.cmd,on.source);
        if(!same)return 58;
        if(!on.controllerOff(false) || on.io[0] || on.pin[0]!=1 || on.io[1]!=3 || on.pin[1]!=output ||
           on.pin[8]!=1 || on.io[8] || on.clk!=0x80004000 || !tx.active(p))return 56;
        if(!enabled(levels(on.pin+4,on.io+4)))return 57;
#if TB321FU_BT_POWER>=6
        wireBus=&p;
        btClockSurvey();
        wireBus=nullptr;
        return btObs.result;
#else
        return 0;
#endif
    };
    int result=tx.run(p,visit);
    printf("[TB321FU-BT-EN] result=%d step=%u en=%x wlan=%x sw=%x/%x polls=%u restored=%u probe=%d\n",
           result,tx.step,tx.en,tx.wlan,tx.sw,tx.wl,tx.polls,tx.restored,tx.probe);
    return result;
}
}
