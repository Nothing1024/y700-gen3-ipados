// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU iPadOS 27.0.1 (24A446) static-link stubs & adapters for optional arm64e weak_import hooks.
// On arm64e.kernel, any referenced weak_import function produces a signed l_<sym>$auth_ptr$ia$...
// relocation that must resolve at static link time.
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <stddef.h>
#include <stdint.h>

class IOService;
class IOMemoryDescriptor;

struct NativeUfsStoreRun {
    uint64_t block;
    uint32_t count;
    void *dst;
};

extern "C" {

// Provided by TB321FU source-storage ShengUfs runtime.
extern int native_ufs_store_read(uint64_t block, uint32_t count, void *dst);

// 1. Storage scatter-gather readv adapter -> delegates directly to single-run native_ufs_store_read().
int native_ufs_store_readv(const NativeUfsStoreRun *runs, uint32_t count) {
    if (!runs) return 0;
    for (uint32_t i = 0; i < count; ++i) {
        if (!native_ufs_store_read(runs[i].block, runs[i].count, runs[i].dst)) {
            return 0;
        }
    }
    return 1;
}

// 2. Boot log checkpoints & RamBlock payload release.
volatile uint32_t boot_log_rounds = 0;
void boot_log_checkpoint(const char *) {}
bool ml_static_mfree_prepare(uintptr_t, size_t) { return false; }

// 3. Upstream Dec-24 GopFramebuffer / Adreno740 optional direct-scanout & DPU hooks.
//    Hardware VBlank VSync (sheng_dpu_vblank_*) is wired in NativeLegacyDisplay.cpp (GIC INTID 115);
//    lock-free GPU fences & display-wait GPU boost (native_adreno_both_rings_fences,
//    native_adreno_ring_done_lockfree, sheng_gpu_note_display_wait) are wired in Tb321fuGpuGlue.cpp.
volatile uint32_t native_external_display_active = 0;
volatile uint32_t sheng_system_sleeping = 0;

void native_adreno_scanout_released(void) {}

bool native_dpu_ubwc_ready(void) { return false; }
void native_dpu_set_scanout_slot(unsigned, uint64_t) {}
bool native_dpu_retain_ubwc_companion(uint64_t, IOMemoryDescriptor **, uint32_t *, uint32_t *, uint32_t *, uint32_t *) {
    return false;
}
bool native_dpu_ubwc_companion_matches(uint64_t, const IOMemoryDescriptor *, bool) { return true; }

extern volatile uint32_t native_legacy_panel_off __attribute__((weak_import));
extern volatile int32_t native_buttons_stats[10] __attribute__((weak_import));
extern void tb321fu_bl_set_sleep(bool asleep) __attribute__((weak_import));
extern void tb321fu_touch_set_sleep(bool asleep) __attribute__((weak_import));
extern void tb321fu_sensors_set_display_off(bool off) __attribute__((weak_import));
extern void tb321fu_audio_set_display_off(bool off) __attribute__((weak_import));
extern void tb321fu_dpu_power_set_standby(bool standby) __attribute__((weak_import));
extern bool tb321fu_display_is_asleep(void) __attribute__((weak_import));
typedef unsigned (*tb321fu_perf_reporter_t)(char *out, size_t size);
extern void tb321fu_register_perf_reporter(tb321fu_perf_reporter_t fn) __attribute__((weak_import));

namespace {
IOLock *gStandbyCoordLock = nullptr;
volatile int gStandbyInitOnce = 0;
uint32_t gStandbyWanted = 0;
uint32_t gStandbyActive = 0;
// Protected by gStandbyCoordLock. Only the worker can enter standby.
uint32_t gStandbyGen = 0;
bool gStandbyRepeat = false;
thread_t gStandbyEntering = THREAD_NULL;
bool gStandbyRestoring = false;
uint32_t gStandbyEnters = 0;
uint32_t gStandbyExits = 0;
uint32_t gStandbyCancelled = 0;

unsigned tb321fuStandbyReport(char *out, size_t cap) {
    if (!out || cap < 48u) return 0u;
    const int n = snprintf(out, cap,
        "TB321FU standby: active=%u wanted=%u enters=%u exits=%u debounced=%u\n",
        __atomic_load_n(&gStandbyActive, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gStandbyEnters, __ATOMIC_RELAXED),
        __atomic_load_n(&gStandbyExits, __ATOMIC_RELAXED),
        __atomic_load_n(&gStandbyCancelled, __ATOMIC_RELAXED));
    if (n <= 0) return 0u;
    return static_cast<size_t>(n) < cap ? static_cast<unsigned>(n) : static_cast<unsigned>(cap - 1u);
}

void standbyChangedLocked() {
    ++gStandbyGen;
    IOLockWakeup(gStandbyCoordLock, &gStandbyGen, false);
}

bool standbyActive() {
    return __atomic_load_n(&gStandbyActive, __ATOMIC_ACQUIRE) != 0u;
}

void resumeStandbyDevices(bool dpuOnly) {
    // Synchronous DPU bandwidth/ACV restore BEFORE first wake RGBA16F scanout.
    if (&tb321fu_dpu_power_set_standby) tb321fu_dpu_power_set_standby(false);
    if (dpuOnly) return;
    if (&tb321fu_touch_set_sleep) tb321fu_touch_set_sleep(false);
    if (&tb321fu_bl_set_sleep) tb321fu_bl_set_sleep(false);
    if (&tb321fu_sensors_set_display_off) tb321fu_sensors_set_display_off(false);
    if (&tb321fu_audio_set_display_off) tb321fu_audio_set_display_off(false);
}

void tb321fuStandbyWorker(void *, wait_result_t) {
    thread_set_thread_name(current_thread(), "tb321fu-standby");
    uint32_t seenGen = 0u;
    for (;;) {
        IOLockLock(gStandbyCoordLock);
        while (gStandbyGen == seenGen) {
            IOLockSleep(gStandbyCoordLock, &gStandbyGen, THREAD_UNINT);
        }
        seenGen = gStandbyGen;
        if (!__atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE) || standbyActive() || gStandbyRestoring) {
            IOLockUnlock(gStandbyCoordLock);
            continue;
        }

        // Ignore transient blank swaps. A new off after a wake needs its own 500 ms.
        uint64_t deadline = 0;
        clock_interval_to_deadline(500u, kMillisecondScale, &deadline);
        IOLockSleepDeadline(gStandbyCoordLock, &gStandbyGen, deadline, THREAD_UNINT);
        const bool unchanged = gStandbyGen == seenGen;
        // Only duplicates arriving during the unlocked panel check matter.
        gStandbyRepeat = false;
        IOLockUnlock(gStandbyCoordLock);

        // The manual display path takes its own sleep lock, possibly across a
        // backlight acknowledgement. Never call it under the coordination lock.
        const bool panelOff = unchanged &&
            ((!&native_legacy_panel_off || __atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE) != 0u) ||
             (&tb321fu_display_is_asleep && tb321fu_display_is_asleep()));
        IOLockLock(gStandbyCoordLock);
        if (!panelOff || gStandbyGen != seenGen || !__atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE)) {
            if (gStandbyGen == seenGen) {
                if (gStandbyRepeat) standbyChangedLocked(); // the panel query may be stale
                else __atomic_store_n(&gStandbyWanted, 0u, __ATOMIC_RELEASE);
            }
            __atomic_add_fetch(&gStandbyCancelled, 1u, __ATOMIC_RELAXED);
            IOLockUnlock(gStandbyCoordLock);
            continue;
        }
        gStandbyEntering = current_thread();
        __atomic_store_n(&gStandbyActive, 1u, __ATOMIC_RELEASE);
        __atomic_add_fetch(&gStandbyEnters, 1u, __ATOMIC_RELAXED);
        IOLockUnlock(gStandbyCoordLock);

        if (standbyActive() && &tb321fu_bl_set_sleep) tb321fu_bl_set_sleep(true);
        // Only stop touch polling with a working hardware wake source.
        if (standbyActive() && &tb321fu_touch_set_sleep && &native_buttons_stats[0] &&
            __atomic_load_n(&native_buttons_stats[0], __ATOMIC_ACQUIRE) == 3) {
            tb321fu_touch_set_sleep(true);
        }
        if (standbyActive() && &tb321fu_sensors_set_display_off) tb321fu_sensors_set_display_off(true);
        if (standbyActive() && &tb321fu_audio_set_display_off) tb321fu_audio_set_display_off(true);
        if (standbyActive() && &tb321fu_dpu_power_set_standby &&
            (!&native_legacy_panel_off || __atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE) != 0u)) {
            tb321fu_dpu_power_set_standby(true);
        }

        IOLockLock(gStandbyCoordLock);
        gStandbyEntering = THREAD_NULL;
        const bool cancelled = !standbyActive();
        IOLockUnlock(gStandbyCoordLock);
        // A wake can race even the final write inside any callback. This
        // worker owns rollback until the callback has actually returned.
        if (cancelled) resumeStandbyDevices(false);
    }
}

