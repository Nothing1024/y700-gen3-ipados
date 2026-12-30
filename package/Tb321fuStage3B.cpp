// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU board service, watchdog keepalive and timed RAM-boot diagnostics.
#include <IOKit/IOService.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOLib.h>
#if defined(TB321FU_FENCE_STATUS) && TB321FU_FENCE_STATUS==1
#include "Tb321fuFenceStatus.h"
#endif
#include <libkern/libkern.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <pexpert/pexpert.h>
#include "Tb321fuProfile.h"
extern "C" int tb321fu_display_job(int,volatile int **,volatile int **);
#if defined(TB321FU_CA_JOB_TEST)
#define TB_JOB_STRING_(x) #x
#define TB_JOB_STRING(x) TB_JOB_STRING_(x)
static volatile int displayJobStage=0,displayJobStatus=-1;
extern "C" int tb321fu_display_job(int files,volatile int **stage,volatile int **status) {
    if(files!=6 || !stage || !status || !tb321fu_display_job_allowed())return 0;
    *stage=&displayJobStage;
    *status=&displayJobStatus;
    return 1;
}
#else
// The static XNU link needs a definition even for a weak import.
extern "C" int tb321fu_display_job(int,volatile int **,volatile int **) {return 0;}
#endif
#include "Tb321fuBootTiming.h"
#if defined(TB321FU_CORE_QUERY)
#include "Tb321fuCoreAffinity.h"
#if defined(TB321FU_CORE_ENTRY)
#include "Tb321fuCoreEntry.h"
#endif
#include "Tb321fuReturnCaps.h"
#endif
#include "Tb321fuPerformance.h"
#if defined(TB321FU_FRAME_TIME_TEST)
#include "Tb321fuFrameTime.h"
static tb_frame::Recorder frameTime{};
extern "C" void tb321fu_frame_confirm(uint64_t tick) {frameTime.event(tb_frame::Recorder::Confirm,tick);}
extern "C" void tb321fu_frame_wait(unsigned us) {frameTime.event(tb_frame::Recorder::Wait,us);}
extern "C" void tb321fu_frame_wake(bool irq) {
    frameTime.event(irq?tb_frame::Recorder::Irq:tb_frame::Recorder::Timeout);
}
#endif
#include <kern/thread.h>
#include <mach/vm_param.h>
#include <sys/types.h>
#if defined(TB321FU_VIDEO_RESOURCES) && TB321FU_VIDEO_RESOURCES==1
#include "Tb321fuVideoResources.inc"
#endif

extern "C" {
extern unsigned int tb321fu_exc_diag;
extern uint32_t tb321fu_timebase_source[8];
extern volatile int sheng_watchdog_policy_status;
void tb321fu_bl_start(void);
void tb321fu_display_sample(unsigned);
void tb321fu_display_report(void);
void tb321fu_display_stats(void);
void tb321fu_orient_state_report(uint64_t);
void tb321fu_clock_start(uint64_t);
void tb321fu_clock_report(unsigned);
void tb321fu_gpu_beats(uint64_t);
extern volatile uint32_t native_legacy_direct[14];
int ml_get_max_cpu_number(void);
struct processor *cpu_to_processor(int);
void processor_cpu_load_info(struct processor *,uint32_t *);
void tb321fu_scan_finish(void);
void tb321fu_ramoops_brief(const uint32_t *);
void tb321fu_display_brief(uint32_t *);
void tb321fu_wcn_sample(unsigned,unsigned);
void tb321fu_wcn_report(void);
void tb321fu_usb_sample(unsigned);
void tb321fu_usb_progress(unsigned);
void tb321fu_usb_report(void);
void tb321fu_usb_finish(void);
void tb321fu_lpass_sample(unsigned);
void tb321fu_lpass_report(uint32_t *);
void tb321fu_lpass_start(unsigned);
void tb321fu_bl_report(void);
extern uint32_t vm_page_pages;
extern unsigned int vm_page_free_count, vm_page_wire_count;
extern unsigned long gPhysBase, gPhysSize;

extern volatile uint32_t armcpu_gic_ready;
extern volatile uint32_t armcpu_gic_stride;
extern volatile uint64_t armcpu_ipi_sent;
extern volatile uint64_t armcpu_ipi_interrupts;
extern volatile uint32_t armcpu_core_timer[8];
extern volatile uint32_t armcpu_core_sgi[8];
extern volatile uint32_t armcpu_smp_requested;
extern volatile uint32_t armcpu_smp_running;
extern volatile uint32_t armcpu_smp_conduit;
extern volatile uint32_t armcpu_smp_step[8];
extern volatile uint32_t armcpu_smp_fail[8];
extern volatile int32_t  armcpu_smp_psci_rc[8];
extern volatile uint32_t armcpu_cpu_init_completed;

extern volatile uint32_t native_legacy_stage;
extern volatile int native_legacy_meta_status;
extern volatile uint32_t native_legacy_init_result, native_legacy_start_result, native_legacy_probe_match;
extern volatile int native_legacy_surface_status;
extern volatile uint32_t native_legacy_surface_found;
extern volatile uint64_t native_legacy_gop_physical, native_legacy_gop_bytes;
extern volatile uint32_t native_legacy_gop_width, native_legacy_gop_height;
extern volatile uint32_t native_legacy_dt_attached;
extern volatile int native_legacy_unit_scale_status;
extern volatile uint32_t native_legacy_chosen_scale;
extern volatile uint32_t native_legacy_pm_stage;

extern volatile uint32_t native_keyevents_stage;
extern volatile int native_keyevents_status;
extern volatile uint32_t native_aks_devid_len;
extern bool native_aks_state_enabled(void);
extern uint32_t native_aks_lock_state(void);

extern volatile uint32_t native_ram_block_ready;
extern volatile uint64_t native_ram_block_bytes;

extern volatile uint32_t native_verified_root_status;
extern volatile uint64_t native_verified_root_block_count;

extern int nprocs;
extern volatile uint64_t native_ufs_block_reads;
extern volatile uint64_t native_ufs_block_failures;
extern volatile uint32_t native_ufs_blocks_published;
extern void native_ufs_stats_text(char *out, size_t size);
extern volatile uint32_t native_legacy_surfaces[14];
extern volatile uint32_t native_legacy_swapstat[16];
extern volatile uint64_t native_gop_transfers;
extern volatile uint64_t native_legacy_gop_virtual, native_legacy_gop_bytes;
extern volatile uint64_t native_legacy_copy_n;
extern volatile uint32_t native_legacy_transfer_calls, native_legacy_retired_frames;
extern volatile uint32_t native_legacy_pm_ordinal;

extern volatile uint32_t native_touch_stage_done, native_touch_frames, native_touch_hid_reports;
extern volatile int native_touch_error;
extern volatile uint32_t native_touch_irq_stats[4];
extern volatile int32_t native_buttons_stats[10];
extern volatile uint32_t native_hid_stage, native_hid_input_events[8];
extern volatile uint32_t native_touch_edge_stats[4];
extern volatile uint32_t tb321fu_gpu_stage;
extern volatile uint32_t tb321fu_gpu_prereq_mask;
extern void tb321fu_start_gpu_bringup(void);
extern void tb321fu_gpu_dump_report(void);
extern uint32_t native_adreno_publish_stats(uint32_t *closed);
extern bool native_adreno_fences(uint32_t *submitted, uint32_t *retired);

extern void tb321fu_ramoops_flush(void);
extern void tb321fu_warm_reset(void);
#if defined(TB321FU_CAPTURE_WARM)
#if !defined(TB321FU_CORE_QUERY) || TB321FU_CAPTURE_WARM!=1
#error The initial warm return requires the 120 second CPU observation
#endif
extern void tb321fu_capture_warm(uint32_t sample,uint32_t seconds);
#endif
}

