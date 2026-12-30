# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opaque FNS1 transport, mocked sysctl and sender, no device or signing."""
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
ENV = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}
build = runpy.run_path(str(TOOL / 'build.py'))['build']
BTT3 = dict(sensors=True, load_stats=True, startup_stats=True, host_vm=True, host_sched=True,
            governor_stats=True, thermal_peaks=True, idle_detail=True, thermal_runs=True,
            bt_timing=True, bt_accept=True, bt_commit=True)
FLAGS = ['-DTB_SENSOR_STATS=1', *('-DTB_' + k.upper() + '=1' for k in list(BTT3)[1:])]
FNS = '-DTB_GPU_FENCES=1'


def harness():
    c = (TOOL / 'telemetry.c').read_text()

    def section(start, end):
        i = c.index(start)
        return c[i:c.index(end, i)]

    return STUB.replace('// SOURCE', ''.join((
        section('struct snapshot {', 'struct early_history {'),
        section('struct sensor_packet {', 'static void add_sensor_counts('),
        section('struct load_packet {', '\n#endif\n\nstatic int serve('),
        section('static int send_once(', '\n#if TB_HOST_VM'))))


STUB = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/types.h>
enum { History=11260, Packet=12284 };
static uint8_t archive[History], wire[Packet];
static unsigned reads, closes;
static size_t reported, sent, stop;
static int error;
static int sysctlbyname(const char *name,void *out,size_t *size,void *write,size_t count) {
    assert(!strcmp(name,"kern.tb321fu.loadhistory27") && !write && !count && *size==History);
    for (unsigned i=0;i<History;i++) assert(!((const uint8_t *)out)[i]);
    ++reads;
    memcpy(out,archive,reported<History?reported:History);
    *size=reported;
    return error;
}
typedef unsigned socklen_t;
struct sockaddr;
struct sockaddr_in { unsigned sin_family; struct { unsigned s_addr; } sin_addr; };
enum { AF_INET=1, INADDR_LOOPBACK=2, SOL_SOCKET=3, SO_NOSIGPIPE=4, MSG_DONTWAIT=5 };
#undef htonl
#define htonl(v) (v)
static int accept(int fd,struct sockaddr *peer,socklen_t *n) {
    assert(fd==1 && *n==sizeof(struct sockaddr_in));
    *(struct sockaddr_in *)peer=(struct sockaddr_in){AF_INET,{INADDR_LOOPBACK}};
    return 2;
}
static int setsockopt(int fd,int group,int key,const int *yes,size_t size) {
    assert(fd==2 && group==SOL_SOCKET && key==SO_NOSIGPIPE && *yes && size==sizeof(*yes));
    return 0;
}
static ssize_t send(int fd,const void *p,size_t n,int flags) {
    assert(fd==2 && flags==MSG_DONTWAIT && n==Packet-sent);
    if (sent==stop) return -1;
    if (n>127) n=127;
    if (n>stop-sent) n=stop-sent;
    memcpy(wire+sent,p,n);
    sent+=n;
    return (ssize_t)n;
}
static int close(int fd){ assert(fd==2); ++closes; return 0; }
// SOURCE
_Static_assert(offsetof(struct load_packet,history)==1024,"prefix");
_Static_assert(sizeof(struct load_packet)==Packet && 12288-Packet==4,"wire");
static struct load_packet packet;
static void check(size_t size,int fault,size_t limit) {
    unsigned old=reads;
    reported=size; error=fault; stop=limit; sent=0;
    memset(wire,0xde,sizeof(wire));
    add_load_history(&packet);
    assert(send_once(1,&packet,sizeof(packet))==(stop==Packet));
    assert(reads==old+1 && closes==reads && sent==stop);
    for (unsigned i=0;i<Packet;i++) {
        uint8_t expect=i<1024 ? 0xa5 : (fault || size!=History) ? 0 : archive[i-1024];
        assert(((uint8_t *)&packet)[i]==expect);
        assert(wire[i]==(i<stop ? expect : 0xde));
    }
}
int main(void) {
    memset(&packet,0xa5,sizeof(packet));
    for (unsigned i=0;i<History;i++) archive[i]=(uint8_t)(i*37+5);
    check(History,0,Packet);  // Arbitrary bytes including malformed status pass through.
    for (unsigned i=11231;i<=History+1;i++) check(i,0,Packet);
    check(0,0,Packet); check(11160,0,Packet); check(History,-1,Packet);
    check(History-1,-1,Packet); check(History,0,0);
    for (unsigned i=12255;i<=Packet;i++) check(History,0,i);
    memset(archive+11232,0,28); check(History,0,Packet);
    archive[History-1]=0xff; check(History,0,Packet);
}
'''


class GPUFenceTelemetry(unittest.TestCase):
    def test_guards_before_staging(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as run:
            for change in (*({k:False} for k in BTT3),
                           *(dict(gpu_fences=v) for v in (None, 0, 1, 2, 1.0, 'true', [], {}))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    build(tmp, **(BTT3 | dict(gpu_fences=True) | change))
            run.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable, '-B', TOOL / 'build.py', '--output', tmp, '--gpu-fences'],
                               env=ENV, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 2)
            self.assertIn('--gpu-fences requires --bt-commit', p.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_cli_and_build_flags(self):
        seen = []

        def intercept(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                seen.append([arg for arg in args if str(arg).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args, ('xcrun', '--sdk', 'iphoneos', '--show-sdk-path'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run', side_effect=intercept):
            for extra in ({}, dict(gpu_fences=False), dict(gpu_fences=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **BTT3, **extra)
            argv = ['build.py', '--output', tmp, *('--'+k.replace('_', '-') for k in BTT3), '--gpu-fences']
            with mock.patch.object(sys, 'argv', argv), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
        self.assertEqual(seen, [FLAGS, FLAGS, [*FLAGS, FNS], [*FLAGS, FNS]])

    @unittest.skipUnless(shutil.which('clang'), 'clang required')
    def test_single_read_and_all_tail_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'mock'
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            *FLAGS, FNS, '-x', 'c', '-', '-o', exe],
                           env=ENV, check=True, timeout=30, text=True, input=harness())
            subprocess.run([exe], env=ENV, check=True, timeout=10)

    @unittest.skipUnless(sys.platform=='darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_arm64e_imports_and_macros(self):
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True, env=ENV).strip()
        cmd = ['xcrun', 'clang', '-target', 'arm64e-apple-ios27.0', '-isysroot', sdk,
               '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', TOOL / 'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / 'reader.o'
            imports = []
            for extra in ([], [FNS]):
                subprocess.run([*cmd, *FLAGS, *extra, '-c', '-o', obj], env=ENV, check=True, timeout=60)
                imports.append(subprocess.check_output(['xcrun', 'nm', '-u', obj], env=ENV, text=True))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*imports)
            for flags in ([*FLAGS[:-1], FNS], [*FLAGS, '-DTB_GPU_FENCES=2'],
                          [*FLAGS[:-1], '-DTB_BT_COMMIT=2', FNS]):
                proc = subprocess.run([*cmd, *flags, '-fsyntax-only'], env=ENV, capture_output=True,
                                      text=True, timeout=60)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('FNS1 status requires', proc.stderr)


if __name__ == '__main__':
    unittest.main()
