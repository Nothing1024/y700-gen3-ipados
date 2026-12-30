// SPDX-License-Identifier: BSD-2-Clause-Patent
// Map only single, enumerated pages. The collapse register and the clock
// votes share one GCC page. The reset controls live on two other pages.
#include "Tb321fuPcieDomains.h"
#if TB321FU_WCN_POWER>=6
#include "Tb321fuPcieClocks.h"
#if TB321FU_WCN_POWER>=7
#include "Tb321fuPcieCrm.h"
#if TB321FU_WCN_POWER>=8
#include "Tb321fuPciePhy.h"
#if TB321FU_WCN_POWER>=9
#include "Tb321fuPcieLink.h"
#if TB321FU_WCN_POWER>=10
#include "Tb321fuPcieBar.h"
#if TB321FU_WCN_POWER>=11
#include <IOKit/IOBufferMemoryDescriptor.h>
#include "Tb321fuPcieDma.h"
#if TB321FU_WCN_POWER>=12
#include "Tb321fuPcieSid.h"
#include "Tb321fuPcieCaps.h"
#if TB321FU_WCN_POWER>=13
#include "Tb321fuWcnBhi.h"
#if TB321FU_WCN_POWER>=15
#include "Tb321fuMhiReady.h"
#if TB321FU_WCN_POWER>=17
#include "Tb321fuMhiSetup.h"
#if TB321FU_WCN_POWER>=18
#include "Tb321fuMhiWake.h"
#if TB321FU_WCN_POWER>=19
#include "Tb321fuBhie.h"
#if TB321FU_WCN_POWER>=22
#include "Tb321fuMhiCommands.h"
#if TB321FU_WCN_POWER>=23
#include "Tb321fuMhiGreeting.h"
#if TB321FU_WLFW_BDF
#include "Tb321fuWlfwSamples.h"
#endif
#endif
#endif
#endif
#endif
#endif
extern "C" const unsigned char tb321fu_wcn_image[tb_wlan_vector::imageBytes];
#elif TB321FU_WCN_POWER>=14
extern "C" const unsigned char tb321fu_wcn_image[0x80000];
#endif
#endif
#endif
#endif
#endif
#include "Tb321fuPcieRoutes.h"
#endif
#endif
#endif
#endif
namespace tb_pcie {
struct Page {
    OSSharedPtr<IOMemoryMap> map;
    volatile uint32_t *regs=nullptr;
    bool open(uint64_t pa) {
        bool readonly=true;
        switch(pa) {
        case 0x152000:readonly=false;break;
        case 0x110000:break;
#if TB321FU_WCN_POWER>=8
        case 0x16b000:case 0x16c000:case 0x1c00000:case 0x1c01000:
        case 0x1c06000:case 0x1c07000:readonly=false;break;
#if TB321FU_WCN_POWER>=9
        case 0x60000000:case 0x60001000:case 0xf15f000:readonly=false;break;
#if TB321FU_WCN_POWER>=11
        case 0x15000000:case 0x15001000:case 0x150c5000:readonly=false;break;
#if TB321FU_WCN_POWER>=12
        case 0x1c02000:readonly=false;break;
#else
        case 0x1c02000:break;
#endif
#else
        case 0x15000000:case 0x15001000:break;
#endif
#if TB321FU_WCN_POWER>=10
        case 0x60100000:readonly=false;break;
#if TB321FU_WCN_POWER>=14
        case 0x60400000:readonly=false;break;
#else
        case 0x60400000:break;
#endif
#else
        case 0x60100000:break;
#endif
#else
        case 0x60000000:break;
#endif
#else
        case 0x16b000:case 0x16c000:break;
#endif
#if TB321FU_WCN_POWER>=6
        case 0x1ff1000:readonly=false;break;
        case 0x1d05000:break;
#if TB321FU_WCN_POWER<8
        case 0x1c00000:break;
#endif
#if TB321FU_WCN_POWER>=7
        case 0x1d01000:case 0x1d02000:case 0x1d07000:case 0x1d08000:readonly=false;break;
#else
        case 0x1d01000:case 0x1d02000:case 0x1d08000:break;
#endif
#else
        case 0x1ff1000:break;
#endif
        default:return false;
        }
        if(regs || map)return false;
        IODeviceMemory *m=IODeviceMemory::withRange(pa,4096);
        if(!m)return false;
        IOOptionBits flags=kIOMapAnywhere|kIOMapInhibitCache|(readonly?kIOMapReadOnly:0);
        map=OSSharedPtr<IOMemoryMap>(m->map(flags),OSNoRetain);
        m->release();
        if(!map || map->getPhysicalAddress()!=pa || map->getLength()!=4096)return false;
        regs=reinterpret_cast<volatile uint32_t *>(map->getVirtualAddress());
        return regs!=nullptr;
    }
    uint32_t get(unsigned offset) const {
        if(!regs || offset>4092 || (offset&3))return ~0u;
        return regs[offset/4];
    }
};
struct DomainBus {
    Page gcc{},pcie{},phyGcc{},noc{},tcsr{};
#if TB321FU_WCN_POWER>=7
    Page ctrl{},channel{},sm{},clock{},code{},parf{};
    Crm tx{};
    bool attempted=false;
#endif
    tb_wcn::PinPort *pins=nullptr;
    bool open(tb_wcn::PinPort &input) {
        pins=&input;
        return gcc.open(0x152000) && pcie.open(0x16b000) && phyGcc.open(0x16c000) &&
               noc.open(0x110000) && tcsr.open(0x1ff1000);
    }
    uint32_t core()const{return pcie.get(4);}
    uint32_t phy()const{return phyGcc.get(0);}
    uint32_t collapse()const{return gcc.get(0x14c);}
    bool safe()const {
        using namespace tb_wcn;
        return pins && pins->get(Pin::Perst,Kind::Config)==resetLow && !pins->get(Pin::Perst,Kind::Io) &&
                pins->get(Pin::Wlan,Kind::Config)==wlanOutput && pins->get(Pin::Wlan,Kind::Io)==3 &&
                pins->get(Pin::Status,Kind::Io)==1 && pins->get(Pin::WlanStatus,Kind::Io)==1 &&
                !pins->get(Pin::Bluetooth,Kind::Io) && !pcie.get(0) && !phyGcc.get(0x1c);
    }
    bool vote(uint32_t before,uint32_t value) const {
        if(before==~0u || (before^value)!=domainsMask || (value&domainsMask &&
           (value&domainsMask)!=domainsMask) || (!(value&domainsMask) &&
           (before!=offVotes || !safe())) || before!=collapse())return false;
        gcc.regs[0x14c/4]=value;
        __asm__ volatile("dsb sy" ::: "memory");
        return collapse()==value;
    }
    void delay()const{IODelay(10);}
    void clocks(unsigned stage)const {
        printf("[TB321FU-WCN-RATE] step=%u ref=%x gcc=%x/%x aux=%x/%x rch=%x/%x mux=%x\n",
               stage,tcsr.get(0x100),gcc.get(0),gcc.get(8),pcie.get(0x74),pcie.get(0x78),
               pcie.get(0x58),pcie.get(0x5c),pcie.get(0x70));
        printf("[TB321FU-WCN-FABRIC] step=%u noc=%x/%x/%x/%x clocks=%x/%x/%x/%x/%x/%x/%x\n",
               stage,noc.get(0x64),noc.get(0x74),noc.get(0x50),noc.get(0x58),
               pcie.get(0x54),pcie.get(0x20),pcie.get(0x2c),pcie.get(0x38),
               pcie.get(0x3c),pcie.get(0x1c),pcie.get(0x48));
    }
};
#if TB321FU_WCN_POWER>=6
#include "Tb321fuPcieClockPort.inc"
#endif
static int runDomains(tb_wcn::PinPort &pins) {
    DomainBus bus{};
    if(!bus.open(pins))return 40;
    bus.clocks(0);
    auto inside=[&]() {
        bus.clocks(1);
#if TB321FU_WCN_POWER>=6
        return runClocks(bus);
#else
        return 0;
#endif
    };
    Domains transaction{};
    int result=transaction.run(bus,inside);
    bus.clocks(2);
#if TB321FU_WCN_POWER>=7
    if(bus.attempted && transaction.restored && bus.core()==offCore &&
       bus.phy()==offPhy && bus.collapse()==offVotes && bus.safe()){
        result=finishCrm(bus,result);
    }
#endif
    printf("[TB321FU-WCN-GATE] result=%d on=%x off=%x core=%x phy=%x polls=%u/%u restored=%u probe=%d\n",
           result,transaction.on,transaction.off,transaction.core,transaction.phy,transaction.up,transaction.down,
           transaction.restored,transaction.probe);
    return result;
}
}