#include "Tb321fuDataReady.inc"
static void reportCpu(){
    unsigned started=0,timers=0,ipi=0,refused=0,pending=0;
    for(unsigned cpu=0;cpu<8;cpu++){
        const unsigned bit=1u<<cpu;
        if(armcpu_core_timer[cpu])timers|=bit;
        if(armcpu_core_sgi[cpu])ipi|=bit;
        if(!cpu)continue;
        if(armcpu_smp_step[cpu]==7)started|=bit;
        if(armcpu_smp_psci_rc[cpu])refused|=bit;
        if(armcpu_smp_fail[cpu])pending|=bit;
    }
    printf("[TB321FU-SMP] req=%u edge=%u running=%u started=%x timer=%x ipi=%x psci=%x failed=%x\n",
           armcpu_smp_requested,armcpu_cpu_init_completed,armcpu_smp_running,started,timers,ipi,refused,pending);
    if(started!=0xfe || timers!=0xff || ipi!=0xff || refused || pending || armcpu_smp_running!=7){
        for(unsigned cpu=1;cpu<8;cpu++)
            printf("[TB321FU-CORE] cpu=%u step=%u rc=%d fail=%u timer=%u ipi=%u\n",cpu,armcpu_smp_step[cpu],
                armcpu_smp_psci_rc[cpu],armcpu_smp_fail[cpu],armcpu_core_timer[cpu],armcpu_core_sgi[cpu]);
    }
}

static inline uint64_t tb321fu_smc_wdt(uint64_t fid, uint64_t a1, uint64_t a2) {
    register uint64_t x0 __asm__("x0") = fid;
    register uint64_t x1 __asm__("x1") = a1;
    register uint64_t x2 __asm__("x2") = a2;
    register uint64_t x3 __asm__("x3") = 0;
    __asm__ volatile ("smc #0" : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
        :: "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x16", "x17", "memory");
    return x0;
}

class Tb321fuStage3A : public IOService {
    OSDeclareDefaultStructors(Tb321fuStage3A)
public:
    virtual bool start(IOService *provider) override;
    static void reportThread(void *arg, wait_result_t);
    static void keepaliveThread(void *arg, wait_result_t);
};

OSDefineMetaClassAndStructors(Tb321fuStage3A, IOService)

#if defined(TB321FU_LPASS)
extern "C" void tb321fu_motion_progress(unsigned,unsigned);
extern "C" void tb321fu_motion_epoch(uint64_t);
#endif

#if defined(TB321FU_CPU_START_TIMING)
static tb_timing::CoreTimes coreTimes{};
extern "C" void tb321fu_cpu_mark(unsigned cpu,unsigned phase){
    uint64_t tick;
    __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(tick)::"memory");
    coreTimes.record(cpu,phase,tick);
}
static void reportCoreTimes(unsigned sample,unsigned t){
#if defined(TB321FU_CORE_ENTRY)
    tb_cpu::reportArmEntry(sample,t);
#endif
    for(unsigned cpu=1;cpu<=7;cpu++) {
        unsigned long long v[5]={};
        for(unsigned j=0;j<5;j++)v[j]=coreTimes.read(cpu,j);
        printf("[TB321FU-CORE-TIME] id=%u t=%u cpu=%u ticks=%llu/%llu/%llu/%llu/%llu\n",
               sample,t,cpu,v[0],v[1],v[2],v[3],v[4]);
    }
}
#endif

#if defined(TB321FU_CORE_QUERY)
static void reportCoreSurvey(const tb_cpu::Survey &s,unsigned sample){
    printf("[TB321FU-CORE-STATE] id=%u t=35 version=%x support=%d queried=%x valid=%x state=%d/%d/%d/%d/%d/%d/%d\n",
           sample,s.version,s.support,s.queried,s.valid,s.states[1],s.states[2],s.states[3],s.states[4],
           s.states[5],s.states[6],s.states[7]);
}
#endif

