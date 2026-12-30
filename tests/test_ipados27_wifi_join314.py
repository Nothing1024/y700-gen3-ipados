# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the generated join wait and synchronous return with a fake clock."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

FIXTURE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_wifi25.py')))

HARNESS = r"""
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
#include <cerrno>
#define log(...) ((void)0)
enum { NW_STA_AUTH = 3 };
struct nw_wifi_status { unsigned state; };
static bool gPower, gLinkSuppressed;
static unsigned now, drainAt, offAt, busyUntil;
static void sheng_wifi_wake() {}
static void nw_wifi_status_get(nw_wifi_status *s) { s->state = now < busyUntil ? NW_STA_AUTH : 1; }
static bool nw_wifi_teardown_pending() { return now < drainAt; }
static void IOSleep(unsigned ms) {
    CHECK(ms == 10 && now < 2000);
    now += ms;
    if (now >= offAt) gPower = false;
}
@WAIT@
static int joinResult(int r) { @RESULT@ }
static void check(unsigned drain, int expected, unsigned elapsed, unsigned off=3000, unsigned busy=0) {
    gPower = gLinkSuppressed = true;
    now = 0; drainAt = drain; offAt = off; busyUntil = busy;
    const int rc = wait_teardown();
    if (rc != expected || now != elapsed)
        std::fprintf(stderr, "drain=%u off=%u busy=%u returned %d at %u ms\n", drain, off, busy, rc, now);
    CHECK(rc == expected && now == elapsed);
    CHECK(gLinkSuppressed == (expected != 0));
}
int main() {
    check(0, 0, 0);
    check(31, 0, 40);
    check(1990, 0, 1990);
    for (unsigned ms = 1991; ms <= 2000; ++ms) check(ms, 0, 2000);
    check(2001, ETIMEDOUT, 2000);
    check(0, ETIMEDOUT, 2000, 3000, 2001);
    check(3000, ENETDOWN, 40, 31);
    check(2000, ENETDOWN, 2000, 2000);
    CHECK(joinResult(0) == 0 && joinResult(-100) == ENETDOWN);
    CHECK(joinResult(-22) == EINVAL && joinResult(-1) == EINVAL && joinResult(100) == EINVAL);
}
"""


@unittest.skipUnless(all((FIXTURE['SHENG'] / f).is_file() for f in ('WifiNet.cpp', 'WifiScan.h')),
                     'requires pinned UniXNU-sheng sources')
class WifiJoin314Tests(unittest.TestCase):
    def test_join_after_teardown_and_power_off(self):
        with tempfile.TemporaryDirectory(prefix='tb-wifi-join-') as tmp:
            work = Path(tmp)
            src = FIXTURE['stage'](work)
            wait = src[src.index('int wait_teardown()'):src.index('int drain_disconnect()')]
            join = src[src.index('    case kAssociate: {'):src.index('    case kDisassociate: case kDeauth:')]
            result, = [line.strip().removesuffix(' }') for line in join.splitlines()
                       if line.strip().startswith('return r ')]
            code = HARNESS.replace('@WAIT@', wait).replace('@RESULT@', result)
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            exe = work / 'check'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-x', 'c++', '-', '-o', exe], input=code, text=True, env=env, check=True)
            subprocess.run([exe], check=True, env=env)


if __name__ == '__main__':
    unittest.main()
