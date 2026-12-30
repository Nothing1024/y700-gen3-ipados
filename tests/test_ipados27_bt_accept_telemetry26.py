# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT2 packet replacement and transfer. All readers and I/O are memory stubs."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-telemetry27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
build = runpy.run_path(str(TOOL / 'build.py'))['build']
OPTIONS = dict(sensors=True, load_stats=True, startup_stats=True, host_vm=True, host_sched=True,
               governor_stats=True, thermal_peaks=True, idle_detail=True, thermal_runs=True, bt_timing=True)
FLAGS = ['-DTB_SENSOR_STATS=1', *('-DTB_' + k.upper() + '=1' for k in list(OPTIONS)[1:])]
ACCEPT = '-DTB_BT_ACCEPT=1'


def harness():
    source = (TOOL / 'telemetry.c').read_text()

    def extract(start, end):
        pos = source.index(start)
        return source[pos:source.index(end, pos)]

    return STUB.replace('// READER', ''.join((
        extract('struct snapshot {', 'struct early_history {'),
        extract('struct sensor_packet {', 'static void add_sensor_counts('),
        extract('struct load_packet {', '\n#endif\n\nstatic int serve('),
        extract('static int send_once(', '\n#if TB_HOST_VM'))))


STUB = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/types.h>

static unsigned reads, opened, closed;
static size_t length, limit, received;
static int error;
static uint8_t archive[11160], wire[12184];
static int sysctlbyname(const char *name, void *out, size_t *count, void *set, size_t n) {
    assert(!strcmp(name, "kern.tb321fu.loadhistory27") && !set && !n);
    assert(*count == EXPECTED - 1024);
    for (size_t i = 0; i < *count; ++i) assert(!((uint8_t *)out)[i]);
    ++reads;
    memcpy(out, archive, length < *count ? length : *count);
    *count = length;
    return error;
}

// Deliberately omit socket headers. Only this in-memory sink is available.
typedef unsigned socklen_t;
struct sockaddr;
struct sockaddr_in { unsigned sin_family; struct { unsigned s_addr; } sin_addr; };
enum { AF_INET=1, INADDR_LOOPBACK=2, SOL_SOCKET=3, SO_NOSIGPIPE=4, MSG_DONTWAIT=5 };
#undef htonl
static unsigned htonl(unsigned x) { return x; }
static int accept(int fd, struct sockaddr *peer, socklen_t *n) {
    assert(fd == 1 && *n == sizeof(struct sockaddr_in));
    *(struct sockaddr_in *)peer = (struct sockaddr_in){AF_INET, {INADDR_LOOPBACK}};
    ++opened;
    return 2;
}
static int setsockopt(int fd, int group, int type, const int *v, size_t n) {
    assert(fd == 2 && group == SOL_SOCKET && type == SO_NOSIGPIPE && *v == 1 && n == sizeof(*v));
    return 0;
}
static ssize_t send(int fd, const void *buf, size_t n, int mode) {
    assert(fd == 2 && n == EXPECTED - received && mode == MSG_DONTWAIT);
    if (received == limit) return -1;
    if (n > 317) n = 317; // Force fragments through the real send loop.
    if (n > limit - received) n = limit - received;
    memcpy(wire + received, buf, n);
    received += n;
    return (ssize_t)n;
}
static int close(int fd) { assert(fd == 2); ++closed; return 0; }

// READER
_Static_assert(offsetof(struct load_packet, history) == 1024, "unchanged primary and SNS3");
_Static_assert(sizeof(struct load_packet) == EXPECTED && EXPECTED <= 12288, "single packet limit");
_Static_assert(EXPECTED == 11392 + 18 * SLOT, "one version of the Bluetooth tail");

