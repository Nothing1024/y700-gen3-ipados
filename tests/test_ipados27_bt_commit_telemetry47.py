# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT3 opt-in and exact framing. No socket, real sysctl or signing required."""
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-telemetry27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
build = runpy.run_path(str(TOOL / 'build.py'))['build']
BTT2 = dict(sensors=True, load_stats=True, startup_stats=True, host_vm=True, host_sched=True,
            governor_stats=True, thermal_peaks=True, idle_detail=True, thermal_runs=True,
            bt_timing=True, bt_accept=True)
FLAGS = ['-DTB_SENSOR_STATS=1', *('-DTB_' + k.upper() + '=1' for k in list(BTT2)[1:])]
COMMIT = '-DTB_BT_COMMIT=1'


def row(sec, accept, commit, flags):
    body = struct.pack('<8s9I', b'TBG2BTT3', sec, sec*1000+1, 0, 0, 0,
                       accept, commit, flags, 0x12340000 + sec)
    return body + struct.pack('<I', zlib.crc32(body))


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
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
static uint8_t archive[11232];
static uint32_t args[3];
static unsigned reads, closed;
static size_t sent;
static int sysctlbyname(const char *name, void *out, size_t *len, void *set, size_t n) {
    assert(!strcmp(name, "kern.tb321fu.loadhistory27") && !set && !n && *len==sizeof(archive));
    for (size_t i=0; i<*len; ++i) assert(!((const uint8_t *)out)[i]);
    ++reads;
    memcpy(out, archive, args[0] < *len ? args[0] : *len);
    *len = args[0];
    return args[1] ? -1 : 0;
}
typedef unsigned socklen_t;
struct sockaddr;
struct sockaddr_in { unsigned sin_family; struct { unsigned s_addr; } sin_addr; };
enum { AF_INET=1, INADDR_LOOPBACK=2, SOL_SOCKET=3, SO_NOSIGPIPE=4, MSG_DONTWAIT=5 };
#undef htonl
#define htonl(x) (x)
static int accept(int fd, struct sockaddr *peer, socklen_t *n) {
    assert(fd==1 && *n==sizeof(struct sockaddr_in));
    *(struct sockaddr_in *)peer = (struct sockaddr_in){AF_INET, {INADDR_LOOPBACK}};
    return 2;
}
static int setsockopt(int fd, int group, int type, const int *v, size_t n) {
    assert(fd==2 && group==SOL_SOCKET && type==SO_NOSIGPIPE && *v==1 && n==sizeof(*v));
    return 0;
}
static ssize_t send(int fd, const void *p, size_t n, int mode) {
    assert(fd==2 && n==12256-sent && mode==MSG_DONTWAIT);
    if (sent==args[2]) return -1;
    if (n > 251) n=251;
    if (n > args[2]-sent) n=args[2]-sent;
    assert(fwrite(p, 1, n, stdout)==n);
    sent += n;
    return (ssize_t)n;
}
static int close(int fd) { assert(fd==2); ++closed; return 0; }
// READER
_Static_assert(offsetof(struct load_packet, history)==1024, "primary and SNS3");
_Static_assert(12288-sizeof(struct load_packet)==32, "BTT3 framing");

int main(void) {
    struct load_packet p;
    memset(&p, 0xa5, sizeof(p));
    unsigned count=0;
    while (fread(args, sizeof(args), 1, stdin)==1) {
        assert(fread(archive, sizeof(archive), 1, stdin)==1);
        add_load_history(&p);
        sent=0;
        assert(send_once(1, &p, sizeof(p))==(args[2]==sizeof(p)));
        ++count;
        assert(sent==args[2] && reads==count && closed==count);
    }
}
'''


class BtCommitTelemetry(unittest.TestCase):
    def test_guards_before_staging(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as invoke:
            for change in (*({k: False} for k in BTT2),
                           *(dict(bt_commit=v) for v in (None, 0, 1, 2, 1.0, 'true', [], {}))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    build(tmp, **(BTT2 | dict(bt_commit=True) | change))
            invoke.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, '-B', TOOL / 'build.py', '--output', tmp, '--bt-commit'],
                                  env=ENV, capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('--bt-commit requires --bt-accept', proc.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_cli_and_kwargs(self):
        seen = []

        def intercept(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                seen.append([a for a in args if str(a).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args, ('xcrun', '--sdk', 'iphoneos', '--show-sdk-path'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run', side_effect=intercept):
            for extra in ({}, dict(bt_commit=False), dict(bt_commit=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **BTT2, **extra)
            argv = ['build.py', '--output', tmp, *('--'+k.replace('_', '-') for k in BTT2), '--bt-commit']
            with mock.patch.object(sys, 'argv', argv), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
        self.assertEqual(seen, [FLAGS, FLAGS, [*FLAGS, COMMIT], [*FLAGS, COMMIT]])

    @unittest.skipUnless(shutil.which('clang'), 'clang required')
    def test_single_read_fragmented_send_and_reuse(self):
        inputs, expected = bytearray(), bytearray()

        def case(accept=0, commit=0, flags=0, length=11232, error=0, limit=12256, corrupt=False):
            archive = bytearray(b'\x57'*10368)
            archive.extend(b''.join(row(t, accept, commit, flags) for t in range(5, 91, 5)))
            if corrupt:
                archive[-1] ^= 1  # Preserve bad row CRC and absent slot for host diagnostics.
                archive[10368:10368+48] = bytes(48)
            inputs.extend(struct.pack('<III', length, error, limit) + archive)
            payload = bytes(11232) if error or length != 11232 else archive
            expected.extend((b'\xa5'*1024 + payload)[:limit])

        for events in ((0, 0, 0), (120, 111, 0), (120, 120, 0), (120, 0, 16),
                       (0, 0, 24), (120, 0, 32), (0, 0, 40)):
            case(*events)
        case(120, 121, 0, corrupt=True)
        for length in (0, 10368, 11088, 11160, 11231, 11233):
            case(length=length)
        case(error=1)
        case(length=67, error=1)
        case(limit=12255)
        case(140, 70, 0)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'model'
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            *FLAGS, COMMIT, '-x', 'c', '-', '-o', exe],
                           input=harness(), text=True, env=ENV, check=True, timeout=30)
            actual = subprocess.check_output([exe], input=inputs, env=ENV, timeout=10)
            self.assertEqual(actual, bytes(expected))

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_arm64e_imports_and_defines(self):
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True, env=ENV).strip()
        cmd = ['xcrun', 'clang', '-target', 'arm64e-apple-ios27.0', '-isysroot', sdk,
               '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', TOOL / 'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / 'reader.o'
            imports = []
            for extra in ([], [COMMIT]):
                subprocess.run([*cmd, *FLAGS, *extra, '-c', '-o', obj], env=ENV, check=True, timeout=60)
                imports.append(subprocess.check_output(['xcrun', 'nm', '-u', obj], env=ENV, text=True))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*imports)
            for flags in ([*FLAGS[:-1], COMMIT], [*FLAGS[:-2], FLAGS[-1], COMMIT],
                          [*FLAGS, '-DTB_BT_COMMIT=2'], [*FLAGS[:-1], '-DTB_BT_ACCEPT=2', COMMIT]):
                proc = subprocess.run([*cmd, *flags, '-fsyntax-only'], env=ENV, capture_output=True,
                                      text=True, timeout=60)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('BTT3 history requires', proc.stderr)


if __name__ == '__main__':
    unittest.main()
