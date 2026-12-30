// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU / SM8650P read-only TSENS v2 thermal sensor driver (tsens0..tsens2 TM blocks).
// Reads only TM status registers via kIOMapReadOnly (never touching Gunyah-protected SROT).
#include <IOKit/IOLib.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IODeviceMemory.h>
#include <libkern/c++/OSSharedPtr.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/thread_call.h>
#include <mach/mach_time.h>
#include <pexpert/pexpert.h>
#include <sys/reboot.h>
#include "PadThermal.h"

extern "C" {
volatile uint32_t tb321fu_thermal_stage = 0;
volatile uint32_t tb321fu_thermal_samples = 0;
#if defined(TB321FU_IPADOS27)
volatile uint32_t tb321fu_thermal_sequence = 0;
#endif
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];
volatile int32_t tb321fu_thermal_peak[PAD_THERMAL_GROUPS];
volatile uint32_t tb321fu_thermal_over_crit = 0;
volatile uint32_t tb321fu_thermal_crit_active = 0;
volatile uint32_t tb321fu_lpm_enabled = 0;
volatile uint32_t tb321fu_cpu_speed_limit_pct = 100;
int reboot_kernel(int howto, char *message);
}

namespace {
struct Window {
    OSSharedPtr<IOMemoryMap> map;
    volatile uint32_t *va = nullptr;
};

Window gTm[PAD_THERMAL_CONTROLLERS];
volatile uint32_t gValidMask[PAD_THERMAL_CONTROLLERS];
volatile uint32_t gOver[PAD_THERMAL_CONTROLLERS];
volatile uint32_t gStarted = 0;
volatile uint8_t gBusy = 0;
bool gHaltEnabled = true;
bool gHaltScheduled = false;
uint32_t gDieCritStreak = 0;
uint64_t gBattCritStartNs = 0;
thread_call_t gHaltCall = nullptr;

constexpr int32_t kCriticalDieMc = 112000;   // 112.0 C (13 C margin below 125 C HW PS_HOLD)
constexpr int32_t kCriticalBattMc = 54000;   // 54.0 C Li-ion pack safety cutoff (30 s sustained)
constexpr uint64_t kBattCritHoldNs = 30ULL * 1000000000ULL;
#if defined(TB321FU_IPADOS27)
// The worker sleeps for 10 s between rounds of ten GETs (1 s each).
// Only four fields follow temperature. Bound delayed publication as well
// as the interval between replies. Use a clock that includes system sleep.
constexpr uint64_t kBattMaxGapNs = 20ULL * 1000000000ULL;
constexpr uint64_t kBattMaxPublishNs = 5ULL * 1000000000ULL;
uint64_t gBattLastNs = 0;
uint64_t gBattConfirmedNs = 0;

uint64_t batteryTimeNs(uint64_t ticks)
{
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(ticks, &ns);
    return ns;
}
#endif

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// Single writer under gBusy. These bins describe observations, not trips.
bool gObserveThermalRuns = false;
struct ThermalRuns {
    uint32_t valid, hot, starts, current, longest;
    bool previousHot;