void ensureStandbyInit() {
    if (__atomic_load_n(&gStandbyInitOnce, __ATOMIC_ACQUIRE) == 2) return;
    int expected = 0;
    if (__atomic_compare_exchange_n(&gStandbyInitOnce, &expected, 1, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        gStandbyCoordLock = IOLockAlloc();
        if (gStandbyCoordLock) {
            thread_t th = THREAD_NULL;
            if (kernel_thread_start(tb321fuStandbyWorker, nullptr, &th) == KERN_SUCCESS) {
                thread_deallocate(th);
                if (&tb321fu_register_perf_reporter) tb321fu_register_perf_reporter(tb321fuStandbyReport);
            } else {
                IOLockFree(gStandbyCoordLock);
                gStandbyCoordLock = nullptr;
            }
        }
        // Publish only a live worker. On failure a later off notification
        // can retry once, after any partial allocation has been released.
        __atomic_store_n(&gStandbyInitOnce, gStandbyCoordLock ? 2 : 0, __ATOMIC_RELEASE);
    }
}
} // namespace

unsigned tb321fu_standby_report(char *out, size_t cap) {
    return tb321fuStandbyReport(out, cap);
}

void sheng_display_standby_wait_awake(void);

void sheng_display_standby_notify(bool standby) {
    unsigned allow = 1u;
    PE_parse_boot_argn("tb-standby", &allow, sizeof(allow));
    if (!allow) return;
    if (!standby) {
        sheng_display_standby_wait_awake();
        return;
    }
    ensureStandbyInit();
    if (__atomic_load_n(&gStandbyInitOnce, __ATOMIC_ACQUIRE) != 2 || !gStandbyCoordLock) return;
    IOLockLock(gStandbyCoordLock);
    if (!__atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE)) {
        __atomic_store_n(&gStandbyWanted, 1u, __ATOMIC_RELEASE);
        standbyChangedLocked();
    } else {
        gStandbyRepeat = true;
    }
    IOLockUnlock(gStandbyCoordLock);
}

