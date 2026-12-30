# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay en0 transitions with deterministic ONCE work and a retained interface."""
import ast
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

FIXTURE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_wifi25.py")))


PRE = r"""
#include <sys/kern_event.h>
#include <net/if.h>
#include <net/net_kev.h>
#include <cassert>
#include <cerrno>
#include <cstddef>
#include <cstdlib>
#include <cstdio>
#include <cstring>

static_assert(KEV_MSG_HEADER_SIZE == 24 && sizeof(net_event_data) == 24);
#define SHENG_WIFI_ETHERNET 0
enum { IFNET_FAMILY_ETHERNET=2, THREAD_CALL_PRIORITY_KERNEL=1, THREAD_CALL_OPTIONS_ONCE=1 };
struct kev_msg { unsigned vendor_code, kev_class, kev_subclass, event_code;
                 struct { unsigned data_length; void *data_ptr; } dv[5]; };
struct Interface { unsigned flags, refs; };
using ifnet_t = Interface *;
using thread_call_param_t = void *;
using thread_call_t = void (*)(void*, void*);
static Interface en0, replacement;
static ifnet_t gIf, live;
static thread_call_t work;
static unsigned lookups, releases, sends, direct, allocations, gLinkUpMs, generation, flagsError;
static unsigned appleCount;
static uint8_t appleData[6][32];
static bool noMemory, queued, running, driverLock, failedPost, inCallback;
static void (*duringLookup)(), (*duringEvent)(), (*beforeReturn)();
static void (*duringSnapshot)(), (*duringFlags)(), (*duringSsid)();
static void runHook(void (*&hook)());
static bool disconnectRace, runUpImmediately;
static void flush();
static unsigned appleUp, appleDown, completionCount;
static unsigned continuous_ms(){return 10;}
namespace tbwifi {
    enum { DoneErrors, Done };
    void note(unsigned) { abort(); }
    void resetHits() {}
    void invalidateBeacons(unsigned) {}
}
static int ifnet_set_flags(ifnet_t iface, unsigned value, unsigned mask) {
    if (flagsError) return EIO;
    if (value & mask & IFF_RUNNING) runHook(duringFlags);
    iface->flags = (iface->flags & ~mask) | (value & mask);
    return 0;
}
static unsigned ifnet_flags(ifnet_t iface) { return iface->flags; }
static thread_call_t thread_call_allocate_with_options(thread_call_t fn, void *obj, int prio, unsigned options) {
    assert(!obj && prio == THREAD_CALL_PRIORITY_KERNEL && options == THREAD_CALL_OPTIONS_ONCE);
    assert(!allocations++);
    work = noMemory ? nullptr : fn;
    return work;
}
static void thread_call_enter(thread_call_t arg) {
    assert(work && work == arg);
    queued = true;  // ONCE coalesces pending calls and requeues a running call at exit.
    if (runUpImmediately && (en0.flags & IFF_RUNNING)) flush();
}
static void runHook(void (*&hook)()) {
    if (hook) { auto fn = hook; hook = nullptr; fn(); }
}
static int ifnet_find_by_name(const char *name, ifnet_t *out) {
    assert(!driverLock && running && !strcmp(name,"en0"));
    ++lookups;
    runHook(duringLookup);
    *out = live;
    if (!live) return ENXIO;
    ++live->refs;
    return 0;
}
static void ifnet_release(ifnet_t iface) {
    assert(!driverLock && running && iface->refs == 1);
    --iface->refs;
    ++releases;
}
static void payload(unsigned vendor, unsigned cls, unsigned sub, unsigned event,
                    const void *data, size_t length) {
    assert(vendor == KEV_VENDOR_APPLE && cls == KEV_NETWORK_CLASS && sub == KEV_DL_SUBCLASS);
    assert(event == unsigned((en0.flags & IFF_RUNNING) ? KEV_DL_LINK_ON : KEV_DL_LINK_OFF));
    net_event_data expected{};
    expected.if_family = IFNET_FAMILY_ETHERNET;
    memcpy(expected.if_name, "en", 3);
    assert(length == sizeof expected && !memcmp(data, &expected, length));
    ++sends;
}
static int sheng_kev_post(kev_msg *msg) {
    if (msg->kev_class == 6) {
        if (disconnectRace) {
            if (msg->event_code == 2) runHook(duringSsid);
            if (msg->event_code == 4) {
                assert(msg->dv[1].data_length == 32);
                if (*static_cast<uint8_t *>(msg->dv[1].data_ptr)) ++appleDown;
                else ++appleUp;
            }
            return 0;
        }
        const char name[16] = "en0";
        const unsigned codes[] = {2, 3, 4, 4, 2, 3};
        const unsigned lengths[] = {0, 28, 32, 32, 0, 28};
        assert(appleCount < 6 && msg->vendor_code == KEV_VENDOR_APPLE && msg->kev_subclass == 1);
        assert(msg->event_code == codes[appleCount] && msg->dv[0].data_length == sizeof name);
        assert(!memcmp(msg->dv[0].data_ptr, name, sizeof name));
        assert(msg->dv[1].data_length == lengths[appleCount] && !msg->dv[2].data_length);
        if (lengths[appleCount])
            memcpy(appleData[appleCount], msg->dv[1].data_ptr, lengths[appleCount]);
        ++appleCount;
        return 0;
    }
    assert(noMemory && !running && !msg->dv[1].data_length);
    payload(msg->vendor_code, msg->kev_class, msg->kev_subclass, msg->event_code,
            msg->dv[0].data_ptr, msg->dv[0].data_length);
    ++direct;
    return 0;
}
static int ifnet_event(ifnet_t iface, kern_event_msg *msg) {
    assert(running && !driverLock && !inCallback && iface == live && iface == gIf && iface->refs == 1);
    assert(!(reinterpret_cast<uintptr_t>(msg) % alignof(kern_event_msg)));
    assert(!msg->id && msg->total_size == KEV_MSG_HEADER_SIZE + sizeof(net_event_data));
    ++generation;  // In XNU dlil_post_complete_msg does this before kev_post_msg.
    payload(msg->vendor_code, msg->kev_class, msg->kev_subclass, msg->event_code,
            &msg->event_data, msg->total_size - KEV_MSG_HEADER_SIZE);
    inCallback = true;
    runHook(duringEvent);
    inCallback = false;
    return failedPost ? ENOBUFS : 0;
}
enum { NW_STA_UP=1, NW_RES_OK=0, NW_RES_BAD_KEY=1, NW_RES_TIMEOUT=2 };
struct nw_wifi_status { unsigned state; int signal_dbm; };
static bool radioUp = true, gKeepJoin, gUserJoin;
static void nw_wifi_disconnect() { radioUp = false; }
static void sheng_wifi_wake() {}
static void nw_wifi_status_get(nw_wifi_status *out) {
    *out = radioUp ? nw_wifi_status{NW_STA_UP, -65} : nw_wifi_status{};
    runHook(duringSnapshot);
}
static bool gJoinPending;
static unsigned gAir, gLastPsScanMs, gConnectionId, gAssocResult;
static void log(int, const char *, ...) {}
static void post_association_result() { assert(disconnectRace); ++completionCount; }
"""