    void record(volatile uint32_t *out, bool complete, bool above)
    {
        const bool inRun = complete && above;
        valid += complete;
        hot += inRun;
        starts += inRun && !previousHot;
        previousHot = inRun;
        current = inRun ? current + 1u : 0u;
        if (current > longest) longest = current;
        __atomic_store_n(out, valid, __ATOMIC_RELEASE);
        __atomic_store_n(out + 1, hot, __ATOMIC_RELEASE);
        __atomic_store_n(out + 2, starts, __ATOMIC_RELEASE);
        __atomic_store_n(out + 3, current, __ATOMIC_RELEASE);
        __atomic_store_n(out + 4, longest, __ATOMIC_RELEASE);
    }
};
ThermalRuns gCpuRuns = {}, gGpuRuns = {};
#endif

void criticalHaltCb(thread_call_param_t, thread_call_param_t)
{
    static char reason[] = "TB321FU critical thermal shutdown";
    printf("[TB321FU-THERMAL] CRITICAL THERMAL SHUTDOWN: halting cleanly to protect hardware\n");
    reboot_kernel(RB_HALT, reason);
}

void triggerCriticalHalt(const char *why, int32_t mc)
{
    __atomic_store_n(&tb321fu_thermal_crit_active, 1u, __ATOMIC_RELEASE);
    if (!gHaltEnabled || gHaltScheduled) return;
    gHaltScheduled = true;
    printf("[TB321FU-THERMAL] CRITICAL trip (%s=%d.%dC) -> clamping OPP & scheduling clean RB_HALT\n",
           why, mc / 1000, (mc >= 0 ? (mc % 1000) : ((-mc) % 1000)) / 100);
    if (gHaltCall) {
        thread_call_enter(gHaltCall);
    }
}

bool mapReadOnly(Window &w, uint64_t pa)
{
    IODeviceMemory *mem = IODeviceMemory::withRange(pa, PAD_THERMAL_WINDOW);
    if (!mem) return false;
    w.map = OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere | kIOMapInhibitCache | kIOMapReadOnly), OSNoRetain);
    mem->release();
    w.va = w.map ? reinterpret_cast<volatile uint32_t *>(w.map->getVirtualAddress()) : nullptr;
    return w.va != nullptr;
}

inline uint32_t rd(const Window &w, uint32_t offset)
{
    return w.va[offset / 4u];
}

void formatTemp(char *out, size_t room, size_t &used, int32_t mc)
{
    if (used + 1 >= room) return;
    int n = 0;
    if (mc == PAD_THERMAL_NONE) {
        n = snprintf(out + used, room - used, "-");
    } else {
        const int32_t tenths = mc / 100;
        const int32_t mag = tenths < 0 ? -tenths : tenths;
        n = snprintf(out + used, room - used, "%s%d.%d", tenths < 0 ? "-" : "", mag / 10, mag % 10);
    }
    if (n > 0) {
        used += (static_cast<size_t>(n) < room - used) ? static_cast<size_t>(n) : (room - used - 1);
    }
}

void thermalWorker(void *, wait_result_t)
{
    thread_set_thread_name(current_thread(), "tb321fu-thermal");
    IOSleep(1000);

    for (unsigned g = 0; g < PAD_THERMAL_GROUPS; ++g) {
        tb321fu_thermal_now[g] = PAD_THERMAL_NONE;
        tb321fu_thermal_peak[g] = PAD_THERMAL_NONE;
    }

    for (unsigned c = 0; c < PAD_THERMAL_CONTROLLERS; ++c) {
        if (!mapReadOnly(gTm[c], pad_thermal_tm_base[c])) {
            __atomic_store_n(&tb321fu_thermal_stage, 0x10u + c, __ATOMIC_RELEASE);
            thread_terminate(current_thread());
            return;
        }
    }

    unsigned haltArg = 1;
    if (PE_parse_boot_argn("tb321fu-thermal-halt", &haltArg, sizeof(haltArg))) {
        gHaltEnabled = (haltArg != 0u);
    }
    gHaltCall = thread_call_allocate(criticalHaltCb, nullptr);

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    // Publish this one-time choice to every sampler through stage 1.
    unsigned observe = 0;
    gObserveThermalRuns = PE_parse_boot_argn("tb-th", &observe, sizeof(observe)) && observe == 1u;
#endif
    __atomic_store_n(&tb321fu_thermal_stage, 1u, __ATOMIC_RELEASE);
    tb321fu_thermal_sample();
    tb321fu_thermal_level_start();

    // 1 Hz thermal safety supervisor: guarantees all 44 TSENS sensors, battery temp,
    // IOPMrootDomain (pmset -g therm) and critical RB_HALT remain active even if
    // thermalmonitord or cpufreq stop polling.
    for (;;) {
        IOSleep(1000);
        tb321fu_thermal_sample();
        tb321fu_thermal_level_tick();
    }
}
} // namespace

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
extern "C" {
volatile uint32_t tb321fu_thermal_runs[10] = {};
}
#endif

