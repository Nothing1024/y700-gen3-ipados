// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU display handoff. No clock, IRQ, GPIO or DSI writes.
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSSharedPtr.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <kern/task.h>
#include "Tb321fuDisplayDomains.h"
#include "Tb321fuScanBank.h"
#include "Tb321fuScanAudit.h"
#include "Tb321fuClockSample.h"
#include "Tb321fuProfile.h"
#if defined(TB321FU_FRAME_TIME_TEST)
extern "C" void tb321fu_frame_confirm(uint64_t);
#endif

extern "C" {
extern volatile uint64_t native_legacy_gop_physical, native_legacy_gop_bytes;
extern volatile uint32_t native_legacy_gop_width, native_legacy_gop_height;
}

namespace {
constexpr uint64_t kMdss = 0x0ae00000u;
#if !defined(TB321FU_IPADOS27)
constexpr uint32_t kPipeOffsets[] = {
    0x5000,0x7000,0x9000,0xb000,0x25000,0x27000,0x29000,0x2b000,0x2d000,0x2f000
};
#endif
struct RegisterPage {
    OSSharedPtr<IOMemoryMap> mapping;
    const volatile uint32_t *p = nullptr;
    bool attach(uint64_t address) {
        if ((address & 4095) || (address != 0x00127000 && address != 0x0af08000 &&
            address != 0x0af09000 && address != 0x15000000 && address != 0x15001000 &&
            address != 0x15083000 && address != 0x15084000 && (address < kMdss || address > kMdss + 0x37000))) return false;
        IODeviceMemory *memory = IODeviceMemory::withRange(address, 4096);
        if (!memory) return false;
        mapping = OSSharedPtr<IOMemoryMap>(
            memory->map(kIOMapAnywhere | kIOMapReadOnly | kIOMapInhibitCache), OSNoRetain);
        memory->release();
        if (!mapping || mapping->getLength() != 4096 || mapping->getPhysicalAddress() != address) return false;
        p = reinterpret_cast<const volatile uint32_t *>(mapping->getVirtualAddress());
        return p != nullptr;
    }
    uint32_t get(unsigned offset) const { return p[offset/4]; }
};
struct DisplaySample {
    uint32_t gccIf, gccBus, gdsc, power, ahb, mdp, hw, frequency;
    struct Interface {
        uint32_t status, config, enable, frame, line, edges, hz1000, hsync, period;
        uint64_t firstTime, lastTime;
        uint32_t firstFrame, lastFrame;
    } link[2];
    struct Control {uint32_t route, fetch, mask;} control[6];
    struct Pipe {uint32_t secure, addr, pitch, size, src, dest, xy, format, op, again;} pipe[10];
    uint32_t selected, active, cr0;
    Tb321fuDomain displayBank, usbBank;
};
DisplaySample sample;
#if !defined(TB321FU_IPADOS27)
int stage;
#endif

uint64_t now() {
    uint64_t value;
    __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(value)::"memory");
    return value;
}
bool clockOn(uint32_t reg) {return (reg & 0x80000001u) == 1u;}

#if !defined(TB321FU_IPADOS27)
// Select only sources staged in an active layer mixer. Do not read addresses
// for secure sources. Offsets match the SM8650 SDE instance in dtb_6.dts.
uint32_t sources(const RegisterPage &ctl) {
    uint32_t ids = 0;
    constexpr unsigned offset[10] = {0,3,6,26,18,21,0,4,0,4};
    constexpr unsigned extra[6] = {0,2,4,6,16,18};
    for (unsigned lm = 0; lm < 6; ++lm) {
        const uint32_t regular=ctl.get(lm==5 ? 0x24 : lm*4), ext=ctl.get(0x40+lm*4);
        const uint32_t a=ctl.get(0x70+lm*4), b=ctl.get(0xa0+lm*4), c=ctl.get(0xb8+lm*4);
        for (unsigned i=0; i<10; ++i) {
            bool used = i<6 ? ((regular>>offset[i])&7) || (ext&(1u<<extra[i]))
                            : (((i<8?a:c)>>offset[i])&15);
            uint32_t second = i<4 ? b>>(i*4) : i<8 ? a>>(8+(i-4)*4) : c>>(8+(i-8)*4);
            if (used || (second&15u)) ids |= 1u<<i;
        }
    }
    return ids;
}

