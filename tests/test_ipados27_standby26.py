# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the iPadOS standby worker against late and reentrant device callbacks."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = r"""
#include <array>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <thread>

using IOLock = std::mutex;
using thread_t = int *;
using wait_result_t = int;
constexpr thread_t THREAD_NULL = nullptr;
enum { KERN_SUCCESS, THREAD_UNINT, kMillisecondScale };
static thread_local int threadID;
static thread_local bool locked, inCallback;
static thread_t current_thread() { return &threadID; }
static void thread_set_thread_name(thread_t, const char *) {}
static volatile uint32_t native_legacy_panel_off = 1;
static volatile int32_t native_buttons_stats[10] = {3};
static int failure;
static bool enabled = true;
static std::atomic<unsigned> allocations, starts;
static unsigned frees, schedules, deadlines;
static unsigned elapsed, nextOff;
static bool newOffDuringQuery;
static void PE_parse_boot_argn(const char *, unsigned *out, size_t) { *out = enabled; }
static IOLock *IOLockAlloc() { ++allocations; return failure == 1 ? nullptr : new IOLock; }
static void IOLockFree(IOLock *l) { ++frees; delete l; }
static void IOLockLock(IOLock *l) { assert(l && !locked); l->lock(); locked = true; }
static void IOLockUnlock(IOLock *l) { assert(locked); locked = false; l->unlock(); }
static void IOLockWakeup(IOLock *, void *, bool) { assert(locked); ++schedules; }
struct Idle {};
static void IOLockSleep(IOLock *l, void *, int) { IOLockUnlock(l); throw Idle{}; }
static void clock_interval_to_deadline(unsigned n, int scale, uint64_t *d) {
    assert(scale == kMillisecondScale && n == 500);
    *d = n;
}
static int kernel_thread_start(void (*)(void *, int), void *, thread_t *t) {
    ++starts;
    *t = current_thread();
    return failure == 2 ? -1 : KERN_SUCCESS;
}
static void thread_deallocate(thread_t) {}
static void tb321fu_register_perf_reporter(unsigned (*fn)(char *, size_t)) {
    char report[200];
    assert(fn(report, sizeof(report)) > 0);
}

