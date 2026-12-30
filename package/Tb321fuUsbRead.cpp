// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed USB30 observation and optional device-only driver, no host role.
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSharedPtr.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include "Tb321fuProfile.h"
#if defined(TB321FU_DESKTOP_USB)
#include "Tb321fuUsbOnline.h"
static TbUsbOnline online;
extern "C" unsigned tb321fu_usb_power_round(void);
#endif
#if defined(TB321FU_USB)
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include "Tb321fuDisplayDomains.h"
extern "C" int tb321fu_usb_mapper_start(unsigned);
extern "C" void tb321fu_usb_mapper_report(void);
extern "C" void tb321fu_usb_mapper_finish(void);
extern "C" kern_return_t OSKextLoadKextWithIdentifier(const char *);
#endif
namespace {
struct UsbPage {
    OSSharedPtr<IOMemoryMap> map;
    const volatile uint32_t *base = nullptr;
    bool open(uint64_t pa) {
        if (pa!=0x00139000 && pa!=0x0a60c000
#if defined(TB321FU_USB)
            && pa!=0x15000000 && pa!=0x15001000 && pa!=0x15084000
#endif
        )return false;
        IODeviceMemory *memory=IODeviceMemory::withRange(pa,4096);
        if (!memory) return false;
        map=OSSharedPtr<IOMemoryMap>(memory->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapInhibitCache),OSNoRetain);
        memory->release();
        if (!map || map->getLength()!=4096 || map->getPhysicalAddress()!=pa) return false;
        base=reinterpret_cast<const volatile uint32_t *>(map->getVirtualAddress());
        return base != nullptr;
    }
    uint32_t get(unsigned offset) const {return base[offset/4];}
    uint32_t read(unsigned offset) const {return get(offset);}
};
struct UsbSample {
    uint32_t reset, domain, master, sleep, utmi;
    uint32_t id, param0, param3, control, status, deviceCtrl, deviceStat;
};
int usbStage;
UsbSample stats;
bool running(uint32_t branch) {return (branch&0x80000001u)==1u;}
int capture(UsbSample &s) {
    UsbPage gcc, usb;
    if (!gcc.open(0x00139000)) return -1;
    s.reset=gcc.read(0); s.domain=gcc.read(4); s.master=gcc.read(0x18);
    s.sleep=gcc.read(0x24); s.utmi=gcc.read(0x28);
    // A powered-off controller must never be examined. Do not toggle clocks,
    // assert a reset or touch shared PHY, role, SMMU or DMA state.
    if ((s.reset&1u) || s.domain==~0u || !(s.domain>>31)) return -2;
    if (!running(s.master) || !running(s.utmi) || !running(s.sleep)) return -3;
    if (!usb.open(0x0a60c000)) return -4;
    s.id=usb.read(0x120);
    if ((s.id>>16)!=0x3331u && (s.id>>16)!=0x3332u && (s.id>>16)!=0x5533u) return -5;
    s.param0=usb.read(0x140); s.param3=usb.read(0x14c);
    s.control=usb.read(0x110); s.status=usb.read(0x118);
    if ((s.param0&7u)==2u || (s.param0&7u)==0u) {
        s.deviceCtrl=usb.read(0x704); s.deviceStat=usb.read(0x70c);
    }
    return 1;
}
#if defined(TB321FU_USB)
#include "Tb321fuUsbStack.inc"
static unsigned usbMode;
#endif
void usbWorker(void *, wait_result_t) {
    const int rc=capture(stats);
#if defined(TB321FU_USB)
    if(rc==1 && usbMode>1) {
        usbStack.state=usbStack.inspect(usbMode,stats);
        if(usbStack.state==2 && usbMode>=3)(void)tb321fu_usb_mapper_start(usbMode);
    }
#endif
    __atomic_store_n(&usbStage,rc,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}
} // namespace
extern "C" void tb321fu_usb_sample(unsigned seconds) {
    unsigned mode=0;
    PE_parse_boot_argn("tb-usb", &mode, sizeof(mode));
#if defined(TB321FU_USB)
#if defined(TB321FU_DESKTOP_USB)
    if(mode || !tb321fu_desktop() || !tb321fu_desktop_usb() || !online.check(45,tb321fu_usb_power_round()))return;
    mode=5;
#endif
    if((mode<2 || mode>5) || seconds<60 || seconds>180)return;
    usbMode=mode;
#else
    if (mode!=1 || seconds<40) return;
#endif
    thread_t th=nullptr;
    if (kernel_thread_start(usbWorker,nullptr,&th)==KERN_SUCCESS) thread_deallocate(th);
    else __atomic_store_n(&usbStage,-99,__ATOMIC_RELEASE);
}
extern "C" void tb321fu_usb_mapper_progress(unsigned);
extern "C" void tb321fu_usb_progress(unsigned elapsed) {
#if defined(TB321FU_USB)
#if defined(TB321FU_DESKTOP_USB)
    if(usbMode==5 && elapsed>45 && !online.check(elapsed,tb321fu_usb_power_round())) {
        tb321fu_usb_mapper_finish();
        return;
    }
#endif
    if (usbMode==5)tb321fu_usb_mapper_progress(elapsed);
#else
    (void)elapsed;
#endif
}
extern "C" void tb321fu_usb_finish() {
#if defined(TB321FU_USB)
    tb321fu_usb_mapper_finish();
#endif
}
extern "C" void tb321fu_usb_report() {
#if defined(TB321FU_DESKTOP_USB)
    printf("[TB321FU-USB-POWER] checks=%u round=%u last=%u off=%u\n",
           online.checks,online.latest,online.lastSeen,online.offAt);
#endif
    const int state=__atomic_load_n(&usbStage,__ATOMIC_ACQUIRE);
    if (!state) {
#if defined(TB321FU_USB)
        if(usbMode==5){usbStack.report();tb321fu_usb_mapper_report();}
#endif
        return;
    }
#if defined(TB321FU_USB)
    usbStack.report();
    tb321fu_usb_mapper_report();
#endif
    const auto &s=stats;
    printf("[TB321FU-USB] stage=%d reset=%x domain=%x master=%x sleep=%x utmi=%x id=%x hw=%x/%x ctrl=%x status=%x dev=%x/%x\n",
           state,s.reset,s.domain,s.master,s.sleep,s.utmi,s.id,s.param0,s.param3,s.control,s.status,s.deviceCtrl,s.deviceStat);
}
