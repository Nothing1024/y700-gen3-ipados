# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App27 v12. Run memory-only host controls and link, never launch, the iOS target."""
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
V10 = runpy.run_path(str(TESTS / 'test_ipados27_app_rate_numeric26.py'))
BUILD, TOOL, parse = V10['BUILD'], V10['TOOL'], V10['PARSE']
OPTIONS = dict(V10['OPTS'], text_timing=True, planar=True)
AUDIO = V10['RATE'] | V10['V9']
PLANAR = {'_AudioConverterConvertComplexBuffer', '_AudioConverterNewWithOptions', '_AudioConverterDispose'}
ZERO = dict(code=0, passes=0, blocks=0, checked=0, errors=0)
GOOD = ZERO | dict(status='ok', passes=2, blocks=12, checked=256)
ENDS = (0, 1, 18, 21, 52, 57, 64)


def wire(row):
    return json.dumps(row, separators=(',', ':')).encode('ascii') + b'\n'


class Options(unittest.TestCase):
    def test_explicit_opt_in(self):
        build = BUILD['build']
        with tempfile.TemporaryDirectory() as td:
            for name in OPTIONS.keys() - {'planar'}:
                with self.subTest(name=name), self.assertRaises(ValueError), \
                        patch('subprocess.run', side_effect=AssertionError):
                    build(td, **(OPTIONS | {name: False}))
            for enabled in [False, True]:
                runner = Mock()
                with patch.dict(build.__globals__, build_executable=runner):
                    target = build(td, **(OPTIONS | dict(planar=enabled)))
                runner.assert_called_once_with(target, **{k: v for k, v in OPTIONS.items() if enabled or k != 'planar'})
            argv = ['build', '--output', td, '--planar']
            with self.assertRaises(SystemExit) as err, patch.object(sys, 'argv', argv), \
                    patch('subprocess.run', side_effect=AssertionError), patch.object(sys, 'stderr', io.StringIO()):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
            self.assertEqual(err.exception.code, 2)
            argv.extend('--' + k.replace('_', '-') for k in OPTIONS if k != 'planar')
            with self.assertRaises(InterruptedError), patch.object(sys, 'argv', argv), \
                    patch('subprocess.run', side_effect=InterruptedError) as call:
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
            args = call.call_args.args[0]
            self.assertEqual(args.count('AudioToolbox'), 1)
            self.assertIn('-DTB_APP_PLANAR=1', args)


