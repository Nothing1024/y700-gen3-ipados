# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v8. No device, filesystem probes, network requests or live sensors."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


V7 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_mtu26.py')))
TOOL, ENV, BUILD, parse, line = (V7[k] for k in ('TOOL', 'ENV', 'BUILD', 'parse', 'line'))
sample = V7['V5']['OLD']['sample']
FLAGS = sum((BUILD[k] for k in ('LIBS', 'SUITE_FLAGS', 'PHASE_FLAGS', 'MTU_FLAGS', 'TEXT_FLAGS')), [])


def record(**changes):
    return V7['record'](version=8, text_steps=31) | changes


class TextProtocol(unittest.TestCase):
    def test_selection_wire_and_start(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                BUILD['build'](folder, suite=True, phases=True, text_steps=True)
            fn = BUILD['build']
            mock = Mock()
            with patch.dict(fn.__globals__, build_executable=mock):
                out = fn(folder, suite=True, phases=True, mtu=True, text_steps=True)
                mock.assert_called_once_with(out, suite=True, phases=True, mtu=True, text_steps=True)
        self.assertEqual(parse(line(V7['record'](t=35)))['version'], 7)
        for t in (45, 50, 55, 75, 80, 85):
            self.assertTrue(parse(line(record(t=t)).rjust(4096))['ok'])
        for bad in (line(record(version=7)), line(V7['record'](version=8)), line(record(t=35)),
                    line(record(t=40)), line(record()).rjust(4097),
                    line(record()).replace(b'"text_steps":', b'"text_steps":31,"text_steps":')):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_exact_masks_and_outcomes(self):
        for state, permitted in (('done', (31,)), ('call_timeout', (0, 1, 3, 7, 15, 17, 19, 23, 31)),
                                 ('queue_timeout', (0,)), ('not_started', (0,))):
            obj = record()
            if state != 'done':
                obj.update(ok=False, status='suite')
                obj['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
                obj['phases']['text'] = dict(state=state, queue_us=None if state=='not_started' else 10,
                                             call_us=100 if state=='call_timeout' else None)
            for mask in (*range(-1, 34), True, 31.0, None, {}, '31'):
                data = line(obj | dict(text_steps=mask))
                if type(mask) is int and mask in permitted:
                    self.assertEqual(parse(data)['text_steps'], mask)
                else:
                    with self.assertRaises(ValueError):
                        parse(data)
        for stage, allowed in (('font', (17,)), ('line', (19, 23)), ('runs', (31,))):
            obj = record(ok=False, status='suite')
            obj['suite'].update(ok=False, text=dict(status=stage, glyphs=0, missing=0, layout=False))
            for mask in (1, 3, 7, 15, 17, 19, 23, 31):
                if mask in allowed:
                    self.assertEqual(parse(line(obj | dict(text_steps=mask)))['text_steps'], mask)
                else:
                    with self.assertRaises(ValueError):
                        parse(line(obj | dict(text_steps=mask)))


GATE = r"""
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "../tb321fu-gpu27/Thermal27.h"
struct Observation { unsigned t, cpu; };
static int next(void *buf) { return fread(buf,768,1,stdin)==1 ? 0 : -1; }
#define sysctlbyname(key,data,len,a,b) next(data)
#define usleep(delay) ((void)0)
"""
GATE_MAIN = r"""
int main(int argc, char **argv) {
    (void)argv;
    struct Observation sample = {0};
    const char *status = qualify(&sample, argc > 1, UINT64_MAX);
    printf("%s %u\n",status ? status : "ok",sample.t);
    return 0;
}
"""


HARNESS = r"""
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#include <assert.h>
static dispatch_semaphore_t gate;
static int hold;
static void pause_step(int bit) {
    if (hold == bit) {
        assert(!dispatch_semaphore_wait(gate, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)));
    }
}
static CTFontRef mock_font(CTFontUIFontType type, CGFloat size, CFStringRef language) {
    pause_step(1);
    return hold==17 ? NULL : CTFontCreateUIFontForLanguage(type, size, language);
}
static CTLineRef line_from(CFAttributedStringRef string) {
    pause_step(4);
    return hold==23 ? NULL : CTLineCreateWithAttributedString(string);
}
static void release_object(CFTypeRef object) {
    if (CFGetTypeID(object)==CTLineGetTypeID()) pause_step(16);
    CFRelease(object);
}
static void read_glyphs(CTRunRef run, CFRange range, CGGlyph *out) {
    if (hold == 8) {
        static bool once;
        if (!once) { once = true; pause_step(8); }
    }
    CTRunGetGlyphs(run, range, out);
}
#define CTFontCreateUIFontForLanguage mock_font
#define CTLineCreateWithAttributedString line_from
#define CTRunGetGlyphs read_glyphs
#define CFRelease release_object
#define main unused_app
#include "TbApp27.m"
#undef main
static void output(char *buffer, size_t size, const struct AppSuite *s, struct AppPhase p[3]) {
    assert(suite_fields(buffer, size, s) && append_phases(buffer, size, p));
    size_t used = strlen(buffer);
    int n = snprintf(buffer+used, size-used, ",\"text_steps\":%u", atomic_load(&s->text_steps));
    assert(n>0 && (size_t)n<size-used);
}
int main(int argc, char **argv) {
    assert(argc == 2);
    hold = atoi(argv[1]);
    @autoreleasepool {
        dispatch_group_t workers = dispatch_group_create();
        gate = dispatch_semaphore_create(0);
        struct AppPhase p[3] = {0};
        uint64_t cap = hold==4 || hold==16 ? UINT64_MAX :
            clock_gettime_nsec_np(CLOCK_MONOTONIC)+250ull*NSEC_PER_MSEC;
        struct AppSuite s = run_phases(cap, hold==16, p, workers);
        char frozen[768], after[768];
        output(frozen, sizeof frozen, &s, p);
        if (hold && hold<=16) {
            assert(p[2].state == CallTimeout && dispatch_group_wait(workers, DISPATCH_TIME_NOW));
            assert(!s.glyphs && !s.missing && !s.layout && !strcmp(s.text,"budget"));
            dispatch_semaphore_signal(gate);
            assert(!dispatch_group_wait(workers, dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
            output(after, sizeof after, &s, p);
            assert(!strcmp(frozen,after));
        }
        printf("{\"version\":8%s}\n", frozen);
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple frameworks')
class TextRunner(unittest.TestCase):
    def test_terminal_line_without_io(self):
        stub = '#include <stdatomic.h>\n#define TB_APP_TEXT_STEPS 1\n' + V7['harness']()
        stub = stub.replace('6, 0, Bytes, 0, true};', '6, 0, Bytes, 0, true, 31, 0};')
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/'format'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-I', TOOL, '-x', 'c', '-', '-o', exe], input=stub.encode(), env=ENV, check=True)
            for mode in ('ok', 'late_start', 'thermal', 'snapshot', 'query_error'):
                proc = subprocess.run([exe, '--timed-probe'], stdout=subprocess.PIPE,
                                      env=ENV | {'MTU_CASE':mode}, timeout=3)
                obj = parse(proc.stdout)
                self.assertEqual(proc.returncode, int(not obj['ok']))
                self.assertEqual(obj['version'], 8)
                self.assertEqual(obj['text_steps'], 0 if mode in ('thermal','snapshot') else 31)
                self.assertEqual(obj['late'] is not None, mode in ('ok','query_error'))

    def test_initial_and_late_qualification(self):
        src = (TOOL/'TbApp27.m').read_text()
        gate = src[src.index('static const char *qualify'):src.index('static bool publish_once')]
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/'gate'
            def run(frames, late=False):
                return subprocess.check_output([exe] + (['late'] if late else []), input=b''.join(frames),
                                               timeout=3, env=ENV).decode().strip()
            for flag in (0, 1):
                subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                                f'-DTB_APP_TEXT_STEPS={flag}', '-I', TOOL, '-x', 'c', '-', '-lz', '-o', exe],
                               input=(GATE+gate+GATE_MAIN).encode(), check=True, env=ENV)
                self.assertEqual(run(map(sample, (30,35,40,45))), 'ok 45' if flag else 'ok 35')
            self.assertEqual(run((sample(40),sample(45,cpu=80000),sample(50))), 'ok 50')
            self.assertEqual(run((sample(40),sample(45,battery=43000),sample(50,speed=76),
                                  sample(55,gpu=80000),sample(60),sample(65),sample(70),sample(75))), 'ok 75')
            self.assertEqual(run((sample(80),sample(85,cpu=80000))), 'thermal 85')
            self.assertEqual(run((sample(40),sample(45,link=1))), 'snapshot 0')
            self.assertEqual(run((sample(70),sample(75)),True), 'ok 75')
            self.assertEqual(run((sample(75,delay=3000),sample(80,delay=3000)),True), 'snapshot 0')

    def test_late_returns_do_not_rewrite_mask(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            source = (TOOL/'AppSuite27.h').read_text()
            target = 'TEXT_LIFETIME NSAttributedString *string'
            self.assertEqual(source.count(target), 1)
            (folder/'AppSuite27.h').write_text(source.replace(target, 'pause_step(2); '+target))
            (folder/'TbApp27.m').write_bytes((TOOL/'TbApp27.m').read_bytes())
            exe = folder/'text'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fobjc-arc', '-I', folder, '-I', TOOL, '-x', 'objective-c', '-', *FLAGS,
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-fsanitize-address-use-after-return=always', '-o', exe],
                           input=HARNESS.encode(), check=True, env=ENV)
            for mode, mask in ((0,31),(1,1),(2,3),(4,7),(8,15),(16,31),(17,17),(23,23)):
                extra = json.loads(subprocess.check_output([exe,str(mode)], env=ENV,timeout=6))
                result = record(t=75 if mode==16 else 45, ok=not mode, status='suite' if mode else 'ok') | extra
                actual = parse(line(result))
                self.assertEqual(actual['text_steps'], mask)
                self.assertEqual(actual['suite']['sqlite']['rows'], 2)
                self.assertEqual(actual['suite']['pdf']['checked'], 8192)
                if mode in (4,16):
                    used = sum(actual['phases'][k][u] for k in (('text',) if mode==4 else ('sqlite','pdf','text'))
                               for u in ('queue_us','call_us'))
                    limit = 1_500_000 if mode==4 else 750_000
                    self.assertLessEqual(used,limit)
                    self.assertGreater(used,limit-100_000)

    def test_host_and_unsigned_arm64e(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            BUILD['build_executable'](folder/'host',host=True,suite=True,phases=True,mtu=True,text_steps=True)
            exe = folder/'arm64e'
            subprocess.run(['xcrun','--sdk','iphoneos','clang','-target','arm64e-apple-ios27.0',
                            '-Wall','-Wextra','-Werror','-O2','-fobjc-arc',TOOL/'TbApp27.m',*FLAGS,
                            '-Wl,-no_adhoc_codesign','-o',exe], env=ENV,check=True)
            self.assertEqual(subprocess.check_output(['xcrun','lipo','-archs',exe],env=ENV).strip(),b'arm64e')
            self.assertNotIn(b'LC_CODE_SIGNATURE',subprocess.check_output(['xcrun','otool','-l',exe],env=ENV))


if __name__ == '__main__':
    unittest.main()
