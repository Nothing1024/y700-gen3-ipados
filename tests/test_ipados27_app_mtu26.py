# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v7 contract, mocked en0 descriptor and unsigned device links. No live I/O."""
import errno
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

V6 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_phases26.py')))
TOOL, ENV, BUILD, parse, line = (V6[k] for k in ('TOOL', 'ENV', 'BUILD', 'parse', 'line'))
V5 = V6['V5']
GOOD = dict(status='ok', errno=0, get=1500, current=1500, min=1500, max=1500)


def record(**changes):
    return V6['report']() | dict(version=7, mtu=GOOD.copy()) | changes


class MtuProtocol(unittest.TestCase):
    def test_selection_and_version_boundaries(self):
        with tempfile.TemporaryDirectory() as td:
            for opt in ({}, dict(suite=True), dict(phases=True)):
                with self.assertRaises(ValueError):
                    BUILD['build'](td, mtu=True, **opt)
            build = BUILD['build']
            runner = Mock()
            with patch.dict(build.__globals__, build_executable=runner):
                target = build(td, suite=True, phases=True, mtu=True)
                runner.assert_called_once_with(target, suite=True, phases=True, mtu=True)
        for data in (V5['OLD']['v4'](), line(V5['row']()), line(V6['report']()), line(record())):
            self.assertTrue(parse(data)['ok'])
        data = line(record(late=V5['OLD']['later']()))
        self.assertEqual(parse(data.rjust(4096))['mtu'], GOOD)
        for invalid in (data.rjust(4097), data[:-1], data + data,
                        data.replace(b'"min":', b'"min":0,"min":'),
                        line(record(version=6)), line(V6['report']() | {'version': 7}),
                        line(record(late=V5['OLD']['later'](mtu=GOOD))),
                        line(record(ok=False, status='mtu'))):
            with self.assertRaises(ValueError):
                parse(invalid)

    def test_inconsistent_values_and_failures(self):
        for changes in ({'get': True}, {'max': 1500.0}, {'min': 1280}, {'current': None},
                        {'status': 'mismatch'}, {'status': []}, {'errno': False}, {'other': 1},
                        {'errno': 1}, {'get': 1 << 31}, {'min': -(1 << 31) - 1}):
            with self.assertRaises(ValueError):
                parse(line(record(mtu=GOOD | changes)))
        empty = dict(get=None, current=None, min=None, max=None)
        for status in ('socket_error', 'query_error', 'device_error'):
            m = empty | dict(status=status, errno=errno.EIO)
            if status == 'device_error':
                m['get'] = 1500
            obj = record(ok=False, status='mtu', mtu=m)
            if status == 'socket_error':
                obj['media'] = V5['OLD']['media']('socket_error', None, None, errno.EIO)
            self.assertEqual(parse(line(obj)), obj)
            for bad in ({'errno': 0}, {'errno': -1}, {'errno': 1 << 31}, {'current': 1500},
                        {'get': None if status == 'device_error' else 0}):
                with self.assertRaises(ValueError):
                    parse(line(obj | {'mtu': m | bad}))
            if status == 'socket_error':
                with self.assertRaises(ValueError):
                    parse(line(obj | {'mtu': m | {'errno': errno.EINVAL}}))
        obj = V6['stopped']() | dict(version=7, mtu=GOOD)
        self.assertEqual(parse(line(obj)), obj)
        obj['phases']['text']['call_us'] += 1
        with self.assertRaises(ValueError):
            parse(line(obj))


