// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed desktop only. Never perform mapping or polling on the keepalive path.
namespace {
struct ClockPage {
    OSSharedPtr<IOMemoryMap> map;
    const volatile uint32_t *words=nullptr;
    bool attach(unsigned domain) {
        const uint64_t pa=tb_clock::address(domain);
        if(!pa)return false;
        IODeviceMemory *region=IODeviceMemory::withRange(pa,4096);
        if(!region)return false;
        map=OSSharedPtr<IOMemoryMap>(region->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapInhibitCache),OSNoRetain);
        region->release();
        if(!map || map->getLength()!=4096 || map->getPhysicalAddress()!=pa)return false;
        words=reinterpret_cast<const volatile uint32_t *>(map->getVirtualAddress());
        return words!=nullptr;
    }
};
static uint64_t clockOrigin;
static tb_clock::Measurement clockStats{};
static int clockDone;
static int sampleClocks(){
    ClockPage pages[4];
    for(unsigned d=0;d<4;++d)if(!pages[d].attach(d))return -2;
    auto read=[&](unsigned d,unsigned offset) {
        if(d>3 || (offset && offset!=0x20))return ~0u;
        return uint32_t(pages[d].words[offset/4]);
    };
    for(;;) {
        const uint64_t t=now();
        if(t<=clockOrigin || t-clockOrigin>=19200000ULL*160)break;
        if(!clockStats.take(uint32_t((t-clockOrigin)/19200),read))return -3;
        IOSleep(250);
    }
    return clockStats.tick?1:-4;
}
static void clockWorker(void *,wait_result_t) {
    const int rc=sampleClocks();
    __atomic_store_n(&clockDone,rc,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}
}
extern "C" void tb321fu_clock_start(uint64_t first) {
    unsigned seconds=0;
    if(!first || clockOrigin || !tb321fu_desktop_direct() || !tb321fu_desktop() ||
       !PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof(seconds)) || seconds!=600)return;
    clockOrigin=first;
    thread_t thread=nullptr;
    if(kernel_thread_start(clockWorker,nullptr,&thread)==KERN_SUCCESS)thread_deallocate(thread);
    else __atomic_store_n(&clockDone,-1,__ATOMIC_RELEASE);
}
extern "C" void tb321fu_clock_report(unsigned id) {
    const int rc=__atomic_load_n(&clockDone,__ATOMIC_ACQUIRE);
    const auto &s=clockStats;
    if(rc!=1){printf("[TB321FU-EPSS] id=%u state=%d\n",id,rc);return;}
    printf("[TB321FU-EPSS] id=%u state=1 samples=%u first_ms=%u last_ms=%u bad=%u\n",
           id,s.tick,s.first,s.last,s.bad);
    for(unsigned d=0;d<4;++d) {
        const auto *r=s.ranges[d];
        printf("[TB321FU-EPSS-DOMAIN] d=%u cpus=%x w0=%u/%u/%u/%u/%u w1=%u/%u/%u/%u/%u w2=%u/%u/%u/%u/%u w3=%u/%u/%u/%u/%u\n",
            d,tb_clock::cpus(d),r[0].samples,r[0].missing,r[0].lo,r[0].hi,r[0].sum,
            r[1].samples,r[1].missing,r[1].lo,r[1].hi,r[1].sum,
            r[2].samples,r[2].missing,r[2].lo,r[2].hi,r[2].sum,
            r[3].samples,r[3].missing,r[3].lo,r[3].hi,r[3].sum);
    }
}
