// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included once by the staged 24A446 WifiNet.cpp after the Sheng scan headers.
#pragma once
#include <stdint.h>

extern "C" void proc_selfname(char *, int);
extern "C" {
extern volatile uint32_t tb321fu_autoreset_deadline_sec, tb321fu_autoreset_elapsed_sec;
}

namespace tbwifi {
constexpr int kRssiBounds = 106;
constexpr int kBeaconScanCache = 390;
static bool rssiEnabled;
static bool paceHits;
enum Counter : unsigned {
    Requests, RequestErrors, AllBand, Done, DoneErrors, Gets, Copied, Wifid,
    Failed, End, Stale, Short, LastBytes, ZeroTimestamp, LastMs, Late, Count
};
static_assert(Count == 16, "Gate-2 Wi-Fi scan counters");
static uint32_t counters[Count];
static uint32_t lastRequestError;
static uint64_t startedMs;
enum : unsigned { InFlight = 1, Cached = 2 };

// The boot parser treats a bare flag as 1. Require exactly one explicit value
// for each trial switch. The live deadline is rechecked at each reservation.
static inline bool optIn(const char *args, const char *name, char value) {
    const size_t n = strlen(name);
    bool found = false;
    for (const char *p = args; p && *p;) {
        while (*p == ' ' || *p == '\t') ++p;
        const char *start = p;
        while (*p && *p != ' ' && *p != '\t') ++p;
        const size_t len = static_cast<size_t>(p - start);
        if (len < n || strncmp(start, name, n) || (len > n && start[n] != '=')) continue;
        if (found || len != n + 2 || start[n + 1] != value) return false;
        found = true;
    }
    return found;
}

static inline void advanceGeneration(uint64_t &value) {
    uint64_t old = __atomic_load_n(&value, __ATOMIC_RELAXED);
    while (!__atomic_compare_exchange_n(&value, &old, ((old >> 32) + 1) << 32,
                                        false, __ATOMIC_RELEASE, __ATOMIC_RELAXED)) {}
}
// The low half is the last scheduled type-3 delivery in continuous ms. The
// high half changes on any radio completion (including busy/error), link
// transition or cache clear, even when the number of BSS rows did not change.
// No BSSID, SSID or row data is retained for this comparison.
static uint64_t hitSchedule;
static inline void resetHits() {
    if (paceHits) advanceGeneration(hitSchedule);
}
static inline uint64_t hitTicket() {
    return paceHits ? __atomic_load_n(&hitSchedule, __ATOMIC_ACQUIRE) : 0;
}
// Only the owner of a newly reserved timer records an interval. The first hit
// still gets the normal async completion and synchronous reads never wait.
static inline unsigned hitDelay(uint64_t ticket, uint64_t now) {
    if (!paceHits || now > UINT32_MAX - 2000u) return 100;
    const uint32_t limit = __atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE);
    if (limit < 75 || limit > 95 ||
        __atomic_load_n(&tb321fu_autoreset_elapsed_sec, __ATOMIC_ACQUIRE) >= limit) return 100;
    const uint32_t last = static_cast<uint32_t>(ticket);
    const unsigned wait = last && now >= last && now - last < 1900u ?
                          2000u - static_cast<unsigned>(now - last) : 100u;
    const uint64_t desired = (ticket - last) + now + wait;
    return __atomic_compare_exchange_n(&hitSchedule, &ticket, desired, false,
                                       __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) ? wait : 100u;
}

static inline void note(Counter i) {
    __atomic_fetch_add(&counters[i], 1u, __ATOMIC_RELAXED);
}
static inline void set(Counter i, uint32_t n) {
    __atomic_store_n(&counters[i], n, __ATOMIC_RELAXED);
}
// Keep the last failed SET request independently of the most recent result
// GET length. Neither successful scans nor result polling clear the error.
static inline void request(int type, int error) {
    note(Requests);
    if (!error) return;
    const uint32_t code = error > 0 && error <= 254 ? static_cast<uint32_t>(error) : 255u;
    const uint32_t packed = (code << 24) | ((static_cast<uint32_t>(type) & 255u) << 16);
    __atomic_store_n(&lastRequestError, packed, __ATOMIC_RELAXED);
    note(RequestErrors);
}
static inline void finish(uint64_t now) {
    const uint64_t start = __atomic_exchange_n(&startedMs, 0, __ATOMIC_ACQ_REL);
    if (!start || start > now) return;
    const uint64_t ms = now - start;
    set(LastMs, ms > UINT32_MAX ? UINT32_MAX : static_cast<uint32_t>(ms));
    if (ms >= 12000) note(Late);  // nw_mainline.c scan_deadline
}

// Ath12k retains rows longer than the Apple80211 result iterator. A nonempty
// radio snapshot may therefore contain no readable rows. Keep the large BSS
// object out of the caller's stack frame and away from live scan request bytes.
static __attribute__((noinline)) bool hasFreshBss() {
    nw_bss_info b;
    for (int i = 0, count = nw_wifi_bss_count(); i < count; ++i)
        if (!nw_wifi_bss_get(i, &b) && !sheng_wifi_held_stale(b.age_ms)) return true;
    return false;
}

