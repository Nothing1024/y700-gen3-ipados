# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v13 fixed-array conversion, synthetic failures and unsigned SDK link. No app launch."""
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
V12 = runpy.run_path(str(TESTS / 'test_ipados27_app_planar43.py'))
BUILD, TOOL, parse, wire = (V12[k] for k in ('BUILD', 'TOOL', 'parse', 'wire'))
OPTIONS = V12['OPTIONS'] | dict(resume=True)
ZERO = dict(code=0, passes=0, checked=0, errors=0, partial=0)
GOOD = ZERO | dict(status='ok', passes=2, checked=882)


class Options(unittest.TestCase):
    def test_requires_planar(self):
        build = BUILD['build']
        with tempfile.TemporaryDirectory() as td:
            for name in OPTIONS.keys() - {'resume'}:
                with self.subTest(name=name), self.assertRaises(ValueError), \
                        patch('subprocess.run', side_effect=AssertionError):
                    build(td, **(OPTIONS | {name: False}))
            runner = Mock()
            with patch.dict(build.__globals__, build_executable=runner):
                target = build(td, **OPTIONS)
                runner.assert_called_once_with(target, **OPTIONS)
            argv = ['build', '--output', td, '--resume']
            with self.assertRaises(SystemExit) as exc, patch.object(sys, 'argv', argv), \
                    patch('subprocess.run', side_effect=AssertionError), patch.object(sys, 'stderr', io.StringIO()):
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
            self.assertEqual(exc.exception.code, 2)
            argv.extend('--' + key.replace('_', '-') for key in V12['OPTIONS'])
            with self.assertRaises(InterruptedError), patch.object(sys, 'argv', argv), \
                    patch('subprocess.run', side_effect=InterruptedError) as call:
                runpy.run_path(str(TOOL / 'build.py'), run_name='__main__')
            args = call.call_args.args[0]
            self.assertEqual(args.count('AudioToolbox'), 1)
            self.assertIn('-DTB_APP_RESUME=1', args)


