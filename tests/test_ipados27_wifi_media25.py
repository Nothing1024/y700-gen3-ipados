# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise only the staged raw ifnet media ioctl using the Darwin ABI."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


fixture = runpy.run_path(str(Path(__file__).with_name('test_ipados27_wifi25.py')))
SHENG, ATH = fixture['SHENG'], fixture['ATH']


PREAMBLE = r"""
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <net/if.h>
#include <net/if_media.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <initializer_list>
#include "nw_abi.h"
static_assert(sizeof(ifmediareq) == 44 && offsetof(ifmediareq, ifm_ulist) == 36);
static nw_wifi_status station{};
static void visible_status(nw_wifi_status &out) { out = station; }
static int interfaceToken, kernelToken;
static void *const kKernelRequest = &kernelToken;
static int copyError;
static unsigned copies, failures;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); ++failures; } } while (0)
static int copyout(const void *src, user_addr_t dst, size_t bytes) {
    ++copies;
    if (copyError) return copyError;
    if (bytes != sizeof(int) || !dst) return EINVAL;
    memcpy(reinterpret_cast<void *>(dst), src, bytes);
    return 0;
}
static int request(void *ifp, unsigned long cmd, void *data) {
    switch (cmd) {
"""


CASES = r"""
    default: return EOPNOTSUPP;
    }
}
int main() {
    constexpr int medium = IFM_IEEE80211 | IFM_AUTO;
    for (unsigned state : {NW_STA_IDLE, NW_STA_SCANNING, NW_STA_AUTH, NW_STA_UP}) {
        station.state = state;
        ifmediareq req{};
        const unsigned before = copies;
        CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == 0);
        CHECK(req.ifm_count == 1 && req.ifm_current == medium && req.ifm_active == medium);
        CHECK(req.ifm_mask == 0 && req.ifm_status == (IFM_AVALID | (state == NW_STA_UP ? IFM_ACTIVE : 0)));
        CHECK(copies == before);
        int list[2] = {-1, -2};
        req.ifm_ulist = list;
        CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == 0);
        CHECK(copies == before + 1 && list[0] == medium && list[1] == -2);
        list[0] = -1;
        req.ifm_count = 2;
        CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == 0);
        CHECK(req.ifm_count == 1 && list[0] == medium && list[1] == -2);
        CHECK(copies == before + 2);
        copyError = EFAULT;
        list[0] = -1;
        CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == EFAULT);
        CHECK(copies == before + 3 && list[0] == -1);
        copyError = 0;
    }
    const unsigned before = copies;
    int unused = -1;
    ifmediareq req{};
    req.ifm_count = 1;
    CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == 0); // Null list.
    req.ifm_ulist = &unused;
    for (int count : {0, -1}) {
        req.ifm_count = count;
        CHECK(request(&interfaceToken, SIOCGIFMEDIA, &req) == 0);
        CHECK(req.ifm_count == 1);
    }
    // Never treat a kernel or non-ifnet invocation as a user list request.
    CHECK(request(kKernelRequest, SIOCGIFMEDIA, &req) == 0);
    CHECK(request(nullptr, SIOCGIFMEDIA, &req) == 0);
    CHECK(copies == before && unused == -1);
    return failures ? 1 : 0;
}
"""


@unittest.skipUnless(sys.platform == 'darwin' and (SHENG / 'WifiNet.cpp').is_file() and
                     (ATH / 'nw_abi.h').is_file(), 'requires Darwin and the pinned Wi-Fi sources')
class WifiMedia25Tests(unittest.TestCase):
    def test_media_count_and_user_list(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-media-') as tmp:
            work = Path(tmp)
            src = fixture['stage'](work)
            block = src[src.index('  case SIOCGIFMEDIA:'):src.index('  case SIOCSIFFLAGS:')]
            (work / 'main.cpp').write_text(PREAMBLE + block + CASES)
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            binary = work / 'harness'
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Werror', '-Wno-unused-function',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', str(ATH), str(work / 'main.cpp'), '-o', str(binary)], check=True, env=env)
            result = subprocess.run([str(binary)], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