CASES = r"""
static void change(bool up) {
    assert(!driverLock);
    driverLock = true;
    post_link(up);
    driverLock = false;
    if (gIf && !flagsError) assert(en0.flags == unsigned(IFF_UP | (up ? IFF_RUNNING : 0)));
}
static void flush() {
    for (unsigned i = 0; queued; ++i) {
        assert(!running && i < 5);
        queued = false;
        running = true;
        work(nullptr, nullptr);
        runHook(beforeReturn);
        running = false;
        assert(!en0.refs && !replacement.refs);
    }
}
static void disconnectCases() {
    disconnectRace = true;
    for (unsigned phase = 0; phase < 7; ++phase) {
        // The worker is interrupted by a disconnect ioctl after copying an
        // UP snapshot, inside ifnet_set_flags, or starting Apple notifications.
        radioUp = true; gLinkSuppressed = false; gJoinPending = true;
        appleUp = appleDown = completionCount = 0;
        switch (phase) {
        case 0: duringSnapshot = disconnect_user; break;
        case 1: duringFlags = disconnect_user; break;
        case 2: duringSsid = disconnect_user; break;
        case 3: duringSnapshot = [] { duringSnapshot = disconnect_user; }; break;
        case 4: duringSnapshot = [] {
            disconnect_user();
            // Suppression may have cleared before the old callback resumes.
            gLinkSuppressed = false; gJoinPending = true;
        }; break;
        case 5: duringFlags = disconnect_user; runUpImmediately = true; break;
        case 6: duringSnapshot = [] { gPower = false; disconnect_user(); }; break;
        }
        const unsigned before = sends;
        on_connect_done(NW_RES_OK); flush();
        runUpImmediately = false;
        assert(!radioUp && !gLinkUpMs && !(en0.flags & IFF_RUNNING));
        assert(completionCount == 1 && gJoinPending == (phase == 4));
        // Without a worker an UP delivered before a late disconnect is
        // already visible and cannot be coalesced with its following DOWN.
        const unsigned down = before + 1 + (noMemory && (phase == 2 || phase == 3));
        assert(appleDown == 1 && !appleUp && sends == down);
        // The next actual link must still be announced normally.
        gPower = true; radioUp = true; gLinkSuppressed = false; gJoinPending = true;
        on_connect_done(NW_RES_OK); flush();
        assert(completionCount == 2 && !gJoinPending);
        assert(appleUp == 1 && (en0.flags & IFF_RUNNING) && sends == down + 1);
    }
}
int main(int argc, char **) {
    change(true);
    assert(!queued && !sends && !lookups);
    noMemory = argc > 1;
    live = &en0;
    attach(live);
    assert(allocations == 1);
    flagsError = true;
    change(true);
    flagsError = false;
    assert(!queued && !sends);
    change(true); change(true);
    if (noMemory) {
        change(false); change(false);
        assert(direct == 4 && sends == 4 && !generation && !lookups && !queued);
        disconnectCases();
        return 0;
    }
    assert(queued && !sends);
    flush(); assert(sends == 1);
    change(true); flush(); assert(sends == 2);
    change(false); change(true); flush(); assert(sends == 3);
    // The visible state changes while the worker pins en0, after taking its first ticket.
    duringLookup = []{ change(true); };
    change(false); flush(); assert(sends == 4);
    // A synchronously reentering client and a change at callback exit both run serially.
    duringEvent = []{ change(true); };
    change(false); flush(); assert(sends == 6 && (en0.flags & IFF_RUNNING));
    beforeReturn = []{ change(true); };
    change(false); flush(); assert(sends == 8 && (en0.flags & IFF_RUNNING));
    failedPost = true;
    change(false); flush(); assert(sends == 9 && !direct);
    failedPost = false;
    change(true); live = &replacement; flush(); assert(sends == 9);
    change(true); live = nullptr; flush(); assert(sends == 9);
    live = &en0;
    change(true); flush(); assert(sends == 10);
    // Apple80211 notifications keep their original order, sizes and bytes.
    on_connect_done(NW_RES_OK);
    assert(appleCount == 3 && queued && sends == 10);
    flush();
    on_link_lost(7);
    assert(appleCount == 6 && queued && sends == 11);
    flush();
    assert(sends == 12 && appleCount == 6);
    bssid_changed_event joined{}, left{};
    joined.reason = 3; left.reason = 2;
    assert(!memcmp(&joined, appleData[1], sizeof joined) && !memcmp(&left, appleData[5], sizeof left));
    link_event up{}, down{};
    up.rssi = -65; up.noise = static_cast<uint16_t>(-95); up.snr = 30;
    down.down = 1; down.involuntary = 1; down.reason = 7;
    assert(!memcmp(&up, appleData[2], sizeof up) && !memcmp(&down, appleData[3], sizeof down));
    // All 510 short batches must produce exactly one final-state refresh.
    for (unsigned count = 1; count <= 8; ++count) {
        for (unsigned bits = 0; bits < (1u << count); ++bits) {
            const unsigned before = sends;
            for (unsigned i = 0; i < count; ++i) change((bits >> i) & 1u);
            flush();
            assert(sends == before + 1);
        }
    }
    assert(generation == sends && releases + 1 == lookups && !direct);
    disconnectCases();
}
"""


