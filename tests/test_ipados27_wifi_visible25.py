# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay 24A446 scan filters on the same staged ioctls as the Wi-Fi tests."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


fixture = runpy.run_path(str(Path(__file__).with_name('test_ipados27_wifi25.py')))
ROOT, SHENG, ATH = (fixture[k] for k in ('ROOT', 'SHENG', 'ATH'))


CASES = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ++failures; } } while (0)
int main() {
    uint32_t totals[4]{};
    auto check = [&](unsigned rssi, unsigned named, unsigned eligible, unsigned flagged) {
        totals[0] += rssi; totals[1] += named; totals[2] += eligible; totals[3] += flagged;
        uint32_t actual[4]{};
        tb321fu_ipados27_wifi_filter_stats(actual);
        CHECK(!memcmp(actual, totals, sizeof totals));
    };
    check(0, 0, 0, 0);
    station.state = NW_STA_IDLE;
    held_count = 1;
    auto &b = held[0];
    b.age_ms = 1; b.ssid_len = 1; b.ssid[0] = 'X';
    b.bssid[0] = 2; b.bssid[5] = 1;
    b.signal_dbm = -80; b.freq_mhz = 2412;
    scan_result result{};
    apple80211req rq{};
    rq.req_type = kScanResult; rq.req_len = sizeof result; rq.req_data = (uintptr_t)&result;
    auto readRow = [&](int status, bool rssi, bool named, bool eligible) {
        tbwifi::rewind();
        CHECK(ioctl_request(&rq, 0) == status);
        check(rssi, named, eligible, 0);
        if (!status && rq.req_len >= sizeof result) {
            CHECK(result.rssi == b.signal_dbm && result.ssid_length == b.ssid_len);
            CHECK(!memcmp(result.bssid, b.bssid, sizeof result.bssid));
        }
    };
    // The observations must never suppress an ioctl or modify its contents.
    readRow(0, true, true, true);
    for (int v : {-128, -81, -80, -79, -1, 0, 1, 127}) {
        b.signal_dbm = v;
        const bool inRange = v >= -80 && v < 0;
        readRow(0, inRange, true, inRange);
    }
    b.signal_dbm = -65;
    b.ssid_len = 0; readRow(0, true, false, false);
    b.ssid_len = 32; b.ssid[0] = 0; b.ssid[1] = 'Y';
    readRow(0, true, false, false); // IO80211 also checks byte +0x61.
    b.ssid[0] = 0xfe; readRow(0, true, true, true);
    b.ssid_len = 33; readRow(0, true, false, false);
    b.ssid_len = 1;
    b.bssid[0] = 1; readRow(0, true, true, false);
    b.bssid[0] = 0; b.bssid[5] = 0; readRow(0, true, true, false);
    b.bssid[5] = 1; readRow(0, true, true, true);
    now_ms = 1; readRow(0, true, true, false); now_ms = 90000;

    // Compare observations against the driver's actual advertised table.
    channels_list channels{};
    apple80211req list{}; list.req_type = kSupportedChannels;
    list.req_len = sizeof channels; list.req_data = (uintptr_t)&channels;
    CHECK(ioctl_request(&list, 0) == 0 && channels.count == 38);
    for (unsigned i = 0; i < channels.count; ++i) {
        const auto &ch = channels.list[i];
        b.freq_mhz = sheng_wifi_channel_mhz(ch.channel, ch.flags);
        readRow(0, true, true, true);
    }
    for (unsigned mhz : {0u, 2484u, 5000u, 5190u, 5480u, 5740u, 5845u, 5955u}) {
        b.freq_mhz = mhz;
        readRow(0, true, true, false);
    }
    b.freq_mhz = 5180;
    b.age_ms = 61000; readRow(EIO, false, false, false); b.age_ms = 3;
    copy_error = EFAULT; readRow(EFAULT, false, false, false); copy_error = 0;
    rq.req_kernel = 1; readRow(0, false, false, false); rq.req_kernel = 0;
    caller = "other"; readRow(0, false, false, false); caller = "wifid";
    rq.req_len = sizeof result - 1; readRow(0, false, false, false);
    rq.req_len = sizeof result;
    rq.req_type = 390; readRow(0, false, false, false);
    CHECK(radio_calls == 0 && events == 0 && timer_arms == 0);

    // The observed async request is 10, type 1, length 0x1598.
    // Faults in the optional 4-byte read must not change scan submission.
    uint8_t data[0x1598]{};
    auto put = [&](unsigned at, uint32_t word) { memcpy(data + at, &word, sizeof word); };
    put(0, 1); put(0x34, 1); put(0x1308, 0x4000);
    put(SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT, 1);
    memcpy(data + SHENG_WIFI_SCAN_ONE_CHANNELS, channels.list, sizeof(channel));
    rq.req_type = kScanReq; rq.req_len = sizeof data; rq.req_data = (uintptr_t)data;
    optional_address = (uintptr_t)data + 0x1308;
    tbwifi::observeScan10(1, 0x1598, UINT64_MAX - 0x1308);
    CHECK(!optional_reads);
    auto attempt = [&](bool sampled, bool flagged) {
        const auto air = radio_calls, reads = optional_reads;
        CHECK(ioctl_request(&rq, SIOCSA80211) == 0 && radio_calls == air + 1);
        CHECK(optional_reads == reads + sampled);
        check(0, 0, 0, flagged);
        on_scan_done();
    };
    attempt(true, true);
    put(0x1308, 0x4001); attempt(true, true);
    put(0x1308, 0x2000); attempt(true, false);
    put(0x1308, 0x4000);
    optional_fault = true; attempt(true, false); optional_fault = false;
    put(0, 2); attempt(false, false); put(0, 1);
    put(0x34, 2); attempt(false, false); put(0x34, 1);
    rq.req_len = 0x1308; attempt(false, false);
    rq.req_len = sizeof data + 1; attempt(false, false);
    rq.req_len = sizeof data; rq.req_kernel = 1; attempt(false, false); rq.req_kernel = 0;
    caller = "other"; attempt(false, false); caller = "wifid";
    rq.req_type = kScanReqMultiple; rq.req_len = SHENG_WIFI_SCAN_MULTIPLE_BYTES;
    put(SHENG_WIFI_SCAN_TYPE, 1); attempt(false, false);
    CHECK(timer_arms == 0 && !gScanning);
    return failures ? 1 : 0;
}
"""


@unittest.skipUnless((SHENG / 'WifiNet.cpp').is_file() and (ATH / 'nw_abi.h').is_file(),
                     'requires pinned UniXNU-sheng and Ath12kWifi sources')
class VisibleWifi25Tests(unittest.TestCase):
    def test_filter_counters_leave_staged_ioctls_unchanged(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-visible-') as tmp:
            work = Path(tmp)
            src = fixture['extract'](fixture['stage'](work))
            old = 'static int copyin(uintptr_t src, void *dst, size_t n) {'
            self.assertEqual(src.count(old), 1)
            self.assertTrue(src.endswith(fixture['CASES']))
            src = src.removesuffix(fixture['CASES']).replace(old, """
static uintptr_t optional_address;
static unsigned optional_reads;
static bool optional_fault;
static int copyin(uintptr_t src, void *dst, size_t n) {
    if (src == optional_address) {
        ++optional_reads;
        if (n != 4) abort();
        if (optional_fault) return EFAULT;
    }
""")
            (work / 'main.cpp').write_text(src + CASES)
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            binary = work / 'harness'
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Werror',
                            '-Wno-unused-function', '-Wno-unused-variable',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', str(ROOT / 'package'), '-I', str(SHENG), '-I', str(ATH),
                            str(work / 'main.cpp'), '-o', str(binary)], check=True, env=env)
            result = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
