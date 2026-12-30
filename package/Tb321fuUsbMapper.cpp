// SPDX-License-Identifier: BSD-2-Clause-Patent
// A non-system IOMapper for the primary USB device controller only. The
// provider and its pinned tables stay alive throughout the timed experiment.
#include <IOKit/IOService.h>
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/IOMapper.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IODMACommand.h>
#include <kern/thread.h>
#include "Tb321fuUsbBank.h"
#include "Tb321fuUsbSession.h"
#include "Tb321fuUsbPort.inc"

namespace {
struct Registers {
    IOMemoryMap *map=nullptr;
    volatile uint32_t *p=nullptr;
    bool open(uint64_t addr,bool writable=false) {
        if(map || (addr!=0x15084000 && addr!=tb_usb::Session::base && (writable || (addr!=0x15000000 &&
           addr!=0x15001000 && addr!=0x0a60c000 && addr!=0x00139000))))return false;
        IODeviceMemory *mem=IODeviceMemory::withRange(addr,4096);
        if(!mem)return false;
        map=mem->map(kIOMapAnywhere|kIOMapInhibitCache|(writable?0:kIOMapReadOnly));
        mem->release();
        if(!map || map->getPhysicalAddress()!=addr || map->getLength()!=4096)return false;
        p=reinterpret_cast<volatile uint32_t *>(map->getVirtualAddress());
        return p!=nullptr;
    }
    uint32_t get(unsigned off) const{return p[off>>2];}
};
Registers gcc,controller,sm,attr;
struct DeviceInput final:Registers {
    void input(uint32_t value){
        p[0x810/4]=value;
        __asm__ volatile("dsb sy" ::: "memory");
    }
};
DeviceInput scratch;
tb_usb::Session session;
bool clocked() {
    return !(gcc.get(0)&1) && gcc.get(4)!=~0u && (gcc.get(4)>>31) &&
        (gcc.get(0x18)&0x80000001)==1 && (gcc.get(0x24)&0x80000001)==1 &&
        (gcc.get(0x28)&0x80000001)==1;
}
struct Context : Registers {
    void set(unsigned off,uint32_t data){p[off/4]=data;}
    bool stopped() const {return clocked() && tb_usb::halted(controller);}
    void barrier(){__asm__ volatile("dsb sy; isb" ::: "memory");}
    bool sync(){
        set(0x618,0);set(0x7f0,0);barrier();
        for(unsigned i=0;i<100000;++i)if(!(get(0x7f4)&1))return true;
        return false;
    }
};
Context cb;
tb_usb::Bank bank;
tb_usb::Pool pool;
IOBufferMemoryDescriptor *tables;
IOLock *mutex;
int result;
unsigned attempts,proof,lookups;
static void clean(uint64_t *memory,unsigned size) {
    auto first=reinterpret_cast<uintptr_t>(memory);
    for(uintptr_t addr=first&~uintptr_t(63);addr<first+size;addr+=64)
        __asm__ volatile("dc civac, %0" :: "r"(addr):"memory");
    __asm__ volatile("dsb sy" ::: "memory");
}
struct Flush {
    bool operator()(uint64_t *start,unsigned bytes) const {
        clean(start,bytes);
        return cb.sync() && bank.ok(cb);
    }
};
struct Physical {
    IOMemoryDescriptor *mem;
    uint64_t operator()(uint64_t off,uint64_t *length) const {
        IOByteCount available=0;
        auto pa=mem->getPhysicalSegment(off,&available,kIOMemoryMapperNone);
        *length=available;return pa;
    }
};
struct Locked {
    Locked(){IOLockLock(mutex);}
    ~Locked(){IOLockUnlock(mutex);}
};
}

