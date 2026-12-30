# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the staged Apple80211 request and result paths against a fake radio."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHENG = ROOT.parent / 'refs/UniXNU-sheng/package'
ATH = ROOT.parent / 'refs/Ath12kWifi/include'


def stage(out):
    script = (ROOT / 'scripts/build-tb321fu-ipados27.py').read_text()
    block = script[script.index('wifi_scan_text = '):script.index("wifi_net_src = WIFI_OUT / 'WifiNet.cpp'")]
    def require(condition, detail):
        if not condition:
            raise AssertionError(detail)
    context = dict(WIFI_OUT=out, LEGACY_SHENG_PKG=SHENG, require=require)
    sys.path.insert(0, str(ROOT / 'scripts'))
    try:
        exec(block, context)
    finally:
        sys.path.pop(0)
    return context['wifi_net_text']


def extract(src):
    def between(left, right):
        start = src.index(left)
        return src[start:src.index(right, start)]
    return (
        PREAMBLE
        + between('#include "WifiScan.h"', 'static_assert(SHENG_WIFI_SCAN_FREQUENCIES')
        + between('struct apple80211req {', '// request types')
        + between('_Atomic(bool) gPower = true;', 'bool gKeepJoin;')
        + between('uint64_t gLastPsScanMs;', '// When the channels')
        + between('void post_event(', '// link state')
        + between('static unsigned gTbDownSerial;', 'void post_link_down(')
        + between('void on_scan_done()', 'void on_connect_done(')
        + between('void fill_channel(', '// A get that gives no buffer')
        + between('int copy_in(', 'int copy_association(')
        + between('uint32_t effective_power_save()', 'int map_state(')
        + '\nint apple80211(bool set, apple80211req &rq) {\n'
        + between('  nw_wifi_status st; visible_status(st);\n  const int type', '    case kPower: {')
        + between('    case kScanReq: case kScanReqMultiple:', '    case kAssociate: {')
        + between('    case kScanCacheClear:', '    case kLocale:')
        + '\n    default: return EOPNOTSUPP; } }\n  switch(type) {\n'
        + between('  case kSupportedChannels: case kHwSupportedChannels:', '  case kCurrentNetwork: {')
        + '\n  default: return EOPNOTSUPP; } }\n'
        + 'int ioctl_request(apple80211req *rq, unsigned long cmd) {\n'
        + between('    int e = apple80211(cmd == SIOCSA80211, *rq);', '    // every request')
        + 'return e; }\n'
        + 'static void load_options() {\n'
        + between('  { uint32_t diagnostics = 0; PE_parse_boot_argn("log-wifi"', '  { uint32_t hwCsum = 1;')
        + '}\n'
        + CASES
    )


