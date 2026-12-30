// SPDX-License-Identifier: MIT
// A single descriptor check for TSENS0. No sensor data access or CPU load.
#if defined(TB321FU_CPU_SENSOR_MAP)
#define TB321FU_TSENS_STR_HELPER(x) #x
#define TB321FU_TSENS_STR(x) TB321FU_TSENS_STR_HELPER(x)
namespace tb_cpu_sensor_map {
static_assert(TB321FU_CPU_SENSOR_MAP>0 && TB321FU_CPU_SENSOR_MAP<=99999999);
static constexpr uint64_t physical=0x0c228000;
static constexpr uint32_t span=0x1ff;
static constexpr uint64_t rate=19200000;
static_assert(!(physical&16383) && span<16384);
enum : int { idle=0, pending=1, mapped=2, creation=-1, timer=-2, outside=-3, mapping=-4, overrun=-5 };
static int state=idle;
static uint64_t started=0;
static uint32_t atMs=0, elapsedUs=0;

static bool allowed(unsigned seconds) {
    if (seconds!=120) return false;
    unsigned v=0;
    auto arg=[&](const char *key) {return PE_parse_boot_argn(key,&v,sizeof v);};
    if (!arg("tb321fu-sample") || v!=TB321FU_CPU_SENSOR_MAP ||
        !arg("tb321fu-capture-sec") || v!=120 || !arg("ramoops_reset") || v!=1 ||
        !arg("tb321fu-bl") || v!=3 || !arg("vsync") || v!=60 ||
        !arg("tb321fu-wdt-pet") || v!=1) return false;
    const char *const conflicts[]={"tb321fu-desktop","tb-dpu","tb-wcn","tb-spf","tb-dsp",
        "tb-imu","tb-bat","tb-usb","tb-bt","tb321fu-vm-diag","tb321fu-exc-diag","adsp-fw",
        "tb-audio-stream","sensor-trace"};
    for (const char *key:conflicts) if (arg(key)) return false;
    return true;
}

static bool descriptor() {
    IODeviceMemory *region=IODeviceMemory::withRange(physical,span);
    if (!region) return false;
    OSSharedPtr<IOMemoryMap> mappingRef(
        region->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapInhibitCache),OSNoRetain);
    region->release();
    return mappingRef && mappingRef->getLength()==span && mappingRef->getPhysicalAddress()==physical;
}

static int delayed(uint64_t frequency) {
    if (!started || frequency!=rate) return timer;
    IOSleep(50000);
    const uint64_t t=now();
    if (t<=started || t-started<49*rate || t-started>60*rate) return outside;
    atMs=static_cast<uint32_t>((t-started)/(rate/1000));
    if (!descriptor()) return mapping;
    const uint64_t post=now();
    if (post<t || post-t>rate/100) return overrun;
    elapsedUs=static_cast<uint32_t>(((post-t)*1000000+rate-1)/rate);
    return mapped;
}

static void runner(void *, wait_result_t) {
    uint64_t frequency=0;
    __asm__ volatile("mrs %0,cntfrq_el0":"=r"(frequency));
    const int result=delayed(frequency);
    __atomic_store_n(&state,result,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}

static void begin(unsigned seconds) {
    if (!allowed(seconds)) return;
    int zero=idle;
    if (!__atomic_compare_exchange_n(&state,&zero,pending,false,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE)) return;
    started=now();
    thread_t job=nullptr;
    if (kernel_thread_start(runner,nullptr,&job)==KERN_SUCCESS) thread_deallocate(job);
    else __atomic_store_n(&state,creation,__ATOMIC_RELEASE);
}

static void report() {
    const int rc=__atomic_load_n(&state,__ATOMIC_ACQUIRE);
    if (rc==idle) return;
    const bool ready=rc==mapped;
    printf("[TB321FU-TSENS-MAP] id=" TB321FU_TSENS_STR(TB321FU_CPU_SENSOR_MAP)
           " mode=1 state=%d at_ms=%u us=%u reads=0 writes=0\n",
           rc,ready?atMs:0u,ready?elapsedUs:0u);
}
}
#undef TB321FU_TSENS_STR
#undef TB321FU_TSENS_STR_HELPER
#endif