class Tb321fuUsbMapper final : public IOMapper {
    OSDeclareDefaultStructors(Tb321fuUsbMapper)
public:
    bool initHardware(IOService *) override {
        fIsSystem=false;
        return bank.changed && bank.ctl==0x21 && bank.ok(cb) && cb.stopped();
    }
    uint64_t getPageSize() const override{return 4096;}
    IOReturn iovmMapMemory(IOMemoryDescriptor *memory,uint64_t offset,uint64_t length,
            uint32_t options,const IODMAMapSpecification *spec,IODMACommand *command,
            const IODMAMapPageList *,uint64_t *address,uint64_t *mapped) override {
        if(!address || !mapped || !spec || !memory || !command)return kIOReturnBadArgument;
        *address=0;*mapped=0;
        Physical ps{memory};
        Flush flush;
        Locked guard;
        if(!bank.changed || cb.get(0)!=0x21 || !bank.ok(cb))return kIOReturnNotReady;
        const auto io=pool.reserve(reinterpret_cast<uintptr_t>(memory),reinterpret_cast<uintptr_t>(command),
            offset,length,memory->getLength(),options,spec->alignment,spec->numAddressBits,ps,flush);
        if(!io)return kIOReturnNoResources;
        *address=io;*mapped=length;return kIOReturnSuccess;
    }
    IOReturn iovmUnmapMemory(IOMemoryDescriptor *memory,IODMACommand *command,
            uint64_t address,uint64_t length) override {
        Flush flush;
        Locked guard;
        if(!bank.changed)return kIOReturnNotReady;
        return pool.release(reinterpret_cast<uintptr_t>(memory),reinterpret_cast<uintptr_t>(command),
            address,length,flush)?kIOReturnSuccess:kIOReturnBadArgument;
    }
    IOReturn iovmInsert(uint32_t,uint64_t,uint64_t,uint64_t,uint64_t) override{return kIOReturnUnsupported;}
    uint64_t mapToPhysicalAddress(uint64_t address) override {
        Locked guard;
        ++lookups;
        return bank.changed?pool.translate(address):0;
    }
};
OSDefineMetaClassAndStructors(Tb321fuUsbMapper,IOMapper)

