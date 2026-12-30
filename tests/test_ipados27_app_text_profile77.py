# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v19. Isolated CoreText only, no probe entry point or network activity."""
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'tb321fu-app27'
BUILD = runpy.run_path(str(TOOL / 'build.py'))
parse = runpy.run_path(str(TOOL / 'protocol.py'))['parse_app']
V16 = dict(suite=True, phases=True, mtu=True, text_steps=True, orientation=True,
           early_repeat=True, power_state=True)
V19 = dict(V16, text_profile=True)


def line(data):
    return (json.dumps(data, separators=(',', ':')) + '\n').encode('ascii')


def sample():
    path = dict(path='unsatisfied', callbacks=1, cpu_mc=65000, en0='present',
                en0_up=True, en0_running=False, en0_ipv4=False, en0_ipv6=False,
                ipv4=False, ipv6=False, dns=False, uses_wifi=False)
    return dict(
        version=19, platform='ipados', t=45, status='ok', ok=True, **path, late=dict(path, t=55),
        js_ok=True, js_result=774368, rgba_checked=8192, rgba_errors=0, png_bytes=100,
        png_checked=8192, png_errors=0, jpeg_checked=512, jpeg_errors=0, jpeg_max_error=1,
        var_status='unavailable', var_total_mib=None, var_available_mib=None,
        media=dict(status='ok', errno=0, type=128, flags=1),
        mtu=dict(status='ok', errno=0, get=1500, current=1500, min=1500, max=1500),
        suite=dict(ok=True, sqlite=dict(status='ok', rows=2),
                   pdf=dict(status='ok', checked=8192, errors=0),
                   text=dict(status='ok', glyphs=6, missing=0, layout=True)),
        phases={name: dict(state='done', queue_us=2, call_us=1000) for name in ('sqlite', 'pdf', 'text')},
        text_steps=31, text_timing=[[10, 20], [20, None], [900, 200], [50, 20], [0, 0]],
        orientation=dict(status='ok', checked=1024, errors=0, mask=255, max_error=1),
        power_state=[[t, t*1000, 65000, 55000, 100, 1, 0, 50] for t in range(60, 85, 5)])


