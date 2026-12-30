// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU Wave 3 Deep Power & Sleep Coordinator:
//   - PSCI 1.x C4 (0x40000004) / CL4 (0x41000044) feature probe (`psci-idle=1`)
//   - True Screen-Off coordinator (`display-sleep=1` or runtime `kern.tb321fu.control="display_sleep=1|0"`):
//     serialized under a single IOLock spanning backlight + touch sleep/wake so concurrent button wake
//     can never invert sleep state.
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <libkern/libkern.h>
#include <pexpert/pexpert.h>
#include <stdint.h>
#include "Tb321fuPowerProto.h"

extern "C" {
void tb321fu_bl_set_sleep(bool asleep) __attribute__((weak_import));
uint32_t tb321fu_bl_get_level(void) __attribute__((weak_import));
void tb321fu_touch_set_sleep(bool asleep) __attribute__((weak_import));
#if defined(TB321FU_IPADOS27)
bool tb321fu_bl27_wait_for_power(bool asleep);
bool tb321fu_bl27_off_confirmed(void);
extern volatile int32_t native_buttons_stats[10];
#endif
}

using namespace tb321fupower;

namespace {

IOLock *gSleepLock = nullptr;
TbSleepState gSleep = {};
uint32_t gPsciVersion = 0;
int32_t gPsciSuspendFeat = -1;
uint32_t gPsciIdleEnabled = 0;
uint32_t gDisplaySleepEnabled = 0;
uint32_t gS2IdleEnabled = 0;

static inline int64_t psciSmc(uint64_t fid, uint64_t a1, uint64_t a2, uint64_t a3) {
    register uint64_t x0 __asm__("x0") = fid;
    register uint64_t x1 __asm__("x1") = a1;
    register uint64_t x2 __asm__("x2") = a2;
    register uint64_t x3 __asm__("x3") = a3;
    __asm__ volatile("smc #0"
                     : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
                     :: "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11",
                        "x12", "x13", "x14", "x15", "x16", "x17", "memory");
    return static_cast<int64_t>(x0);
}

}  // namespace

extern "C" void tb321fu_power_idle_init(void) {
    static volatile int inited = 0;
    if (__atomic_exchange_n(&inited, 1, __ATOMIC_ACQ_REL)) return;
    gSleepLock = IOLockAlloc();

    unsigned v = 0;
    if (PE_parse_boot_argn("psci-idle", &v, sizeof(v))) gPsciIdleEnabled = v ? 1u : 0u;
    v = 0;
    if (PE_parse_boot_argn("display-sleep", &v, sizeof(v))) gDisplaySleepEnabled = v ? 1u : 0u;
    v = 0;
    if (PE_parse_boot_argn("s2idle", &v, sizeof(v))) gS2IdleEnabled = v ? 1u : 0u;

    const int64_t ver = psciSmc(kPsciVersionFid, 0, 0, 0);
    gPsciVersion = (ver > 0) ? static_cast<uint32_t>(ver) : 0u;
    if (gPsciVersion >= 0x00010000u) {
        gPsciSuspendFeat = static_cast<int32_t>(psciSmc(kPsciFeaturesFid, kPsciCpuSuspendFid, 0, 0));
    }
    printf("[TB321FU-PWR] PSCI v%u.%u cpu_suspend_feat=%d psci_idle=%u display_sleep=%u s2idle=%u\n",
           gPsciVersion >> 16, gPsciVersion & 0xffffu, gPsciSuspendFeat,
           gPsciIdleEnabled, gDisplaySleepEnabled, gS2IdleEnabled);
}

#if defined(TB321FU_IPADOS27)
// Keep automatic system sleep disabled. A manual transition is accepted
// only with a working backlight worker and a currently armed wake source.
static bool wakeButtonsReady() {
    return __atomic_load_n(&native_buttons_stats[0], __ATOMIC_ACQUIRE) == 3 &&
           __atomic_load_n(&native_buttons_stats[3], __ATOMIC_ACQUIRE) == 0;
}