int main(void) {
    struct { uint32_t before; struct load_packet packet; uint32_t after; } env;
    memset(&env, 0xa5, sizeof(env));
    const size_t bytes = sizeof(env.packet.history);
    const size_t sizes[] = {bytes, 11088, 10368, bytes-1, bytes+1, 0, 11160, 42, bytes, bytes};
    const int errors[] = {0,0,0,0,0,0,0,-1,-1,0};
    for (unsigned i = 0; i < sizeof(sizes)/sizeof(*sizes); ++i) {
        for (size_t j = 0; j < sizeof(archive); ++j) archive[j] = (uint8_t)(7*i+13*j);
        // Opaque data includes a missing slot and arbitrary unchecked bytes.
        if (SLOT) memset(archive + 10368 + 3*SLOT, 0, SLOT);
        length = sizes[i];
        error = errors[i];
        add_load_history(&env.packet);
        assert(reads == i+1 && env.before == 0xa5a5a5a5 && env.after == 0xa5a5a5a5);
        limit = EXPECTED;
        received = 0;
        assert(send_once(1, &env.packet, sizeof(env.packet)));
        assert(received == EXPECTED && opened == i+1 && closed == opened);
        for (size_t j = 0; j < 1024; ++j) assert(wire[j] == 0xa5);
        for (size_t j = 0; j < bytes; ++j)
            assert(wire[1024+j] == ((error || length != bytes) ? 0 : archive[j]));
    }
    limit = EXPECTED-1;
    received = 0;
    assert(!send_once(1, &env.packet, sizeof(env.packet)));
    assert(closed == opened && received == limit);
    received = 0;
    assert(!send_once(1, NULL, sizeof(env.packet)));
    assert(closed == opened && !received);
}
'''


class BtAcceptTelemetry(unittest.TestCase):
    def test_dependency_and_strict_boolean_before_staging(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as invoke:
            for bad in (*({k:False} for k in OPTIONS),
                        *(dict(bt_accept=x) for x in (None, 0, 1, 2, 1.0, 'true', [], {}))):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    build(tmp, **(OPTIONS | dict(bt_accept=True) | bad))
            invoke.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, '-B', TOOL / 'build.py', '--output', tmp, '--bt-accept'],
                                  env=ENV, capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('--bt-accept requires --bt-timing', proc.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_build_and_cli_are_opt_in(self):
        seen = []

        def intercept(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                seen.append([a for a in args if str(a).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args, ('xcrun', '--sdk', 'iphoneos', '--show-sdk-path'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run', side_effect=intercept):
            for extra in ({}, dict(bt_accept=False), dict(bt_accept=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **OPTIONS, **extra)
            argv = ['build.py', '--output', tmp, *('--'+k.replace('_', '-') for k in OPTIONS), '--bt-accept']
            with mock.patch.object(sys, 'argv', argv), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
        self.assertEqual(seen, [FLAGS, FLAGS, [*FLAGS, ACCEPT], [*FLAGS, ACCEPT]])

    @unittest.skipUnless(shutil.which('clang'), 'clang required')
    def test_one_read_one_reply_and_discard_short_archives(self):
        source = harness()
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'model'
            for flags, size, slot in ((FLAGS[:-1], 11392, 0), (FLAGS, 12112, 40),
                                      ([*FLAGS, ACCEPT], 12184, 44)):
                with self.subTest(size=size):
                    subprocess.run(['clang', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                    *flags, f'-DEXPECTED={size}', f'-DSLOT={slot}', '-x', 'c', '-', '-o', exe],
                                   input=source, text=True, check=True, env=ENV, timeout=30)
                    subprocess.run([exe], check=True, env=ENV, timeout=10)

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_arm64e_imports_and_compile_guards(self):
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True, env=ENV).strip()
        cmd = ['xcrun', 'clang', '-target', 'arm64e-apple-ios27.0', '-isysroot', sdk,
               '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', TOOL / 'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / 'reader.o'
            imports = []
            for flags in (FLAGS, [*FLAGS, ACCEPT]):
                subprocess.run([*cmd, *flags, '-c', '-o', obj], env=ENV, check=True, timeout=60)
                imports.append(subprocess.check_output(['xcrun', 'nm', '-u', obj], env=ENV, text=True))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*imports)
            for flags in ([*FLAGS[:-1], ACCEPT], [*FLAGS, '-DTB_BT_ACCEPT=2'],
                          [*FLAGS[:-1], '-DTB_BT_TIMING=2', ACCEPT]):
                proc = subprocess.run([*cmd, *flags, '-fsyntax-only'], env=ENV, capture_output=True,
                                      text=True, timeout=60)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('BTT2 history requires', proc.stderr)


if __name__ == '__main__':
    unittest.main()
