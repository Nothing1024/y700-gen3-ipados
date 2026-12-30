// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "Tb321fuHalfBlit.h"
#include "Tb321fuScanout.h"
#include "Tb321fuFp16Scanout.h"

extern "C" uint32_t native_ufs_dpu_live(unsigned);
extern "C" bool tb321fu_display_is_asleep(void);
extern "C" bool tb321fu_dpu_power_holds_mmcx(void);
extern "C" bool tb321fu_ipados27_frame_counter(uint32_t *);
#if defined(KERNEL)
extern "C" {
extern volatile uint32_t nt01_gpu_published __attribute__((weak_import));
extern void tb321fu_dpu_power_apply_ddr_floor(void) __attribute__((weak_import));
extern void tb321fu_cpufreq_frame_boost(void) __attribute__((weak_import));
extern void tb321fu_gpu_note_ui_frame(void) __attribute__((weak_import));
}
#endif
namespace tb_video {
static inline void ensureDdrFloor() {
#if defined(KERNEL)
    if ((&nt01_gpu_published) && __atomic_load_n(&nt01_gpu_published, __ATOMIC_ACQUIRE) != 0u &&
        (&tb321fu_dpu_power_apply_ddr_floor)) {
        tb321fu_dpu_power_apply_ddr_floor();
    }
#endif
}
// Updated only by the primary display work loop. The progress reader samples
// counters without taking the display gate. No frame content is exported.
static uint32_t values[16];
static uint64_t cpuTotal, latchTotal, blockStart;
static bool blocked, timedOut;
static uint32_t probe, sourceFlags;
static bool repeatRequested;
static uint32_t repeatConfirmed;
static uint32_t bootCsc, pipeCheck, halfGc = tb_fp16::rgba16f.gc;
static bool captured;
enum Index { Mode, Reason, CpuCount, CpuAvg, CpuMax, At8, At16, Submit, Confirm,
             Timeout, LatchAvg, LatchMax, Hw, Stride, Allocation, Waits };
static inline uint32_t get(unsigned i) {return __atomic_load_n(values+i,__ATOMIC_RELAXED);}
static inline void set(unsigned i,uint32_t x) {__atomic_store_n(values+i,x,__ATOMIC_RELAXED);}
static inline void inc(unsigned i) {__atomic_fetch_add(values+i,1u,__ATOMIC_RELAXED);}
static inline void reason(unsigned bits) {__atomic_fetch_or(values+Reason,bits,__ATOMIC_RELAXED);}
static inline void flag(unsigned bits) {__atomic_fetch_or(values+Hw,bits,__ATOMIC_RELAXED);}
static inline bool enabled() {return get(Mode)==2 || get(Mode)==3;}
static inline uint32_t fp16Gc() {return halfGc;}
static inline bool repeatEnabled() {return repeatRequested && probe!=1 && get(Mode)==3;}
static inline bool ready() {
    if(get(Mode)==3)return true;
    return get(Mode)==2 && get(CpuCount)>=48 && (get(Confirm)!=32 || (get(Hw)&(1u<<23)));
}
// tb-g2=2 only. Count rejected tbPresentHalf attempts, not copies or swaps.
// The first three categories split reason 64 in the original guard order.
enum DailyRefusal { SameSlot, SameIova, PinnedSlot, OtherRefusal };
static uint32_t dailyRefusals[4];
static inline bool refused(DailyRefusal why=OtherRefusal) {
    if(probe==2)__atomic_fetch_add(dailyRefusals+why,1u,__ATOMIC_RELAXED);
    return false;
}
// Confirm publishes the completed bank. A reader preempted by a flip can
// retry without delaying the work loop. No clocks are sampled on refusal.
static uint32_t dailyFrames[2][10];
static uint64_t dailyFirst, dailyLast;
static inline uint32_t dailyTime(uint64_t value) {
    return value>0xffffffffull?0xffffffffu:uint32_t(value);
}
static __attribute__((noinline)) void dailyLatch(uint32_t count,uint64_t now) {
    if(count==1) {
        dailyFirst=dailyLast=now;
        return;
    }
    uint64_t gap=0,span=0;
    absolutetime_to_nanoseconds(now-dailyLast,&gap);
    absolutetime_to_nanoseconds(now-dailyFirst,&span);
    dailyLast=now;
    static constexpr uint32_t limits[]={9000000,12000000,17000000,25000000,34000000,50000000,100000000};
    unsigned bin=0;
    while(bin<7 && gap>limits[bin])++bin;
    const auto *prev=dailyFrames[(count-1)&1];
    auto *next=dailyFrames[count&1];
    for(unsigned i=0;i<8;++i) {
        const uint32_t n=__atomic_load_n(prev+i,__ATOMIC_RELAXED);
        __atomic_store_n(next+i,n+(i==bin),__ATOMIC_RELAXED);
    }
    const uint32_t high=__atomic_load_n(prev+9,__ATOMIC_RELAXED);
    const uint32_t us=dailyTime(gap/1000);
    __atomic_store_n(next+8,dailyTime(span/1000000),__ATOMIC_RELAXED);
    __atomic_store_n(next+9,us>high?us:high,__ATOMIC_RELAXED);
}
static inline void latched(uint32_t us) {
    const uint32_t count=get(Confirm)+1;
    if(!count)return;
    latchTotal+=us;
    set(LatchAvg,uint32_t(latchTotal/count));
    if(us>get(LatchMax))set(LatchMax,us);
    const uint64_t now=(probe==2 || (count&31)==1)?mach_absolute_time():0;
    if(probe==2)dailyLatch(count,now);
    // Maximum over non-overlapping groups of 32 real latch intervals.
    if((count&31)==1) {
        if(blockStart && now>blockStart) {
            uint64_t ns=0;absolutetime_to_nanoseconds(now-blockStart,&ns);
            const uint64_t hz10=ns?320000000000ull/ns:0;
            if(hz10>(get(Reason)>>16) && hz10<65536)
                set(Reason,(get(Reason)&0xffffu)|(uint32_t(hz10)<<16));
        }
        blockStart=now;
    }
    if(probe==2)__atomic_store_n(values+Confirm,count,__ATOMIC_RELEASE);
    else set(Confirm,count);
}
static __attribute__((noinline)) void cpu(uint64_t ticks) {
    uint64_t freq;
    __asm__ volatile("mrs %0, cntfrq_el0":"=r"(freq));
    if(!freq)return;
    uint32_t us=uint32_t(ticks*1000000ull/freq);
    uint32_t count=get(CpuCount)+1;
    if(!count)return;
    cpuTotal+=us;
    set(CpuAvg,uint32_t(cpuTotal/count));
    if(us>get(CpuMax))set(CpuMax,us);
    if(ticks*120<=freq)inc(At8);
    if(ticks*60<=freq)inc(At16);
    set(CpuCount,count);
}
static inline void start() {
    unsigned mode=1;
    PE_parse_boot_argn("tb-fb",&mode,sizeof(mode));
    unsigned half=1;
    PE_parse_boot_argn("fb-half",&half,sizeof(half));
    PE_parse_boot_argn("tb-g2",&probe,sizeof(probe));
    halfGc=(half==2)?0u:tb_fp16::rgba16f.gc;
    set(Mode,((mode==2 || mode==3) && half!=1 && half!=2)?1:(mode<=3?mode:0));
    unsigned repeat=0;
    if(probe!=1 && get(Mode)==3)PE_parse_boot_argn("tb-rp",&repeat,sizeof(repeat));
    repeatRequested=repeat==1;
}
static __attribute__((noinline)) uint32_t inspect(volatile uint32_t *mdp) {
    if(!mdp)return 0;
    uint32_t result=0;
    for(unsigned i=0;i<2;++i) {
        volatile uint32_t *p=mdp+(0x4000+i*0x2000)/4;
        unsigned bits=0;
        if(p[0]==0xa000320u && p[2]==800*i && p[3]==0xa000320u && p[4]==800*i)bits|=1;
        if(p[0x70/4]==0 && p[0x38/4]==0x80000000)bits|=2;
        if(p[0x14/4]==tb_scan::boot && p[0x24/4]==tb_scan::pitch)bits|=4;
        if(p[0x30/4]==0x237ff)bits|=8;
        if(p[0x34/4]==0x03020001)bits|=16;
        if(p[0x200/4]==0)bits|=32;
        if(p[0x34/4]==0x03010002)bits|=64;
        if(p[0x34/4]==0x00020001)bits|=128;
        result|=bits<<(8*i);
    }
    if(mdp[0x150f4/4]==6 && mdp[0x150fc/4]==0x30000)result|=1u<<16;
    if(!mdp[0x15018/4])result|=1u<<17;
    if(!(native_ufs_dpu_live(1)&0xc00001feu))result|=1u<<18;
    if((native_ufs_dpu_live(0)&1)!=0)result|=1u<<19;
    return result;
}
}
extern "C" uint32_t tb321fu_ipados27_source_stats(void) {
    return __atomic_load_n(&tb_video::sourceFlags,__ATOMIC_RELAXED);
}
// [0..7] consecutive confirmed FP16 intervals, including idle and fallback
// gaps, in disjoint buckets ending at 9/12/17/25/34/50/100 ms and overflow.
// [8] first-to-last ms, [9] maximum gap us, [10..13] DailyRefusal counts.
extern "C" void tb321fu_ipados27_daily_display(uint32_t out[14]) {
    using namespace tb_video;
    if(!out)return;
    for(unsigned attempt=0;attempt<4;++attempt) {
        const uint32_t n=__atomic_load_n(values+Confirm,__ATOMIC_ACQUIRE);
        const auto *src=dailyFrames[n&1];
        for(unsigned i=0;i<10;++i)out[i]=__atomic_load_n(src+i,__ATOMIC_RELAXED);
        for(unsigned i=0;i<4;++i)out[10+i]=__atomic_load_n(dailyRefusals+i,__ATOMIC_RELAXED);
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if(n==get(Confirm))return;
    }
    // A sample interrupted by four successive confirmations is unavailable.
    for(unsigned i=0;i<14;++i)out[i]=0;
}
extern "C" uint32_t tb321fu_ipados27_repeat_count(void) {
    return __atomic_load_n(&tb_video::repeatConfirmed,__ATOMIC_RELAXED);
}
extern "C" void tb321fu_ipados27_video_stats(uint32_t out[16]) {
    for(unsigned i=0;i<16;++i)out[i]=tb_video::get(i);
    // SUM4 bit 15 is an observation. Keep it out of the failure accumulator.
    if(__atomic_load_n(&tb_video::repeatConfirmed,__ATOMIC_RELAXED))out[tb_video::Reason]|=0x8000u;
    out[tb_video::Waits]=__atomic_load_n(&native_legacy_direct[9],__ATOMIC_RELAXED);
    if(__atomic_load_n(&native_legacy_scan_return[0],__ATOMIC_RELAXED))out[tb_video::Hw]|=1u<<25;
    if(__atomic_load_n(&native_legacy_scan_return[1],__ATOMIC_RELAXED))out[tb_video::Hw]|=1u<<26;
    if(__atomic_load_n(&native_legacy_e1_stats[12],__ATOMIC_RELAXED))out[tb_video::Hw]|=1u<<27;
    if(__atomic_load_n(&native_legacy_e1_stats[13],__ATOMIC_RELAXED))out[tb_video::Hw]|=1u<<28;
    out[tb_video::Timeout]=(out[tb_video::Timeout]&65535u) |
        (__atomic_load_n(&tb_video::pipeCheck,__ATOMIC_RELAXED)<<16);
}
