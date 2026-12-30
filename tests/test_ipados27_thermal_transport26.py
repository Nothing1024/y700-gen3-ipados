# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline THR1 transfer, compile-time gating and unchanged IDL1 imports."""
from pathlib import Path
import runpy
import struct
import zlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

IDL = runpy.run_path(str(Path(__file__).with_name('test_ipados27_idle_detail_wire26.py')))
TOOL, ENV, build, imports = (IDL[k] for k in ('TOOL', 'ENV', 'build', 'imports'))
FLAGS = [*IDL['FLAGS'], '-DTB_THERMAL_RUNS=1']
OPTIONS = IDL['OPTIONS'] | dict(idle_detail=True)


class ThermalOptions(unittest.TestCase):
    def test_full_chain_and_boolean(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('subprocess.run') as invoke:
            for change in (*({k:False} for k in OPTIONS), *(dict(thermal_runs=x) for x in (1,0,'yes',None))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    build(tmp, **(OPTIONS | dict(thermal_runs=True) | change))
            invoke.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, TOOL/'build.py', '--output', tmp, '--thermal-runs']
            proc = subprocess.run(cli, env=ENV, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn('--thermal-runs requires --idle-detail', proc.stderr)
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
            for more in ({}, dict(thermal_runs=False), dict(thermal_runs=True)):
                with self.assertRaises(InterruptedError):
                    build(tmp, **OPTIONS, **more)
            args = ['build.py', '--output', tmp, *('--'+k.replace('_','-') for k in OPTIONS), '--thermal-runs']
            with mock.patch.object(sys, 'argv', args), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL/'build.py'), run_name='__main__')
        self.assertEqual(flags, [IDL['FLAGS'], IDL['FLAGS'], FLAGS, FLAGS])


def checked(body):
    return bytes(body) + struct.pack('<I', zlib.crc32(body))


def sample(n):
    # Generation n includes n hot CPU publications and n cool GPU publications.
    # Bind TMP1 and THR1 to the same CRC, time and AUX5 generation.
    clock = struct.pack('<II', n*5, n*5000)
    primary = bytearray(b'TBG2SUM4' + clock + bytes(236))
    struct.pack_into('<II', primary, 16, 65, (5000 << 16) | n)
    struct.pack_into('<III', primary, 136, 3, 96000, 50000)
    primary = checked(primary)
    anchor = primary[-4:]
    aux = bytearray(b'TBG2AUX5' + clock + bytes(232) + anchor)
    struct.pack_into('<II', aux, 192, 2, n)
    radio = b'TBG2RAD1' + clock + struct.pack('<II', 1, 901234567) + bytes(224) + anchor
    peak = checked(b'TBG2TMP1' + clock + struct.pack('<I8i', n, 96000, *([50000]*7)) + anchor)
    run = checked(b'TBG2THR1' + clock + struct.pack('<11I', n, n, n, 1, n, n, n, 0, 0, 0, 0) + anchor)
    return primary + checked(aux) + checked(radio), peak, run


def archives(n, *, broken=False):
    rows = [sample(i) for i in range(1, n+1)]
    peaks = b''.join(row[1] for row in rows).ljust(1080, b'\0')
    runs = b''.join(row[2] for row in rows).ljust(1224, b'\0')
    if broken:
        # Keep a bad checksum and an independently checksummed bad generation
        # visible for host-side validation. The transport never repairs them.
        runs = runs[:67] + bytes([runs[67]^1]) + checked(runs[68:84] + struct.pack('<I', 3) + runs[88:132]) + runs[136:]
    return peaks, runs


def expected_transfers():
    return b''.join(sample(n)[0] + b''.join(archives(n, broken=bad))
                    for n, bad in ((8, True), (8, False), (18, False)))


def harness():
    # The existing fixture replaces clocks, all OIDs and every socket operation.
    # Also test a short legacy archive and verify no residual bytes are sent.
    source = IDL['harness']()
    peak, run = archives(18)
    broken = archives(8, broken=True)[1][:136]
    tables = '#include <stdio.h>\n' + ''.join(
        'static const uint8_t ' + name + '[] = {' + ','.join(map(str, data)) + '};\n'
        for name, data in (('peaks', peak), ('runs', run), ('badRuns', broken)))
    for old, new in (
        ('bytes[10168], archive[9144]', 'bytes[11392], archive[10368]'),
        ('static struct snapshot current;', tables + 'static struct snapshot current;'),
        ('row[2] = (group() + 1) * 5;', 'row[2] = (group() ? group()*2 : 1) * 5;'),
        ('row[5] = group() + 1;', '''
            unsigned k = row[2] / 5;
            if (!i) {
                row[4] = 65; row[5] = (5000u << 16) | k;
                row[34] = 3; row[35] = 96000; row[36] = 50000;
            } else if (i == 1) { row[48] = 2; row[49] = k; }
            else { row[4] = 1; row[5] = 901234567; }'''),
        ('memcpy(p, archive, *size);', '''
            unsigned k = current.words[0][2] / 5;
            assert(k <= 18);
            memset(archive + 6912, 0, 1080);
            memset(archive + 9144, 0, 1224);
            memcpy(archive + 6912, peaks, k*60);
            memcpy(archive + 9144, runs, k*68);
            if (tick == 7) memcpy(archive + 9144, badRuns, sizeof badRuns);
            memcpy(p, archive, *size);'''),
        ('*size = 7992;', '*size = 9144;'),
        ('assert(!memcmp(bytes + 9016, archive + 7992, 1152));',
         '''assert(!memcmp(bytes + 9016, archive + 7992, 1152));
            assert(!memcmp(bytes + 10168, archive + 9144, 1224));
            if (!strcmp(scenario,"ok") && (tick==7 || tick==8 || tick==17)) {
                assert(fwrite(bytes, 1, 768, stdout) == 768);
                assert(fwrite(bytes+7936, 1, 1080, stdout) == 1080);
                assert(fwrite(bytes+10168, 1, 1224, stdout) == 1224);
            }'''),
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
            for flags in (IDL['FLAGS'], FLAGS):
                obj = Path(tmp)/'reader.o'
                subprocess.run([*cmd,*flags,'-c','-o',obj], env=ENV, check=True)
                names.append(imports(obj))
                self.assertEqual(obj.read_bytes().count(b'kern.tb321fu.loadhistory27\0'), 1)
            self.assertEqual(*names)
            bad = subprocess.run([*cmd,*FLAGS[:-2],FLAGS[-1],'-fsyntax-only'], env=ENV, text=True, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('requires IDL1', bad.stderr)

    def test_11392_bytes_one_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'mock'
            args = ['xcrun','clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-I',TOOL,
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',*FLAGS,
                    '-DFRAME=11392','-DSIMULATE_REV3=0','-x','c','-','-o',out]
            subprocess.run(args, env=ENV, input=harness().encode(), check=True)
            self.assertFalse(imports(out) & {'bind','socket','send','accept','connect','sysctlbyname',
                'mach_host_self','mach_port_deallocate','mach_task_self_','mach_timebase_info','host_page_size',
                'host_statistics','host_statistics64','processor_set_default','processor_set_statistics',
                'clock_gettime_nsec_np'})
            for mode in ('ok','wide','stats_error','vm_denied','expired_denied','deadline','late_name','late_stats'):
                with self.subTest(mode=mode):
                    data = subprocess.check_output([out,mode], timeout=5, env=ENV)
                    if mode == 'ok':
                        self.assertEqual(data, expected_transfers())


if __name__ == '__main__':
    unittest.main()