#if defined(TB321FU_IPADOS27)
// Both link transitions and completed rounds enter here under the battery
// channel lock. Only actual replies can advance the sustained-hot interval.
extern "C" int tb321fu_thermal_battery_sample(int32_t mc, uint64_t received)
{
    if (!&tb321fu_battery_temp_mc) return 0;
    const uint64_t at = received ? batteryTimeNs(received) : 0;
    const uint64_t now = at ? batteryTimeNs(mach_continuous_time()) : 0;
    if (mc < -40000 || mc > 90000 || !at || at <= gBattLastNs ||
        at > now || now - at > kBattMaxPublishNs) {
        __atomic_store_n(&gBattConfirmedNs, 0, __ATOMIC_RELEASE);
        gBattCritStartNs = gBattLastNs = 0;
        // Retain an existing CPU/GPU thermal ceiling until a fresh reading
        // supersedes it. Neither telemetry nor shutdown uses this as proof.
        if (__atomic_load_n(&tb321fu_battery_temp_mc, __ATOMIC_RELAXED) < 45500)
            __atomic_store_n(&tb321fu_battery_temp_mc, PAD_THERMAL_NONE, __ATOMIC_RELEASE);
        return 0;
    }
    if (mc < kCriticalBattMc) {
        gBattCritStartNs = 0;
    } else if (!gBattCritStartNs || at - gBattLastNs > kBattMaxGapNs) {
        gBattCritStartNs = at;
    }
    gBattLastNs = at;
    __atomic_store_n(&tb321fu_battery_temp_mc, mc, __ATOMIC_RELEASE);
    const bool confirmed = gBattCritStartNs && at - gBattCritStartNs >= kBattCritHoldNs;
    __atomic_store_n(&gBattConfirmedNs, confirmed ? at : 0, __ATOMIC_RELEASE);
    return 1;
}
#endif

extern "C" void tb321fu_thermal_sample(void)
{
    // Only stages 1 and 2 publish all TM mappings. A 0x10 + controller
    // failure leaves at least one window unmapped while callers keep polling.
    const uint32_t stage = __atomic_load_n(&tb321fu_thermal_stage, __ATOMIC_ACQUIRE);
    if (stage != 1u && stage != 2u) return;
    if (__atomic_exchange_n(&gBusy, 1u, __ATOMIC_ACQUIRE)) return;

    int32_t groupMax[PAD_THERMAL_GROUPS];
    for (unsigned g = 0; g < PAD_THERMAL_GROUPS; ++g) groupMax[g] = PAD_THERMAL_NONE;

    for (unsigned c = 0; c < PAD_THERMAL_CONTROLLERS; ++c) {
        uint32_t validBits = 0, upper = 0, critical = 0;
        const unsigned count = pad_thermal_sensor_count[c];
        for (unsigned s = 0; s < count; ++s) {
            uint32_t status[PAD_THERMAL_READ_TRIES];
            unsigned reads = 0;
            do {
                status[reads] = rd(gTm[c], PAD_THERMAL_TM_STATUS + 4u * s);
            } while (!(status[reads++] & PAD_THERMAL_STATUS_VALID) && reads < PAD_THERMAL_READ_TRIES);

            const uint32_t last = status[reads - 1];
            if (last == UINT32_MAX) continue;
            int32_t mc = PAD_THERMAL_NONE;
            if (pad_thermal_pick(status, reads, &mc) && mc >= -40000 && mc <= 150000) {
                validBits |= 1u << s;
                const unsigned g = pad_thermal_group_of[c][s];
                if (groupMax[g] == PAD_THERMAL_NONE || mc > groupMax[g]) groupMax[g] = mc;
                const uint32_t flags = (last >> PAD_THERMAL_STATUS_FLAGS_SHIFT) & PAD_THERMAL_STATUS_FLAGS_MASK;
                if (flags & 4u) upper |= 1u << s;
                if (flags & 0x18u) critical |= 1u << s;
            }
        }
        __atomic_store_n(&gValidMask[c], validBits, __ATOMIC_RELEASE);
        __atomic_store_n(&gOver[c], upper | (critical << 16), __ATOMIC_RELEASE);
    }

    int32_t maxAllMc = PAD_THERMAL_NONE;
    uint32_t anyCritFlag = 0;
    for (unsigned c = 0; c < PAD_THERMAL_CONTROLLERS; ++c) {
        if (__atomic_load_n(&gOver[c], __ATOMIC_RELAXED) >> 16) anyCritFlag |= (1u << c);
    }
#if defined(TB321FU_IPADOS27)
    // The existing gBusy lock serializes publishers. Mark the entire group
    // update in progress before the first temperature can be observed.
    __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_ACQ_REL);
