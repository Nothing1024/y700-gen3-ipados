# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline TMP1 transfer, compile-time gating and unchanged GOV1 imports."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

GOV = runpy.run_path(str(Path(__file__).with_name('test_ipados27_governor_wire26.py')))
TOOL, ENV, build, imports = (GOV[k] for k in ('TOOL', 'ENV', 'build', 'imports'))
FLAGS = [*GOV['FLAGS'], '-DTB_THERMAL_PEAKS=1']
OPTIONS = dict.fromkeys(GOV['MODES'], True)


class ThermalOptions(unittest.TestCase):
    def test_full_chain_and_boolean(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as invoke:
            for change in (*({k:False} for k in OPTIONS), *(dict(thermal_peaks=x) for x in (1,0,'yes',None))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    build(tmp, **(OPTIONS | dict(thermal_peaks=True) | change))
            invoke.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, TOOL/'build.py', '--output', tmp, '--thermal-peaks']
            proc = subprocess.run(cli, env=ENV, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('--thermal-peaks requires --governor-stats', proc.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_macro_is_opt_in(self):
        flags = []
        def compile_only(args, **kw):
            if args[:2] == ('xcrun', 'clang'):
                flags.append([a for a in args if str(a).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args[:2], ('xcrun','--sdk'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with mock.patch('subprocess.run', side_effect=compile_only), tempfile.TemporaryDirectory() as tmp:
            for more in ({}, dict(thermal_peaks=False), dict(thermal_peaks=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **OPTIONS, **more)
            args = ['build.py', '--output', tmp, *('--'+k.replace('_','-') for k in OPTIONS), '--thermal-peaks']
            with mock.patch.object(sys, 'argv', args), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL/'build.py'), run_name='__main__')
        self.assertEqual(flags, [GOV['FLAGS'], GOV['FLAGS'], FLAGS, FLAGS])


def harness():
    # All sockets, clocks, scheduler queries and OIDs are intercepted by the
    # GOV1 fixture. It also asserts one archive query per reply and no stale data.
    source = GOV['harness']()
    for old, new in (
        ('bytes[7936], archive[6912]', 'bytes[9016], archive[7992]'),
        (': (i - 5760) / 64;', ': i < 6912 ? (i - 5760) / 64 : (i - 6912) / 60;'),
        ('i < 5760 ? 100 : 180', 'i < 5760 ? 100 : i < 6912 ? 180 : 210'),
        ('*size = CpuBytes + SystemBytes;', '*size = 6912;'),
        ('assert(!memcmp(bytes + 6784, archive + CpuBytes + SystemBytes, 1152));',
         '''assert(!memcmp(bytes + 6784, archive + CpuBytes + SystemBytes, 1152));
            assert(!memcmp(bytes + 7936, archive + 6912, 1080));'''),
    ):
        assert source.count(old) == 1
        source = source.replace(old, new)
    return source


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple public SDKs')
class ThermalWire(unittest.TestCase):
    def test_arm64e_imports_and_dependency(self):
        sdk = subprocess.check_output(['xcrun','--sdk','iphoneos','--show-sdk-path'], env=ENV, text=True).strip()
        cmd = ['xcrun','clang','-target','arm64e-apple-ios27.0','-isysroot',sdk,'-std=c11',
               '-Os','-Wall','-Wextra','-Werror',TOOL/'telemetry.c']
        with tempfile.TemporaryDirectory() as tmp:
            names = []
            for flags in (GOV['FLAGS'], FLAGS):
                obj = Path(tmp)/'reader.o'
                subprocess.run([*cmd,*flags,'-c','-o',obj], env=ENV, check=True)
                names.append(imports(obj))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*names)
            bad = subprocess.run([*cmd,*FLAGS[:-2],FLAGS[-1],'-fsyntax-only'], env=ENV, text=True, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('requires GOV1', bad.stderr)

    def test_9016_bytes_one_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'mock'
            args = ['xcrun','clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-I',TOOL,
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',*FLAGS,
                    '-DFRAME=9016','-DSIMULATE_REV3=0','-x','c','-','-o',out]
            subprocess.run(args, env=ENV, input=harness().encode(), check=True)
            self.assertFalse(imports(out) & {'bind','socket','send','accept','connect','sysctlbyname',
                'mach_host_self','mach_port_deallocate','mach_task_self_','mach_timebase_info','host_page_size',
                'host_statistics','host_statistics64','processor_set_default','processor_set_statistics',
                'clock_gettime_nsec_np'})
            for mode in ('ok','wide','stats_error','vm_denied','expired_denied','deadline','late_name','late_stats'):
                with self.subTest(mode=mode):
                    subprocess.run([out,mode], check=True, timeout=5, env=ENV)


if __name__ == '__main__':
    unittest.main()