void sheng_display_standby_wait_awake(void) {
    // Also called for ordinary frames. No wakeup or lock on the awake path.
    if (!__atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE)) return;
    IOLockLock(gStandbyCoordLock);
    if (!__atomic_exchange_n(&gStandbyWanted, 0u, __ATOMIC_ACQ_REL)) {
        IOLockUnlock(gStandbyCoordLock);
        return;
    }
    const bool active = __atomic_exchange_n(&gStandbyActive, 0u, __ATOMIC_ACQ_REL) != 0u;
    if (active) __atomic_add_fetch(&gStandbyExits, 1u, __ATOMIC_RELAXED);
    // Never wait for a worker callback from scanout, or recurse into it.
    // During entry the worker will undo all its own device writes. Another
    // thread still restores DPU synchronously through its own bandwidth lock.
    const bool restore = active && gStandbyEntering != current_thread();
    const bool entering = gStandbyEntering != THREAD_NULL;
    if (restore) gStandbyRestoring = true;
    standbyChangedLocked();
    IOLockUnlock(gStandbyCoordLock);
    if (!restore) return;

    resumeStandbyDevices(entering);
    IOLockLock(gStandbyCoordLock);
    gStandbyRestoring = false;
    if (__atomic_load_n(&gStandbyWanted, __ATOMIC_ACQUIRE)) standbyChangedLocked();
    IOLockUnlock(gStandbyCoordLock);
}

// 4. AppleKeyStoreState optional board overrides (-1 => defer to default / aks-sls boot-arg).
int native_aks_per_user_not_found(void) { return -1; }
int native_aks_soft_screen_lock(void) { return -1; }
void native_aks_call_detail(uint32_t, uint32_t, uint64_t, int32_t) {}

// 5. macOS-only runtime telemetry / boot-shim / Ethernet / SoftwareAES hooks.
volatile int native_gpu_bundle_protected = 0;
volatile int native_gpu_bundle_system_view = 0;
volatile int native_owner_boot_shim_stage = 0;
volatile int native_owner_boot_shim_status = 0;
volatile int native_owner_library_apple_stage = 0;
volatile int native_owner_library_apple_status = 0;
volatile int sheng_ethernet_state = 0;
void sheng_ethernet_probe(void) {}
void tb321fu_software_aes_probe(void) {}

// 6. macOS-only touch pointer / desktop touchscreen / ALS HID stubs (iPadOS 27 uses NativeHidInput).
volatile uint32_t tb321fu_ptr_ready = 0;
volatile uint32_t tb321fu_ptr_downs = 0;
volatile uint32_t tb321fu_ptr_ups = 0;
volatile uint32_t tb321fu_ptr_scrolls = 0;
volatile uint32_t tb321fu_ptr_rclicks = 0;
volatile uint32_t tb321fu_ptr_errors = 0;
volatile uint32_t tb321fu_screen_ready = 0;
volatile uint32_t tb321fu_screen_uuid_on_svc = 0;
volatile uint32_t tb321fu_screen_reports = 0;
volatile uint32_t tb321fu_screen_downs = 0;
volatile uint32_t tb321fu_screen_ups = 0;
volatile uint32_t tb321fu_screen_cancels = 0;
volatile uint32_t tb321fu_screen_max_fingers = 0;
volatile uint32_t tb321fu_screen_errors = 0;
volatile uint32_t tb321fu_touch_mode = 0;
volatile uint32_t tb321fu_touch_rot = 0;

void tb321fu_touch_set_mode(uint32_t) {}
void tb321fu_touch_set_rot(uint32_t) {}
bool tb321fu_touch_pop_action(uint32_t *, uint8_t *, int16_t *) { return false; }
unsigned tb321fu_touch_gesture_report(char *out, size_t cap) {
    if (out && cap) out[0] = '\0';
    return 0;
}
IOService *tb321fu_touch_pointer_start(IOService *) { return nullptr; }
void tb321fu_touch_pointer_frame(unsigned, const int *, const int *, const int *, unsigned, uint64_t) {}
IOService *tb321fu_touch_screen_start(IOService *) { return nullptr; }
void tb321fu_touch_screen_frame(unsigned, const int *, const int *, const int *, unsigned, uint64_t) {}
void tb321fu_touch_screen_cancel(void) {}

}  // extern "C"