#endif
    __atomic_store_n(&tb321fu_thermal_over_crit, anyCritFlag, __ATOMIC_RELEASE);

    for (unsigned g = 0; g < PAD_THERMAL_GROUPS; ++g) {
        __atomic_store_n(&tb321fu_thermal_now[g], groupMax[g], __ATOMIC_RELEASE);
        if (groupMax[g] != PAD_THERMAL_NONE && (maxAllMc == PAD_THERMAL_NONE || groupMax[g] > maxAllMc)) {
            maxAllMc = groupMax[g];
        }
        const int32_t prev = __atomic_load_n(&tb321fu_thermal_peak[g], __ATOMIC_RELAXED);
        if (groupMax[g] != PAD_THERMAL_NONE && (prev == PAD_THERMAL_NONE || groupMax[g] > prev)) {
            __atomic_store_n(&tb321fu_thermal_peak[g], groupMax[g], __ATOMIC_RELEASE);
        }
    }

    // Critical die protection (>= 112.0 C for 3 consecutive samples, or HW TSENS critical bit).
    if ((maxAllMc != PAD_THERMAL_NONE && maxAllMc >= kCriticalDieMc) || anyCritFlag != 0u) {
        if (++gDieCritStreak >= 3u) {
            triggerCriticalHalt(anyCritFlag ? "tsens-hw-crit" : "tsens-112C", maxAllMc);
        }
    } else {
        gDieCritStreak = 0;
    }

    // Critical Li-ion battery pack protection (>= 54.0 C sustained 30 s).
#if defined(TB321FU_IPADOS27)
    // Stay on the serialized TSENS path for halt scheduling. Never take
    // the channel lock or wait for a writer in the sampling path.
    const uint64_t confirmed = __atomic_load_n(&gBattConfirmedNs, __ATOMIC_ACQUIRE);
    if (confirmed && &tb321fu_battery_temp_mc) {
        const uint64_t now = batteryTimeNs(mach_continuous_time());
        const int32_t battMc = __atomic_load_n(&tb321fu_battery_temp_mc, __ATOMIC_ACQUIRE);
        if (now >= confirmed && now - confirmed <= kBattMaxGapNs &&
            battMc >= kCriticalBattMc && battMc <= 90000 &&
            __atomic_load_n(&gBattConfirmedNs, __ATOMIC_ACQUIRE) == confirmed)
            triggerCriticalHalt("battery-54C", battMc);
    }
#else
    if (&tb321fu_battery_temp_mc) {
        const int32_t battMc = __atomic_load_n(&tb321fu_battery_temp_mc, __ATOMIC_ACQUIRE);
        if (battMc != PAD_THERMAL_NONE && battMc >= kCriticalBattMc && battMc <= 90000) {
            uint64_t nowNs = 0;
            absolutetime_to_nanoseconds(mach_absolute_time(), &nowNs);
            if (!gBattCritStartNs) {
                gBattCritStartNs = nowNs;
            } else if (nowNs - gBattCritStartNs >= kBattCritHoldNs) {
                triggerCriticalHalt("battery-54C", battMc);
            }
        } else {
            gBattCritStartNs = 0;
        }
    }
