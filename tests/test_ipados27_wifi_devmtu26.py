# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the iPadOS raw-ifnet MTU query without a socket or interface."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCH = runpy.run_path(str(ROOT / 'scripts/tb321fu_ipados27_wifi.py'))['patch_devmtu']
MEDIA = '  case SIOCGIFMEDIA: {'
FLAGS = '  case SIOCSIFFLAGS:'
BASE = '''  case SIOCGIFMEDIA: {
    return 0;
  }
  case SIOCSIFFLAGS: case SIOCSIFMTU: case SIOCADDMULTI: case SIOCDELMULTI: case SIOCSIFADDR: case SIOCSIFMEDIA: return 0;
  ifnet_set_mtu(ifp, 1500);
'''

PREAMBLE = r"""
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <net/ethernet.h>
#include <net/if.h>
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <initializer_list>

struct Interface { uint32_t mtu; };
using ifnet_t = Interface *;
static Interface en0{1500}, sentinel{};
static const ifnet_t kKernelRequest = &sentinel;
static unsigned reads;
static uint32_t ifnet_mtu(ifnet_t ifp) {
    assert(ifp == &en0);
    ++reads;
    return ifp->mtu;
}
static int request(ifnet_t ifp, unsigned long cmd, void *data) {
    switch (cmd) {
"""

CASES = r"""
    default: return EOPNOTSUPP;
    }
}
int main() {
    static_assert(sizeof(ifreq) == 32);
    // Both DLIL's unnamed kernel request and the named user request
    // supply the ifreq itself. Leave its name and trailing bytes intact.
    for (bool named : {false, true}) {
        ifreq req{};
        if (named) {
            memset(&req, 0x5a, sizeof(req));
            memcpy(req.ifr_name, "en0", 4);
        }
        ifreq expected;
        memcpy(&expected, &req, sizeof(req));
        expected.ifr_devmtu = {1500, 1500, 1500};
        assert(request(&en0, SIOCGIFDEVMTU, &req) == 0);
        assert(!memcmp(&req, &expected, sizeof(req)) && en0.mtu == 1500);
    }
    assert(reads == 2);
    ifreq req, saved;
    memset(&req, 0x5a, sizeof(req));
    memcpy(&saved, &req, sizeof(req));
    assert(request(nullptr, SIOCGIFDEVMTU, &req) == EINVAL);
    assert(request(kKernelRequest, SIOCGIFDEVMTU, &req) == EINVAL);
    assert(request(&en0, SIOCGIFDEVMTU, nullptr) == EINVAL);
    // Ordinary MTU GET belongs to XNU's ifioctl dispatch.
    assert(request(&en0, SIOCGIFMTU, &req) == EOPNOTSUPP);
    assert(reads == 2 && !memcmp(&req, &saved, sizeof(req)));
    for (uint32_t mtu : {0u, 1280u, 1492u, 1501u, 9000u, UINT32_MAX}) {
        en0.mtu = mtu;
        assert(request(&en0, SIOCGIFDEVMTU, &req) == EOPNOTSUPP);
        assert(!memcmp(&req, &saved, sizeof(req)) && en0.mtu == mtu);
    }
    assert(reads == 8);
}
"""


class WifiDevMtu26(unittest.TestCase):
    def test_existing_media_slice_and_setters_unchanged(self):
        patched = PATCH(BASE)
        self.assertEqual(patched[patched.index(MEDIA):], BASE)
        self.assertEqual(patched[patched.index(MEDIA):patched.index(FLAGS)], BASE[:BASE.index(FLAGS)])
        for changed in (patched, BASE + MEDIA, BASE.replace('1500', '1492'),
                        BASE.replace('case SIOCSIFMTU:', 'case SIOCSIFMTU: return EINVAL;'),
                        BASE + 'ifnet_set_mtu(ifp, n);'):
            with self.assertRaises(ValueError):
                PATCH(changed)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires the Darwin ifreq ABI')
    def test_device_mtu(self):
        handler = PATCH(BASE).split(MEDIA, 1)[0]
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory(prefix='tb-wifi-devmtu-') as temp:
            work = Path(temp)
            (work / 'replay.cpp').write_text(PREAMBLE + handler + CASES)
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            'replay.cpp', '-o', 'replay'], cwd=work, env=env, check=True)
            subprocess.run(['./replay'], cwd=work, env=env, check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
