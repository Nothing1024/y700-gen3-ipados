// SPDX-License-Identifier: MIT
// Include in the private 120 s display translation unit only.
#if defined(TB_CPU_SENSOR_ID) && defined(TB_CPU_SENSOR_MODE)
#include "Tb321fuCpuSensor.h"
namespace tb_cpu_sensor {
static_assert(TB_CPU_SENSOR_ID>0 && TB_CPU_SENSOR_ID<=99999999);
static_assert(TB_CPU_SENSOR_MODE==mapOnly || TB_CPU_SENSOR_MODE==singleStatus);
struct Window {
    OSSharedPtr<IOMemoryMap> mappingRef;
    const volatile uint32_t *words=nullptr;
    bool attach(uint64_t where,unsigned length) {
        if (where!=physical || length!=span) return false;
        IODeviceMemory *region=IODeviceMemory::withRange(physical,span);
        if (!region) return false;
        mappingRef=OSSharedPtr<IOMemoryMap>(
            region->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapInhibitCache),OSNoRetain);
        region->release();
        if (!mappingRef || mappingRef->getLength()!=span ||
            mappingRef->getPhysicalAddress()!=physical) return false;
        const uintptr_t va=mappingRef->getVirtualAddress();
        if (!va || (va&3u) || va>UINTPTR_MAX-span) return false;
        words=reinterpret_cast<const volatile uint32_t *>(va);
        return true;
    }
    __attribute__((noinline)) uint32_t status() const { return words[offset/4]; }
};
static int state=idle;
static Reading sample;
static uint64_t started=0;
static int delayed() {
    uint64_t frequency=0;
    __asm__ volatile("mrs %0,cntfrq_el0":"=r"(frequency));
    if (frequency!=rate) return timer;
    IOSleep(50000);
    Window bus;
    return once<TB_CPU_SENSOR_MODE>(sample,started,frequency,bus,now);
}
static void runner(void *, wait_result_t) {
    const int result=delayed();
    __atomic_store_n(&state,result,__ATOMIC_RELEASE);
    (void)thread_terminate(current_thread());
}
static void begin(unsigned seconds) {
    const auto arg=[](const char *key,unsigned &v) {return PE_parse_boot_argn(key,&v,sizeof v);};
    if (!allowed(TB_CPU_SENSOR_ID,seconds,arg)) return;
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
    if (rc==pending || rc==creation) {
        printf("[TB321FU-TSENS] id=%u mode=%u state=%d\n",unsigned(TB_CPU_SENSOR_ID),unsigned(TB_CPU_SENSOR_MODE),rc);
        return;
    }
    printf("[TB321FU-TSENS] id=%u mode=%u state=%d at_ms=%u us=%u n=%u valid=%u mc=%d flags=%x\n",
           unsigned(TB_CPU_SENSOR_ID),unsigned(TB_CPU_SENSOR_MODE),rc,sample.atMs,sample.elapsedUs,
           sample.sampled,sample.valid,sample.mc,sample.flags);
}
}
#endif