// Snapshot the local control register once, on the CPU that owns it. Bit 31
// is a software validity flag. No event-stream or timer writes here.
static uint32_t firstControl[8];
extern "C" void tb321fu_core_timebase(unsigned cpu,unsigned control){
    if(cpu>=8)return;
    uint32_t missing=0;
    __atomic_compare_exchange_n(firstControl+cpu,&missing,(control&0x203ffU)|0x80000000U,
                                false,__ATOMIC_RELEASE,__ATOMIC_RELAXED);
}
// Called by the existing processor_start helpers. A bit is set only after
// the result has been published. Zero with a clear bit is not success.
static int32_t processorResult[8];
static unsigned processorReturned;
extern "C" void tb321fu_processor_result(unsigned cpu,int rc){
    if(!cpu || cpu>=8)return;
    __atomic_store_n(processorResult+cpu,rc,__ATOMIC_RELAXED);
    __atomic_fetch_or(&processorReturned,1u<<cpu,__ATOMIC_RELEASE);
}
static tb_timing::CoreStart readCoreStart(){
    tb_timing::CoreStart s{};
    s.request=armcpu_smp_requested;
    s.edge=armcpu_cpu_init_completed;
    s.running=__atomic_load_n(&armcpu_smp_running,__ATOMIC_RELAXED);
    s.returned=__atomic_load_n(&processorReturned,__ATOMIC_ACQUIRE);
    for(unsigned i=0;i<8;++i){
        const unsigned bit=1u<<i;
        if(__atomic_load_n(firstControl+i,__ATOMIC_ACQUIRE)>>31)s.seen|=bit;
        if(armcpu_core_timer[i])s.timer|=bit;
        if(!i)continue;
        if(armcpu_smp_step[i]==7)s.started|=bit;
        if(armcpu_smp_psci_rc[i])s.psci|=bit;
        if(armcpu_smp_fail[i])s.failed|=bit;
    }
    return s;
}
static void reportCoreStart(unsigned id,unsigned t,const tb_timing::CoreStart &s){
    printf("[TB321FU-CPU-PATH] id=%u t=%u req=%u edge=%u running=%u seen=%x timer=%x returned=%x conduit=%u step=%u/%u/%u/%u/%u/%u/%u\n",
           id,t,s.request,s.edge,s.running,s.seen,s.timer,s.returned,armcpu_smp_conduit,
           armcpu_smp_step[1],armcpu_smp_step[2],armcpu_smp_step[3],armcpu_smp_step[4],
           armcpu_smp_step[5],armcpu_smp_step[6],armcpu_smp_step[7]);
    if(!s.ready() || t==15){
        int rc[8]={};
        for(unsigned i=1;i<8;++i)if(s.returned&(1u<<i))
            rc[i]=__atomic_load_n(processorResult+i,__ATOMIC_RELAXED);
        printf("[TB321FU-CPU-RC] id=%u t=%u helper=%d/%d/%d/%d/%d/%d/%d psci=%d/%d/%d/%d/%d/%d/%d fail=%u/%u/%u/%u/%u/%u/%u\n",
               id,t,rc[1],rc[2],rc[3],rc[4],rc[5],rc[6],rc[7],
               armcpu_smp_psci_rc[1],armcpu_smp_psci_rc[2],armcpu_smp_psci_rc[3],armcpu_smp_psci_rc[4],
               armcpu_smp_psci_rc[5],armcpu_smp_psci_rc[6],armcpu_smp_psci_rc[7],
               armcpu_smp_fail[1],armcpu_smp_fail[2],armcpu_smp_fail[3],armcpu_smp_fail[4],
               armcpu_smp_fail[5],armcpu_smp_fail[6],armcpu_smp_fail[7]);
    }
}
static void reportTimebase(unsigned t,unsigned id){
    unsigned words[8],valid=0;
    for(unsigned c=0;c<8;++c){
        const unsigned first=__atomic_load_n(firstControl+c,__ATOMIC_ACQUIRE);
        valid|=(first>>31)<<c;
        words[c]=first&0x203ffU;
    }
    printf("[TB321FU-TIMEBASE] id=%u t=%u seen=%x cpu=%x/%x/%x/%x/%x/%x/%x/%x\n",
           id,t,valid,words[0],words[1],words[2],words[3],words[4],words[5],words[6],words[7]);
    unsigned seen=0,changed=0;
    for(unsigned c=0;c<8;++c){
        const unsigned original=tb321fu_timebase_source[c];
        seen|=(original>>31)<<c;
        words[c]=original&0x203ffU;
        if((original&0x200b0U)!=0)changed|=1u<<c;
    }
    printf("[TB321FU-EVENT-INIT] id=%u t=%u seen=%x changed=%x cpu=%x/%x/%x/%x/%x/%x/%x/%x\n",
           id,t,seen,changed,words[0],words[1],words[2],words[3],words[4],words[5],words[6],words[7]);
}