#endif
int observe(DisplaySample &s) {
    if (native_legacy_gop_physical != 0xd5100000ull || native_legacy_gop_width != 1600 ||
        native_legacy_gop_height != 2560 || native_legacy_gop_bytes < 6400u*2560u) return -1;
    RegisterPage gcc, clocks, power, mdss, ints[2];
    if (!gcc.attach(0x00127000)) return -2;
    s.gccIf=gcc.get(4); s.gccBus=gcc.get(12);
    // GCC_DISP_AHB is an always-requested interface. In the handed-off
    // automatic mode (request and HW control bits both set), HALT may be
    // high at idle. Only admit that observed AHB value, never a stopped
    // AXI pipeline or a disabled request. Recheck the vote before access.
    const bool autoIdle = s.gccIf==0x80000003u && (gcc.get(4)&3u)==3u;
    if ((!clockOn(s.gccIf) && !autoIdle) || !clockOn(s.gccBus)) return -3;
    if (!power.attach(0x0af09000) || !clocks.attach(0x0af08000)) return -4;
    s.gdsc=power.get(0); s.power=power.get(4);
    if (s.gdsc==~0u || s.power==~0u || !(s.gdsc>>31) || !(s.power&(1u<<16))) return -5;
    s.ahb=clocks.get(0xa4); s.mdp=clocks.get(12);
    if (!clockOn(s.ahb) || !clockOn(s.mdp)) return -6;
    if (!mdss.attach(kMdss) || (s.hw=mdss.get(0)) != 0xa0000000) return -7;
    uint64_t freq = 0;
    __asm__ volatile("mrs %0,cntfrq_el0":"=r"(freq));
    s.frequency=static_cast<uint32_t>(freq);
    if (freq!=19200000) return -8;
    for (unsigned i=0; i<2; ++i) {
        if (!ints[i].attach(kMdss + 0x36000 + i*4096)) return -9;
        auto &v=s.link[i];
        v.status=ints[i].get(0x26c); v.config=ints[i].get(4); v.enable=ints[i].get(0xa8);
        v.hsync=ints[i].get(8); v.period=ints[i].get(0xc);
        if (v.status==~0u || !(v.status&1)) continue;
        s.active |= 1u<<i;
        v.frame=ints[i].get(0xac); v.line=ints[i].get(0xb0);
        v.lastFrame=v.frame;
    }
    if (!s.active) return -10;
    uint64_t start=now();
    for (unsigned i=0; i<500 && now()-start < freq/3; ++i) {
        IOSleep(1);
        for (unsigned k=0; k<2; ++k) {
            if (!(s.active & (1u<<k))) continue;
            auto &v=s.link[k];
            uint32_t f=ints[k].get(0xac);
            if (f==v.lastFrame) continue;
            v.lastFrame=f; v.lastTime=now();
            if (!v.edges++) { v.firstFrame=f; v.firstTime=v.lastTime; }
        }
    }
    for (unsigned k=0; k<2; ++k) {
        if (!(s.active & (1u<<k))) continue;
        auto &v=s.link[k];
        uint32_t count=v.lastFrame-v.firstFrame;
        if (v.edges<3 || count>100 || v.lastTime<=v.firstTime) return -11;
        v.hz1000=static_cast<uint32_t>(count*freq*1000/(v.lastTime-v.firstTime));
    }
#if !defined(TB321FU_IPADOS27)
    for (unsigned i=0;i<6;++i) {
        RegisterPage ctl;
        if (!ctl.attach(kMdss+0x16000+i*4096)) return -12;
        auto &c=s.control[i];
        c.route=ctl.get(0xf4); c.fetch=ctl.get(0xfc);
        if (c.route==~0u || !(c.route&6)) continue;
        c.mask=sources(ctl);
        s.selected|=c.mask;
    }
    if (!s.selected) return -13;
    for (unsigned i=0;i<10;++i) {
        if (!(s.selected & (1u<<i))) continue;
        RegisterPage g;
        if (!g.attach(kMdss+kPipeOffsets[i])) return -14;
        auto &p=s.pipe[i];
        p.secure=g.get(0x70);
        if (p.secure&15u) continue;
        p.addr=g.get(0x14); p.pitch=g.get(0x24); p.size=g.get(0);
        p.src=g.get(8); p.dest=g.get(12); p.xy=g.get(16);
        p.format=g.get(0x30); p.op=g.get(0x38);
        IOSleep(25);
        if (!(g.get(0x70)&15u)) p.again=g.get(0x14);
    }
    RegisterPage sm, attr, displayBank, usbBank;
    if (sm.attach(0x15000000) && attr.attach(0x15001000)) {
        s.cr0=sm.get(0);
        if (displayBank.attach(0x15083000)) tb321fu_domain(sm,attr,displayBank,3,0x1c00,s.displayBank);
        if (usbBank.attach(0x15084000)) tb321fu_domain(sm,attr,usbBank,4,0x40,s.usbBank);
    }
#endif
    return 1;
}
#if defined(TB321FU_IPADOS27)
} // namespace

// Only the timed progress thread calls this function. It observes both active
// display links with the same clock checks as the original handoff reader.
extern "C" int tb321fu_ipados27_links(uint32_t out[3]) {
    sample.active = 0;
    for (auto &link : sample.link) link = {};
    const int status = observe(sample);
    out[0] = sample.active;
    out[1] = sample.link[0].hz1000;
    out[2] = sample.link[1].hz1000;
    return status;
}
#else
#include "Tb321fuDisplayDma.inc"
void displayWorker(void *arg, wait_result_t) {
    unsigned mode=static_cast<unsigned>(reinterpret_cast<uintptr_t>(arg));
    const int state=observe(sample);
    if(state==1 && (mode==2 || mode==3))displayTrial(sample,mode);
    __atomic_store_n(&stage,state,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}
} // namespace