@unittest.skipUnless(sys.platform == 'darwin', 'requires local Apple SDKs')
class Resume(unittest.TestCase):
    def setUp(self):
        self.host = V12['V10']['RateMath']('runTest')
        self.host.setUp()
        self.addCleanup(self.host.doCleanups)

    def worker(self):
        exe = self.host.root / 'worker'
        self.host.invoke('xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror', '-O1',
                         '-fno-autolink', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                         '-I', TOOL, '-fobjc-arc', '-framework', 'Foundation', *BUILD['TEXT_TIMING_FLAGS'],
                         *BUILD['PLANAR_FLAGS'], *BUILD['RESUME_FLAGS'], '-x', 'objective-c', '-',
                         '-framework', 'AudioToolbox', '-o', exe, input=V12['V10']['worker']().encode())
        self.host.check_imports(exe, V12['AUDIO'] | V12['PLANAR'])
        self.assertFalse(any(n.startswith('_nw_') for n in self.host.invoke('xcrun', 'nm', '-uj', exe, text=True).split()))
        return exe

    def report(self, exe, key='ok', status='ok'):
        p = subprocess.run([exe, '--timed-probe'], env=self.host.env | dict(RATE_CASE=key),
                           cwd=self.host.root, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, int(status != 'ok'), p.stderr)
        row = parse(p.stdout)
        self.assertEqual((row['version'], row['ok'], row['status']), (13, status == 'ok', status))
        self.assertNotIn('resume', row['late'] or {})
        return row

    def test_worker_ownership(self):
        exe = self.worker()
        for key, status, state in [
                ('ok', 'ok', 'ok'), ('late_start', 'ok', 'ok'), ('resume_error', 'resume', 'create'),
                ('hold_resume', 'resume', 'budget'), ('hold_planar', 'planar', 'skipped'),
                ('planar_error', 'planar', 'skipped'), ('rate_error', 'rate', 'skipped'),
                ('pcm_error', 'pcm', 'skipped'), ('snapshot', 'snapshot', 'skipped'),
                ('thermal', 'thermal', 'skipped'), ('hold_pcm', 'pcm', 'skipped'),
                ('hold_rate', 'rate', 'skipped'), ('mtu_error', 'mtu', 'skipped'), ('js_error', 'js', 'skipped')]:
            with self.subTest(key=key):
                r = self.report(exe, key, status)
                if state == 'ok':
                    self.assertEqual(r['resume'], GOOD | dict(partial=r['resume']['partial']))
                else:
                    self.assertEqual(r['resume'], ZERO | dict(status=state, code=-54 if state == 'create' else 0))
                if state != 'skipped':
                    self.assertEqual(r['planar'], V12['GOOD'])
                    self.assertEqual(r['rate'], V12['V10']['GOOD'])
                if key == 'rate_error':
                    self.assertEqual(r['rate'], V12['V10']['EMPTY'] | dict(status='create', code=-52))
                if key == 'hold_resume':
                    self.assertIsNone(r['late'])
                if key == 'resume_error':
                    self.assertIsNotNone(r['late'])

    def test_resume_and_faults(self):
        row = self.report(self.worker())
        exe = self.host.host((TESTS / 'ipados27_app_resume_faults45.c').read_text(), False)

        def check(mode, at, state, **fields):
            with self.subTest(mode=mode, at=at):
                value = json.loads(self.host.invoke(exe, mode, str(at)))['resume']
                ok = state == 'ok'
                if mode == 'real':
                    fields['partial'] = value['partial']
                expect = GOOD if ok else ZERO | dict(status=state, passes=0 if state == 'budget' else at)
                self.assertEqual(value, expect | fields)
                record = row | dict(resume=value, ok=ok, status='ok' if ok else 'resume')
                self.assertEqual(parse(wire(record)), record)
                for k in ('checked', 'errors'):
                    with self.assertRaises(ValueError):
                        parse(wire(record | dict(resume=value | {k: value[k] + (1 if k == 'checked' else 883)})))

        check('real', 1, 'ok')
        check('expired', 0, 'budget')
        for key, frames in [('empty', 0), ('single', 2), ('full', 166), ('mixed', 110)]:
            check(key, 1, 'ok', partial=frames)
        for at in range(2):
            for mode, state, code in [('create', 'create', -51), ('null', 'create', 0),
                                      ('convert', 'convert', -52), ('dispose', 'dispose', -54)]:
                check(mode, at, state, code=code)
            for state, modes in [('gap', ['unsolicited']), ('short', ['short', 'no_eof']),
                                 ('extra', ['extra']), ('input', ['input']),
                                 ('guard', ['guard', 'combined', 'before', 'source_guard']),
                                 ('layout', ['size', 'pointer', 'buffers', 'channels', 'count']),
                                 ('budget', ['late_create', 'late_supply', 'late_fill', 'late_dispose'])]:
                for mode in modes:
                    check(mode, at, state)
            check('swap', at, 'channel', checked=882, errors=882)
            check('nan', at, 'channel', checked=882, errors=1)
            check('ramp', at, 'ramp', checked=626, errors=1)
        for mode in ('again', 'swallow', 'first_data'):
            check(mode, 1, 'gap')
        check('drop', 1, 'short')
        check('lost_tail', 1, 'short')
        check('system_error', 1, 'convert', code=-55)
        check('duplicate', 1, 'continuity', checked=882, errors=1)
        check('edge', 1, 'continuity', checked=882, errors=1)

    def test_exact_wire(self):
        row = self.report(self.worker())
        prior = {k: v for k, v in row.items() if k != 'resume'}
        self.assertEqual(parse(wire(prior | dict(version=12)))['version'], 12)
        for obj in [prior, row | dict(version=12), row | dict(resume=None),
                    row | dict(late=row['late'] | dict(resume=GOOD)),
                    row | dict(status='resume', ok=False), row | dict(resume=ZERO | dict(status='budget'))]:
            with self.assertRaises(ValueError):
                parse(wire(obj))
        for k in GOOD:
            for bad in [GOOD | {k: False}, {name: v for name, v in GOOD.items() if name != k}]:
                with self.assertRaises(ValueError):
                    parse(wire(row | dict(resume=bad)))
        for partial in range(167):
            parse(wire(row | dict(resume=GOOD | dict(partial=partial))))
        for bad in [GOOD | dict(partial=167), GOOD | dict(partial=-1), GOOD | dict(extra=1)]:
            with self.assertRaises(ValueError):
                parse(wire(row | dict(resume=bad)))
        for bad in [dict(status='skipped'), dict(status='x'), dict(status='budget', passes=1),
                    dict(status='convert', code=0x67617021), dict(status='convert'), dict(status='dispose'),
                    dict(status='create', code=2**31), dict(status='dispose', code=-(2**31)-1),
                    dict(status='gap', code=1), dict(status='gap', passes=-1),
                    dict(status='short', partial=1), dict(status='extra', passes=2),
                    dict(status='continuity', checked=882, errors=1), dict(status='channel', checked=882),
                    dict(status='ramp', checked=626, errors=627), dict(status='guard', extra=1)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(wire(row | dict(status='resume', ok=False, resume=ZERO | bad)))

    def test_unsigned_links_only(self):
        previous = None
        for version in (12, 13):
            groups = ['LIBS', 'SUITE_FLAGS', 'PHASE_FLAGS', 'MTU_FLAGS', 'TEXT_FLAGS', 'PCM_FLAGS',
                      'RATE_FLAGS', 'TEXT_TIMING_FLAGS', 'PLANAR_FLAGS']
            if version == 13:
                groups.append('RESUME_FLAGS')
            exe = self.host.root / str(version)
            self.host.invoke('xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                             '-Wl,-no_adhoc_codesign', '-O2', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                             TOOL / 'TbApp27.m', *(flag for name in groups for flag in BUILD[name]), '-o', exe)
            self.assertNotIn(b'LC_CODE_SIGNATURE', self.host.invoke('xcrun', 'otool', '-l', exe))
            self.host.check_imports(exe, V12['AUDIO'] | V12['PLANAR'], False)
            deps = self.host.invoke('xcrun', 'otool', '-L', exe).splitlines()[1:]
            if previous is not None:
                self.assertEqual(deps, previous)
            previous = deps


if __name__ == '__main__':
    unittest.main()