# Run the actual first/late window control flow, read_media, read_mtu, phase
# formatting and final line formatter. All platform operations are stubs.
PREAMBLE = r"""
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <net/if.h>
#include <net/if_media.h>
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define PLATFORM "ipados"
#define TB_APP_MTU 1
#define TB_APP_PHASES 1
#define TB_APP_SUITE 1
#define NSEC_PER_SEC 1000000000ull
#define clock_gettime_nsec_np(x) 0ull
#define alarm(x) assert((x) == 79)
typedef int dispatch_group_t;
#define dispatch_group_create() 1
#define dispatch_group_wait(x,y) 0
static bool mode(const char *s) { return !strcmp(getenv("MTU_CASE"), s); }
static unsigned opens, closes, calls, samples;
static int fake_socket(int family, int kind, int proto) {
    assert(family == AF_INET && kind == SOCK_DGRAM && !proto && ++opens == 1);
    if (mode("socket_error")) { errno = EMFILE; return -1; }
    return 71;
}
static int fake_close(int fd) {
    assert(fd == 71 && ++closes == 1);
    errno = EBADF;
    return 0;
}
static int fake_ioctl(int fd, unsigned long cmd, void *arg) {
    assert(fd == 71 && !closes && opens == 1 && samples == 1);
    const char name[IFNAMSIZ] = "en0";
    assert(!memcmp(arg, name, sizeof name));
    ++calls;
    if (cmd == SIOCGIFMEDIA) {
        struct ifmediareq *m = arg;
        assert(calls <= 2);
        if (mode("media_error")) {errno = EIO; return -1;}
        if (calls == 2) { assert(m->ifm_count == 1); *m->ifm_ulist = IFM_IEEE80211; }
        m->ifm_current = IFM_IEEE80211; m->ifm_status = 1; m->ifm_count = 1;
        return 0;
    }
    struct ifreq *r = arg;
    const struct ifreq blank = {.ifr_name = "en0"};
    assert(!memcmp(r, &blank, sizeof blank));
    unsigned index = calls + mode("media_error");
    if (cmd == SIOCGIFMTU) {
        assert(index == 3);
        if (mode("query_error")) {errno = EIO; return -1;}
        r->ifr_mtu = mode("get") ? 1492 : 1500;
        return 0;
    }
    assert(cmd == SIOCGIFDEVMTU && index == 4);
    if (mode("device_error")) {errno = EOPNOTSUPP; return -1;}
    if (!mode("unfilled")) {
        r->ifr_devmtu.ifdm_current = mode("current") ? 1400 : 1500;
        r->ifr_devmtu.ifdm_min = mode("min") ? 1280 : 1500;
        r->ifr_devmtu.ifdm_max = mode("max") ? INT_MAX : 1500;
    }
    return 0;
}
#define socket fake_socket
#define close fake_close
#define ioctl fake_ioctl
#include "AppMtu26.h"
"""

STUBS = r"""
enum { JpegW = 32, JpegH = 16 };
static unsigned javascript(void) { return JsReference; }
static void graphics(struct Result *r) { r->rawChecked = r->pngChecked = Bytes; r->pngBytes = 128; }
static void jpeg(struct Result *r) { r->jpegChecked = JpegW * JpegH; }
static struct Capacity capacity(void) {return (struct Capacity){"ok", 10, 8};}
static const char *qualify(struct Observation *o, bool late, uint64_t end) {
    assert(end == 65 * NSEC_PER_SEC);
    if (mode("snapshot")) return "snapshot";
    if (mode("thermal")) { o->t = 85; o->cpu = 81000; return "thermal"; }
    o->t = late || mode("late_start") ? 75 : 45;
    o->cpu = 68000;
    return NULL;
}
static void observe(struct Observation *o) {
    ++samples;
    o->path.state = "unsatisfied"; o->path.callbacks = 1;
    o->en0.state = mode("absent") ? "absent" : mode("unavailable") ? "unavailable" : "present";
}
static struct AppSuite run_phases(uint64_t end, bool late, struct AppPhase *p, dispatch_group_t workers) {
    assert(end == 68 * NSEC_PER_SEC && late == mode("late_start") && workers);
    for (unsigned i=0; i<3; ++i) p[i] = (struct AppPhase){PhaseDone, 42, 1024};
    return (struct AppSuite){"ok", "ok", "ok", 2, 6, 0, Bytes, 0, true};
}
static bool publish_once(const char *s, size_t n) {
    assert(n && n <= 4096 && s[n-1] == '\n');
    if (mode("thermal") || mode("snapshot")) assert(!samples && !opens && !calls);
    else if (mode("absent") || mode("unavailable")) assert(!opens && !calls && !closes);
    else if (mode("socket_error")) assert(opens == 1 && !calls && !closes);
    else {
        assert(opens == 1 && closes == 1 && samples == (mode("late_start") ? 1u : 2u));
        assert(calls == (mode("media_error") || mode("query_error") ? 3u : 4u));
    }
    return fwrite(s, 1, n, stdout) == n;
}
"""


