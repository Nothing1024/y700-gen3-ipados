# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay scan publication and sleep/link transitions without a radio."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


FIXTURE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_wifi25.py')))
ROOT, SHENG, ATH = (FIXTURE[k] for k in ('ROOT', 'SHENG', 'ATH'))

SCAN = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ++failures; } } while (0)
static int readRow(scan_result &row) {
    apple80211req rq{};
    rq.req_type = kScanResult; rq.req_len = sizeof row; rq.req_data = (uintptr_t)&row;
    return ioctl_request(&rq, 0);
}
static void publishPair() {
    held_count = 2;
    held[0].age_ms = held[1].age_ms = 1;
    held[0].freq_mhz = 5180; held[1].freq_mhz = 5825;
    ++nw_wifi_stats.scans;
    on_scan_done();
}
static void checkPair() {
    scan_result row{};
    CHECK(readRow(row) == 0 && row.ch.channel == 36);
    CHECK(readRow(row) == 0 && row.ch.channel == 165);
    CHECK(readRow(row) == EIO);
}
int main() {
    station.state = NW_STA_IDLE;
    // The radio drops boundary_lock between count, row fetch and scan_done.
    // Neither an old count nor a skipped old row can claim the new first row.
    for (unsigned phase = 0; phase < 3; ++phase) {
        held_count = 1;
        held[0].freq_mhz = 2412; held[0].age_ms = phase == 1 ? 61000 : 1;
        ++nw_wifi_stats.scans; on_scan_done();
        if (phase == 0) during_count = publishPair;
        else during_read = publishPair;
        scan_result row{};
        const int result = readRow(row);
        if (result != EIO || row.ch.channel != 0)
            fprintf(stderr, "phase %u old GET returned %d channel %u\n", phase, result, row.ch.channel);
        CHECK(result == EIO && row.ch.channel == 0);
        checkPair();
    }
    // EFAULT on an older ticket after publication must leave the new scan intact.
    publishPair();
    during_copy = publishPair;
    copy_error = EFAULT;
    scan_result row{};
    CHECK(readRow(row) == EFAULT);
    copy_error = 0;
    checkPair();
    // A peer reaching the end while the last row is in flight is not a new scan.
    CHECK(readRow(row) == 0 && row.ch.channel == 36);
    during_read = [] { scan_result last{}; CHECK(readRow(last) == EIO); };
    CHECK(readRow(row) == 0 && row.ch.channel == 165);
    // Repeated reads, including wrap of a 16-bit pass counter, stay restartable.
    for (unsigned i = 0; i < 65538 && !failures; ++i) checkPair();
    CHECK(!radio_calls && !timer_arms && !gScanning);
    return failures ? 1 : 0;
}
"""


TIMER = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ++failures; } } while (0)
static int requestScan(bool cached) {
    uint8_t data[4096]{};
    apple80211req set{}; set.req_type = kScanReq;
    set.req_data = (uintptr_t)data; set.req_len = sizeof data;
    data[0x34] = cached ? kScanTypeCached : 1;
    channel ch{}; ch.channel = 1; ch.flags = 0x0a;
    data[SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT] = 1;
    memcpy(data + SHENG_WIFI_SCAN_ONE_CHANNELS, &ch, sizeof ch);
    return ioctl_request(&set, SIOCSA80211);
}
static thread_call_param_t oldCookie;
int main() {
    held_count = 1; held[0].freq_mhz = 2412; held[0].age_ms = 1;
    for (unsigned phase = 0; phase < 3; ++phase) {
        // Cache timer A is superseded by a real scan following link loss.
        const unsigned base = events, arms = timer_arms, calls = radio_calls;
        station.state = NW_STA_UP; gLinkUpMs = now_ms - 13000;
        CHECK(!requestScan(false) && deadline == now_ms + 2000 && timer_arms == arms + 1);
        oldCookie = timerCookie;
        now_ms += 300; post_link(false); station.state = NW_STA_IDLE;
        CHECK(!requestScan(false) && radio_calls == calls + 1 && freq_count == 1);
        now_ms += 700; ++nw_wifi_stats.scans; on_scan_done();
        CHECK(events == base + 1 && !gScanning);
        // A worker can have dequeued A just as B starts. Resume it before
        // B's enqueue, after enqueue, or after B has already completed.
        now_ms = deadline;
        if (!phase) beforeArm = [] { cached_scan_done(nullptr, oldCookie); };
        CHECK(!requestScan(true) && deadline == now_ms + 100 && timer_arms == arms + 2);
        if (phase == 1) cached_scan_done(nullptr, oldCookie);
        CHECK(gScanning && events == base + 1);
        now_ms = deadline; cached_scan_done(nullptr, timerCookie);
        if (phase == 2) cached_scan_done(nullptr, oldCookie);
        cached_scan_done(nullptr, timerCookie);
        CHECK(!gScanning && events == base + 2 && radio_calls == calls + 1);
    }
    // An old submitter resuming after a newer timer is armed must not
    // overwrite its cookie and deadline, which would lose the new event.
    const unsigned arms = timer_arms, base = events;
    beforeArm = [] {
        ++now_ms; ++nw_wifi_stats.scans; on_scan_done();
        CHECK(!requestScan(true));
    };
    CHECK(!requestScan(true) && deadline == now_ms + 100 && timer_arms == arms + 1);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    CHECK(!gScanning && events == base + 2);
    // Preserve immediate completion when a replacement radio submission fails.
    CHECK(!requestScan(true));
    submit_error = -1;
    CHECK(requestScan(false) == ENETDOWN && !gScanning && events == base + 3);
    now_ms = deadline; cached_scan_done(nullptr, timerCookie);
    CHECK(!gScanning && events == base + 3);
    return failures ? 1 : 0;
}
"""


@unittest.skipUnless((SHENG / 'WifiNet.cpp').is_file() and (ATH / 'nw_abi.h').is_file(),
                     'requires pinned UniXNU-sheng and Ath12kWifi sources')
class WifiTransitions26Tests(unittest.TestCase):
    def replay(self, work, source):
        (work / 'main.cpp').write_text(source)
        binary = work / 'harness'
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Werror',
                        '-Wno-unused-function', '-Wno-unused-variable',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-I', str(ROOT / 'package'), '-I', str(SHENG), '-I', str(ATH),
                        str(work / 'main.cpp'), '-o', str(binary)], check=True, env=env)
        result = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_scan_done_during_get(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-transition-') as tmp:
            work = Path(tmp)
            src = FIXTURE['extract'](FIXTURE['stage'](work))
            self.assertTrue(src.endswith(FIXTURE['CASES']))
            old = 'extern "C" int nw_wifi_bss_count() { return held_count; }'
            self.assertEqual(src.count(old), 1)
            src = src.removesuffix(FIXTURE['CASES']).replace(old, """
static void (*during_count)();
extern "C" int nw_wifi_bss_count() {
    const int count = held_count;
    if (during_count) { auto fn = during_count; during_count = nullptr; fn(); }
    return count;
}
""")
            self.replay(work, src + SCAN)

    def test_replaced_cache_timer(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-timer-') as tmp:
            work = Path(tmp)
            src = FIXTURE['extract'](FIXTURE['stage'](work))
            self.assertTrue(src.endswith(FIXTURE['CASES']))
            self.replay(work, src.removesuffix(FIXTURE['CASES']) + TIMER)


if __name__ == '__main__':
    unittest.main()