// Slow boots have been seen with and without USB. Keep enough early
// progress in the tail of the RAM log to tell them apart from a late reset.
// This is observational only. No retry, reset or change of watchdog policy.
namespace {
// Each XNU console write is bounded. Separate the transfer count from
// interrupt timing so the end of the line cannot erase the next log tag.
static void logStorage(unsigned id,unsigned t,bool slow) {
    char stats[512]={};
    native_ufs_stats_text(stats,sizeof stats);
    char *timing=nullptr;
    for(unsigned i=0;i+6<sizeof stats && stats[i];++i) {
        if(!strncmp(stats+i," irqs=",6)) {
            stats[i]=0;
            timing=stats+i+1;
            break;
        }
    }
    if(slow)printf("[TB321FU-BOOT-IO] id=%u t=%u %.200s\n",id,t,stats);
    else printf("[TB321FU-UFS] %.222s\n",stats);
    if(timing)printf("[TB321FU-UFS-IRQ] id=%u t=%u %.200s\n",id,t,timing);
}
struct TimedBootHistory {
    struct Point {
        unsigned procs,reads,retired;
    } at[10];
    void sample(unsigned t,unsigned id) {
        if(t<5 || t>80 || t%5)return;
        const unsigned reads=static_cast<unsigned>(native_ufs_block_reads);
        if(t<=50)at[t/5-1]={static_cast<unsigned>(nprocs),reads,
                             static_cast<unsigned>(native_legacy_retired_frames)};
        const bool slow=(t==20 && reads<40000) || (t==35 && reads<100000) ||
            (t>=40 && t%10==0 && (reads<225000 || !native_legacy_retired_frames));
        if(!slow)return;
        logStorage(id,t,true);
    }
    void report() const {
        for(unsigned n=0;n<10;n+=5) {
            const auto *a=&at[n];
            printf("[TB321FU-BOOT] t=%u step=5 procs/reads/frames=%u/%u/%u,%u/%u/%u,%u/%u/%u,%u/%u/%u,%u/%u/%u\n",
                5*(n+1),a[0].procs,a[0].reads,a[0].retired,
                a[1].procs,a[1].reads,a[1].retired,a[2].procs,a[2].reads,a[2].retired,
                a[3].procs,a[3].reads,a[3].retired,a[4].procs,a[4].reads,a[4].retired);
        }
    }
};
static TimedBootHistory timedHistory{};
static tb_perf::Windows performance{};
#if defined(TB321FU_FRAME_TIME_TEST)
static tb_perf::Activity activity{};
static void reportActivity(unsigned sample) {
    printf("[TB321FU-ACTIVITY] id=%u points=%u valid=%u mask=%08x/%08x/%08x/%08x\n",
           sample,activity.count,unsigned(activity.valid()),activity.mask[0],activity.mask[1],
           activity.mask[2],activity.mask[3]);
    if(!activity.valid())return;
    for(unsigned which=0;which<2;++which) {
        const auto &period=which?activity.active:activity.idle;
        if(!period.start)continue;
        const auto &a=period.begin,&b=period.end;
        int busy[8];
        for(unsigned i=0;i<8;++i)busy[i]=b.busyPermille(a,i);
        printf("[TB321FU-ACTIVITY-SPAN] id=%u active=%u start=%u ms=%llu cpu=%d/%d/%d/%d/%d/%d/%d/%d touch=%u flips=%u waits=%u wait_us=%u ge8ms=%u\n",
               sample,which,period.start,(unsigned long long)((b.tick-a.tick)/19200),
               busy[0],busy[1],busy[2],busy[3],busy[4],busy[5],busy[6],busy[7],
               b.touch-a.touch,b.flips-a.flips,b.waits-a.waits,b.waitUs-a.waitUs,b.ge8ms-a.ge8ms);
    }
}
#endif
// Summarize at the end so early intervals survive the 32 KiB log wrap.
// A wait start and its completion can fall in different intervals.
static void reportPerformance(unsigned sample) {
    tb321fu_clock_report(sample);
#if defined(TB321FU_FRAME_TIME_TEST)
    const bool valid=frameTime.finish();
    reportActivity(sample);
#endif
    for(unsigned w=0;w<2;++w) {
        const auto &a=performance.p[w], &b=performance.p[w+1];
        if(!a.tick || b.tick<=a.tick)continue;
        int busy[8];
        for(unsigned i=0;i<8;++i)busy[i]=b.busyPermille(a,i);
        printf("[TB321FU-SCAN-PERF] id=%u t=%u-%u ms=%llu busy_permille=%d/%d/%d/%d/%d/%d/%d/%d touch=%u flips=%u waits=%u wait_us=%u ge8ms=%u\n",
               sample,60+w*30,90+w*30,(unsigned long long)((b.tick-a.tick)/19200),
               busy[0],busy[1],busy[2],busy[3],busy[4],busy[5],busy[6],busy[7],
               b.touch-a.touch,b.flips-a.flips,b.waits-a.waits,b.waitUs-a.waitUs,b.ge8ms-a.ge8ms);
#if defined(TB321FU_FRAME_TIME_TEST)
        if(valid){
            const auto &f=frameTime.spans[w];
            printf("[TB321FU-FRAME-TIME] id=%u t=%u-%u n=%u span_us=%u peak_us=%u best=%u gaps=%u/%u/%u/%u/%u/%u/%u wait_us=%u wait_peak=%u waits=%u/%u/%u/%u/%u irq=%u timeout=%u\n",
                   sample,60+w*30,90+w*30,f.confirmed,f.elapsed(),f.peak,f.best,
                   f.gaps[0],f.gaps[1],f.gaps[2],f.gaps[3],f.gaps[4],f.gaps[5],f.gaps[6],
                   f.waitUs,f.waitPeak,f.waits[0],f.waits[1],f.waits[2],f.waits[3],f.waits[4],f.irq,f.timeout);
        }else printf("[TB321FU-FRAME-TIME] id=%u invalid\n",sample);
#endif
    }
    printf("[TB321FU-SCAN-WAIT] id=%u total_us=%u peak_us=%u ge8ms=%u\n",
           sample,native_legacy_direct[10],native_legacy_direct[11],native_legacy_direct[13]);
}
static tb_timing::Watch petWatch{};
static uint64_t hardwareTicks(){
    uint64_t value;
    __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(value)::"memory");
    return value;
}
static void reportInterval(unsigned t,unsigned id,bool last){
    const auto &w=petWatch;
    if(last || t==35)reportTimebase(t,id);
    printf("[TB321FU-%s] id=%u t=%u real=%llums gap=%llums peak=%llums at=%u samples=%u bad=%u pet=%llx policy=%d smp=%u timer=%x/%x stage=%d\n",
           last?"TIMING":"INTERVAL",id,t,(unsigned long long)w.realMs(),(unsigned long long)w.gapMs(),
           (unsigned long long)w.peakMs(),w.at,w.samples,w.invalid,(unsigned long long)w.errors,
           sheng_watchdog_policy_status,armcpu_smp_running,w.timer,w.ever,native_owner_data_stage);
}
}
void Tb321fuStage3A::keepaliveThread(void *, wait_result_t) {
    unsigned captureSec = 0;
    PE_parse_boot_argn("tb321fu-capture-sec", &captureSec, sizeof(captureSec));
    unsigned doReset = 0;
    PE_parse_boot_argn("ramoops_reset", &doReset, sizeof(doReset));

    uint64_t disRc = tb321fu_smc_wdt(0x86000005ULL, 2ULL, 0ULL);
    uint64_t petRc = tb321fu_smc_wdt(0x86000007ULL, 0ULL, 0ULL);
    if(captureSec){
        uint64_t hz;
        __asm__ volatile("mrs %0,cntfrq_el0":"=r"(hz));
        petWatch.begin(hardwareTicks(),hz,petRc|disRc);
    }
    printf("[TB321FU-WDT] keepalive active (dis=0x%llx pet0=0x%llx capture=%us reset=%u)\n",
           static_cast<unsigned long long>(disRc),
           static_cast<unsigned long long>(petRc), captureSec, doReset);
    tb321fu_ramoops_flush();

    // Mark each sample even when the 32 KiB ring has wrapped over the boot log.
    unsigned sample = 0;
    PE_parse_boot_argn("tb321fu-sample", &sample, sizeof(sample));
    const bool desktop=tb321fu_desktop();
    const bool directDesktop=desktop && tb321fu_desktop_direct();
#if defined(TB321FU_LPASS)
#if defined(TB321FU_ORIENTATION_TIME_TEST)
    if((directDesktop && captureSec==600) ||
       (desktop && captureSec==180 && tb321fu_desktop_scanout()))
        tb321fu_motion_epoch(petWatch.first);
#else
    if(directDesktop && captureSec==600)tb321fu_motion_epoch(petWatch.first);
#endif
#endif
#if defined(TB321FU_CORE_QUERY)
    tb_cpu::Survey survey{};
    tb_return::Capabilities capabilities{};
#endif
    tb_timing::CoreStart initial{};
    const bool guarded=directDesktop || captureSec>=30;
    bool enableWorkers=!guarded;
#if defined(TB321FU_FENCE_STATUS) && TB321FU_FENCE_STATUS==1
    static tb_fence::History fenceHistory{};
#endif
    unsigned elapsed = 0;
    while (true) {
        IOSleep(5000);
        elapsed += 5;
        if(captureSec)timedHistory.sample(elapsed,sample);
        // Decide only once, for the timed and stay-on variants alike. Never
        // retry a failed CPU start or change the watchdog/reset schedule.
        if(guarded && (elapsed==5 || elapsed==15 ||
           (elapsed<=90 && elapsed>=20 && (elapsed==35 || elapsed%10==0)))){
            const auto state=readCoreStart();
            if(elapsed==15){initial=state;enableWorkers=initial.ready();}
            if(elapsed==15 || !state.ready() || !enableWorkers)
                reportCoreStart(sample,elapsed,state);
#if defined(TB321FU_CPU_START_TIMING)
            if(!enableWorkers && (elapsed==35 || elapsed==60))reportCoreTimes(sample,elapsed);
#if defined(TB321FU_CORE_QUERY)
            if(captureSec==120 && sample && elapsed==35){
                survey.observe(armcpu_smp_conduit,state.returned,tb321fu_smc_wdt);
                if(enableWorkers)capabilities.observe(armcpu_smp_conduit,survey.version,survey.valid,tb321fu_smc_wdt);
                else reportCoreSurvey(survey,sample);
            }
#endif
#endif
        }
#if defined(TB321FU_BT_POWER) && TB321FU_BT_POWER==11
        if (enableWorkers && captureSec == 120 && (elapsed == 20 || elapsed == 35 || elapsed == 100)) tb321fu_wcn_sample(captureSec,elapsed);
#elif TB321FU_WLFW_LATE
        if (enableWorkers && captureSec == 95 && (elapsed == 20 || elapsed == 35 || elapsed == 55)) tb321fu_wcn_sample(captureSec,elapsed);
#else
        if (enableWorkers && (elapsed == 20 || elapsed == 35 || elapsed == 40) && captureSec >= 60) tb321fu_wcn_sample(captureSec,elapsed);
#endif
        if (enableWorkers && elapsed == 20 && (captureSec >= 30 || directDesktop)) tb321fu_display_sample(captureSec);
        if (enableWorkers && captureSec >= 60 && elapsed + (directDesktop?30:5) == captureSec) tb321fu_scan_finish();
        if (enableWorkers && elapsed == 15 && (captureSec >= 40 || desktop)) tb321fu_lpass_sample(captureSec);
        if (enableWorkers && elapsed == 25 && (captureSec >= 85 || desktop)) tb321fu_lpass_start(captureSec);
        if (enableWorkers && elapsed == (tb321fu_desktop_usb()?45u:30u) && captureSec >= 40) tb321fu_usb_sample(captureSec);
        if (enableWorkers && elapsed>=45 && elapsed+10<captureSec) tb321fu_usb_progress(elapsed);
        if (enableWorkers && elapsed+10 == captureSec && captureSec >= 60) tb321fu_usb_finish();
#if defined(TB321FU_LPASS)
        if(captureSec && (elapsed==35 || elapsed==50)) tb321fu_motion_progress(elapsed,sample);
#endif
        uint64_t result=tb321fu_smc_wdt(0x86000007ULL, 0ULL, 0ULL);
        if(captureSec){
            petWatch.note(hardwareTicks(),elapsed,result,armcpu_core_timer);
#if defined(TB321FU_VIDEO_RESOURCES) && TB321FU_VIDEO_RESOURCES==1
            tb_video_resources::begin(sample,captureSec,elapsed,enableWorkers && !desktop &&
                doReset==1 && armcpu_smp_running==7 && !tb321fu_exc_diag && !petWatch.late() &&
                petWatch.samples==18 && petWatch.peakMs()<5500);
#endif
            if(directDesktop && enableWorkers && captureSec==600 && elapsed==40)
                tb321fu_clock_start(petWatch.first);
#if defined(TB321FU_FRAME_TIME_TEST)
            if(directDesktop && enableWorkers && captureSec==600 && tb_perf::Activity::due(elapsed)){
                const bool fixed=tb_perf::Windows::due(elapsed);
                if(fixed)frameTime.mark(elapsed);
                tb_perf::Point p;
                tb_perf::take(p,hardwareTicks(),native_touch_hid_reports,native_legacy_direct,
                              ml_get_max_cpu_number(),cpu_to_processor,processor_cpu_load_info);
                if(fixed)performance.p[(elapsed-60)/30]=p;
                activity.observe(elapsed,p);
            }
#else
            if(directDesktop && enableWorkers && captureSec==600 && tb_perf::Windows::due(elapsed)){
                performance.sample(elapsed,hardwareTicks(),native_touch_hid_reports,native_legacy_direct,
                                   ml_get_max_cpu_number(),cpu_to_processor,processor_cpu_load_info);
            }
#endif
            if(petWatch.late() || (elapsed>=20 && elapsed<=90 &&
               (elapsed==35 || (elapsed%10==0 && (!native_legacy_retired_frames ||
                native_ufs_block_reads<200000)))))
                reportInterval(elapsed,sample,false);
        }
        uint32_t fbLit = 0, fbCenter = 0, fbFirst = 0;
        uint64_t fbVa = native_legacy_gop_virtual;
        uint32_t fbW = native_legacy_gop_width, fbH = native_legacy_gop_height;
        uint64_t fbBytes = native_legacy_gop_bytes;
        if (fbVa != 0 && fbW >= 32 && fbH >= 32 && fbBytes >= static_cast<uint64_t>(fbW) * fbH * 4ULL) {
            const volatile uint32_t *fb = reinterpret_cast<const volatile uint32_t *>(fbVa);
            fbCenter = fb[(static_cast<uint64_t>(fbH / 2) * fbW) + (fbW / 2)];
            for (uint32_t gy = 0; gy < 32; ++gy) {
                uint32_t y = (gy * fbH) / 32;
                for (uint32_t gx = 0; gx < 32; ++gx) {
                    uint32_t x = (gx * fbW) / 32;
                    uint32_t px = fb[static_cast<uint64_t>(y) * fbW + x];
                    if ((px & 0x00ffffffU) != 0) {
                        ++fbLit;
                        if (fbFirst == 0) fbFirst = px;
                    }
                }
            }
        }
        uint32_t gpuClosed = 0, gpuOpen = native_adreno_publish_stats(&gpuClosed);
        uint32_t gpuSub = 0, gpuRet = 0;
#if defined(TB321FU_FENCE_STATUS) && TB321FU_FENCE_STATUS==1
        if(captureSec)fenceHistory.sample(elapsed,gpuOpen,&gpuSub,&gpuRet);
        else (void)native_adreno_fences(&gpuSub, &gpuRet);
#else
        (void)native_adreno_fences(&gpuSub, &gpuRet);
#endif
        printf("[TB321FU-LIVE t=%us] procs=%d free=%uMB ufs_pub=%u r=%llu f=%llu surf=%u/%u swap=%u/%u/%u copy=%llu ret=%u pm=%u/%u fb=%u/1024(%08x,%08x) tch=%u/%d(i%u:%u,fr%u,h%u) btn=%d(%u) hid=%u/e%u gpu=%x/%03x(%u/%u:%u/%u)\n",
               elapsed, nprocs, (vm_page_free_count * 4U) >> 10,
               native_ufs_blocks_published,
               static_cast<unsigned long long>(native_ufs_block_reads),
               static_cast<unsigned long long>(native_ufs_block_failures),
               native_legacy_surfaces[0], native_legacy_surfaces[1],
               native_legacy_swapstat[0], native_legacy_swapstat[1], native_legacy_swapstat[11],
               static_cast<unsigned long long>(native_legacy_copy_n),
               native_legacy_retired_frames,
               native_legacy_pm_stage, native_legacy_pm_ordinal,
               fbLit, fbCenter, fbFirst,
               native_touch_stage_done, native_touch_error,
               native_touch_irq_stats[0], native_touch_irq_stats[1],
               native_touch_frames, native_touch_hid_reports,
               native_buttons_stats[0], native_buttons_stats[1],
               native_hid_stage, native_touch_edge_stats[0],
               tb321fu_gpu_stage, tb321fu_gpu_prereq_mask, gpuOpen, gpuClosed, gpuSub, gpuRet);
        tb321fu_ramoops_flush();
        if (captureSec > 0 && elapsed >= captureSec) {
            printf("[TB321FU-MEM] id=%u page=%u base=0x%lx bytes=0x%lx max=0x%llx pages=%u free=%u wired=%u smp=%u diag=%u\n",
                   sample, static_cast<unsigned>(PAGE_SIZE), gPhysBase, gPhysSize,
                   static_cast<unsigned long long>(max_mem), vm_page_pages,
                   vm_page_free_count, vm_page_wire_count, armcpu_smp_running, tb321fu_exc_diag);
            reportCpu();
#if defined(TB321FU_CPU_START_TIMING)
            reportCoreTimes(sample,elapsed);
#if defined(TB321FU_CORE_QUERY)
            if(enableWorkers){
                reportCoreSurvey(survey,sample);
                printf("[TB321FU-RETURN-CAPS] id=%u t=35 version=%x asked=%u warm=%d allowed=%u\n",
                       sample,survey.version,(unsigned)capabilities.asked,capabilities.warm,
                       (unsigned)capabilities.available());
            }
#endif
#endif
            if(guarded){
                const auto &s=initial;
                printf("[TB321FU-WORKERS] id=%u seconds=%u allow=%u\n",sample,captureSec,(unsigned)enableWorkers);
                printf("[TB321FU-CPU-GATE] id=%u t=15 allow=%u req=%u edge=%u running=%u seen=%x started=%x timer=%x returned=%x psci=%x fail=%x\n",
                       sample,(unsigned)enableWorkers,s.request,s.edge,s.running,s.seen,s.started,
                       s.timer,s.returned,s.psci,s.failed);
                if(!enableWorkers)reportCoreStart(sample,elapsed,readCoreStart());
            }
            reportInterval(elapsed,sample,true);
            reportData();
            logStorage(sample,elapsed,false);
            timedHistory.report();
            tb321fu_bl_report();
            tb321fu_display_report();
            tb321fu_display_stats();
            tb321fu_orient_state_report(petWatch.first);
            if(directDesktop && enableWorkers && captureSec==600){
                reportPerformance(sample);
                tb321fu_gpu_beats(petWatch.first);
#if defined(TB321FU_CA_JOB_TEST)
                printf("[TB321FU-CA-JOB] id=" TB_JOB_STRING(TB321FU_CA_JOB_TEST)
                       " stage=%d status=%d files=%d\n",displayJobStage,displayJobStatus,displayJobStage?6:0);
#endif
            }
            tb321fu_wcn_report();
            tb321fu_usb_report();
            if(tb321fu_desktop_usb())printf("[TB321FU-DESKTOP] profile=2\n");
            else if(directDesktop)printf("[TB321FU-DESKTOP] profile=4\n");
            else if(desktop && tb321fu_desktop_scanout())printf("[TB321FU-DESKTOP] profile=3\n");
            else if(desktop)printf("[TB321FU-DESKTOP] profile=1\n");
            tb321fu_lpass_report(nullptr);
#if defined(TB321FU_FENCE_STATUS) && TB321FU_FENCE_STATUS==1
            printf("[TB321FU-FENCE-READS] id=%u t=%u step=5 n=%u overflow=%u states=%s\n",
                   sample,elapsed,fenceHistory.n,unsigned(fenceHistory.invalidLength),fenceHistory.reads);
#endif
            tb321fu_gpu_dump_report();
            tb321fu_ramoops_flush();
            if (doReset != 0) {
#if defined(TB321FU_CAPTURE_WARM)
                const bool warm=sample && captureSec==120 && enableWorkers && capabilities.available() &&
                    armcpu_smp_conduit==1 && armcpu_smp_running==7 && !native_ufs_block_failures &&
                    max_mem==(12ull<<30) && !tb321fu_exc_diag;
                printf("[TB321FU-RETURN] id=%u secs=%u attempted=%u\n",sample,captureSec,(unsigned)warm);
#endif
                printf("[TB321FU] Capture window (%us) complete -> PSCI warm reset...\n", captureSec);
                uint32_t brief[60]={};
                brief[0]=sample;brief[1]=captureSec;brief[2]=static_cast<uint32_t>(max_mem>>20);
                brief[3]=vm_page_free_count;brief[4]=armcpu_smp_running;
                brief[5]=static_cast<uint32_t>(native_ufs_block_reads);
                brief[6]=static_cast<uint32_t>(native_ufs_block_failures);
                brief[7]=gpuSub;brief[8]=gpuRet;brief[9]=native_legacy_retired_frames;
                brief[10]=native_touch_hid_reports;brief[11]=fbLit;
                tb321fu_display_brief(brief+12);
                tb321fu_lpass_report(brief+31);
                printf("[TB321FU-BRIEF] version=2\n");
                tb321fu_ramoops_brief(brief);
                IOSleep(200);
#if defined(TB321FU_CAPTURE_WARM)
                if(warm)tb321fu_capture_warm(sample,captureSec);
#endif
                tb321fu_warm_reset();
            }
            break;
        }
    }
    thread_terminate(current_thread());
}

