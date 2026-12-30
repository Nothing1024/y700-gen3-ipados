# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the 24A446 Apple80211 current-channel getter through association."""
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
    // IO80211 24A446 at 0x286319054 requests 16 bytes and reads +8/+12.
    uint32_t wire[4]{};
    apple80211req query{};
    query.req_type = kChannel; query.req_len = sizeof wire;
    query.req_data = reinterpret_cast<uintptr_t>(wire);
    auto unavailable = [&] {
        memset(wire, 0, sizeof wire);
        CHECK(ioctl_request(&query, 0) == ENOENT);
        CHECK(!wire[0] && !wire[1] && !wire[2] && !wire[3]);
    };
    channels_list channels{};
    apple80211req list{};
    list.req_type = kSupportedChannels; list.req_len = sizeof channels;
    list.req_data = reinterpret_cast<uintptr_t>(&channels);
    CHECK(ioctl_request(&list, 0) == 0 && channels.count == 38);
    for (unsigned kernel : {0u, 1u}) {
        query.req_kernel = kernel;
        for (unsigned state = NW_STA_OFF; state <= NW_STA_UP; ++state) {
            station.state = state;
            // clear_connection(NW_STA_AUTH) sets freq_mhz to zero. A later
            // association result may also lack channel information.
            station.freq_mhz = 0;
            unavailable();
            for (unsigned i = 0; i < channels.count; ++i) {
                const auto &ch = channels.list[i];
                station.freq_mhz = sheng_wifi_channel_mhz(ch.channel, ch.flags);
                if (state < NW_STA_AUTH) { unavailable(); continue; }
                CHECK(ioctl_request(&query, 0) == 0);
                CHECK(wire[0] == 1 && wire[1] == 1 && wire[2] == ch.channel);
                CHECK(wire[3] == (ch.flags & ~0x80u));
            }
        }
    }
    query.req_kernel = 0;
    copy_error = EFAULT;
    CHECK(ioctl_request(&query, 0) == EFAULT);
    station.freq_mhz = 0;
    unavailable(); // No attempt to copy a placeholder into a faulty buffer.
    CHECK(!radio_calls && !timer_arms && !events);
    return failures ? 1 : 0;
}
"""


@unittest.skipUnless((SHENG / 'WifiNet.cpp').is_file() and (ATH / 'nw_abi.h').is_file(),
                     'requires pinned UniXNU-sheng and Ath12kWifi sources')
class CurrentChannel25Tests(unittest.TestCase):
    def test_no_channel_until_frequency_is_known(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-channel-') as tmp:
            work = Path(tmp)
            src = fixture['stage'](work)
            getter = src[src.index('  case kChannel:'):src.index('  case kRssi: case kNoise:')]
            harness = fixture['extract'](src).removesuffix(fixture['CASES'])
            harness = harness.replace('enum { kScanReq = ', 'enum { kChannel = 4, kScanReq = ')
            start = harness.index('  case kSupportedChannels:')
            (work / 'main.cpp').write_text(harness[:start] + getter + harness[start:] + CASES)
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