def harness(src):
    build = (FIXTURE["ROOT"] / "scripts/build-tb321fu-ipados27.py").read_text()
    compat = ast.literal_eval(build.split("wifi_net_compat = ", 1)[1].split("\n)", 1)[0] + "\n)")
    types = (src[src.index("_Atomic(bool) gPower = true;"):src.index("bool gKeepJoin;")] +
             src[src.index("enum { kEvPowerChanged"):src.index("// 26C5035r apple80211_join_status")] +
             src[src.index("struct link_event {"):src.index("static_assert(sizeof(scan_result)")])
    handlers = (src[src.index("void post_event("):src.index("void post_association_result()")] +
                src[src.index("void disconnect_user()"):src.index("int wait_teardown(")] +
                src[src.index("void on_connect_done("):src.index("void on_link_update(")])
    publish = src[src.index("  gTbLinkCall = thread_call_allocate_with_options("):]
    publish = publish[:publish.index("  nw_wifi_set_events(")]
    return (PRE + compat + types + handlers +
            "\nstatic void attach(ifnet_t ifp) {\n" + publish + "\n}\n" + CASES)


@unittest.skipUnless(sys.platform == "darwin" and (FIXTURE["SHENG"] / "WifiNet.cpp").exists(),
                     "requires a Darwin SDK and pinned UniXNU-sheng sources")
class WifiLink25(unittest.TestCase):
    def test_bsd_link_delivery(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src = FIXTURE["stage"](work)
            code = harness(src)
            exe = work / "link"
            for opt in ([], ["-DXNU_KERN_EVENT_DATA_IS_VLA"]):
                with self.subTest(flags=opt):
                    subprocess.run(["xcrun", "--sdk", "macosx", "clang++", "-std=c++17", "-O1",
                                    "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                                    "-fno-sanitize-recover=all", *opt, "-x", "c++", "-", "-o", exe],
                                   input=code.encode(), env=env, check=True, timeout=30)
                    subprocess.run([exe], env=env, check=True, timeout=10)
                    subprocess.run([exe, "no-memory"], env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