#endif

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    if (gObserveThermalRuns) {
        bool complete = true, hot = false;
        for (unsigned g = PAD_TG_CPU_D0; g <= PAD_TG_CPUSS; ++g) {
            complete &= groupMax[g] != PAD_THERMAL_NONE;
            hot |= groupMax[g] >= 95000;
        }
        gCpuRuns.record(tb321fu_thermal_runs, complete, hot);
        const int32_t gpu = groupMax[PAD_TG_GPU];
        gGpuRuns.record(tb321fu_thermal_runs + 5, gpu != PAD_THERMAL_NONE, gpu >= 80000);
    }
#endif
    __atomic_add_fetch(&tb321fu_thermal_samples, 1u, __ATOMIC_RELEASE);
    __atomic_store_n(&tb321fu_thermal_stage, 2u, __ATOMIC_RELEASE);
#if defined(TB321FU_IPADOS27)
    __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_RELEASE);
#endif
    __atomic_store_n(&gBusy, 0u, __ATOMIC_RELEASE);
}

extern "C" void tb321fu_thermal_start(void)
{
    unsigned expected = 0;
    if (!__atomic_compare_exchange_n(&gStarted, &expected, 1u, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return;

    unsigned disabled = 0;
    if (PE_parse_boot_argn("tb321fu-thermal-off", &disabled, sizeof(disabled)) && disabled == 1u)
        return;

    thread_t thread = THREAD_NULL;
    if (kernel_thread_start(thermalWorker, nullptr, &thread) == KERN_SUCCESS) {
        thread_deallocate(thread);
    }
}

extern "C" unsigned tb321fu_thermal_report(char *out, size_t room)
{
    if (!out || room < 2) return 0;
    const uint32_t stage = __atomic_load_n(&tb321fu_thermal_stage, __ATOMIC_ACQUIRE);
    if (!stage) return 0;
    if (stage == 1u || stage == 2u) tb321fu_thermal_sample();

    size_t used = 0;
    int n = snprintf(out, room, "TB321FU thermal: stage=%u n=%u",
                     __atomic_load_n(&tb321fu_thermal_stage, __ATOMIC_ACQUIRE),
                     __atomic_load_n(&tb321fu_thermal_samples, __ATOMIC_ACQUIRE));
    if (n > 0) used = (static_cast<size_t>(n) < room) ? static_cast<size_t>(n) : (room - 1);

    for (unsigned g = 0; g < PAD_THERMAL_GROUPS && used + 2 < room; ++g) {
        n = snprintf(out + used, room - used, " %s=", pad_thermal_group_name[g]);
        if (n > 0) used += (static_cast<size_t>(n) < room - used) ? static_cast<size_t>(n) : (room - used - 1);
        formatTemp(out, room, used, __atomic_load_n(&tb321fu_thermal_now[g], __ATOMIC_ACQUIRE));
        if (used + 2 < room) out[used++] = '/';
        formatTemp(out, room, used, __atomic_load_n(&tb321fu_thermal_peak[g], __ATOMIC_ACQUIRE));
    }
    if (used + 2 < room) {
        n = snprintf(out + used, room - used, " valid=%x,%x,%x over=%x,%x,%x\n",
                     __atomic_load_n(&gValidMask[0], __ATOMIC_RELAXED),
                     __atomic_load_n(&gValidMask[1], __ATOMIC_RELAXED),
                     __atomic_load_n(&gValidMask[2], __ATOMIC_RELAXED),
                     __atomic_load_n(&gOver[0], __ATOMIC_RELAXED),
                     __atomic_load_n(&gOver[1], __ATOMIC_RELAXED),
                     __atomic_load_n(&gOver[2], __ATOMIC_RELAXED));
        if (n > 0) used += (static_cast<size_t>(n) < room - used) ? static_cast<size_t>(n) : (room - used - 1);
    }
    if (used + 2 < room) {
        used += tb321fu_thermal_level_report(out + used, room - used);
    }
    return static_cast<unsigned>(used);
}