PREAMBLE = r"""
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <mutex>
#include <thread>
#include "nw_abi.h"
#include "WifiScanResult.h"
#include "WifiScanPolicy.h"
#define user_addr_t uintptr_t
#define SHENG_WIFI_ETHERNET 1
static void sheng_ethernet_wifi_link(bool) {}
struct nw_wifi_stats nw_wifi_stats{};
static void (*during_read)(), (*during_copy)();
using channel = sheng_wifi_channel;
using scan_result = sheng_wifi_scan_result;
struct channels_list { uint32_t version, count; channel list[401]; uint32_t unused; };
enum { kScanReq = 10, kScanResult = 11, kScanReqMultiple = 86, kScanTypeCached = 3,
       kSupportedChannels = 27, kHwSupportedChannels = 254, kEvScanDone = 10,
       kScanCacheClear = 90, SIOCSA80211 = 1, kMillisecondScale = 1, KEV_VENDOR_APPLE = 1 };
static uint64_t now_ms = 90000, deadline;
static unsigned radio_calls, timer_arms, events, freq_count, failures;
static unsigned last_freq, last_name_len;
static int copy_error, post_error, submit_error;
static bool no_timer;
static bool gRxProfile, teardown, with_rssi;
static unsigned rssi_arg;
static const char *args = "";
static const char *PE_boot_args() { return args; }
extern "C" {
volatile uint32_t tb321fu_autoreset_deadline_sec, tb321fu_autoreset_elapsed_sec;
}
static bool PE_parse_boot_argn(const char *arg, void *out, int size) {
    if (!with_rssi || strcmp(arg, "tb-rssi") || size != 4) return false;
    memcpy(out, &rssi_arg, sizeof rssi_arg);
    return true;
}
static nw_wifi_status station;
static sheng_wifi_air gAir;
static uint64_t gLinkUpMs;
static uint32_t gPowerSaveMode;
static const char *caller = "wifid";
static nw_bss_info held[3];
static int held_count;
struct kev_msg { unsigned vendor_code, kev_class, kev_subclass, event_code;
                 struct { unsigned data_length; void *data_ptr; } dv[2]; };
using thread_call_t = void *;
using thread_call_param_t = void *;
static thread_call_param_t timerCookie;
static std::mutex scanLock;
static auto *gLock = &scanLock;
static void lck_mtx_lock(std::mutex *lock) { lock->lock(); }
static void lck_mtx_unlock(std::mutex *lock) { lock->unlock(); }
static void log(int, const char *, ...) {}
static int sheng_kev_post(kev_msg *) { ++events; return post_error; }
static thread_call_t thread_call_allocate(void (*)(void *, void *), void *) {
    return no_timer ? nullptr : &timer_arms;
}
static void thread_call_free(thread_call_t) {}
static void (*beforeArm)();
static void clock_interval_to_deadline(unsigned ms, int, uint64_t *at) {
    *at = now_ms + ms;
    if (beforeArm) { auto fn = beforeArm; beforeArm = nullptr; fn(); }
}
static void thread_call_enter1_delayed(thread_call_t timer, thread_call_param_t cookie, uint64_t at) {
    if (!timer) ++failures;
    ++timer_arms; deadline = at; timerCookie = cookie;
}
static uint64_t mach_continuous_time() { return now_ms * 1000000; }
static uint64_t continuous_ms() { return now_ms; }
static void absolutetime_to_nanoseconds(uint64_t ns, uint64_t *out) { *out = ns; }
static void *IOMallocData(size_t n) { return malloc(n); }
static void IOFreeData(void *p, size_t) { free(p); }
static void visible_status(nw_wifi_status &st) { st = station; }
static void sheng_wifi_wake() {}
static int nw_wifi_teardown_pending() { return teardown; }
extern "C" void proc_selfname(char *out, int n) { snprintf(out, n, "%s", caller); }
extern "C" void nw_wifi_status_get(nw_wifi_status *st) { *st = station; }
extern "C" int nw_wifi_bss_count() { return held_count; }
extern "C" int nw_wifi_bss_get(int i, nw_bss_info *b) {
    if (i < 0 || i >= held_count) return -1;
    *b = held[i];
    if (during_read) { auto fn = during_read; during_read = nullptr; fn(); }
    return 0;
}
extern "C" int nw_wifi_scan_frequencies(const uint8_t *ssid, size_t len, const uint32_t *freq, size_t n) {
    last_freq = n ? freq[n - 1] : 0;
    last_name_len = ssid ? static_cast<unsigned>(len) : 0;
    ++radio_calls; freq_count = (unsigned)n; return submit_error;
}
static int copyout(const void *src, uintptr_t dst, size_t n) {
    if (during_copy) { auto fn = during_copy; during_copy = nullptr; fn(); }
    if (copy_error) return copy_error;
    memcpy((void *)dst, src, n); return 0;
}
static int copyin(uintptr_t src, void *dst, size_t n) { memcpy(dst, (void *)src, n); return 0; }
"""

