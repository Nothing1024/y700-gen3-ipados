// SPDX-License-Identifier: BSD-2-Clause-Patent
// Controller subclass for 21H461 arm64. Only exposed by a timed, device-only
// test. This board inherits the running USB2 PHY, NXP repeater and routing.
#include "OriginalXdciABI.h"
#include "Tb321fuUsbCore.h"
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IOPlatformExpert.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <mach/kmod.h>

extern kmod_info_t g_kernel_kmod_info;
extern "C" void usb_static_init(void) __asm__("__GLOBAL__sub_I_Tb321fuUsbController.cpp");
extern "C" bool tb321fu_usb_dma_ready(void);
extern "C" bool tb321fu_usb_valid_ring(uint64_t,unsigned);
namespace {
struct UsbTrace {
    uint32_t before=0,attached=0,started=0,on=0,off=0,resets=0,lastReset=0;
    uint32_t parameters=0,reads=0,writes=0,blocked=0,offset=0,value=0;
    uint32_t runs=0,stops=0,ready=0,speed=0,power=0,addr=0;
};
UsbTrace trace;
bool enabled;
bool frozen;
int stage;
}
class Tb321fuXdci : public AppleUSBXDCI {
    OSDeclareDefaultStructors(Tb321fuXdci)
    uint8_t *raw() {return reinterpret_cast<uint8_t *>(this);}
    volatile uint32_t *regs() {return *reinterpret_cast<volatile uint32_t **>(raw()+0x238);}
    uint32_t *parameters() {return reinterpret_cast<uint32_t *>(raw()+0x2410);}
    void deny(uint32_t off,uint32_t value) {
        if(!__atomic_fetch_add(&trace.blocked,1,__ATOMIC_RELAXED)) {
            trace.offset=off;trace.value=value;
        }
    }
    bool ring() {
        auto *r=regs();
        uint64_t va=(uint64_t(r[0x404/4])<<32)|r[0x400/4];
        uint32_t size=r[0x408/4]&0xffff;
        return tb_usb::windowRange(va,size) && tb321fu_usb_valid_ring(va,size);
    }
public:
    bool start(IOService *provider) override {
        if(!enabled || !tb321fu_usb_dma_ready())return false;
        auto *map=provider->mapDeviceMemoryWithIndex(0,kIOMapInhibitCache);
        if(!map || map->getPhysicalAddress()!=tb_usb::baseAddress || map->getLength()!=4096 ||
           !map->getVirtualAddress()){OSSafeReleaseNULL(map);return false;}
        *reinterpret_cast<IOMemoryMap **>(raw()+0x230)=map;
        *reinterpret_cast<uint64_t *>(raw()+0x238)=map->getVirtualAddress();
        trace.before=readRegister(0x70c);
        if(!(trace.before&(1u<<22)) || (readRegister(0x704)&0xc0000000) ||
           !AppleUSBXDCI::start(provider))return false;
        trace.started=1;return true;
    }
    bool keepConfigurations() override {return false;}
    bool transportActive() override {
        return __atomic_load_n(&enabled,__ATOMIC_ACQUIRE) && tb321fu_usb_dma_ready();
    }
    void halt() {
        auto *r=regs();
        if(!r || !__atomic_load_n(&frozen,__ATOMIC_ACQUIRE))return;
        r[0x704/4]=r[0x704/4]&~tb_usb::runBit;
        __asm__ volatile("dsb sy" ::: "memory");
    }
    void requestDisconnect() {
        trace.power=getPowerState();
        __atomic_store_n(&enabled,false,__ATOMIC_RELEASE);
        (void)changePowerStateTo(0);
    }
    IOReturn powerOn() override {
        ++trace.on;
        return transportActive()?kIOReturnSuccess:kIOReturnNotReady;
    }
    IOReturn powerOff() override {++trace.off;return kIOReturnSuccess;}
    void controllerParameters() override {
        ++trace.parameters;
        auto *values=parameters();
        values[0]=1;values[1]=0;values[2]=4;values[3]=4;
    }
    IOReturn controllerReset() override {
        if(!transportActive())return kIOReturnNotReady;
        ++trace.resets;
        auto rc=AppleUSBXDCI::controllerReset();
        trace.lastReset=rc;
        if(rc!=kIOReturnSuccess)return rc;
        uint32_t ctl=readRegister(0x110);
        parameters()[1]=ctl>>19;
        parameters()[2]=tb_usb::numPackets(readRegister(0x140),readRegister(0x158),readRegister(0x15c));
        writeRegister(0x110,ctl);
        if(readRegister(0x704)&0xc0000000)return kIOReturnNotReady;
        writeRegister(0x700,tb_usb::afterReset(readRegister(0x700)));
        return ((readRegister(0x110)&0x3000)==0x2000 &&
            !(readRegister(0x700)&1023))?kIOReturnSuccess:kIOReturnIOError;
    }
    uint32_t periodicUsage() override {return 0;}
    void setPeriodicUsage(uint32_t) override {}
    uint32_t readRegister(uint32_t off) override {
        if(__atomic_load_n(&frozen,__ATOMIC_ACQUIRE))return 0;
        if(!regs() || !tb_usb::dataRegister(off)){deny(off,0);return 0;}
        ++trace.reads;return regs()[off/4];
    }
    void writeRegister(uint32_t off,uint32_t value) override {
        if(__atomic_load_n(&frozen,__ATOMIC_ACQUIRE))return;
        bool run=off==0x704 && (value&tb_usb::runBit);
        if(!regs() || !tb_usb::safeWrite(off,value,!run || transportActive(),
                                        !run || ring())){deny(off,value);return;}
        ++trace.writes;
        if(run) {
            if(!trace.runs)trace.addr=(regs()[0x700/4]>>3)&127;
            ++trace.runs;
        }
        if(off==0x704 && !run)++trace.stops;
        regs()[off/4]=value;
        __asm__ volatile("dsb sy" ::: "memory");
    }
    void setRegisterBits(uint32_t off,uint32_t mask) override {writeRegister(off,readRegister(off)|mask);}
    void andRegisterBits(uint32_t off,uint32_t mask) override {writeRegister(off,readRegister(off)&mask);}
    void updateRegisterBits(uint32_t off,uint32_t shift,uint32_t mask,uint32_t value) override {
        if(shift>31){deny(off,value);return;}
        writeRegister(off,(readRegister(off)&~mask)|(value<<shift));
    }
};
OSDefineMetaClassAndStructors(Tb321fuXdci,AppleUSBXDCI)
namespace {
Tb321fuXdci *instance;
}
extern "C" int tb321fu_usb_bind(IOService *provider,unsigned mode) {
    if(stage || !provider || (mode!=4 && mode!=5))return -70;
    stage=1;
    void *handle=OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if(!handle)return stage=-71;
    usb_static_init();
    if(OSMetaClass::postModLoad(handle))return stage=-72;
    stage=2;
    instance=new Tb321fuXdci;
    if(!instance || !instance->metaCast("AppleUSBXDCI") || !instance->metaCast("IOUSBDeviceController") ||
       instance->getMetaClass()->getClassSize()!=0x2440)return stage=-73;
    if(!instance->init())return stage=-74;
    if(!instance->attach(provider))return stage=-75;
    trace.attached=1;
    stage=4;
    if(mode==4)return stage;
    if(!tb321fu_usb_dma_ready())return stage=-76;
    __atomic_store_n(&enabled,true,__ATOMIC_RELEASE);
    if(!instance->start(provider))return stage=-77;
    return stage=5;
}
extern "C" void tb321fu_usb_force_stop() {if(instance && trace.before)instance->halt();}
extern "C" void tb321fu_usb_driver_off(bool freeze) {
    if(freeze)__atomic_store_n(&frozen,true,__ATOMIC_RELEASE);
    else if(instance && trace.started)instance->requestDisconnect();
}
extern "C" void tb321fu_usb_driver_report() {
    if(!stage)return;
    printf("[TB321FU-USB-BIND] stage=%d attached=%u started=%u params=%u before=%x on=%u off=%u resets=%u last=%x\n",
           stage,trace.attached,trace.started,trace.parameters,trace.before,trace.on,trace.off,trace.resets,trace.lastReset);
    printf("[TB321FU-USB-ACTIVE] power=%u firstaddr=%u\n",trace.power,trace.addr);
    printf("[TB321FU-USB-CORE] reads=%u writes=%u blocked=%u reg=%x value=%x run=%u stops=%u\n",
           trace.reads,trace.writes,trace.blocked,trace.offset,trace.value,trace.runs,trace.stops);
}
