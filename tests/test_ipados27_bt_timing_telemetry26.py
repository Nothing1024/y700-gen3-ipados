# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline BTT1 telemetry option, archive lifetime and packet size checks."""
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
               governor_stats=True, thermal_peaks=True, idle_detail=True, thermal_runs=True)
FLAGS = ['-DTB_SENSOR_STATS=1', '-DTB_LOAD_STATS=1', '-DTB_STARTUP_STATS=1', '-DTB_HOST_VM=1',
         '-DTB_HOST_SCHED=1', '-DTB_GOVERNOR_STATS=1', '-DTB_THERMAL_PEAKS=1',
         '-DTB_IDLE_DETAIL=1', '-DTB_THERMAL_RUNS=1']


def extract(text, start, end):
    pos = text.index(start)
    return text[pos:text.index(end, pos)]


# Compile the actual packet and copy routine with an in-memory data source.
# No sockets, Mach services or real sysctls are in this translation unit.
STUB = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
static unsigned calls;
static size_t reply;
static int failed;
static uint8_t source[11088];
static int sysctlbyname(const char *key, void *out, size_t *size, void *set, size_t setlen) {
    assert(!strcmp(key,"kern.tb321fu.loadhistory27") && !set && !setlen);
    assert(*size == EXPECTED - 1024);
    for (size_t i=0; i<*size; ++i) assert(!((const uint8_t *)out)[i]);
    ++calls;
    memcpy(out,source,*size < reply ? *size : reply);
    *size = reply;
    return failed;
}
// ARCHIVE
_Static_assert(offsetof(struct load_packet,history)==1024,"unchanged SNS3 prefix");
_Static_assert(sizeof(struct load_packet)==EXPECTED,"archive framing");
int main(void) {
    struct { uint32_t head; struct load_packet packet; uint32_t tail; } data;
    memset(&data,0x55,sizeof(data));
    const size_t bytes = sizeof(data.packet.history);
    const size_t lengths[] = {bytes,10368,bytes-1,0,bytes+1,bytes,173,bytes};
    const int errors[] = {0,0,0,0,0,-1,-1,0};
    for (unsigned k=0; k<sizeof(lengths)/sizeof(*lengths); ++k) {
        for (size_t j=0; j<sizeof(source); ++j) source[j]=(uint8_t)(13*j+k);
        // Exercise an empty BTT1 slot and arbitrary nonzero bytes in the
        // other slots. Only the host is responsible for validating them.
        memset(source+10368+40,0,40);
        reply=lengths[k];
        failed=errors[k];
        add_load_history(&data.packet);
        assert(calls==k+1 && data.head==0x55555555 && data.tail==0x55555555);
        const uint8_t *wire=(const uint8_t *)&data.packet;
        for (unsigned j=0; j<1024; ++j) assert(wire[j]==0x55);
        for (size_t j=0; j<bytes; ++j)
            assert(wire[1024+j]==((failed || reply!=bytes) ? 0u : source[j]));
    }
}
'''


class BtTimingTelemetry(unittest.TestCase):
    def test_full_chain_validation_before_staging(self):
        with tempfile.TemporaryDirectory() as out, mock.patch('subprocess.run') as invoke:
            for change in (*({key: False} for key in OPTIONS),
                           *(dict(bt_timing=x) for x in (None, 1, 0, '1', 'yes'))):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'requires|require'):
                    build(out, **(OPTIONS | dict(bt_timing=True) | change))
            invoke.assert_not_called()
            self.assertFalse(list(Path(out).iterdir()))

    def test_cli_dependency(self):
        with tempfile.TemporaryDirectory() as out:
            bad = subprocess.run([sys.executable, TOOL / 'build.py', '--output', out, '--bt-timing'],
                                 text=True, capture_output=True, env=ENV, timeout=10)
            self.assertEqual(bad.returncode, 2)
            self.assertIn('--bt-timing requires --thermal-runs', bad.stderr)
            self.assertFalse(list(Path(out).iterdir()))

    def test_build_flags_and_cli(self):
        seen = []

        def intercept(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                seen.append([arg for arg in args if str(arg).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args, ('xcrun', '--sdk', 'iphoneos', '--show-sdk-path'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with tempfile.TemporaryDirectory() as out, mock.patch('subprocess.run', side_effect=intercept):
            for extra in ({}, dict(bt_timing=False), dict(bt_timing=True)):
                with self.assertRaises(InterruptedError):
                    build(out, **OPTIONS, **extra)
            argv = ['build.py', '--output', out, *('--' + k.replace('_','-') for k in OPTIONS), '--bt-timing']
            with mock.patch.object(sys, 'argv', argv), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
        enabled = [*FLAGS, '-DTB_BT_TIMING=1']
        self.assertEqual(seen, [FLAGS, FLAGS, enabled, enabled])

    @unittest.skipUnless(shutil.which('clang'), 'clang required')
    def test_archive_forwarding_and_failed_reads(self):
        text = (TOOL / 'telemetry.c').read_text()
        archive = (extract(text, 'struct snapshot {', 'struct early_history {') +
                   extract(text, 'struct sensor_packet {', 'static void add_sensor_counts(') +
                   extract(text, 'struct load_packet {', '\n#endif\n\nstatic int serve('))
        source = STUB.replace('// ARCHIVE', archive)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'model'
            for extra, size in (([], 11392), (['-DTB_BT_TIMING=0'], 11392), (['-DTB_BT_TIMING=1'], 12112)):
                with self.subTest(extra=extra):
                    subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                    *FLAGS, *extra, f'-DEXPECTED={size}', '-x', 'c', '-', '-o', out],
                                   input=source, text=True, check=True, env=ENV, timeout=30)
                    subprocess.run([out], check=True, env=ENV, timeout=10)

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_arm64e_same_imports_and_required_tail(self):
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True, env=ENV).strip()
        cmd = ['xcrun', 'clang', '-target', 'arm64e-apple-ios27.0', '-isysroot', sdk,
               '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', TOOL / 'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / 'reader.o'
            imports = []
            for flags in (FLAGS, [*FLAGS, '-DTB_BT_TIMING=1']):
                subprocess.run([*cmd, *flags, '-c', '-o', obj], env=ENV, check=True, timeout=60)
                imports.append(subprocess.check_output(['xcrun', 'nm', '-u', obj], env=ENV, text=True))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*imports)
            for flags in ([*FLAGS[:-1], '-DTB_BT_TIMING=1'], [*FLAGS, '-DTB_BT_TIMING=2']):
                proc = subprocess.run([*cmd, *flags, '-fsyntax-only'], env=ENV, text=True,
                                      capture_output=True, timeout=60)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('BTT1 history requires THR1', proc.stderr)


if __name__ == '__main__':
    unittest.main()