CASES = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ++failures; } } while (0)
int main() {
    // One stale entry followed by fresh 5 GHz and 2.4 GHz entries.
    held_count = 3; held[0].age_ms = 61000; held[1].age_ms = 1250;
    held[1].freq_mhz = 5825; held[2].freq_mhz = 2412;
    const uint8_t fakeBssid[6] = {0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
    memcpy(held[1].bssid, fakeBssid, sizeof(fakeBssid));
    held[1].ssid_len = 32; memset(held[1].ssid, 'X', 32);
    held[1].ie_len = sizeof(held[1].ie);
    held[1].ie[0] = 1; held[1].ie[1] = 250;
    held[1].ie[252] = 221; held[1].ie[253] = 180; // ath12k cut the last vendor IE at byte 384
    scan_result result{};
    apple80211req rq{}; rq.req_type = kScanResult; rq.req_len = sizeof(result);
    rq.req_data = (uintptr_t)&result;
    copy_error = EFAULT;
    CHECK(ioctl_request(&rq, 0) == EFAULT);
    copy_error = 0;
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 165);
    CHECK(result.ch.flags == 0x12 && result.timestamp == (now_ms - 1250) * 1000000);
    CHECK(!memcmp(result.bssid, fakeBssid, 6) && result.ssid_length == 32);
    CHECK(!memcmp(result.ssid, held[1].ssid, sizeof(result.ssid)));
    CHECK(result.elements_length == 252);
    caller = "other";
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 1);
    CHECK(ioctl_request(&rq, 0) == EIO);
    rq.req_len = SHENG_WIFI_SCAN_ELEMENTS + 100;
    CHECK(ioctl_request(&rq, 0) == 0 && result.elements_length == 0);
    rq.req_len = sizeof(result); rq.req_kernel = 1;
    CHECK(ioctl_request(&rq, 0) == 0);
    rq.req_kernel = 0;
    CHECK(ioctl_request(&rq, 0) == EIO);

    // The board advertises 13+25=38 channels. Keep the full-band fallback
    // for more than 32 frequencies and exact channel lists below that limit.
    channels_list channels{};
    rq.req_type = kSupportedChannels; rq.req_len = sizeof(channels); rq.req_data = (uintptr_t)&channels;
    CHECK(ioctl_request(&rq, 0) == 0 && channels.count == 38);
    uint8_t data[4096]{};
    memcpy(data + SHENG_WIFI_SCAN_ONE_CHANNELS, channels.list, channels.count * sizeof(channel));
    rq.req_type = kScanReq; rq.req_len = sizeof(data); rq.req_data = (uintptr_t)data;
    station.state = NW_STA_UP; gLinkUpMs = 10000; gPowerSaveMode = 1;
    data[SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT] = 2;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && freq_count == 2);
    now_ms += 500; on_scan_done();
    data[SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT] = channels.count;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && radio_calls == 2 && freq_count == 0);
    now_ms += 12001; on_scan_done();

    // Repeated queries on the same channels must not move the 2s completion deadline.
    no_timer = true;
    CHECK(ioctl_request(&rq, SIOCSA80211) == ENOMEM);
    no_timer = false;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0);
    const uint64_t first = deadline;
    now_ms += 1200;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && deadline == first && timer_arms == 1);
    now_ms = deadline;
    post_error = EIO; cached_scan_done(nullptr, timerCookie);
    CHECK(events == 3);
    post_error = 0; station.state = NW_STA_IDLE; submit_error = -1;
    CHECK(ioctl_request(&rq, SIOCSA80211) == ENETDOWN);
    uint32_t vals[16]{};
    tb321fu_ipados27_wifi_stats(vals);
    CHECK(vals[0] == 6 && vals[1] == 2 && vals[2] == 1);
    CHECK(vals[3] == 2 && vals[4] == 1);
    CHECK(vals[5] == 7 && vals[6] == 3 && vals[7] == 1 && vals[8] == 1);
    CHECK(vals[9] == 2 && vals[10] == 2 && vals[11] == 1);
    const uint32_t lastDown = (uint32_t(ENETDOWN) << 24) | (kScanReq << 16) | sizeof(result);
    CHECK(vals[12] == lastDown && vals[13] == 0 && vals[14] == 12001 && vals[15] == 1);

    // A new directed request supersedes a pending cache timer. Its late
    // callback must neither end the active scan nor release the cursor.
    station.state = NW_STA_UP; gLinkUpMs = now_ms - 20000;
    submit_error = 0;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && timer_arms == 2);
    memset(data, 0, sizeof(data));
    data[SHENG_WIFI_SCAN_SSID_COUNT] = 1;
    data[SHENG_WIFI_SCAN_SSIDS + 4] = 1;
    data[SHENG_WIFI_SCAN_SSIDS + 8] = 'X';
    data[SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT] = 1;
    memcpy(data + SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, &channels.list[37], sizeof(channel));
    rq.req_type = kScanReqMultiple;
    station.state = NW_STA_IDLE;
    CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && last_name_len == 1 && last_freq == 5825);
    cached_scan_done(nullptr, timerCookie);
    CHECK(events == 3 && gScanning != 0);
    now_ms += 700;
    on_scan_done();
    CHECK(events == 4 && gScanning == 0);

    // A retry after a bad destination must not consume a fresh BSS. Only a
    // real user copyout with room for the timestamp contributes to zeroTs.
    caller = "wifid"; rq.req_type = kScanResult; rq.req_len = sizeof(result);
    rq.req_data = 0;
    CHECK(ioctl_request(&rq, 0) == EINVAL);
    rq.req_data = (uintptr_t)&result;
    now_ms = 1250;
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 165 && !result.timestamp);
    tb321fu_ipados27_wifi_stats(vals);
    CHECK(vals[6] == 4 && vals[7] == 2 && vals[8] == 2 && vals[13] == 1);
    CHECK(vals[14] == 700 && vals[15] == 1);
    CHECK(vals[12] == lastDown); // later successful requests/GETs preserve the most recent SET error

    // 24A446 Apple80211ScanAsync begins waiting for completion after SET.
    // A type-3 hit also has to support an immediate synchronous reader.
    now_ms = 130000;
    const unsigned before = radio_calls;
    apple80211req cached{}; cached.req_type = kScanReqMultiple;
    cached.req_data = (uintptr_t)data; cached.req_len = sizeof(data);
    data[SHENG_WIFI_SCAN_TYPE] = kScanTypeCached;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0);
    CHECK(radio_calls == before && events == 4 && timer_arms == 3 && deadline == now_ms + 100);
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 165);
    now_ms += 100;
    cached_scan_done(nullptr, timerCookie);
    CHECK(events == 5 && !gScanning);
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 1);
    CHECK(ioctl_request(&rq, 0) == EIO);
    memset(data, 0, sizeof(data));
    cached.req_type = kScanReq;
    data[0x34] = kScanTypeCached;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && timer_arms == 4);
    const uint64_t scheduled = deadline;
    now_ms += 50;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == scheduled && timer_arms == 4);
    now_ms = scheduled;
    cached_scan_done(nullptr, timerCookie);
    CHECK(events == 6 && radio_calls == before && !gScanning);

    // The radio retains snapshots for 120 seconds but the result iterator
    // drops any entry over 60 seconds old. An all-expired list is a miss.
    held[1].age_ms = 61000; held[2].age_ms = 61000;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && radio_calls == before + 1);
    now_ms += 700; on_scan_done();
    CHECK(events == 7 && !gScanning);
    held_count = 0;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && radio_calls == before + 2);
    now_ms += 700; on_scan_done();
    CHECK(events == 8 && !gScanning);

    // A burst of retries during disconnect must retain EBUSY, with no
    // extra on-air scans and no attempt to bypass the teardown guard.
    gLinkSuppressed = true; teardown = true;
    cached.req_type = kScanReqMultiple;
    memset(data, 0, sizeof(data));
    for (unsigned i = 0; i < 15; ++i) CHECK(ioctl_request(&cached, SIOCSA80211) == EBUSY);
    CHECK(radio_calls == before + 2 && gLinkSuppressed);
    teardown = false;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && !gLinkSuppressed);
    now_ms += 700; on_scan_done();
    CHECK(ioctl_request(&rq, 0) == EIO);
    tb321fu_ipados27_wifi_stats(vals);
    CHECK(vals[1] == 17);
    CHECK(vals[12] == ((uint32_t(EBUSY) << 24) | (kScanReqMultiple << 16) | sizeof(result)));
    data[SHENG_WIFI_SCAN_SSID_COUNT] = 11;
    CHECK(ioctl_request(&cached, SIOCSA80211) == EINVAL);
    tb321fu_ipados27_wifi_stats(vals);
    CHECK(vals[12] == ((uint32_t(EINVAL) << 24) | (kScanReqMultiple << 16) | sizeof(result)));
    for (int err = 254; err <= 256; ++err) {
        tbwifi::request(kScanReq, err);
        tb321fu_ipados27_wifi_stats(vals);
        CHECK((vals[12] >> 24) == (err == 254 ? 254u : 255u));
    }
    tbwifi::request(kScanReqMultiple, -1);
    tb321fu_ipados27_wifi_stats(vals);
    CHECK((vals[12] >> 16) == (0xff00u | kScanReqMultiple));

    // 24A446 IO80211 GET table[106+1] at 0x28631a518 selects 0x286311d88.
    // The client initializes four int32s at 0x28634b610, requests 16 bytes
    // and reads RSSI_MIN, RSSI_MAX, RSSI_THRESHOLD at +4, +8 and +12.
    int32_t bounds[4] = {1, 0, 0, 0};
    apple80211req rssi{}; rssi.req_type = 106; rssi.req_len = 16;
    rssi.req_data = reinterpret_cast<uintptr_t>(bounds);
    load_options();
    CHECK(ioctl_request(&rssi, 0) == EOPNOTSUPP);
    with_rssi = true; rssi_arg = 0; load_options();
    CHECK(ioctl_request(&rssi, 0) == EOPNOTSUPP);
    rssi_arg = 2; load_options();
    CHECK(ioctl_request(&rssi, 0) == EOPNOTSUPP);
    rssi_arg = 1; load_options();
    CHECK(ioctl_request(&rssi, 0) == 0 && bounds[0] == 1);
    CHECK(bounds[1] == -100 && bounds[2] == 0 && bounds[3] == -80);
    CHECK(ioctl_request(&rssi, SIOCSA80211) != 0);
    rssi.req_len = 12;
    CHECK(ioctl_request(&rssi, 0) == EINVAL);
    rssi.req_len = 16;
    copy_error = EFAULT; CHECK(ioctl_request(&rssi, 0) == EFAULT); copy_error = 0;
    rssi.req_data = 0; CHECK(ioctl_request(&rssi, 0) == EINVAL);

    // Only exact trial flags on a live 75..95 s boot can change type-3 delay.
    const char *badArgs[] = {"", "tb-wc=1", "tb-g2=2", "tb-g2=2 tb-wc",
        "tb-g2=1 tb-wc=1", "tb-g2=2 tb-wc=1 tb-wc=1", "tb-g2=2 tb-wc=10",
        "tb-g2=2 tb-wc=1 tb-g2=1", "tb-g2=2 tb-wc=0", "x-tb-g2=2 tb-wc=1"};
    tb321fu_autoreset_deadline_sec = 95;
    tbwifi::hitSchedule = 129900;
    for (const char *bad : badArgs) {
        args = bad; load_options();
        CHECK(!tbwifi::paceHits);
        CHECK(tbwifi::hitDelay(129900, 130000) == 100 && tbwifi::hitSchedule == 129900);
    }
    args = "tb-wc=1\ttb-g2=2  extra=0 "; load_options();
    CHECK(tbwifi::paceHits);
    unsigned badLimits[] = {0, 74, 96, 180};
    for (unsigned bad : badLimits) {
        tb321fu_autoreset_deadline_sec = bad;
        CHECK(tbwifi::hitDelay(129900, 130000) == 100 && tbwifi::hitSchedule == 129900);
    }
    tb321fu_autoreset_deadline_sec = 95;
    tb321fu_autoreset_elapsed_sec = 95;
    CHECK(tbwifi::hitDelay(129900, 130000) == 100 && tbwifi::hitSchedule == 129900);
    tb321fu_autoreset_elapsed_sec = 50;
    for (unsigned limit = 75; limit <= 95; ++limit) {
        tb321fu_autoreset_deadline_sec = limit;
        for (unsigned ms = 0; ms <= 2500; ++ms) {
            const uint64_t due = (uint64_t{19} << 32) | 129900;
            tbwifi::hitSchedule = due;
            const unsigned gap = ms < 1900 ? 2000 - ms : 100;
            CHECK(tbwifi::hitDelay(due, 129900 + ms) == gap);
            CHECK(tbwifi::hitTicket() == due + ms + gap);
        }
    }
    tbwifi::resetHits();
    held_count = 2; held[1].age_ms = 120;
    cached.req_type = kScanReq;
    memset(data, 0, sizeof(data));
    data[0x34] = kScanTypeCached;
    const unsigned base = radio_calls, count = timer_arms;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    const uint64_t firstHit = now_ms;
    now_ms += 50;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == firstHit + 2000);
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 165);
    for (unsigned i = 0; i < 15; ++i) {
        now_ms += 100;
        CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == firstHit + 2000);
    }
    CHECK(timer_arms == count + 2 && radio_calls == base);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    now_ms += 1950;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 2000);

    // A fresh radio snapshot with unchanged row count still supersedes a
    // pending timer. Neither that timer nor an old ticket may delay new hits.
    const unsigned oldEvents = events;
    uint64_t staleTicket = tbwifi::hitTicket();
    now_ms = deadline;
    on_scan_done();
    CHECK(events == oldEvents + 1 && !gScanning);
    cached_scan_done(nullptr, timerCookie);
    CHECK(events == oldEvents + 1);
    const uint64_t afterRadio = tbwifi::hitTicket();
    CHECK(tbwifi::hitDelay(staleTicket, now_ms) == 100 && tbwifi::hitTicket() == afterRadio);
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; post_error = EIO; cached_scan_done(nullptr, timerCookie); post_error = 0;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    apple80211req clear{}; clear.req_type = kScanCacheClear;
    CHECK(ioctl_request(&clear, SIOCSA80211) == 0);
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    tb321fu_autoreset_deadline_sec = 0;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && deadline == now_ms + 100);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    tb321fu_autoreset_deadline_sec = 75;
    held[1].age_ms = 61000;
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && radio_calls == base + 1);
    now_ms += 700; on_scan_done();
    CHECK(!gScanning);

    // CoreWiFi 24A446 beaconCache: requests 390 at 0x2424883e4.
    // IO80211 0x2863106e4 and 0x286319c58 read 0x8e8 bytes per ioctl,
    // apply an optional maximum age at +0x84 and iterate until EIO.
    station.state = NW_STA_IDLE;
    now_ms += 1500; // Both rows were heard after the earlier cache clear.
    held_count = 3; held[1].age_ms = 1250; held[2].age_ms = 30;
    held[2].ie_len = sizeof(held[2].ie);
    held[2].ie[0] = 1; held[2].ie[1] = 250;
    held[2].ie[252] = 221; held[2].ie[253] = 130;
    held[2].ie[383] = 0x4f;
    ++nw_wifi_stats.scans; on_scan_done();
    const auto airBefore = radio_calls, timerBefore = timer_arms;
    const auto eventsBefore = events;
    scan_result beacon{};
    apple80211req query{};
    query.req_type = 390; query.req_len = sizeof(beacon); query.req_data = (uintptr_t)&beacon;
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 165);
    uint32_t baseline[16]{};
    tb321fu_ipados27_wifi_stats(baseline);
    CHECK(ioctl_request(&query, SIOCSA80211) == EOPNOTSUPP);
    for (unsigned invalid : {0u, 140u, 2279u, 2281u}) {
        query.req_len = invalid;
        CHECK(ioctl_request(&query, 0) == EINVAL);
    }
    query.req_len = sizeof(beacon); query.req_data = 0;
    CHECK(ioctl_request(&query, 0) == EINVAL);
    query.req_data = (uintptr_t)&beacon;
    copy_error = EFAULT;
    CHECK(ioctl_request(&query, 0) == EFAULT);
    copy_error = 0;
    CHECK(ioctl_request(&query, 0) == 0 && !memcmp(&beacon, &result, sizeof result));
    CHECK(beacon.elements_length == 252 && beacon.age_ms == 1250);
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(beacon.elements_length == 384 && !memcmp(beacon.elements, held[2].ie, 384));
    CHECK(ioctl_request(&query, 0) == EIO);
    uint32_t bstats[4]{};
    tb321fu_ipados27_beacon_stats(bstats);
    CHECK(bstats[0] == 9 && bstats[1] == 2 && bstats[2] == 1 && bstats[3] == 6);
    tb321fu_ipados27_wifi_stats(vals);
    CHECK(!memcmp(vals, baseline, sizeof vals) && events == eventsBefore);
    CHECK(ioctl_request(&rq, 0) == 0 && result.ch.channel == 1);
    CHECK(ioctl_request(&rq, 0) == EIO);

    // Neither a synchronous type-3 rewind nor its timer can restart a beacon walk.
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 165);
    CHECK(ioctl_request(&cached, SIOCSA80211) == 0 && timer_arms == timerBefore + 1);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(ioctl_request(&query, 0) == EIO);
    gPower = false; CHECK(ioctl_request(&query, 0) == ENETDOWN); gPower = true;
    station.state = NW_STA_OFF; CHECK(ioctl_request(&query, 0) == ENETDOWN); station.state = NW_STA_IDLE;
    gLinkSuppressed = true; CHECK(ioctl_request(&query, 0) == EBUSY); gLinkSuppressed = false;
    teardown = true; CHECK(ioctl_request(&query, 0) == EBUSY); teardown = false;

    // Clear and link loss hide even the joined row whose driver-reported age
    // stays zero. Control acknowledgements do not publish a new BSS snapshot.
    held[2].age_ms = 0;
    CHECK(ioctl_request(&clear, SIOCSA80211) == 0);
    now_ms += 30;
    CHECK(ioctl_request(&query, 0) == EIO);
    on_scan_done();
    CHECK(ioctl_request(&query, 0) == EIO);
    ++nw_wifi_stats.scans; on_scan_done();
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(ioctl_request(&query, 0) == EIO);
    post_link(false);
    now_ms += 30;
    CHECK(ioctl_request(&query, 0) == EIO);
    held[1].age_ms = 5;
    ++nw_wifi_stats.scans; on_scan_done();

    // Invalidate a read while its BSS copy is in progress. A later EFAULT
    // on an older ticket must never roll back the replacement snapshot.
    memset(&beacon, 0, sizeof beacon);
    during_read = [] { post_link(false); };
    CHECK(ioctl_request(&query, 0) == EIO && beacon.version == 0);
    now_ms += 30;
    ++nw_wifi_stats.scans; on_scan_done();
    during_copy = [] { ++nw_wifi_stats.scans; on_scan_done(); };
    copy_error = EFAULT; CHECK(ioctl_request(&query, 0) == EFAULT); copy_error = 0;
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 165);
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(ioctl_request(&query, 0) == EIO);
    // Concurrent reads of the same snapshot reserve distinct rows.
    uint32_t seen[2]{};
    auto reader = [&](unsigned i) {
        scan_result item{};
        apple80211req call = query; call.req_data = (uintptr_t)&item;
        if (!ioctl_request(&call, 0)) seen[i] = item.ch.channel;
    };
    std::thread firstReader(reader, 0), secondReader(reader, 1);
    firstReader.join(); secondReader.join();
    CHECK((seen[0] == 165 && seen[1] == 1) || (seen[0] == 1 && seen[1] == 165));
    CHECK(ioctl_request(&query, 0) == EIO);
    // End of iteration may race the final copy, but must not revoke a valid
    // row in flight. Test the interleaving deterministically before copyout.
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 165);
    during_read = [] {
        scan_result item{};
        apple80211req call{}; call.req_type = 390; call.req_len = sizeof item;
        call.req_data = (uintptr_t)&item;
        CHECK(ioctl_request(&call, 0) == EIO);
    };
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 165);
    during_read = [] { teardown = true; };
    CHECK(ioctl_request(&query, 0) == EBUSY);
    teardown = false;
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 1);
    CHECK(ioctl_request(&query, 0) == EIO);
    CHECK(ioctl_request(&query, 0) == 0 && beacon.ch.channel == 165);
    during_read = [] {
        apple80211req call{}; call.req_type = kScanCacheClear;
        CHECK(ioctl_request(&call, SIOCSA80211) == 0);
    };
    CHECK(ioctl_request(&query, 0) == EIO && beacon.ch.channel == 165);
    now_ms += 62000;
    held[1].age_ms = held[2].age_ms = 61000;
    ++nw_wifi_stats.scans; on_scan_done();
    CHECK(ioctl_request(&query, 0) == EIO);
    held_count = 0;
    CHECK(ioctl_request(&query, 0) == EIO);
    CHECK(timer_arms == timerBefore + 1 && radio_calls == airBefore && !gScanning);
    return failures ? 1 : 0;
}
"""


@unittest.skipUnless((SHENG / 'WifiNet.cpp').is_file() and (ATH / 'nw_abi.h').is_file(),
                     'requires pinned UniXNU-sheng and Ath12kWifi sources')
class Wifi25Tests(unittest.TestCase):
    def test_generated_scan_and_copyout(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi25-') as tmp:
            work = Path(tmp)
            source = stage(work)
            (work / 'main.cpp').write_text(extract(source))
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            binary = work / 'harness'
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Werror', '-Wno-unused-function', '-Wno-unused-variable',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', str(ROOT / 'package'), '-I', str(SHENG), '-I', str(ATH),
                            str(work / 'main.cpp'), '-o', str(binary)], check=True, env=env)
            result = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
