// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed, read-only samples of the Kirby handoff. No endpoint registers,
// PMIC, serial-engine or PCI configuration accesses in this survey.
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSharedPtr.h>
#include <pexpert/pexpert.h>
#include <kern/thread.h>
#include "Tb321fuWcnState.h"
#include "Tb321fuWcnStart.h"
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=3
#include "Tb321fuBtPins.h"
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=4
#include "Tb321fuWcnPort.inc"
#if TB321FU_WCN_POWER>=5
#include "Tb321fuPciePort.inc"
#endif
extern "C" volatile uint64_t native_ufs_block_failures, native_ufs_block_reads;
#endif
extern "C" int tb321fu_wcn_query(void);
namespace {
struct Page {
    OSSharedPtr<IOMemoryMap> map;
    const volatile uint32_t *base=nullptr;
    bool open(uint64_t pa) {
        switch(pa) {
            case 0xf110000:case 0xf111000:case 0xf112000:case 0xf113000:
            case 0xf118000:case 0xf119000:case 0xf11a000:case 0xf11b000:
            case 0xf15e000:case 0xf15f000:case 0xf160000:
#if defined(TB321FU_BT) || (defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=6)
            case 0x898000:break;
#endif
            case 0x16c000:case 0x16b000:case 0x152000:case 0x11e000:case 0x123000:break;
            default:return false;
        }
        IODeviceMemory *m=IODeviceMemory::withRange(pa,4096);
        if(!m)return false;
        map=OSSharedPtr<IOMemoryMap>(m->map(kIOMapReadOnly|kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        m->release();
        if(!map || map->getLength()!=4096 || map->getPhysicalAddress()!=pa)return false;
        base=reinterpret_cast<const volatile uint32_t *>(map->getVirtualAddress());
        return base!=nullptr;
    }
    uint32_t get(unsigned off) const {return base[off/4];}
};
constexpr unsigned pins[]={16,17,18,19,24,25,26,27,94,95,96};
struct Snapshot {
    int stage;
    uint32_t pin[11],io[11],vote[3],gdscr,reset,aux,pipe,slave,master,ahb,bridge,rate;
    uint32_t clk,cmd,source,ma,sa,collapse,phy,phyReset;
    int read() {
        for(unsigned i=0;i<11;++i) {
            Page page;
            if(!page.open(0xf100000+4096*pins[i]))return -1;
            pin[i]=page.get(0); io[i]=page.get(4);
        }
        Page votes,pcie,branch,bus,pciePhy;
        if(!pciePhy.open(0x16c000))return -3;
        if(!votes.open(0x152000)||!pcie.open(0x16b000)||!branch.open(0x11e000)||!bus.open(0x123000))return -2;
        // gcc-pineapple.ko: GCC PCIe0 clocks and wrap2 S6 (DT clock 0x85).
        vote[0]=votes.get(0);vote[1]=votes.get(8);vote[2]=votes.get(16);
        phy=pciePhy.get(0);phyReset=pciePhy.get(0x1c);collapse=votes.get(0x14c);
        reset=pcie.get(0);gdscr=pcie.get(4);aux=pcie.get(0x3c);pipe=pcie.get(0x48);
        slave=pcie.get(0x20);master=pcie.get(0x2c);ahb=pcie.get(0x38);
        bridge=pcie.get(0x1c);rate=pcie.get(0x54);
        ma=bus.get(0x28c);sa=bus.get(0x290);
        clk=branch.get(0x754);cmd=branch.get(0x760);source=branch.get(0x764);
        return 1;
    }
    bool controllerOff(bool enabled) const {
        if(stage!=1 || reset || gdscr!=0x22f801 || phy!=0x222801 || phyReset ||
           clk!=0x80004000 || aux!=0x80000000 || pipe!=0x80000000 ||
           collapse!=0x1f || master!=0x80200000 || slave!=0x80000000 ||
           ahb!=0x80000000 || bridge!=0x80000000 || rate ||
           !tb_wcn::sideband(enabled,pin[9],io[9],pin[10],io[10]))return false;
        return true;
    }
    bool idle() const {
        if(!controllerOff(false) || pin[8]!=1 || io[8])return false;
        for(unsigned i=0;i<4;++i)if(pin[i]!=1 || io[i])return false;
        return true;
    }
    void report(unsigned t) const {
        printf("[TB321FU-WCN-DOMAINS] t=%u collapse=%x phy=%x reset=%x\n",t,collapse,phy,phyReset);
        printf("[TB321FU-WCN] t=%u stage=%d en=%x/%x,%x/%x sw=%x/%x,%x/%x pci=%x/%x,%x/%x,%x/%x uart=%x/%x,%x/%x,%x/%x,%x/%x\n",
               t,stage,pin[0],io[0],pin[1],io[1],pin[2],io[2],pin[3],io[3],
               pin[8],io[8],pin[9],io[9],pin[10],io[10],pin[4],io[4],pin[5],io[5],
               pin[6],io[6],pin[7],io[7]);
        printf("[TB321FU-WCN-GCC] t=%u reset=%x gdsc=%x aux=%x pipe=%x slave=%x master=%x ahb=%x bridge=%x rate=%x votes=%x/%x/%x se14=%x/%x/%x bus=%x/%x\n",
               t,reset,gdscr,aux,pipe,slave,master,ahb,bridge,rate,vote[0],vote[1],vote[2],clk,cmd,source,ma,sa);
    }
};
Snapshot snapshots[2];
int queryResult=0;
#if (defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=4) || defined(TB321FU_BT_POWER)
tb_wcn::StartGate wcnStartCheck{};
#endif
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=3
bool serialReleased(const Snapshot &s,unsigned phase){
    const unsigned v=tb_bt_en::levels(s.pin+4,s.io+4);
    bool quiet=s.idle() && s.cmd==0x80000000 && s.source==0x100000 && tb_bt_en::quiet(v);
    printf("[TB321FU-WCN-BTIDLE] phase=%u levels=%x idle=%u\n",phase,v,quiet);
    return quiet;
}
#endif
void worker(void *,wait_result_t) {
    int answer=tb321fu_wcn_query();
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=3
    Snapshot after{};after.stage=after.read();
    if(!serialReleased(after,3) && !answer)answer=59;
#endif
    __atomic_store_n(&queryResult,answer? -answer:1,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}
}
#if defined(TB321FU_BT)
#if defined(TB321FU_WCN_POWER) || defined(TB321FU_LPASS)
#error "SE14 experiment requires the isolated kernel"
#endif
extern "C" volatile uint64_t native_ufs_block_failures, native_ufs_block_reads;
#include "Tb321fuBtPort.inc"
#endif
#if defined(TB321FU_BT_POWER)
#if TB321FU_WCN_POWER!=3 || defined(TB321FU_BT) || defined(TB321FU_LPASS) || (TB321FU_BT_POWER!=2 && TB321FU_BT_POWER!=3 && TB321FU_BT_POWER!=6 && TB321FU_BT_POWER!=7 && TB321FU_BT_POWER!=8 && TB321FU_BT_POWER!=9 && TB321FU_BT_POWER!=11)
#error "Dedicated BT supply trial required"
#endif
#if TB321FU_BT_POWER>=3
#include "Tb321fuBtPinPort.inc"
#if TB321FU_BT_PASSIVE
#include <libkern/c++/OSSymbol.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSIterator.h>
#include "Tb321fuBtPassiveBoard.inc"
#endif
#endif
extern "C" volatile uint64_t native_ufs_block_failures, native_ufs_block_reads;
#endif
#if defined(TB321FU_WCN_POWER)
extern "C" int tb321fu_wcn_hold(void);
extern "C" int tb321fu_wcn_hold(void) {
#if TB321FU_WCN_POWER==3
#if defined(TB321FU_BT_POWER)
    Snapshot before={};before.stage=before.read();
    if(!before.idle() || native_ufs_block_failures || native_ufs_block_reads<40000)return 30;
#if TB321FU_BT_POWER>=3
    if(!serialReleased(before,0))return 32;
#endif
    IOSleep(60);
    Snapshot during={};during.stage=during.read();
    printf("[TB321FU-BT-POWER] pins=%x/%x,%x/%x sw=%x/%x,%x/%x idle=%u\n",
           during.pin[0],during.io[0],during.pin[1],during.io[1],during.pin[2],during.io[2],
           during.pin[3],during.io[3],during.idle());
    if(!during.idle())return 31;
#if TB321FU_BT_POWER>=3
    if(!serialReleased(during,1))return 33;
    int checked=tb_bt_en::enableTest();
    Snapshot after{};after.stage=after.read();
    if(!serialReleased(after,2) && !checked)checked=34;
    if(checked)return checked;
#endif
#else
    IOSleep(60);
#endif
#elif TB321FU_WCN_POWER>=4
    Snapshot pre={};
    pre.stage=pre.read();
    if(!pre.idle() || native_ufs_block_failures || native_ufs_block_reads<40000)return 30;
    tb_wcn::PinPort port{};
    if(!port.open())return 34;
    auto visit=[&]() {
        Snapshot during={};
        during.stage=during.read();
        printf("[TB321FU-WCN-ACTIVE] rc=%d clkreq=%x/%x wake=%x/%x core=%x phy=%x vote=%x reset=%x/%x se14=%x\n",
               during.stage,during.pin[9],during.io[9],during.pin[10],during.io[10],during.gdscr,
               during.phy,during.collapse,during.reset,during.phyReset,during.clk);
        printf("[TB321FU-WCN-CLK] aux=%x pipe=%x slave=%x master=%x ahb=%x bridge=%x rate=%x\n",
               during.aux,during.pipe,during.slave,during.master,during.ahb,during.bridge,during.rate);
        if(!during.controllerOff(true) || during.pin[1]!=1 || during.io[1] ||
           during.pin[2]!=1 || during.pin[3]!=1 || during.io[2]!=1 || during.io[3]!=1)return 35;
#if TB321FU_WCN_POWER>=5
        return tb_pcie::runDomains(port);
#else
        return 0;
#endif
    };
    tb_wcn::Pins transaction{};
    int ret=transaction.run(port,visit);
    printf("[TB321FU-WCN-EN] result=%d stage=%u seen=%u en=%x bt=%x sw=%x/%x perst=%x restored=%u probe=%d\n",
           ret,transaction.stage,transaction.seen,transaction.en,transaction.bt,transaction.sw,transaction.wl,transaction.reset,transaction.restored,transaction.probe);
    if(ret)return ret;
#endif
    Snapshot check={};
    check.stage=check.read();
    if(!check.idle())return 24;
    return 0;
}
#endif
// SE14 at 115200 requires at least 23.6 s of wire time. Sample
// the idle state only after the 48 s transport limit plus shutdown.
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER==11
static constexpr unsigned lastWirelessSample=100;
#elif TB321FU_WLFW_LATE
// Retain the original 20 second shutdown interval after the latest
// eligible start. A second check can never repeat an attempted start.
static constexpr unsigned lastWirelessSample=55;
static_assert(lastWirelessSample-35==40-20,"unchanged shutdown margin");
#else
static constexpr unsigned lastWirelessSample=40;
#endif
extern "C" void tb321fu_wcn_sample(unsigned seconds,unsigned elapsed) {
#if TB321FU_WLFW_LATE
    if(seconds!=95 || (elapsed==lastWirelessSample &&
       __atomic_load_n(&queryResult,__ATOMIC_ACQUIRE)==-12))return;
#endif
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER==11
    if(seconds!=120)return;
#endif
    unsigned mode=0;
    if(!PE_parse_boot_argn("tb-wcn",&mode,sizeof mode)||(mode<1 || mode>24)||seconds<60||seconds>120||
       (elapsed!=20 && elapsed!=35 && elapsed!=lastWirelessSample))return;
    auto &s=snapshots[elapsed==lastWirelessSample?1:0];
    if(elapsed!=35)s.stage=s.read();
#if TB321FU_BT_PASSIVE
    if(elapsed==lastWirelessSample)btPassiveSample(seconds,elapsed,s);
#endif
    if(elapsed==lastWirelessSample || seconds<70)return;
#if defined(TB321FU_BT)
    unsigned btMode=0;
    auto &btGate=btObs.gate;
    if(mode!=1 || !PE_parse_boot_argn("tb-bt",&btMode,sizeof btMode) || btMode!=TB321FU_BT ||
       seconds<90 || (elapsed==35 && !btGate.waiting))return;
    Snapshot btRetry{};
    if(elapsed==35)btRetry.stage=btRetry.read();
    int attempt=btGate.check(elapsed,native_ufs_block_reads,native_ufs_block_failures,
                             s.idle() && (elapsed!=35 || btRetry.idle()));
    if(elapsed==20)btObs.first=attempt;else btObs.later=attempt;
    if(attempt==1)btClockSurvey();
    return;
#endif
#if defined(TB321FU_WCN_POWER)
    if(mode!=TB321FU_WCN_POWER || seconds<90)return;
#if TB321FU_WCN_POWER==24
    if(seconds<95)return;
#if TB321FU_WLFW_WAIT==10 && !TB321FU_WLFW_LATE
    // Leave time to stop and restore before the second idle sample at t=40.
    // The longer wait is never eligible for a delayed start at t=35.
    if(elapsed!=20 || seconds!=95)return;
#endif
#endif
#if defined(TB321FU_BT_POWER)
    unsigned btRails=0;
    if(!PE_parse_boot_argn("tb-bt",&btRails,sizeof btRails) || btRails!=TB321FU_BT_POWER)return;
#endif
#if TB321FU_WCN_POWER>=4 || defined(TB321FU_BT_POWER)
    if(elapsed==35 && !wcnStartCheck.waiting)return;
    Snapshot retry{};
    if(elapsed==35)retry.stage=retry.read();
    bool idle=s.idle() && (elapsed!=35 || retry.idle());
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=3
    idle=idle && tb_bt_en::levels(s.pin+4,s.io+4)==5 &&
          (elapsed!=35 || tb_bt_en::levels(retry.pin+4,retry.io+4)==5);
#endif
    auto decision=wcnStartCheck.check(elapsed,native_ufs_block_reads,native_ufs_block_failures,idle);
    if(decision!=1){queryResult=decision;return;}
#else
    if(elapsed==35)return;
#endif
#else
    if(elapsed==35 || mode!=2)return;
#endif
    queryResult=-11;
    if(!s.idle())return;
    thread_t thread=nullptr;
    queryResult=-12;
    if(kernel_thread_start(worker,nullptr,&thread)==KERN_SUCCESS)thread_deallocate(thread);
    else queryResult=-13;
}
extern "C" void tb321fu_wcn_report(void) {
#if defined(TB321FU_BT)
    btClockReport();
#endif
    const int result=__atomic_load_n(&queryResult,__ATOMIC_ACQUIRE);
#if (defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=4) || defined(TB321FU_BT_POWER)
#if TB321FU_WLFW_LATE
#if TB321FU_WLFW_WORK20==25 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,474,475,476,477,478,507 bytes=102400\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==24 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,474,475,476,477,507 bytes=98304\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==23 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,474,475,476,507 bytes=94208\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==22 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,474,475,507 bytes=90112\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==21 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,474,507 bytes=86016\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==20 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,473,507 bytes=81920\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==19 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,472,507 bytes=77824\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==18 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,471,507 bytes=73728\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==17 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,470,507 bytes=69632\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==16 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,46f,507 bytes=65536\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==15 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,46e,507 bytes=61440\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==14 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,40f,411,412,413,414,415,507 bytes=57344\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==13 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,411,412,413,414,415,507 bytes=53248\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==12 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3ce,3cf,3d1,408,40c,40e,412,413,414,415,507 bytes=49152\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3ce,3cf bytes=12288 baseline=original\n");
#elif TB321FU_WLFW_WORK20==11 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cd,3cf,3d1,408,40c,40e,412,413,414,415,507 bytes=45056\n");
    printf("[TB321FU-WCN-INIT20] slots=3cd,3cf bytes=8192 baseline=original\n");
#elif TB321FU_WLFW_WORK20==10 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cf,3d1,408,40c,40e,412,413,414,415,507 bytes=40960\n");
    printf("[TB321FU-WCN-INIT20] slot=3cf bytes=4096 baseline=original\n");
#elif TB321FU_WLFW_WORK20==9 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cf,3d1,408,40e,412,413,414,415,507 bytes=36864\n");
    printf("[TB321FU-WCN-INIT20] slot=3cf bytes=4096 baseline=original\n");
#elif TB321FU_WLFW_WORK20==8 && TB321FU_WLFW_INIT20
    printf("[TB321FU-WCN-PAGES] slots=3cf,408,40e,412,413,414,415,507 bytes=32768\n");
    printf("[TB321FU-WCN-INIT20] slot=3cf bytes=4096 baseline=original\n");
#elif TB321FU_WLFW_WORK20==7
    printf("[TB321FU-WCN-PAGES] slots=408,40e,412,413,414,415,507 bytes=28672\n");
#elif TB321FU_WLFW_WORK20==6
    printf("[TB321FU-WCN-PAGES] slots=408,40e,412,414,415,507 bytes=24576\n");
#elif TB321FU_WLFW_WORK20==5
    printf("[TB321FU-WCN-PAGES] slots=408,40e,412,415,507 bytes=20480\n");
#elif TB321FU_WLFW_WORK20==4
    printf("[TB321FU-WCN-PAGES] slots=40e,412,415,507 bytes=16384\n");
#elif TB321FU_WLFW_SLOT507
    printf("[TB321FU-WCN-PAGES] slots=40e,415,507 bytes=12288\n");
#endif
    printf("[TB321FU-WCN-CHECKS] start=20/35 idle=55 minimum=40000\n");
#endif
    if(wcnStartCheck.first)printf("[TB321FU-WCN-START] reads=%llu/%llu t=%u\n",
        (unsigned long long)wcnStartCheck.first,(unsigned long long)wcnStartCheck.second,wcnStartCheck.when);
#endif
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER>=6
    if(result)btClockReport();
#if TB321FU_BT_PASSIVE
    if(result==1)btPassiveReport();
#endif
#endif
    if(result)printf("[TB321FU-WCN-QUERY] result=%d\n",result);
    for(unsigned n=0;n<2;++n)if(snapshots[n].stage)snapshots[n].report(n?lastWirelessSample:20);
}