// A power-saving scan may reuse only channels that have actually been visited.
// E.g. an auto-join probe on 1/6 must not suppress the Settings scan for 60s.
static inline bool covered(const sheng_wifi_air &air, const uint32_t *mhz,
                           unsigned count, uint64_t now) {
    const auto recent = [now](uint64_t at) { return at && now >= at && now - at < 60000; };
    if (recent(air.every_ms)) return true;
    if (!count) return false;
    for (unsigned i = 0; i < count; ++i) {
        unsigned j = 0;
        while (j < SHENG_WIFI_AIR_CHANNELS && air.mhz[j] != mhz[i]) ++j;
        if (j == SHENG_WIFI_AIR_CHANNELS || !recent(air.at_ms[j])) return false;
    }
    return true;
}

// Ath12k caps its copy at sizeof(b.ie). A short Apple80211 request can cut it
// a second time. Only expose complete 802.11 information elements to the reader.
static inline uint16_t elements(const nw_bss_info &b, uint32_t requested) {
    unsigned limit = sheng_wifi_scan_elements_room(requested);
    if (limit > sizeof(b.ie)) limit = sizeof(b.ie);
    if (limit > b.ie_len) limit = b.ie_len;
    unsigned off = 0;
    while (off + 2 <= limit) {
        const unsigned next = off + 2 + b.ie[off + 1];
        if (next > limit) break;
        off = next;
    }
    return static_cast<uint16_t>(off);
}