enum Device { Backlight, Touch, Sensors, Audio, Dpu, Count };
static std::array<std::atomic<bool>, Count> off{};
static bool nested, late, replace, duringQuery, duringRestore;
static Device cancelAt = Count;
static unsigned touchMasks, dpuRestores;
void sheng_display_standby_wait_awake();
void sheng_display_standby_notify(bool);
static void worker();
static void wake() {
    __atomic_store_n(&native_legacy_panel_off, 0, __ATOMIC_RELEASE);
    sheng_display_standby_wait_awake();
}
static void request() {
    __atomic_store_n(&native_legacy_panel_off, 1, __ATOMIC_RELEASE);
    sheng_display_standby_notify(true);
}
static void IOLockSleepDeadline(IOLock *l, void *, uint64_t d, int) {
    assert(d == 500);
    ++deadlines;
    IOLockUnlock(l);
    // A duplicate off every 100 ms would push a restartable timeout out
    // to 1700 ms. Simulate the wait returning on the first actual wake.
    const unsigned due = elapsed + d;
    const unsigned before = schedules;
    while (nextOff && nextOff <= due && nextOff <= 1200) {
        elapsed = nextOff;
        nextOff += 100;
        std::thread(request).join();
        if (schedules != before) { IOLockLock(l); return; }
    }
    elapsed = due;
    if (replace) {
        replace = false;
        std::thread([] { wake(); request(); }).join();
    }
    IOLockLock(l);
}
static bool tb321fu_display_is_asleep() {
    assert(!locked);
    if (newOffDuringQuery) {
        newOffDuringQuery = false;
        std::thread(request).join();
        return false; // query sampled before the newer off
    }
    if (duringQuery) {
        std::thread(wake).join();
        return true; // the answer was already stale on return
    }
    return false;
}
static void device(Device id, bool sleep) {
    assert(!locked && !inCallback);
    inCallback = true;
    if (sleep && id == Touch) ++touchMasks;
    if (!sleep && id == Dpu) ++dpuRestores;
    if (!late) off[id] = sleep;
    if (sleep && id == cancelAt) {
        if (nested) wake();
        else std::thread(wake).join();
    }
    if (!sleep && id == Dpu) {
        sheng_display_standby_wait_awake(); // no recursion into hardware
        if (duringRestore) {
            duringRestore = false;
            request();
            std::thread(worker).join(); // the new request cannot enter yet
        }
    }
    if (late) off[id] = sleep;
    inCallback = false;
}
static void tb321fu_bl_set_sleep(bool b) { device(Backlight, b); }
static void tb321fu_touch_set_sleep(bool b) { device(Touch, b); }
static void tb321fu_sensors_set_display_off(bool b) { device(Sensors, b); }
static void tb321fu_audio_set_display_off(bool b) { device(Audio, b); }
static void tb321fu_dpu_power_set_standby(bool b) { device(Dpu, b); }
// COORDINATOR
static void worker() {
    try { tb321fuStandbyWorker(nullptr, 0); } catch (Idle &) {}
    assert(!locked);
}
static void awake() {
    assert(!gStandbyActive && !gStandbyWanted);
    for (auto &state : off) assert(!state.load());
    assert(gStandbyEnters == gStandbyExits);
    unsigned prior = schedules;
    for (unsigned i = 0; i < 240; ++i) wake();
    assert(schedules == prior);
}
int main() {
    enabled = false;
    request();
    assert(!gStandbyCoordLock);
    enabled = true;
    for (int kind : {1, 1, 2, 2}) {
        failure = kind;
        const unsigned prior = allocations;
        request();
        sheng_display_standby_notify(false);
        wake();
        assert(allocations == prior + 1);
        assert(!gStandbyCoordLock && !gStandbyWanted && !schedules);
    }
    assert(starts == 2 && frees == 2);
    failure = 0;
    std::thread first(request), second(request);
    first.join(); second.join();
    assert(allocations == 5 && starts == 3 && gStandbyCoordLock && gStandbyWanted);
    wake(); // no worker has yet run
    worker();
    assert(!deadlines && !gStandbyEnters);

    request();
    native_legacy_panel_off = 0;
    duringQuery = true;
    worker();
    duringQuery = false;
    assert(!gStandbyEnters);
    awake();

    replace = true;
    deadlines = 0;
    request();
    worker();
    assert(deadlines == 2 && gStandbyEnters == 1 && gStandbyActive);
    for (auto &state : off) assert(state.load());
    wake();
    assert(dpuRestores == 1);
    awake();

    // One continuing blank keeps the first 500 ms deadline. Once asleep
    // duplicate requests must not schedule the worker either.
    elapsed = deadlines = 0;
    nextOff = 100;
    request();
    unsigned scheduled = schedules;
    worker();
    assert(gStandbyActive && deadlines == 1 && elapsed == 500);
    for (; nextOff <= 1200; nextOff += 100) request();
    nextOff = 0;
    assert(schedules == scheduled && gStandbyEnters == 2);
    wake();
    awake();

    // A failed panel check retires an old request. A new off arriving
    // inside the unlocked check needs another complete debounce window.
    request();
    native_legacy_panel_off = 0;
    worker();
    awake();
    deadlines = 0;
    request();
    native_legacy_panel_off = 0;
    newOffDuringQuery = true;
    worker();
    assert(gStandbyActive && deadlines == 2 && gStandbyEnters == 3);
    wake();
    awake();

    for (int ready : {-9, 1, 3}) {
        native_buttons_stats[0] = ready;
        touchMasks = 0;
        request();
        worker();
        assert(gStandbyActive && touchMasks == unsigned(ready == 3));
        std::thread a(wake), b(wake);
        a.join(); b.join();
        awake();
    }

    for (Device which : {Backlight, Touch, Sensors, Audio, Dpu}) {
        for (bool recursive : {false, true}) {
            for (bool delayed : {false, true}) {
                late = delayed;
                nested = recursive;
                cancelAt = which;
                touchMasks = dpuRestores = 0;
                unsigned before = gStandbyEnters;
                request();
                worker();
                assert(gStandbyEnters == before + 1 && dpuRestores);
                assert(touchMasks == unsigned(which != Backlight));
                awake();
            }
        }
    }

    cancelAt = Count;
    request();
    worker();
    duringRestore = true;
    unsigned before = gStandbyEnters;
    wake();
    assert(gStandbyWanted && !gStandbyActive && gStandbyEnters == before);
    worker();
    assert(gStandbyEnters == before + 1 && gStandbyActive);
    wake();
    awake();
    IOLockFree(gStandbyCoordLock);
}
"""


class Standby26(unittest.TestCase):
    def test_cancel_and_reentry(self):
        source = (ROOT / "package/Tb321fuIpados27Stubs.cpp").read_text()
        start = source.index("namespace {\nIOLock *gStandbyCoordLock")
        program = PROGRAM.replace("// COORDINATOR", source[start:source.index("// 4. AppleKeyStore", start)])
        env = {key: val for key, val in os.environ.items() if key != "SDKROOT"}
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "standby"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-Wno-pointer-bool-conversion", "-O1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-pthread", "-x", "c++", "-", "-o", str(exe)],
                           input=program, text=True, check=True, env=env, timeout=30)
            subprocess.run([str(exe)], cwd=temp, env=env, check=True, timeout=12)


if __name__ == "__main__":
    unittest.main()