def harness():
    src = (TOOL / 'TbApp27.m').read_text()
    suite = (TOOL / 'AppSuite27.h').read_text()
    phases = (TOOL / 'AppPhases26.h').read_text()
    return (PREAMBLE + src[src.index('enum { W ='):src.index('#if TARGET_OS_IOS\n// Use')]
            + suite[suite.index('struct AppSuite {'):suite.index('static void suite_sql(')]
            + phases[phases.index('enum PhaseState'):phases.index('static bool run_phase(')]
            + STUBS + src[src.index('enum { TypeMask'):src.index('#include "AppSuite27.h"')]
            + suite[suite.index('static bool suite_ok('):] + phases[phases.index('static bool append_phases('):]
            + '#define TB_APP_ORIENTATION 0\n'
            + src.split('#include "AppSuite27.h"\n', 1)[1].replace('@autoreleasepool {', '{'))


@unittest.skipUnless(sys.platform == 'darwin', 'requires Darwin public headers')
class MtuReplay(unittest.TestCase):
    def test_mock_driver(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'replay'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-I', TOOL,
                            '-x', 'c', '-', '-o', exe], input=harness().encode(), env=ENV, check=True)
            for mode in ('ok', 'late_start', 'thermal', 'snapshot', 'unavailable', 'absent', 'socket_error',
                         'media_error', 'query_error', 'device_error', 'get', 'current', 'min', 'max', 'unfilled'):
                with self.subTest(mode=mode):
                    p = subprocess.run([exe, '--timed-probe'], env=ENV | {'MTU_CASE': mode},
                                       stdout=subprocess.PIPE, timeout=5)
                    self.assertLessEqual(len(p.stdout), 4096)
                    obj = parse(p.stdout)
                    self.assertEqual(obj['version'], 7)
                    self.assertEqual(p.returncode, int(not obj['ok']))
                    if mode in ('ok', 'late_start', 'media_error'):
                        self.assertEqual(obj['mtu'], GOOD)
                        self.assertTrue(obj['ok'])
                        self.assertEqual(obj['late'] is None, mode == 'late_start')
                    elif mode in ('thermal', 'snapshot'):
                        self.assertEqual((obj['status'], obj['mtu']['status']), (mode, 'skipped'))
                    elif mode in ('absent', 'unavailable'):
                        self.assertEqual(obj['mtu']['status'], 'unavailable')
                        self.assertEqual(obj['status'], 'interface' if mode == 'unavailable' else 'mtu')
                    else:
                        self.assertEqual(obj['status'], 'mtu')
                        self.assertIsNotNone(obj['late'])
                        errors = dict(socket_error=errno.EMFILE, query_error=errno.EIO, device_error=errno.EOPNOTSUPP)
                        self.assertEqual(obj['mtu']['status'], mode if mode in errors else 'mismatch')
                        self.assertEqual(obj['mtu']['errno'], errors.get(mode, 0))

    def test_unsigned_links(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'app'
            flags = list(BUILD['LIBS'])
            for flag in (None, 'SUITE_FLAGS', 'PHASE_FLAGS', 'MTU_FLAGS'):
                if flag:
                    flags.extend(BUILD[flag])
                subprocess.run(['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                                '-O2', '-fobjc-arc', '-Wall', '-Wextra', '-Werror', TOOL / 'TbApp27.m',
                                *flags, '-Wl,-no_adhoc_codesign', '-o', exe], env=ENV, check=True)
                self.assertEqual(subprocess.check_output(['xcrun', 'lipo', '-archs', exe], env=ENV).strip(), b'arm64e')
                self.assertNotIn(b'LC_CODE_SIGNATURE', subprocess.check_output(['xcrun', 'otool', '-l', exe], env=ENV))


if __name__ == '__main__':
    unittest.main()