// Reserve one row at a time without holding a lock over copyout. The generation
// in the high half prevents a fault on an old ioctl from undoing a new scan.
static uint64_t cursor;
static inline void rewind() {
    advanceGeneration(cursor);
}
// [63:32] is the generation, [31:16] the walk, [15:0] the index (max 128).
// A peer reaching the end must not revoke an in-flight copy of the last row.
// A reset, however, must stop old readers before they claim new rows with
// an old count. Keep the two cursors independent and never lock over copyout.
static inline bool reserveRow(uint64_t &which, uint64_t &ticket, int count) {
    const uint64_t pass = ticket >> 16;
    do {
        const bool end = static_cast<uint16_t>(ticket) >= count;
        const uint64_t next = end ? (ticket & 0xffffffff00000000ULL) |
                                    static_cast<uint32_t>((pass + 1) << 16) : ticket + 1;
        if (__atomic_compare_exchange_n(&which, &ticket, next, false,
                                        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return !end;
    } while ((ticket >> 16) == pass);
    return false;
}
static inline bool currentRow(uint64_t &which, uint64_t ticket) {
    return (__atomic_load_n(&which, __ATOMIC_ACQUIRE) >> 32) == (ticket >> 32);
}
static inline void rollBack(uint64_t ticket, bool end, uint64_t &which = cursor) {
    uint64_t expected = ticket + 1;
    const uint64_t target = end ? ((ticket >> 32) + 1) << 32 : ticket;
    __atomic_compare_exchange_n(&which, &expected, target, false,
                                __ATOMIC_RELEASE, __ATOMIC_RELAXED);
}

// CoreWiFi can walk the beacon cache while a scan iterator is active. Only
// NW_CONTROL_SCAN_DONE publishes a snapshot. The other scan callbacks can
// acknowledge a request without replacing a single row.
static uint64_t beaconCursor, beaconAfterMs;
static uint32_t beaconPublished, beaconBlocked;
static inline uint32_t scanNumber() {
    return __atomic_load_n(&nw_wifi_stats.scans, __ATOMIC_ACQUIRE);
}
static inline void beaconSnapshot() {
    const uint32_t n = scanNumber();
    if (__atomic_exchange_n(&beaconPublished, n, __ATOMIC_ACQ_REL) != n)
        advanceGeneration(beaconCursor);
}
static inline void invalidateBeacons(uint64_t now) {
    // Ath12k reports age zero for the joined BSS. Also require a subsequent
    // snapshot so an old joined row cannot reappear immediately after clear.
    __atomic_store_n(&beaconBlocked, scanNumber(), __ATOMIC_RELAXED);
    __atomic_store_n(&beaconAfterMs, now ? now : 1, __ATOMIC_RELEASE);
    advanceGeneration(beaconCursor);
}
static inline bool beaconCurrent(uint64_t ticket) {
    return currentRow(beaconCursor, ticket)
        && scanNumber() == __atomic_load_n(&beaconPublished, __ATOMIC_ACQUIRE);
}
static inline int nextBeacon(nw_bss_info &b, uint64_t now, uint64_t &ticket) {
    ticket = __atomic_load_n(&beaconCursor, __ATOMIC_ACQUIRE);
    const uint64_t after = __atomic_load_n(&beaconAfterMs, __ATOMIC_ACQUIRE);
    if (after && scanNumber() == __atomic_load_n(&beaconBlocked, __ATOMIC_RELAXED)) return EIO;
    const int count = nw_wifi_bss_count();
    while (reserveRow(beaconCursor, ticket, count)) {
        if (nw_wifi_bss_get(static_cast<uint16_t>(ticket), &b)) {
            rollBack(ticket, true, beaconCursor);
            return EIO;
        }
        if (!beaconCurrent(ticket)) return EIO;
        if (!sheng_wifi_held_stale(b.age_ms) && (!after || (now > after && b.age_ms < now - after)))
            return 0;
        ++ticket;
    }
    return EIO;
}
enum BeaconCounter : unsigned { BeaconGets, BeaconCopied, BeaconEnd, BeaconFailed };
static uint32_t beaconCounters[4];
static inline void beaconRequest(int error, bool user) {
    __atomic_fetch_add(&beaconCounters[BeaconGets], 1u, __ATOMIC_RELAXED);
    if (!error && !user) return;
    const auto i = !error ? BeaconCopied : error == EIO ? BeaconEnd : BeaconFailed;
    __atomic_fetch_add(&beaconCounters[i], 1u, __ATOMIC_RELAXED);
}
// Counts only. No identifiers, request contents or per-network state survive
// the ioctl. These are necessary checks, not the Settings UI's final list.
enum FilterCounter : unsigned { InRange, Named, Candidate, UIFlag };
static uint32_t filterCounters[4];
static inline void observe(FilterCounter i) {
    __atomic_fetch_add(&filterCounters[i], 1u, __ATOMIC_RELAXED);
}
static inline bool fromWifid() {
    char name[17] = {};
    proc_selfname(name, sizeof(name));
    return !strcmp(name, "wifid");
}
// 24A446 CWFUIScanManager sets type 1 and 0x4000 (0x24247a914..954).
// IO80211 0x28631c58c..64c issues request 10 with 0x1598 bytes. The 32-bit
// SCAN_FLAGS at +0x1308 (0x28631cb70..b8c) is beyond the driver's normal
// copy. Read just that word on a matching request. A fault is diagnostic only.
static inline void observeScan10(uint32_t scanType, uint32_t bytes, user_addr_t data) {
    constexpr unsigned offset = 0x1308;
    uint32_t flags = 0;
    if (scanType != 1 || bytes != 0x1598 || !data ||
        data > UINT64_MAX - offset - sizeof flags || !fromWifid()) return;
    if (!copyin(data + offset, &flags, sizeof flags) && (flags & 0x4000u)) observe(UIFlag);
}
static inline bool advertised(const sheng_wifi_channel &ch) {
    const uint32_t n = ch.channel;
    if (ch.flags == 0x0a) return n >= 1 && n <= 13;
    if (ch.flags != 0x12) return false;
    return (n % 4 == 0 && ((n >= 36 && n <= 64) || (n >= 100 && n <= 144))) ||
           (n % 4 == 1 && n >= 149 && n <= 165);
}
static inline void observeRow(const sheng_wifi_scan_result &r) {
    // UI and cache filters both use -80 dBm. Exclude unset/positive RSSI.
    const bool signal = r.rssi >= -80 && r.rssi < 0;
    // IO80211 0x28630eb18..b28 omits the SSID if length or byte zero is 0.
    const bool named = r.ssid_length && r.ssid_length <= sizeof r.ssid && r.ssid[0];
    if (signal) observe(InRange);
    if (named) observe(Named);
    if (!signal || !named || !r.timestamp || !advertised(r.ch) || (r.bssid[0] & 1u)) return;
    for (uint8_t b : r.bssid)
        if (b) { observe(Candidate); break; }
}
static inline void delivered(uint32_t bytes, const sheng_wifi_scan_result &r) {
    note(Copied);
    if (fromWifid()) {
        note(Wifid);
        if (bytes >= sizeof r) observeRow(r);
    }
    if (bytes < SHENG_WIFI_SCAN_RESULT_BYTES) note(Short);
    if (bytes >= SHENG_WIFI_SCAN_TIMESTAMP + sizeof(r.timestamp) && !r.timestamp) note(ZeroTimestamp);
}
} // namespace tbwifi

extern "C" void tb321fu_ipados27_wifi_filter_stats(uint32_t out[4]) {
    for (unsigned i = 0; i < 4; ++i)
        out[i] = __atomic_load_n(&tbwifi::filterCounters[i], __ATOMIC_RELAXED);
}

extern "C" void tb321fu_ipados27_beacon_stats(uint32_t out[4]) {
    for (unsigned i = 0; i < 4; ++i)
        out[i] = __atomic_load_n(&tbwifi::beaconCounters[i], __ATOMIC_RELAXED);
}

extern "C" void tb321fu_ipados27_wifi_stats(uint32_t out[16]) {
    for (unsigned i = 0; i < tbwifi::Count; ++i)
        out[i] = __atomic_load_n(&tbwifi::counters[i], __ATOMIC_RELAXED);
    uint32_t &word = out[tbwifi::LastBytes];
    word = (word <= 65535u ? word : 65535u) |
           __atomic_load_n(&tbwifi::lastRequestError, __ATOMIC_RELAXED);
}
