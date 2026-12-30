# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use v16's in-memory power sampler with a CPU query double. No actual host reads."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_power_sampler56.py')))
APP, BUILD = BASE['APP'], BASE['BUILD']
PROTO = runpy.run_path(str(APP / 'protocol.py'))
MODE = dict.fromkeys(('suite', 'phases', 'mtu', 'text_steps', 'orientation',
                      'early_repeat', 'power_state', 'apng', 'cpu_events'), True)
packet = BASE['packet']
case = BASE['case']

QUERY = r"""
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 0
#define TB_APP_CPU_EVENTS 1
#include "AppCpuEvents115.h"
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
static unsigned attempts;

static struct AppEvent115 app_event115(struct AppEventCursor115 *cursor, unsigned index,
                                       uint64_t until, uint32_t left) {
    assert(cursor->next == index && attempts == index && now < until && left > 0 && left < 250000);
    assert(current && infos == index + 1 && thermals == infos && lows == infos);
    ++attempts;
    cursor->next++;
    if (current->fault == 10) return (struct AppEvent115){0};
    if (current->fault == 11) now += 250000000;
    if (current->fault == 12) now = until;
    now += 2500;
    if (current->fault == 13) return (struct AppEvent115){.stage="query",.query_us=3};
    if (!index) return (struct AppEvent115){.stage="base",.query_us=3};
    return (struct AppEvent115){.stage="ok", .query_us=3, .span_us=5000000,
        .irq=34359738360ull, .ipi=0, .timer=34359738360ull, .max_irq=4294967295u};
}
"""

CHECK = r"""
        assert(app_events115_complete(power, events) == !strcmp(status, "ok"));
        if (args[1]) assert(!attempts && !strcmp(status,"repeat"));
        char test[400];
        bool ready = false;
        for (unsigned n = 0; n < sizeof test; ++n) {
            memset(test,0x55,sizeof test);
            test[0] = '\0';
            bool result = append_events115(test,n,events);
            for (unsigned k = n ? n : 1; k < sizeof test; ++k) assert(test[k] == 0x55);
            if (result) { ready = true; assert(strlen(test)+1 == n); break; }
        }
        assert(ready && attempts <= 5);
        printf("{\"attempts\":%u,\"status\":\"%s\"%s}\n",attempts,status,extra);
"""

class Build(unittest.TestCase):
    def test_opt_in_and_guards(self):
        builder = BUILD['build']
        with patch.dict(builder.__globals__, build_executable=Mock()) as scope:
            builder(Path('.'), **MODE)
            self.assertEqual(scope['build_executable'].call_args.kwargs, MODE)
        invalid = [dict(MODE, **{k: False}) for k in MODE if k != 'cpu_events']
        invalid += [dict(MODE, cpu_events=x) for x in (None, 1, 0, [], 'yes')]
        invalid += [dict(MODE, **{k: True}) for k in
                    ('jpeg420', 'image_pair', 'heic_rgb', 'image_eager', 'text_profile', 'pcm', 'resume')]
        with patch('subprocess.run', side_effect=AssertionError):
            for args in invalid:
                for entry in (builder, BUILD['build_executable']):
                    with self.subTest(args=args, entry=entry.__name__), self.assertRaises(ValueError):
                        entry(None, **args)
        self.assertEqual(BUILD['CPU_EVENTS_FLAGS'], ['-DTB_APP_CPU_EVENTS=1'])

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
    def test_ios_and_mac_boundaries(self):
        flags = ['-DTB_APP_' + name.upper() + '=1' for name in MODE]
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        for sdk, target in (('macosx', []), ('iphoneos', ['-target', 'arm64e-apple-ios27.0'])):
            cmd = ['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-Wall', '-Wextra', '-Werror',
                   '-fobjc-arc', '-fblocks', '-fsyntax-only', APP / 'TbApp27.m', *flags]
            subprocess.run(cmd, env=env, check=True, timeout=45)
            p = subprocess.run([*cmd, '-UTB_APP_APNG'], env=env, capture_output=True, timeout=45)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(b'CPU events require the v22 APNG suite', p.stderr)


@unittest.skipUnless(sys.platform == 'darwin', 'requires Mac Foundation for the local doubles')
class Sampler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        stub = BASE['compile_stub']
        source = BASE['HOST'].replace('#include "AppPowerState56.h"', QUERY + '\n#include "AppPowerState56.h"')
        source = source.replace('reads=infos=thermals=lows=0;', 'reads=infos=thermals=lows=attempts=0;')
        start = source.index('        printf(')
        source = source[:start] + CHECK + source[source.index('\n    }', start):]
        with patch.dict(stub.__globals__, HOST=source):
            cls.exe = stub(Path(tmp.name), 1)
        names = subprocess.check_output(['xcrun', 'nm', '-uj', cls.exe], timeout=10)
        assert b'host_processor_info' not in names

    def run_case(self, *cases):
        env = dict(os.environ, HOME=str(self.exe.parent), TMPDIR=str(self.exe.parent))
        output = subprocess.check_output([self.exe], input=b''.join(cases), env=env,
                                         cwd=self.exe.parent, timeout=20)
        rows = [json.loads(s) for s in output.splitlines()]
        self.assertEqual(len(rows), len(cases))
        for row in rows:
            row.update(ok=row['status'] == 'ok', version=23)
            PROTO['_power_state'](row)
            self.assertEqual(PROTO['_cpu_events'](row), row['ok'])
        return rows

    def test_power_points_and_events(self):
        rows = [packet(t) for t in range(60, 81, 5) for _ in range(20)]
        r, = self.run_case(case(*rows))
        self.assertEqual((r['status'], r['attempts']), ('ok', 5))
        self.assertEqual([p[0] for p in r['power_state']], [60, 65, 70, 75, 80])
        self.assertEqual(r['cpu_events'][0], ['base', 3, 0, 0, 0, 0, 0])
        self.assertEqual(r['cpu_events'][1:], [['ok', 3, 5000000, 34359738360, 0, 34359738360, 4294967295]] * 4)

    def test_no_retry_after_error_missing_or_crossing(self):
        for i in range(5):
            for fail in ('denied', 'absent', 'confirmed_late', 'crossed', 'missed'):
                rows = [packet(t) for t in range(60, 81, 5) for _ in range(4)]
                pos = 4*i
                if fail == 'crossed':
                    rows[pos + 1] = packet(60 + i*5, ms=(60+i*5)*1000+1)
                elif fail == 'missed':
                    del rows[pos:pos+4]
                else:
                    rows[pos] = packet(60 + i*5, fault={'denied':13, 'absent':10, 'confirmed_late':11}[fail])
                r, = self.run_case(case(*rows))
                self.assertEqual(r['status'], 'events')
                self.assertEqual(r['attempts'], i + int(fail != 'missed'))
                first_absent = i + int(fail == 'denied')
                self.assertEqual(r['cpu_events'][first_absent:], [None]*(5-first_absent))
                if fail == 'denied':
                    self.assertEqual(r['cpu_events'][i], ['query', 3, 0, 0, 0, 0, 0])
                if fail != 'missed' and fail != 'crossed':
                    self.assertTrue(all(r['power_state']))

    def test_deadline_and_skipped(self):
        p = packet(60)
        cases = (case(p, p, status=1), case(p, p, busy=1), case(p, p, late=75),
                 case(p, p, ms=500), case(packet(60, fault=12), p))
        for i, row in enumerate(self.run_case(*cases)):
            self.assertEqual(row['status'], 'repeat' if not i else 'events')
            self.assertEqual(row['attempts'], int(i == 4))
            self.assertEqual(row['cpu_events'], [None]*5)