static int changeDisplayPower(bool asleep) {
    // gSleepLock protects both this flag and gSleep. A failed wake keeps
    // the phase for button retries but has already resumed touch.
    static bool wakeIncomplete = false;
    if (asleep) {
        if (gSleep.phase != TB_SLEEP_AWAKE)
            return !wakeIncomplete && tb321fu_bl27_off_confirmed() ? 0 : -1;
        if (!wakeButtonsReady() || !&tb321fu_bl_get_level || !&tb321fu_bl_set_sleep ||
            !&tb321fu_touch_set_sleep) return -1;
        const uint32_t current = tb321fu_bl_get_level();
        if (!current) return -1;
        if (!tb321fu_bl27_wait_for_power(true) || !wakeButtonsReady()) {
            // A late completion must not leave the device off with no wake path.
            tb321fu_bl_set_sleep(false);
            return -1;
        }
        tbSleepEnterDisplayOff(gSleep, current);
        tb321fu_touch_set_sleep(true);
        return 0;
    }
    if (gSleep.phase == TB_SLEEP_AWAKE) return 0;
    if (&tb321fu_touch_set_sleep) tb321fu_touch_set_sleep(false);
    wakeIncomplete = !tb321fu_bl27_wait_for_power(false);
    if (wakeIncomplete) return -1;
    tbSleepWake(gSleep, nullptr);
    return 0;
}
#endif

extern "C" int tb321fu_display_set_sleep(bool asleep) {
    if (!gSleepLock) return -1;
    IOLockLock(gSleepLock);
#if defined(TB321FU_IPADOS27)
    const int status = changeDisplayPower(asleep);
    IOLockUnlock(gSleepLock);
    return status;
#else
    if (asleep) {
        const uint32_t curBl = (&tb321fu_bl_get_level) ? tb321fu_bl_get_level() : 0u;
        if (tbSleepEnterDisplayOff(gSleep, curBl)) {
            if (&tb321fu_bl_set_sleep) tb321fu_bl_set_sleep(true);
            if (&tb321fu_touch_set_sleep) tb321fu_touch_set_sleep(true);
            printf("[TB321FU-PWR] display_sleep -> OFF (saved_bl=%u)\n", curBl);
        }
        IOLockUnlock(gSleepLock);
        return 0;
    }

    uint32_t restoreBl = 0u;
    if (tbSleepWake(gSleep, &restoreBl)) {
        if (&tb321fu_touch_set_sleep) tb321fu_touch_set_sleep(false);
        if (&tb321fu_bl_set_sleep) tb321fu_bl_set_sleep(false);
        printf("[TB321FU-PWR] display_sleep -> ON (restore_bl=%u)\n", restoreBl);
    }
    IOLockUnlock(gSleepLock);
    return 0;
#endif
}

extern "C" bool tb321fu_display_is_asleep(void) {
    if (!gSleepLock) return false;
    IOLockLock(gSleepLock);
    const bool asleep = (gSleep.phase != TB_SLEEP_AWAKE);
    IOLockUnlock(gSleepLock);
    return asleep;
}

extern "C" unsigned tb321fu_power_idle_report(char *out, size_t cap) {
    if (!out || cap == 0 || !gSleepLock) return 0;
    IOLockLock(gSleepLock);
    const TbSleepState snap = gSleep;
    IOLockUnlock(gSleepLock);
    const int n = snprintf(out, cap,
        "TB321FU power-idle: psci=v%u.%u susp_feat=%d psci_idle=%u "
        "disp_sleep_en=%u s2idle_en=%u phase=%u slp=%u wk=%u s2=%u\n",
        gPsciVersion >> 16, gPsciVersion & 0xffffu, gPsciSuspendFeat,
        gPsciIdleEnabled, gDisplaySleepEnabled, gS2IdleEnabled,
        static_cast<unsigned>(snap.phase), snap.sleepCount, snap.wakeCount, snap.s2idleCount);
    if (n <= 0) return 0;
    return static_cast<size_t>(n) >= cap ? static_cast<unsigned>(cap - 1u) : static_cast<unsigned>(n);
}