#include "Tb321fuClockRead.inc"
#if defined(TB321FU_CPU_SENSOR_MAP)
#include "Tb321fuCpuSensorMap.inc"
#endif

extern "C" void tb321fu_display_sample(unsigned seconds) {
#if defined(TB321FU_CPU_SENSOR_MAP)
    tb_cpu_sensor_map::begin(seconds);
#endif
    unsigned mode=0;
    const bool direct=tb321fu_desktop_direct() && tb321fu_desktop();
    if(direct || (tb321fu_desktop_scanout() && tb321fu_desktop()))mode=3;
    else PE_parse_boot_argn("tb-dpu", &mode, sizeof(mode));
    if(direct) {
        if(seconds && seconds!=600)return;
    } else if ((mode!=1 && mode!=2 && mode!=3) || seconds<30 || (mode==3 && seconds<60)) return;
    thread_t th=nullptr;
    if (kernel_thread_start(displayWorker, reinterpret_cast<void *>(static_cast<uintptr_t>(mode)), &th)==KERN_SUCCESS) thread_deallocate(th);
    else __atomic_store_n(&stage, -99, __ATOMIC_RELEASE);
}

extern "C" void tb321fu_display_report() {
#if defined(TB321FU_CPU_SENSOR_MAP)
    tb_cpu_sensor_map::report();
#endif
    int state=__atomic_load_n(&stage,__ATOMIC_ACQUIRE);
    if (!state) return;
    auto &s=sample;
    printf("\n[TB321FU-DPU] stage=%d gcc=%x/%x power=%x/%x clk=%x/%x hw=%x timer=%u active=%x pipes=%x\n",
           state,s.gccIf,s.gccBus,s.gdsc,s.power,s.ahb,s.mdp,s.hw,s.frequency,s.active,s.selected);
    for(unsigned i=0;i<2 && s.frequency;++i) {
        auto &v=s.link[i];
        printf("[TB321FU-DPU-DSI] id=%u stat=%x cfg=%x en=%x count=%u/%u line=%u edges=%u millihz=%u sync=%x period=%x\n",
               i,v.status,v.config,v.enable,v.frame,v.lastFrame,v.line,v.edges,v.hz1000,v.hsync,v.period);
    }
    for (unsigned i=0;i<6;++i) {
        auto &c=s.control[i];
        if (c.mask || c.fetch || c.route) printf("[TB321FU-DPU-CTL] id=%u route=%x fetch=%x selected=%x\n",i,c.route,c.fetch,c.mask);
    }
    for (unsigned i=0;i<10;++i) {
        if (!(s.selected&(1u<<i))) continue;
        auto &p=s.pipe[i];
        printf("[TB321FU-DPU-PIPE] id=%u sec=%x addr=%x/%x pitch=%x size=%x src=%x dest=%x xy=%x fmt=%x op=%x\n",
               i,p.secure,p.addr,p.again,p.pitch,p.size,p.src,p.dest,p.xy,p.format,p.op);
    }
    for (unsigned k=0;k<2;++k) {
        const auto &a=k?s.usbBank:s.displayBank;
        printf("[TB321FU-DMA] bank=%u smr=%x s2cr=%x users=%u matches=%u cbar=%x cba2r=%x ctl=%x tcr=%x fsr=%x exclusive=%u\n",
               a.bank,a.match,a.stream,a.users,a.matches,a.cbar,a.cba2r,a.control,a.tcr,a.fsr,
               (unsigned)a.exclusive(k?4:3,k?0x80000040u:0x80021c00u));
    }
    displayDmaReport();
}

extern "C" void tb321fu_display_brief(uint32_t *b) {
    int ready=__atomic_load_n(&stage,__ATOMIC_ACQUIRE);
    b[0]=static_cast<uint32_t>(ready);
    if(ready==1){b[1]=sample.link[0].hz1000;b[2]=sample.link[1].hz1000;}
    int status=__atomic_load_n(&dma.status,__ATOMIC_ACQUIRE);
    b[3]=static_cast<uint32_t>(status);
    if(!status)return;
    b[4]=dma.mode;b[5]=dma.frames[0];b[6]=dma.frames[1];
    b[7]=dma.state.control;b[8]=dma.state.observed[0];b[9]=dma.state.fsr;b[10]=dma.state.restored;
    b[11]=wires.flips;b[12]=wires.confirmed;b[13]=wires.emergency;b[14]=static_cast<uint32_t>(wires.fault);
    b[15]=dma.gate;b[16]=dma.scr0;b[17]=dma.matches;b[18]=dma.users;
}
#endif