class TextProfile(unittest.TestCase):
    def reject(self, r):
        with self.assertRaises(ValueError):
            parse(line(r))

    def test_build_opt_in(self):
        # Stop before invoking the compiler or any other external command.
        class Selected(Exception):
            pass
        build = BUILD['build']
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, 'run', side_effect=Selected) as run:
            for legacy in (False, True):
                with self.assertRaises(Selected):
                    build(tmp, **(V16 if legacy else V19))
                args = run.call_args.args[0]
                self.assertEqual(args.count('-DTB_APP_TEXT_PROFILE=1'), int(not legacy))
                self.assertNotIn('-DTB_APP_TEXT_TIMING=1', args)
                self.assertNotIn('AudioToolbox', args)
            run.reset_mock()
            for delta in ([{k: False} for k in V16] +
                          [dict(text_profile=v) for v in (None, 0, 1, 'yes')] +
                          [{k: True} for k in ('image_pair', 'image_eager', 'pcm', 'rate',
                                               'text_timing', 'planar', 'resume')]):
                with self.subTest(delta=delta), self.assertRaises(ValueError):
                    build(tmp, **(V19 | delta))
            run.assert_not_called()

    def test_cli_passthrough(self):
        script = str(TOOL / 'build.py')
        options = ['--' + key.replace('_', '-') for key in V19]
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, 'run', side_effect=InterruptedError) as run:
            common = [script, '--host', '--output', str(Path(tmp) / 'mock')]
            with patch.object(sys, 'argv', common + options), self.assertRaises(InterruptedError):
                runpy.run_path(script, run_name='__main__')
            self.assertIn('-DTB_APP_TEXT_PROFILE=1', run.call_args.args[0])
            run.reset_mock()
            for flags in (['--text-profile'], options + ['--image-pair'], options + ['--pcm']):
                with patch.object(sys, 'argv', common + flags), patch.object(sys, 'stderr', io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        runpy.run_path(script, run_name='__main__')
                    self.assertEqual(error.exception.code, 2)
            run.assert_not_called()

    def test_version_selection(self):
        r = sample()
        self.assertEqual(parse(line(r).rjust(4096)), r)
        with self.assertRaises(ValueError):
            parse(line(r).rjust(4097))
        old = dict(r, version=16)
        del old['text_timing']
        self.assertEqual(parse(line(old)), old)
        self.reject(dict(old, version=19))
        for version in (11, 16, 17, 18):
            self.reject(dict(r, version=version))
        for key in ('pcm', 'rate', 'webp', 'heic'):
            self.reject(dict(r, **{key: None}))
        for key in ('power_state', 'orientation', 'text_steps'):
            x = sample()
            del x[key]
            self.reject(x)
        self.reject(dict(r, late=dict(r['late'], text_timing=r['text_timing'])))
        self.reject(dict(r, late=dict(r['late'], t=75)))
        self.reject(dict(r, late=None))
        fail = dict(r, ok=False, status='repeat', late=None, power_state=[None]*5)
        self.assertEqual(parse(line(fail)), fail)
        self.reject(dict(fail, power_state=r['power_state']))
        for value in (None, False, [True, 0], [10, False], [0, -1], [0, 1500001], [1000, 0]):
            self.reject(dict(r, text_timing=[value] + r['text_timing'][1:]))

    def test_call_timeout_only_publishes_prior_steps(self):
        for entered, finished in ((0,0), (1,0), (3,1), (7,3), (15,7), (17,1), (19,3), (23,7), (31,15)):
            r = sample()
            r.update(ok=False, status='suite', late=None, power_state=[None]*5, text_steps=entered,
                     text_timing=[[50, None] if finished & 1 << j else None for j in range(5)])
            r['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
            r['phases']['text'].update(state='call_timeout', call_us=1499998)
            r['orientation'].update(status='skipped', mask=0, checked=0, max_error=0)
            self.assertEqual(parse(line(r)), r)
            for j in range(5):
                bad = r['text_timing'].copy()
                bad[j] = None if bad[j] else [0, 0]
                self.reject(dict(r, text_timing=bad))
            self.reject(dict(r, orientation=sample()['orientation']))

    def test_no_text_started(self):
        for state, wait in (('queue_timeout', 1500000), ('not_started', None)):
            r = sample()
            r.update(ok=False, status='suite', late=None, power_state=[None]*5, text_steps=0,
                     text_timing=[None]*5)
            r['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
            r['phases']['text'].update(state=state, queue_us=wait, call_us=None)
            r['orientation'].update(status='skipped', mask=0, checked=0, max_error=0)
            self.assertEqual(parse(line(r)), r)
            self.reject(dict(r, text_timing=[[0, None]] + [None]*4))

    @unittest.skipUnless(sys.platform == 'darwin', 'Apple CoreText headers required')
    def test_worker_with_profile_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            exe = Path(tmp) / 'text'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-x', 'objective-c', '-fobjc-arc',
                            '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                            '-DTB_APP_TEXT_PROFILE=1', '-DTB_APP_TEXT_STEPS=1', '-DTB_APP_PHASES=1',
                            '-I', TOOL, '-', '-framework', 'Foundation', '-framework', 'CoreText',
                            '-framework', 'CoreGraphics', '-lsqlite3', '-o', exe], input=WORKER,
                           text=True, check=True, env=env, timeout=25)
            for args, mask in (([], 31), (['no-line'], 23)):
                part = subprocess.check_output([exe, *args], text=True, env=env, timeout=5)
                item = json.loads('{"start":0' + part + '}')
                self.assertEqual(item['text_steps'], mask)
                self.assertEqual([p is not None for p in item['text_timing']],
                                 [bool(mask & 1 << i) for i in range(5)])
                self.assertLessEqual(sum(p[0] for p in item['text_timing'] if p), item['call_us'])


# Follow only run_phase -> suite_text. Unrelated PDF helpers must never be called.
WORKER = r"""
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#include <assert.h>
enum { W = 64, H = 32, Bytes = W * H * 4 };
static unsigned check_pixels(const uint8_t *p) { (void)p; abort(); }
static const char *boolean(bool v) { (void)v; abort(); }
static bool stop_line;
static CTLineRef line_or_null(CFAttributedStringRef text) {
    return stop_line ? NULL : CTLineCreateWithAttributedString(text);
}
#define CTLineCreateWithAttributedString line_or_null
#include "AppSuite27.h"

int main(int argc, char **argv) {
    (void)argv;
    stop_line = argc > 1;
    @autoreleasepool {
        struct AppSuite suite = {0};
        struct AppPhase phase = {0};
        dispatch_group_t tasks = dispatch_group_create();
        uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 1500ull * NSEC_PER_MSEC;
        assert(run_phase(&suite, &phase, suite_text, end, tasks));
        assert(phase.state == PhaseDone);
        char data[256] = "";
        assert(append_text_timing(data, sizeof data, &suite.text_timing));
        printf(",\"text_steps\":%u,\"call_us\":%u%s\n", atomic_load(&suite.text_steps), phase.called, data);
    }
    return 0;
}
"""


if __name__ == '__main__':
    unittest.main()
