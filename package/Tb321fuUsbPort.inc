// SPDX-License-Identifier: BSD-2-Clause-Patent
// Device role only. This object supplies the single interrupt and the
// DWC3 device register window, never the SoC PHY or the xHCI host block.
#ifndef TB321FU_IRQ_TEST
#include <libkern/c++/OSArray.h>
#include <libkern/c++/OSData.h>
#endif
#include "Tb321fuUsbCore.h"
extern "C" int armcpu_spi_attach(uint32_t,bool,void (*)(void *),void *,uint32_t *,uint64_t *);
extern "C" int armcpu_spi_mask(uint32_t,bool);
namespace {
struct InterruptStats {
    unsigned requests,enabled,masked,delivered,storm,off;
    unsigned added,removed,rejected;
    int code;
};
InterruptStats irq;
}
class Tb321fuUsbPort : public IOService {
    OSDeclareDefaultStructors(Tb321fuUsbPort)
    IOInterruptAction action=nullptr;
    IOInterruptAction pinned=nullptr;
    OSObject *owner=nullptr;
    void *arg=nullptr;
    static void interrupt(void *context) {
        auto *self=static_cast<Tb321fuUsbPort *>(context);
        auto count=__atomic_add_fetch(&irq.delivered,1,__ATOMIC_RELAXED);
        auto fn=__atomic_load_n(&self->action,__ATOMIC_ACQUIRE);
        if(count>32768 || !fn || __atomic_load_n(&irq.off,__ATOMIC_ACQUIRE)) {
            armcpu_spi_mask(tb_usb::coreIrq,true);
            if(count>32768)irq.storm=1;
            return;
        }
        fn(self->owner,self->arg,self,0);
    }
public:
#ifndef TB321FU_IRQ_TEST
    bool configure() {
        auto *memory=IODeviceMemory::withRange(tb_usb::baseAddress,4096);
        OSArray *list=OSArray::withCapacity(1);
        const char *profile="standardBringup";
        uint8_t bus=0;
        auto *data=OSData::withBytes(&bus,1);
        bool ok=memory && list && data && list->setObject(memory) &&
                setProperty("bus-number",data) && setProperty("configuration-string",
                    const_cast<char *>(profile),16) &&
                setProperty("u1-init-disable",true) && setProperty("u2-init-disable",true);
        if(ok)setDeviceMemory(list);
        OSSafeReleaseNULL(data);OSSafeReleaseNULL(list);OSSafeReleaseNULL(memory);
        return ok;
    }
#endif
    IOReturn getInterruptType(int source,int *type) override {
        if(source!=0 || !type)return kIOReturnNoInterrupt;
        *type=kIOInterruptTypeLevel;
        return kIOReturnSuccess;
    }
    IOReturn registerInterrupt(int source,OSObject *target,IOInterruptAction handler,void *context) override {
        if(source!=0 || !target || !handler)return kIOReturnNoInterrupt;
        if(__atomic_load_n(&action,__ATOMIC_ACQUIRE) || irq.off || irq.storm ||
           (irq.requests && (irq.code || owner!=target || pinned!=handler || arg!=context))) {
            ++irq.rejected;
            return kIOReturnNoResources;
        }
        // IOInterruptEventSource::setWorkLoop(nullptr) unregisters the source.
        // Pin one callback/owner until reset. Work-loop reattachment can only
        // reactivate it, never attach a second GIC handler or swap identities.
        if(!irq.requests) {
            ++irq.requests;
            owner=target;owner->retain();arg=context;pinned=handler;
            irq.code=armcpu_spi_attach(tb_usb::coreIrq,false,interrupt,this,nullptr,nullptr);
            if(irq.code)return kIOReturnNoResources;
        }
        ++irq.added;
        __atomic_store_n(&action,handler,__ATOMIC_RELEASE);
        return disableInterrupt(source);
    }
    IOReturn unregisterInterrupt(int source) override {
        if(source!=0 || !action)return kIOReturnNoInterrupt;
        disableInterrupt(0);
        ++irq.removed;
        __atomic_store_n(&action,IOInterruptAction(nullptr),__ATOMIC_RELEASE);
        return kIOReturnSuccess;
    }
    IOReturn enableInterrupt(int source) override {
        if(source!=0 || !action || irq.off || irq.storm)return kIOReturnNoInterrupt;
        ++irq.enabled;
        return armcpu_spi_mask(tb_usb::coreIrq,false)?kIOReturnNotReady:kIOReturnSuccess;
    }
    IOReturn disableInterrupt(int source) override {
        if(source!=0 || !action)return kIOReturnNoInterrupt;
        ++irq.masked;
        return armcpu_spi_mask(tb_usb::coreIrq,true)?kIOReturnNotReady:kIOReturnSuccess;
    }
    void finish() {
        __atomic_store_n(&irq.off,1,__ATOMIC_RELEASE);
        if(irq.requests && !irq.code)(void)armcpu_spi_mask(tb_usb::coreIrq,true);
    }
};
OSDefineMetaClassAndStructors(Tb321fuUsbPort,IOService)