namespace {
Tb321fuUsbPort *nub;
Tb321fuUsbMapper *adapter;
uint32_t phase,diagnostic,generated,cleared;
int install() {
    if(!gcc.open(0x00139000) || !clocked() || !controller.open(0x0a60c000) ||
        !sm.open(0x15000000) || !attr.open(0x15001000) || !cb.open(0x15084000,true) ||
        !tb_usb::ready<Registers>(sm,attr,cb,controller))return -41;
    mutex=IOLockAlloc();
    if(!mutex)return -42;
    tables=IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task,
        IOOptionBits(kIODirectionInOut)|IOOptionBits(kIOMemoryPhysicallyContiguous)|
        IOOptionBits(kIOMemoryMapperNone),tb_usb::tableBytes,4096);
    if(!tables)return -43;
    IOByteCount size=0;
    uint64_t base=tables->getPhysicalSegment(0,&size,kIOMemoryMapperNone);
    auto *p=static_cast<uint64_t *>(tables->getBytesNoCopy());
    if(!pool.init(p,base,size))return -44;
    clean(p,tb_usb::tableBytes);
    if(!clocked() || !tb_usb::ready<Registers>(sm,attr,cb,controller))return -45;
    int enabled=bank.enable(cb,base);
    if(enabled!=1)return -50+enabled;
    IOMapper *global=IOMapper::gSystem;
    nub=new Tb321fuUsbPort;
    if(!nub || !nub->init() || !nub->attach(IOService::getPlatform()))return -61;
    nub->setName("usb-drd0");
    adapter=new Tb321fuUsbMapper;
    if(!adapter || !adapter->init() || !adapter->attach(nub) || !adapter->start(nub) ||
        IOMapper::gSystem!=global || !nub->setProperty("iommu-parent",adapter))return -62;
    auto *found=IOMapper::copyMapperForDevice(nub);
    bool matched=found==adapter;
    OSSafeReleaseNULL(found);
    if(!matched)return -63;
    return 1;
}
bool roundTrip(unsigned length,unsigned skip) {
    constexpr IOOptionBits options=IOOptionBits(kIODirectionInOut);
    auto *buffer=IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task,options,skip+length,4096);
    auto *command=IODMACommand::withSpecification(IODMACommand::OutputHost64,64,0,IODMACommand::kMapped,0,1,adapter);
    ++attempts;
    bool good=false;
    if(buffer && command) {
        phase=1;
        diagnostic=command->setMemoryDescriptor(buffer,false);
        if(!diagnostic) {
            phase=2;
            diagnostic=command->prepare(skip,length);
            if(!diagnostic) {
                phase=3;
                UInt64 offset=0;
                IODMACommand::Segment64 io={};
                UInt32 n=1;
                diagnostic=command->gen64IOVMSegments(&offset,&io,&n);
                if(!diagnostic && n==1 && io.fLength==length && offset==length &&
                   io.fIOVMAddr>=tb_usb::window+4096 && pool.active==1 && cb.stopped()) {
                    ++generated;
                    good=true;
                    for(unsigned k=0;k<length;++k) {
                        IOByteCount count=0;
                        auto pa=buffer->getPhysicalSegment(skip+k,&count,kIOMemoryMapperNone);
                        if(!pa || !count || pa!=adapter->mapToPhysicalAddress(io.fIOVMAddr+k)) {
                            good=false;break;
                        }
                    }
                }
                if(command->complete()!=kIOReturnSuccess || pool.active || pool.used ||
                   adapter->mapToPhysicalAddress(io.fIOVMAddr)!=0)good=false;
                else ++cleared;
            }
            if(command->clearMemoryDescriptor(false)!=kIOReturnSuccess)good=false;
        }
    }
    OSSafeReleaseNULL(command);OSSafeReleaseNULL(buffer);
    if(good)++proof;
    return good;
}
}
extern "C" int tb321fu_usb_bind(IOService *,unsigned);
extern "C" void tb321fu_usb_driver_report(void);
extern "C" void tb321fu_usb_driver_off(bool freeze);
extern "C" void tb321fu_usb_force_stop(void);
namespace {
struct Transfer {
    uint32_t config=0,dctl=0,dsts=0,ctrl=0,ep=0,events=0,eventSize=0,eventCount=0;
    uint32_t stop=0,endCtl=0,endStatus=0,mmu=0,fsr=0,far=0,syndrome=0,global=0;
    unsigned peak=0,active=0,started=0,mode=0;
    uint32_t qcfg=0,qhs=0,qss=0,endhs=0,endss=0,startCfg=0;
};
Transfer linkState;
struct Snapshot {
    unsigned seconds,active,pages,maps,unmaps,irqCount;
};
Snapshot samples[26];
unsigned sampleCount,closing;
bool unmodifiedHandoff() {
    // The single masked event ring left by the 21H461 loader was observed
    // in both the class inventory and DMA-only tests. Never adopt its IOVA.
    return cb.stopped() && controller.get(0x408)==0x80001000 &&
        !controller.get(0x40c) && controller.get(0x200)==0x102400 &&
        controller.get(0x2c0)==0xb081402 && controller.get(0x110)==0x102001 &&
        controller.get(0x700)==0x48080c && controller.get(0x704)==0x10f00000 &&
        controller.get(0x708)==0x1277 && controller.get(0x720)==0xf;
}
void finishWorker(void *,wait_result_t) {
    auto &s=linkState;
    if(nub && bank.changed && clocked()) {
        if(scratch.p){s.endhs=scratch.get(0x810);s.endss=scratch.get(0x830);}
        s.config=controller.get(0x700);s.dctl=controller.get(0x704);s.dsts=controller.get(0x70c);
        s.ctrl=controller.get(0x110);s.ep=controller.get(0x720);s.events=controller.get(0x708);
        s.eventSize=controller.get(0x408);s.eventCount=controller.get(0x40c);
        s.mmu=cb.get(0);s.fsr=cb.get(0x58);s.global=sm.get(0x48);
        s.active=pool.active;s.peak=pool.peak;
        if(s.fsr&tb_usb::faults){s.far=cb.get(0x60);s.syndrome=cb.get(0x68);}
        tb321fu_usb_driver_off(false);
        IOSleep(500);
        nub->finish();
        tb321fu_usb_driver_off(true);
        IOSleep(20);
        if(clocked()) {
            if(!cb.stopped())tb321fu_usb_force_stop();
            for(unsigned i=0;i<500 && !cb.stopped();++i)IOSleep(1);
            if(clocked()) {
                s.endCtl=controller.get(0x704);s.endStatus=controller.get(0x70c);
                Locked guard;
                if(cb.stopped()) {
                    session.finish(scratch,true);
                    if(bank.restore(cb))s.stop=1;
                }
            }
        }
    }
    (void)thread_terminate(current_thread());
}
}
extern "C" void tb321fu_usb_mapper_progress(unsigned elapsed) {
    if(__atomic_load_n(&result,__ATOMIC_ACQUIRE)!=5 || sampleCount>=26 || !mutex ||
       !IOLockTryLock(mutex))return;
    samples[sampleCount++]={elapsed,pool.active,pool.used,pool.requests,pool.removed,
                            __atomic_load_n(&irq.delivered,__ATOMIC_RELAXED)};
    IOLockUnlock(mutex);
}
extern "C" void tb321fu_usb_mapper_finish(void) {
    if(!__atomic_load_n(&linkState.started,__ATOMIC_ACQUIRE) || linkState.mode!=5 || !bank.changed)return;
    if(__atomic_exchange_n(&closing,1u,__ATOMIC_ACQ_REL))return;
    thread_t th=nullptr;
    if(kernel_thread_start(finishWorker,nullptr,&th)==KERN_SUCCESS)thread_deallocate(th);
    else __atomic_store_n(&closing,0u,__ATOMIC_RELEASE);
}
extern "C" int tb321fu_usb_mapper_start(unsigned mode) {
    if((mode<3 || mode>5) || result)return -40;
    linkState.mode=mode;
    int rc=install();
    if(rc==1) {
        bool ok=roundTrip(4096,0) && roundTrip(8291,71) && roundTrip(65536,0);
        rc=(ok && bank.ok(cb) && !pool.errors && !pool.poisoned)?3:-64;
    }
    if(rc==3 && mode==4)rc=tb321fu_usb_bind(nub,mode);
    if(rc==3 && mode==5) {
        if(!unmodifiedHandoff() || !nub->configure())rc=-66;
        else {
            if(clocked() && scratch.open(tb_usb::Session::base,true)) {
                linkState.qcfg=scratch.get(0x808);
                linkState.qhs=scratch.get(0x810);linkState.qss=scratch.get(0x830);
                linkState.startCfg=controller.get(0x700);
            }
            if(!scratch.p || !session.begin(scratch,cb.stopped(),bank.ok(cb)))rc=-67;
            else {
                nub->registerService();
                __atomic_store_n(&linkState.started,1,__ATOMIC_RELEASE);
                rc=tb321fu_usb_bind(nub,mode);
            }
        }
    }
    if(!linkState.started && bank.changed && !bank.restore(cb))rc=-65;
    __atomic_store_n(&result,rc,__ATOMIC_RELEASE);
    return rc;
}
extern "C" void tb321fu_usb_mapper_report(void) {
    int status=__atomic_load_n(&result,__ATOMIC_ACQUIRE);
    tb321fu_usb_driver_report();
    if(linkState.mode==5) {
        const auto &s=linkState;
        for(unsigned i=0;i<sampleCount;++i) {
            const auto &p=samples[i];
            printf("[TB321FU-USB-BUFFERS] t=%u active=%u pages=%u maps=%u unmaps=%u irq=%u\n",
                p.seconds,p.active,p.pages,p.maps,p.unmaps,p.irqCount);
        }
        printf("[TB321FU-USB-IRQ] attach=%u code=%x enabled=%u masked=%u irq=%u storm=%u off=%u\n",
               irq.requests,irq.code,irq.enabled,irq.masked,irq.delivered,irq.storm,irq.off);
        printf("[TB321FU-USB-SOURCE] added=%u removed=%u rejected=%u bound=%u\n",
               irq.added,irq.removed,irq.rejected,irq.added>irq.removed?1u:0u);
        printf("[TB321FU-USB-SESSION] mapped=%u cfg=%x hs=%x ss=%x endhs=%x endss=%x oldaddr=%u\n",
               scratch.p?1u:0u,s.qcfg,s.qhs,s.qss,s.endhs,s.endss,(s.startCfg>>3)&127);
        printf("[TB321FU-USB-INPUT] set=%x restored=%u held=%u\n",
               session.applied,session.restored,session.held?1u:0u);
        printf("[TB321FU-USB-LINK] cfg=%x addr=%u dctl=%x dsts=%x ctrl=%x ep=%x events=%x evsize=%x evcount=%x\n",
               s.config,(s.config>>3)&127,s.dctl,s.dsts,s.ctrl,s.ep,s.events,s.eventSize,s.eventCount);
        printf("[TB321FU-USB-END] stopped=%u ctl=%x stat=%x mmu=%x fsr=%x far=%x syndrome=%x global=%x peak=%u active=%u\n",
               s.stop,s.endCtl,s.endStatus,s.mmu,s.fsr,s.far,s.syndrome,s.global,s.peak,s.active);
    }
    if(!status)return;
    printf("[TB321FU-USB-MAPPER] stage=%d attempts=%u pass=%u generated=%u clear=%u lookups=%u phase=%u last=%x\n",
        status,attempts,proof,generated,cleared,lookups,phase,diagnostic);
    printf("[TB321FU-USB-MMU] step=%u ctl=%x fsr=%x far=%x syndrome=%x restored=%u changed=%u maps=%u unmaps=%u active=%u pages=%u peak=%u errors=%u reason=%u poisoned=%u\n",
        bank.stage,bank.ctl,bank.fsr,bank.far,bank.syndrome,bank.restored,unsigned(bank.changed),
        pool.requests,pool.removed,pool.active,pool.used,pool.peak,pool.errors,pool.reason,unsigned(pool.poisoned));
}
extern "C" bool tb321fu_usb_dma_ready() {
    return proof==3 && bank.changed && !pool.poisoned && !pool.errors && clocked() &&
        cb.get(0)==0x21 && !(cb.get(0x58)&tb_usb::faults);
}
// Only walk pinned L3 entries when the hardware starts. No blocking, command
// allocation or IOMemoryDescriptor access from the USB interrupt path.
extern "C" bool tb321fu_usb_valid_ring(uint64_t address,unsigned bytes) {
    if(!tb321fu_usb_dma_ready() || !bytes || bytes>65535 || (bytes&3) ||
       (address&3) || !pool.translate(address) || !pool.translate(address+bytes-1))return false;
    for(unsigned n=0;n<bytes;n+=4096)if(!pool.translate(address+n))return false;
    return true;
}