void Tb321fuStage3A::reportThread(void *, wait_result_t) {
    // Wait up to 6s for native_legacy_display_late_probe() and secondary CPUs to settle.
    for (unsigned i = 0; i < 60; ++i) {
        if (native_legacy_stage == 10 && native_keyevents_stage == 3 && armcpu_smp_running >= 7) {
            IOSleep(500);
            break;
        }
        IOSleep(100);
    }

    const OSSymbol *ramSym = OSSymbol::withCString("NativeRamBlock");
    bool ramMeta = ramSym && (OSMetaClass::getMetaClassWithName(ramSym) != nullptr);
    OSSafeReleaseNULL(ramSym);

    const OSSymbol *aksSym = OSSymbol::withCString("AppleKeyStore");
    bool aksMeta = aksSym && (OSMetaClass::getMetaClassWithName(aksSym) != nullptr);
    OSSafeReleaseNULL(aksSym);

    IORegistryEntry *gopDt = IORegistryEntry::fromPath("/arm-io/gop-display", gIODTPlane);
    bool gopDtFound = (gopDt != nullptr);
    OSSafeReleaseNULL(gopDt);

    printf("\n================ TB321FU STAGE 3B TELEMETRY ================\n");
    printf("MEM: PAGE_SIZE=%u phys=0x%lx+0x%lx max_mem=0x%llx (%llu MiB) pages=%u free=%u wired=%u\n",
           static_cast<unsigned>(PAGE_SIZE), gPhysBase, gPhysSize,
           static_cast<unsigned long long>(max_mem),
           static_cast<unsigned long long>(max_mem >> 20),
           vm_page_pages, vm_page_free_count, vm_page_wire_count);

    printf("SMP: req=%u running=%u edge_done=%u conduit=%u gic_ready=%u stride=0x%x ipi_sent=%llu ipi_rx=%llu\n",
           armcpu_smp_requested, armcpu_smp_running, armcpu_cpu_init_completed, armcpu_smp_conduit,
           armcpu_gic_ready, armcpu_gic_stride,
           static_cast<unsigned long long>(armcpu_ipi_sent),
           static_cast<unsigned long long>(armcpu_ipi_interrupts));
    printf("SMP_DETAIL: step=%u,%u,%u,%u,%u,%u,%u psci=%d,%d,%d,%d,%d,%d,%d fail=%u,%u,%u,%u,%u,%u,%u\n",
           armcpu_smp_step[1], armcpu_smp_step[2], armcpu_smp_step[3], armcpu_smp_step[4],
           armcpu_smp_step[5], armcpu_smp_step[6], armcpu_smp_step[7],
           armcpu_smp_psci_rc[1], armcpu_smp_psci_rc[2], armcpu_smp_psci_rc[3], armcpu_smp_psci_rc[4],
           armcpu_smp_psci_rc[5], armcpu_smp_psci_rc[6], armcpu_smp_psci_rc[7],
           armcpu_smp_fail[1], armcpu_smp_fail[2], armcpu_smp_fail[3], armcpu_smp_fail[4],
           armcpu_smp_fail[5], armcpu_smp_fail[6], armcpu_smp_fail[7]);
    printf("SMP_TICKS: timers=%u,%u,%u,%u,%u,%u,%u,%u sgi=%u,%u,%u,%u,%u,%u,%u,%u\n",
           armcpu_core_timer[0], armcpu_core_timer[1], armcpu_core_timer[2], armcpu_core_timer[3],
           armcpu_core_timer[4], armcpu_core_timer[5], armcpu_core_timer[6], armcpu_core_timer[7],
           armcpu_core_sgi[0], armcpu_core_sgi[1], armcpu_core_sgi[2], armcpu_core_sgi[3],
           armcpu_core_sgi[4], armcpu_core_sgi[5], armcpu_core_sgi[6], armcpu_core_sgi[7]);

    printf("DISPLAY: stage=%u meta=%d init=%u surf=%d/%u probe=%u start=%u pm=%u dt=%u(path=%u) pa=0x%llx %ux%u bytes=0x%llx scale=%u(rc=%d)\n",
           native_legacy_stage, native_legacy_meta_status, native_legacy_init_result,
           native_legacy_surface_status, native_legacy_surface_found,
           native_legacy_probe_match, native_legacy_start_result, native_legacy_pm_stage,
           native_legacy_dt_attached, gopDtFound ? 1U : 0U,
           static_cast<unsigned long long>(native_legacy_gop_physical),
           native_legacy_gop_width, native_legacy_gop_height,
           static_cast<unsigned long long>(native_legacy_gop_bytes),
           native_legacy_chosen_scale, native_legacy_unit_scale_status);

    printf("KEYSTORE: stage=%u status=%d meta=%u aks=%u sls=%u devid_len=%u\n",
           native_keyevents_stage, native_keyevents_status, aksMeta ? 1U : 0U,
           native_aks_state_enabled() ? 1U : 0U, native_aks_lock_state(), native_aks_devid_len);

    printf("RAMBLOCK: meta=%u ready=%u bytes=0x%llx mounted_stage=%d\n",
           ramMeta ? 1U : 0U, native_ram_block_ready,
           static_cast<unsigned long long>(native_ram_block_bytes), native_owner_data_stage);

    printf("VROOT: status=%u blocks=%llu\n",
           native_verified_root_status,
           static_cast<unsigned long long>(native_verified_root_block_count));
    printf("============================================================\n");

    unsigned doReset = 0;
    if (PE_parse_boot_argn("ramoops_reset", &doReset, sizeof(doReset)) && doReset != 0) {
        IOSleep(1000);
        printf("[TB321FU] Triggering PSCI warm reset for Stage 3B ramoops capture...\n");
        IOSleep(200);
        tb321fu_warm_reset();
    }
    thread_terminate(current_thread());
}

bool Tb321fuStage3A::start(IOService *provider) {
    unsigned enable = 0, wdtPet = 0, captureSec = 0;
    PE_parse_boot_argn("tb321fu-stage3b", &enable, sizeof(enable));
    PE_parse_boot_argn("tb321fu-wdt-pet", &wdtPet, sizeof(wdtPet));
    PE_parse_boot_argn("tb321fu-capture-sec", &captureSec, sizeof(captureSec));
    if (enable == 0 && wdtPet == 0 && captureSec == 0) return false;
    if (!IOService::start(provider)) return false;
    if (enable != 0) {
        thread_t th = nullptr;
        if (kernel_thread_start(&Tb321fuStage3A::reportThread, this, &th) == KERN_SUCCESS) {
            thread_deallocate(th);
        }
    }
    if (wdtPet != 0 || captureSec != 0) {
        thread_t kth = nullptr;
        if (kernel_thread_start(&Tb321fuStage3A::keepaliveThread, this, &kth) == KERN_SUCCESS) {
            thread_deallocate(kth);
        }
    }
    tb321fu_bl_start();
    tb321fu_start_gpu_bringup();
    return true;
}