@unittest.skipUnless(sys.platform == 'darwin', 'requires local Apple SDKs')
class Planar(unittest.TestCase):
    def setUp(self):
        self.host = V10['RateMath']('runTest')
        self.host.setUp()
        self.addCleanup(self.host.doCleanups)

    def compile_host(self, objc):
        exe = self.host.root / ('worker' if objc else 'faults')
        source = V10['worker']() if objc else (TESTS / 'ipados27_app_planar_faults43.c').read_text()
        extra = ['-fobjc-arc', '-framework', 'Foundation', *BUILD['TEXT_TIMING_FLAGS'],
                 *BUILD['PLANAR_FLAGS']] if objc else []
        self.host.invoke('xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror', '-O1',
                         '-fno-autolink', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                         '-I', TOOL, *extra, '-x', 'objective-c' if objc else 'c', '-',
                         '-framework', 'AudioToolbox', '-o', exe, input=source.encode())
        self.host.check_imports(exe, AUDIO | PLANAR if objc else PLANAR)
        self.assertFalse(any(n.startswith('_nw_') for n in self.host.invoke('xcrun', 'nm', '-uj', exe, text=True).split()))
        return exe

    def run_worker(self, exe, key='ok', status='ok'):
        p = subprocess.run([exe, '--timed-probe'], env=self.host.env | dict(RATE_CASE=key),
                           cwd=self.host.root, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, int(status != 'ok'), p.stderr)
        row = parse(p.stdout)
        self.assertEqual((row['version'], row['ok'], row['status']), (12, status == 'ok', status))
        self.assertNotIn('planar', row['late'] or {})
        return row

    def test_shared_deadline_and_worker_ownership(self):
        exe = self.compile_host(True)
        for key, status, field in [
                ('ok', 'ok', 'ok'), ('late_start', 'ok', 'ok'), ('planar_error', 'planar', 'create'),
                ('pcm_error', 'pcm', 'skipped'), ('rate_error', 'rate', 'skipped'),
                ('snapshot', 'snapshot', 'skipped'), ('thermal', 'thermal', 'skipped'),
                ('hold_pcm', 'pcm', 'skipped'), ('hold_rate', 'rate', 'skipped'),
                ('hold_planar', 'planar', 'budget'), ('mtu_error', 'mtu', 'skipped'),
                ('js_error', 'js', 'skipped')]:
            with self.subTest(key=key):
                r = self.run_worker(exe, key, status)
                expected = GOOD if field == 'ok' else ZERO | dict(status=field, code=-53 if field == 'create' else 0)
                self.assertEqual(r['planar'], expected)
                self.assertEqual(r['rate']['status'] == 'ok', field != 'skipped')
                if key == 'hold_planar':
                    self.assertEqual(r['rate'], V10['GOOD'])
                    self.assertIsNone(r['late'])
                if key == 'planar_error':
                    self.assertIsNotNone(r['late'])

    def test_real_blocks_and_faults(self):
        exe = self.compile_host(False)
        base = self.run_worker(self.compile_host(True))

        def check(mode, at, result):
            with self.subTest(mode=mode, at=at):
                value = json.loads(self.host.invoke(exe, mode, str(at)))['planar']
                self.assertEqual(value, ZERO | result)
                ok = result['status'] == 'ok'
                report = base | dict(ok=ok, status='ok' if ok else 'planar', planar=value)
                self.assertEqual(parse(wire(report)), report)
                for field in ('checked', 'errors'):
                    bad = value | {field: value[field] + (1 if field == 'checked' else 63)}
                    with self.assertRaises(ValueError):
                        parse(wire(report | dict(planar=bad)))

        check('ok', 0, GOOD)
        check('expired', 0, dict(status='budget'))
        for p in range(2):
            start = dict(passes=p, blocks=6*p, checked=128*p)
            check('create', p, start | dict(status='create', code=-51))
            check('null', p, start | dict(status='create'))
            check('dispose', p, dict(status='dispose', code=-53, passes=p, blocks=6*(p+1), checked=128*(p+1)))
            for mode in ('late_create', 'late_dispose'):
                check(mode, p, dict(status='budget'))
            for i in range(6):
                at = p*6 + i
                hit = dict(status='mismatch', passes=p, blocks=at, checked=128*p + 2*ENDS[i+1])
                check('swap', at, hit | dict(errors=2*(ENDS[i+1] - ENDS[i])))
                check('repeat' if i else 'value', at, hit | dict(errors=1))
            at = 6*p + 3  # largest block
            check('late_convert', at, dict(status='budget'))
            for state, modes in [('guard', ('before', 'after', 'right_guard')),
                                 ('layout', ('bytes', 'channels', 'right_size', 'null_data', 'buffers')),
                                 ('convert', ('convert',)), ('input', ('input',))]:
                for mode in modes:
                    check(mode, at, dict(status=state, code=-52 if state == 'convert' else 0,
                                        passes=p, blocks=at, checked=128*p + 2*ENDS[3]))

    def test_exact_wire(self):
        row = self.run_worker(self.compile_host(True))
        older = {k: v for k, v in row.items() if k != 'planar'}
        self.assertEqual(parse(wire(older | dict(version=11)))['version'], 11)
        for invalid in [older, row | dict(version=11), row | dict(planar=None),
                        row | dict(late=row['late'] | dict(planar=GOOD)),
                        row | dict(status='planar', ok=False), row | dict(planar=ZERO | dict(status='budget'))]:
            with self.assertRaises(ValueError):
                parse(wire(invalid))
        for field in GOOD:
            for item in [GOOD | {field: False}, {k: v for k, v in GOOD.items() if k != field}]:
                with self.assertRaises(ValueError):
                    parse(wire(row | dict(planar=item)))
        for fields in [dict(status='skipped'), dict(status='other'), dict(status='budget', blocks=1),
                       dict(status='create', blocks=1), dict(status='dispose', code=1),
                       dict(status='dispose', blocks=6, checked=128), dict(status='convert'),
                       dict(status='create', code=2**31), dict(status='create', code=-(2**31)-1),
                       dict(status='guard', code=1), dict(status='input', passes=-1),
                       dict(status='layout', passes=2, blocks=12, checked=256), dict(status='layout', extra=1),
                       dict(status='mismatch', checked=2), dict(status='mismatch', checked=2, errors=3)]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                parse(wire(row | dict(ok=False, status='planar', planar=ZERO | fields)))

    def test_unsigned_links_only(self):
        deps = None
        for version in (11, 12):
            groups = ['LIBS', 'SUITE_FLAGS', 'PHASE_FLAGS', 'MTU_FLAGS', 'TEXT_FLAGS', 'PCM_FLAGS',
                      'RATE_FLAGS', 'TEXT_TIMING_FLAGS']
            if version == 12:
                groups.append('PLANAR_FLAGS')
            exe = self.host.root / str(version)
            self.host.invoke('xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                             '-Wl,-no_adhoc_codesign', '-O2', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                             TOOL / 'TbApp27.m', *(flag for name in groups for flag in BUILD[name]), '-o', exe)
            self.assertNotIn(b'LC_CODE_SIGNATURE', self.host.invoke('xcrun', 'otool', '-l', exe))
            self.host.check_imports(exe, AUDIO if version == 11 else AUDIO | PLANAR, False)
            actual = self.host.invoke('xcrun', 'otool', '-L', exe).splitlines()[1:]
            if deps is not None:
                self.assertEqual(actual, deps)
            deps = actual


if __name__ == '__main__':
    unittest.main()
