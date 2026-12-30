# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v6 scheduler, timing contract and offline API controls."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


V5 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_suite.py')))
TOOL, ENV, BUILD, parse, row, line = (V5[k] for k in ('TOOL', 'ENV', 'BUILD', 'parse', 'row', 'line'))
order = ('sqlite', 'pdf', 'text')


def phase(state='done', queue=10, call=1000):
    return dict(state=state, queue_us=queue, call_us=call)


def report(**changes):
    return row(version=6, phases={key: phase() for key in order}, **changes)


def stopped():
    obj = report(status='suite', ok=False)
    obj['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
    obj['phases']['text'] = phase('call_timeout', 50, 1_499_950)
    return obj


class PhasesProtocol(unittest.TestCase):
    def test_thermal_and_snapshot_are_not_timeouts(self):
        for status, t, cpu in (('snapshot', 0, 0), ('thermal', 85, 80000)):
            obj = report(ok=False, t=t, cpu_mc=cpu, status=status, path='skipped', callbacks=0,
                         en0='skipped', en0_up=False, js_ok=False, js_result=0, png_bytes=0, png_checked=0,
                         rgba_checked=0, jpeg_checked=0, jpeg_max_error=0, var_status='skipped',
                         var_total_mib=None, var_available_mib=None, media=V5['OLD']['media']('skipped', None, None))
            obj['suite'] = dict(ok=False, sqlite=dict(status='skipped', rows=0),
                                text=dict(status='skipped', glyphs=0, missing=0, layout=False),
                                pdf=dict(status='skipped', checked=0, errors=0))
            obj['phases'] = {k: phase('skipped', None, None) for k in order}
            self.assertEqual(parse(line(obj)), obj)
            obj['phases']['text'] = phase('not_started', None, None)
            with self.assertRaises(ValueError):
                parse(line(obj))

    def test_versions_and_budgets(self):
        obj = stopped()
        self.assertEqual(parse(line(obj)), obj)
        obj['phases'].update(sqlite=phase('done', 100, 499_900), pdf=phase('done', 100, 249_900))
        self.assertEqual(parse(line(obj).rjust(4096)), obj)
        with self.assertRaises(ValueError):
            parse(line(obj).rjust(4097))
        obj['phases']['pdf']['call_us'] += 1
        with self.assertRaises(ValueError):
            parse(line(obj))
        old = stopped()['suite']
        old['pdf'] = dict(status='budget', checked=0, errors=0)
        self.assertEqual(parse(line(row(status='suite', ok=False, suite=old)))['version'], 5)
        for bad in (row(version=6), report() | dict(version=5), report() | dict(phases=None),
                    report() | dict(phases={}), report() | dict(phases=report()['phases'] | {'extra': phase()}),
                    stopped() | dict(t=75), stopped() | dict(ok=True, status='ok'),
                    stopped() | dict(suite=old), stopped() | dict(version=4)):
            with self.assertRaises(ValueError):
                parse(line(bad))
        self.assertTrue(parse(line(report(t=85)))['ok'])
        self.assertEqual(parse(line(stopped() | dict(late=V5['OLD']['later']())))['late']['t'], 75)

    def test_reject_contradictory_states(self):
        for bad in (phase('done'), phase('queue_timeout'), phase('skipped', None, None),
                    phase('not_started', 0, None), phase([], None, None), phase('timeout'),
                    phase('call_timeout', 5, 1_499_996), phase('call_timeout', None, 0),
                    phase('call_timeout', True, 1), phase('call_timeout', 1, 2.0),
                    phase('call_timeout', 1, -1), phase('queue_timeout', -1, None),
                    phase('queue_timeout', 1_500_001, None), {},
                    phase('call_timeout') | {'detail': 'unexpected'}):
            obj = stopped()
            obj['phases']['text'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(line(obj))
        for key in order:
            obj = report()
            obj['phases'][key] = phase('not_started', None, None)
            with self.assertRaises(ValueError):
                parse(line(obj))
        obj = stopped()
        obj['suite']['pdf'] = dict(status='budget', checked=0, errors=0)
        obj['phases']['pdf'] = phase('queue_timeout', 300, None)
        with self.assertRaises(ValueError):
            parse(line(obj))
        obj['phases']['text'] = phase('not_started', None, None)
        self.assertEqual(parse(line(obj)), obj)
        obj['suite']['pdf'].update(status='pixels', checked=8192, errors=1)
        obj['phases']['pdf'] = phase()
        self.assertEqual(parse(line(obj)), obj)
        with self.assertRaises(ValueError):
            parse(line(obj).replace(b'"queue_us":', b'"queue_us":0,"queue_us":'))


# Hold a queue slot or one actual API wrapper until AFTER the observer returns.
# The test never opens a listener and never reads sensors or system configuration.
HARNESS = r'''
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#include <sqlite3.h>
#include <assert.h>
#include <stdatomic.h>
static dispatch_semaphore_t gate;
static const char *mode;
static unsigned submitted;
static _Atomic unsigned invoked;
static bool is(const char *choice) { return !strcmp(mode, choice); }
static void delay(void) { nanosleep(&(struct timespec){.tv_nsec=20000000}, NULL); }
static void enqueue(dispatch_group_t group, dispatch_queue_t queue, dispatch_block_t block) {
    unsigned position = submitted++;
    dispatch_group_async(group, queue, ^{
        if (is("cold") && position == 0) delay();
        if (is("queue") && position == 1) dispatch_semaphore_wait(gate, DISPATCH_TIME_FOREVER);
        block();
    });
}
static int start_sql(const char *name, sqlite3 **db, int flags, const char *vfs) {
    assert(atomic_fetch_add(&invoked, 1) == 0);
    if (is("open")) return SQLITE_CANTOPEN;
    return sqlite3_open_v2(name, db, flags, vfs);
}
static CGDataConsumerRef start_pdf(CFMutableDataRef data) {
    assert(atomic_fetch_add(&invoked, 1) == 1);
    if (is("cold")) delay();
    if (is("pdf")) dispatch_semaphore_wait(gate, DISPATCH_TIME_FOREVER);
    return CGDataConsumerCreateWithCFData(data);
}
static CTFontRef start_text(CTFontUIFontType t, CGFloat size, CFStringRef lang) {
    assert(atomic_fetch_add(&invoked, 1) == 2);
    if (is("text") || is("late")) dispatch_semaphore_wait(gate, DISPATCH_TIME_FOREVER);
    return CTFontCreateUIFontForLanguage(t, size, lang);
}
#define dispatch_group_async enqueue
#define sqlite3_open_v2 start_sql
#define CGDataConsumerCreateWithCFData start_pdf
#define CTFontCreateUIFontForLanguage start_text
#define main app_main
#include "TbApp27.m"
#undef main
int main(int argc, char **argv) {
    assert(argc == 2);
    mode = argv[1];
    @autoreleasepool {
        gate = dispatch_semaphore_create(0);
        dispatch_group_t workers = dispatch_group_create();
        struct AppPhase phases[3] = {0};
        uint64_t cap = is("expired") ? clock_gettime_nsec_np(CLOCK_MONOTONIC) : UINT64_MAX;
        struct AppSuite result = run_phases(cap, is("late"), phases, workers);
        char before[768], after[768];
        assert(suite_fields(before, sizeof before, &result) && append_phases(before, sizeof before, phases));
        if (is("expired")) assert(!submitted && !atomic_load(&invoked));
        if (is("queue") || is("pdf") || is("text") || is("late")) {
            assert(dispatch_group_wait(workers, DISPATCH_TIME_NOW));
            assert(submitted == ((is("queue") || is("pdf")) ? 2u : 3u));
            dispatch_semaphore_signal(gate);
            assert(!dispatch_group_wait(workers, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)));
            if (is("queue")) assert(atomic_load(&invoked) == 1);
            assert(suite_fields(after, sizeof after, &result) && append_phases(after, sizeof after, phases));
            assert(!strcmp(before, after));
        }
        printf("{\"version\":6%s}\n", before);
    }
    return 0;
}
'''


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple frameworks')
class PhaseRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.flags = [*BUILD['LIBS'], *BUILD['SUITE_FLAGS'], *BUILD['PHASE_FLAGS']]
        cls.binary = cls.root / 'phase-harness'
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                        '-fobjc-arc', '-I', TOOL, '-x', 'objective-c', '-', '-o', cls.binary,
                        *cls.flags, '-fsanitize=address,undefined', '-fno-sanitize-recover=all'],
                       input=HARNESS.encode(), env=ENV, check=True)

    def observe(self, mode):
        extra = json.loads(subprocess.check_output([self.binary, mode], env=ENV, timeout=6))
        ok = extra['suite']['ok']
        return parse(line(row(t=75 if mode == 'late' else 45, status='ok' if ok else 'suite',
                              ok=ok, **extra)))

    def test_cold_canceled_and_expired(self):
        result = self.observe('cold')
        self.assertEqual(result['suite'], V5['suite']())
        self.assertGreaterEqual(result['phases']['sqlite']['queue_us'], 19000)
        self.assertGreaterEqual(result['phases']['pdf']['call_us'], 19000)
        expired = self.observe('expired')
        self.assertTrue(all(p == phase('not_started', None, None) for p in expired['phases'].values()))
        error = self.observe('open')
        self.assertEqual(error['suite']['sqlite'], dict(status='open', rows=0))
        self.assertTrue(all(p['state'] == 'done' for p in error['phases'].values()))
        for mode in ('queue', 'pdf'):
            result = self.observe(mode)
            self.assertEqual(result['suite']['sqlite']['rows'], 2)
            self.assertEqual(result['phases']['pdf']['state'], 'queue_timeout' if mode == 'queue' else 'call_timeout')
            self.assertEqual(result['phases']['text'], phase('not_started', None, None))

    def test_outstanding_text_never_hides_completed_pdf(self):
        for mode, limit in (('text', 1_500_000), ('late', 750_000)):
            result = self.observe(mode)
            self.assertEqual(result['suite']['pdf'], dict(status='ok', checked=8192, errors=0))
            self.assertEqual(result['suite']['sqlite']['rows'], 2)
            self.assertEqual(result['suite']['text']['status'], 'budget')
            self.assertEqual(result['phases']['text']['state'], 'call_timeout')
            keys = ('text',) if mode == 'text' else order
            spent = sum(result['phases'][k][t] for k in keys for t in ('call_us', 'queue_us'))
            self.assertLessEqual(spent, limit)
            self.assertGreater(spent, limit - 100_000)

    def test_builds(self):
        with self.assertRaises(ValueError):
            BUILD['build'](self.root, phases=True)
        host = BUILD['build_executable'](self.root / 'host', host=True, suite=True, phases=True)
        raw = subprocess.check_output([host, '--host-test'], env=ENV, timeout=12)
        self.assertLessEqual(len(raw), 4096)
        with self.assertRaises(ValueError):
            parse(raw)
        result = json.loads(raw)
        result.update(platform='ipados', t=45, cpu_mc=63000)
        self.assertEqual(parse(line(result))['suite'], V5['suite']())
        arm = self.root / 'app-arm64e'
        subprocess.run(['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                        '-O2', '-fobjc-arc', '-Wall', '-Wextra', '-Werror', TOOL / 'TbApp27.m',
                        *self.flags, '-Wl,-no_adhoc_codesign', '-o', arm], env=ENV, check=True)
        self.assertEqual(subprocess.check_output(['xcrun', 'lipo', '-archs', arm], env=ENV).strip(), b'arm64e')
        self.assertNotIn(b'LC_CODE_SIGNATURE', subprocess.check_output(['xcrun', 'otool', '-l', arm], env=ENV))


if __name__ == '__main__':
    unittest.main()
