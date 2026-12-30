# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline GOV1 option, arm64e and fixed-length transfer tests."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SNS3 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_hostsched_wire26.py')))
TOOL, ENV, build = (SNS3[k] for k in ('TOOL', 'ENV', 'build'))
FLAGS = [*SNS3['FLAGS'], '-DTB_GOVERNOR_STATS=1']
MODES = ('sensors', 'load_stats', 'startup_stats', 'host_vm', 'host_sched', 'governor_stats')


class GovernorOptions(unittest.TestCase):
    def test_full_chain_required(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as invoke:
            full = dict.fromkeys(MODES, True)
            for key in MODES:
                for bad in (False, 1, None):
                    if key == 'governor_stats' and bad is False:
                        continue
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        build(tmp, **(full | {key:bad}))
            invoke.assert_not_called()
            self.assertEqual(list(Path(tmp).iterdir()), [])
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, TOOL/'build.py', '--output', tmp, '--governor-stats']
            proc = subprocess.run(cli, env=ENV, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('--governor-stats requires --host-sched', proc.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_enabled_macro_only(self):
        calls = []

        def capture(args, **kw):
            if args[:2] == ('xcrun', 'clang'):
                calls.append([x for x in args if str(x).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args[:2], ('xcrun','--sdk'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run', side_effect=capture):
            for opts in ({}, dict(governor_stats=False), dict(governor_stats=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **dict.fromkeys(MODES[:-1], True), **opts)
            cli = ['build.py', '--output', tmp, *('--'+k.replace('_','-') for k in MODES)]
            with mock.patch.object(sys, 'argv', cli), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL/'build.py'), run_name='__main__')
        self.assertEqual(calls, [FLAGS[:-1], FLAGS[:-1], FLAGS, FLAGS])


def harness():
    # Retain the SNS3 checks of permission-free synthetic calls, timeouts,
    # one archive read per live reply, zeroing on errors and partial writes.
    source = SNS3['harness']()
    for before, after in (
        ('bytes[6784], archive[5760]', 'bytes[7936], archive[6912]'),
        ('(i - CpuBytes) / 128;', 'i < 5760 ? (i - CpuBytes) / 128 : (i - 5760) / 64;'),
        ('i < CpuBytes ? 20 : 100', 'i < CpuBytes ? 20 : i < 5760 ? 100 : 180'),
        ('FRAME == 6784 ? CpuBytes : 0', 'CpuBytes + SystemBytes'),
        ('if (FRAME == 6784) assert(!memcmp(bytes + 4480, archive + CpuBytes, SystemBytes));',
         '''assert(!memcmp(bytes + 4480, archive + CpuBytes, SystemBytes));
            assert(!memcmp(bytes + 6784, archive + CpuBytes + SystemBytes, 1152));'''),
    ):
        assert source.count(before) == 1
        source = source.replace(before, after)
    return source


def imports(binary):
    output = subprocess.check_output(['nm', '-u', binary], text=True, env=ENV)
    return {k.lstrip('_') for k in output.split()}


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple public SDKs')
class GovernorWire(unittest.TestCase):
    def test_arm64e_objects_keep_imports(self):
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], env=ENV, text=True).strip()
        compile_c = ['xcrun','clang','-target','arm64e-apple-ios27.0','-isysroot',sdk,'-std=c11',
                     '-Os','-Wall','-Wextra','-Werror',TOOL/'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            names = []
            for flags in (FLAGS[:-1], FLAGS):
                obj = Path(tmp)/'reader.o'
                subprocess.run([*compile_c,*flags,'-c','-o',obj], env=ENV, check=True)
                names.append(imports(obj))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*names)
            failed = subprocess.run([*compile_c,*FLAGS[:-2],FLAGS[-1],'-fsyntax-only'],
                                    env=ENV, text=True, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn('requires SNS3', failed.stderr)

    def test_single_archive_and_deadlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'reader'
            args = ['xcrun','clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-I',TOOL,
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',*FLAGS,
                    '-DFRAME=7936','-DSIMULATE_REV3=0','-x','c','-','-o',out]
            subprocess.run(args, env=ENV, input=harness().encode(), check=True)
            self.assertFalse(imports(out) & {'bind','socket','send','accept','connect','sysctlbyname',
                'mach_host_self','mach_port_deallocate','mach_task_self_','mach_timebase_info','host_page_size',
                'host_statistics','host_statistics64','processor_set_default','processor_set_statistics',
                'clock_gettime_nsec_np'})
            for mode in ('ok','wide','stats_error','vm_denied','expired_denied','deadline','late_name','late_stats'):
                with self.subTest(mode=mode):
                    subprocess.run([out, mode], check=True, timeout=5, env=ENV)


if __name__ == '__main__':
    unittest.main()
