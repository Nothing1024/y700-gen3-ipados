# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v25. Synthetic packets and in-process doubles only. No live API queries."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
SAMPLER = runpy.run_path(str(TESTS / 'test_ipados27_app_events_sampler115.py'))
EVENTS = runpy.run_path(str(TESTS / 'test_ipados27_app_events115.py'))
APP, BUILD, PROTO = (SAMPLER[k] for k in ('APP', 'BUILD', 'PROTO'))
line = EVENTS['line']
OPTIONS = dict(SAMPLER['MODE'], irq_observe157=True)
MARKERS = (b'TB321FU_APP_APNG_114', b'TB321FU_APP_CPU_EVENTS_115', b',"cpu_events":[',
           b'TB321FU_APP_IRQ_OBSERVE_157', b',"joint_q12":[')
EXTRA = (b'TB321FU_APP_USAGE_291', b',"usage291":')
RAW = [625, 12, 1919991, 0, 0, 100000, 0, 0, 1920010, 0, 10]


def sample(stage='ok'):
    row = EVENTS['packet'](stage)
    q = [x if point and point[0] == 'ok' and all(point[3:6]) else None
         for x, point in zip((512, 540, 575, 600), row['cpu_events'][1:], strict=True)]
    return dict(row, version=25, joint_q12=q, usage291=RAW.copy() if row['ok'] else None)


class Usage291(unittest.TestCase):
    def test_strict_opt_in_and_markers(self):
        build, executable = BUILD['build'], BUILD['build_executable']
        with patch.object(subprocess, 'run', side_effect=AssertionError('Unexpected build')):
            for entry in (build, executable):
                for bad in (0, 1, None, '1', [], {}):
                    with self.assertRaises(ValueError):
                        entry('unused', **OPTIONS, usage291=bad)
                for key in OPTIONS:
                    with self.assertRaises(ValueError):
                        entry('unused', **dict(OPTIONS, **{key: False}), usage291=True)
        with patch.dict(build.__globals__, build_executable=lambda *a, **kw: received.append(kw)):
            received = []
            build('.', **OPTIONS)
            build('.', **OPTIONS, usage291=True)
            self.assertNotIn('usage291', received[0])
            self.assertEqual(received[1], dict(received[0], usage291=True))
        markers = b'\0'.join(MARKERS + EXTRA) + b'\0'
        check = BUILD['_check_irq_reader']
        check(markers, usage291=True)
        with self.assertRaises(ValueError):
            check(markers)
        for item in MARKERS + EXTRA:
            for bad in (markers.replace(item, b''), markers + item + b'\0'):
                with self.assertRaises(ValueError):
                    check(bad, usage291=True)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/'app'
            flags = ['--' + k.replace('_', '-') for k in OPTIONS]
            for on in (False, True):
                def capture(cmd, **kwargs):
                    self.assertEqual(cmd[:4], ['xcrun', '--sdk', 'macosx', 'clang'])
                    self.assertNotIn('SDKROOT', kwargs['env'])
                    self.assertEqual(cmd.count('-DTB_APP_USAGE291=1'), int(on))
                    Path(cmd[-1]).write_bytes(markers if on else b'\0'.join(MARKERS)+b'\0')
                argv = ['app', '--host', '--output', str(out), *flags] + (['--usage291'] if on else [])
                with patch.object(subprocess, 'run', side_effect=capture), patch.object(sys, 'argv', argv):
                    runpy.run_path(str(APP/'build.py'), run_name='__main__')
            for bad in (['--usage291'], flags+['--usage291']*2, flags+['--usage29'],
                        flags+['--usage29','--usage291']):
                argv = ['app', '--host', '--output', str(out), *bad]
                error = StringIO()
                with patch.object(subprocess, 'run', side_effect=AssertionError('Unexpected build')), \
                        patch.object(sys, 'argv', argv), redirect_stderr(error), self.assertRaises(SystemExit) as stop:
                    runpy.run_path(str(APP/'build.py'), run_name='__main__')
                self.assertEqual(stop.exception.code, 2)
                self.assertIn('--usage291', error.getvalue())

    def test_old_and_new_envelopes(self):
        parse = PROTO['parse_usage291']
        for stage in ('ok','repeat','apng','storage','thermal','snapshot','query','missing'):
            obj = sample(stage)
            self.assertEqual(parse(line(obj)), obj)
            self.assertEqual(parse(line(dict(obj, usage291=None)))['status'], obj['status'])
            if stage != 'ok':
                with self.assertRaises(ValueError):
                    parse(line(dict(obj, usage291=RAW)))
            for legacy in ('parse_irq157', 'parse_app'):
                with self.assertRaises(ValueError):
                    PROTO[legacy](line(obj))
            old = dict(obj, version=24)
            with self.assertRaises(ValueError):
                PROTO['parse_irq157'](line(old))
            del old['usage291']
            self.assertEqual(PROTO['parse_irq157'](line(old)), old)
            for bad in (old, dict(old, version=25), dict(obj, joint_q12=[]),
                        dict(obj, extra=None), dict(obj, version=25.0)):
                with self.assertRaises(ValueError):
                    parse(line(bad))
        blob = line(sample())
        self.assertEqual(parse(blob.rjust(4095)), sample())
        for bad in (blob.rjust(4096), blob[:-1], blob + blob, blob[:-1] + b'\r\n',
                    blob.replace(b'"usage291":', b'"usage291":null,"usage291":')):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_strict_qualification(self):
        parse = PROTO['parse_usage291']
        for i, bits in enumerate((32,32,64,64,63,31,63,31,64,64,32)):
            for bad in (-1, True, False, None, 1 << bits, 0.5, '1'):
                obj = sample()
                obj['usage291'][i] = bad
                with self.assertRaises(ValueError):
                    parse(line(obj))
        for bad in ([], {}, True, RAW[:-1], RAW+[0], [0]+RAW[1:], [625,0]+RAW[2:],
                    RAW[:-1]+[0], RAW[:-1]+[249937]):
            with self.assertRaises(ValueError):
                parse(line(dict(sample(), usage291=bad)))
        parse(line(dict(sample(), usage291=RAW[:-1]+[249936])))
        for i, bad in ((2,80000),(3,80000),(4,99),(5,2)):
            obj = sample()
            obj['power_state'][-1][i] = bad
            parse(line(dict(obj, usage291=None)))
            with self.assertRaises(ValueError):
                parse(line(obj))

    def test_inverse_model_witnesses(self):
        parse, summary = PROTO['parse_usage291'], PROTO['usage291_summary']
        f, t = 19200000, 1920000
        self.assertEqual(summary(None, bound=True), 'missing')
        self.assertEqual(summary(sample(), bound=False), 'unbound')
        self.assertEqual(summary(dict(sample(), temperature_matches=False), bound=True), 'unbound')
        with self.assertRaises(ValueError):
            summary(sample(), bound=1)
        for value, expected in (
            (None, 'missing'), (RAW, 'corrected-only'), ([125,3]+RAW[2:], 'unsupported-timebase'),
            ([625,12,t,0,0,101052,0,0,t,0,10], 'old-only'),
            ([625,12,t,0,0,100000,0,0,t,0,10], 'corrected-only'),
            ([625,12,0,0,0,0,0,0,0,0,10], 'both'),
            ([625,12,1900018,0,0,100000,0,0,t,0,10], 'both'),
            ([625,12,1900019,0,0,100000,0,0,t,0,10], 'corrected-only'),
            ([625,12,t,t,0,100000,0,101052,t,t,10], 'neither'),
            ([625,12,0,t,0,0,0,100000,0,t,10], 'corrected-only'),
            ([625,12,t,1,0,100000,0,0,t,0,10], 'regression'),
            ([625,12,f-1,0,1,0,0,0,f+1,0,10], 'both'),
            ([625,12,f-1,0,0,999999,0,0,f+1,0,10], 'corrected-only'),
            ([625,12,f-1,0,0,1010526,0,0,f+1,0,10], 'invalid-timeval-old-compatible'),
            ([625,12,f-1,0,0,1010527,0,0,f+1,0,10], 'invalid-timeval'),
            ([625,12,19000000,0,1,1000,0,0,f-1,0,10], 'possible-legacy-carry'),
        ):
            obj = parse(line(dict(sample(), usage291=value)))
            self.assertEqual(summary(obj, bound=True), expected)
            self.assertTrue(obj['ok'])  # the v24 suite has independent evidence


DOUBLES = r"""
static unsigned requests;
static void tick(void) {
    assert(current && current->data[8] == 80 && attempts == 5);
    ++requests;
    unsigned f = current->fault;
    if (f == 40 && requests == 2) --now;
    else if (f == 41) now += 250000001ull;
    else if (f == 42) now += 70000000000ull;
    else if (f != 43) now += 1000;
}
static kern_return_t timebase_stub(mach_timebase_info_t out) {
    assert(!requests);
    tick();
    out->numer = current->fault == 24 ? 0 : 625;
    out->denom = current->fault == 25 ? 0 : 12;
    return current->fault == 20 ? KERN_FAILURE : KERN_SUCCESS;
}
static kern_return_t task_stub(task_name_t self, task_flavor_t flavor, task_info_t fields,
                               mach_msg_type_number_t *count) {
    assert((requests == 1 || requests == 3) && self == 42 && flavor == TASK_ABSOLUTETIME_INFO);
    assert(*count == TASK_ABSOLUTETIME_INFO_COUNT);
    tick();
    unsigned f = current->fault;
    task_absolutetime_info_t out = (task_absolutetime_info_t)fields;
    out->total_user = requests == 2 ? 1919991 : 1920010;
    if (f == 33) out->total_user = 19199999;
    if (f == 34 && requests == 4) out->total_user = 0;
    out->total_system = 0;
    out->threads_user = out->threads_system = 7654321;  // never exported
    if (f == 26 && requests == 2) --*count;
    if (f == 27 && requests == 4) ++*count;
    return (f == 21 && requests == 2) || (f == 23 && requests == 4) ? KERN_FAILURE : KERN_SUCCESS;
}
static int usage_stub(int who, struct rusage *out) {
    assert(requests == 2 && who == RUSAGE_SELF);
    tick();
    unsigned f = current->fault;
    out->ru_utime = (struct timeval){f == 28 ? -1 : 0, f == 29 ? -1 : f == 33 ? 1010526 : 100000};
    out->ru_stime = (struct timeval){f == 30 ? -1 : 0, f == 31 ? -1 : 0};
    return f == 22 ? -1 : 0;
}
#undef mach_task_self
#define mach_task_self() 42
#define mach_timebase_info timebase_stub
#define task_info task_stub
#define getrusage usage_stub
"""

OUTPUT = r"""
        printf("{\"status\":\"%s\",\"requests\":%u,\"reads\":%u,\"usage291\":%s%s}\n",
               status, requests, reads - 2, usageFields, extra);
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires Mac Foundation for local doubles')
class UsageSampler291(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        old = SAMPLER['BASE']
        includes = '#include <mach/mach.h>\n#include <mach/mach_time.h>\n#include <sys/resource.h>\n'
        source = includes + old['HOST']
        flags = '#define TB_APP_IRQ_OBSERVE157 1\n#define TB_APP_USAGE291 1\n'
        inc = '#include "AppPowerState56.h"'
        source = source.replace(inc, flags + SAMPLER['QUERY'] + DOUBLES + inc)
        source = source.replace('reads=infos=thermals=lows=0;', 'reads=infos=thermals=lows=attempts=requests=0;')
        start = source.index('        printf(')
        source = source[:start] + OUTPUT + source[source.index('\n    }', start):]
        stub = old['compile_stub']
        with patch.dict(stub.__globals__, HOST=source):
            cls.exe = stub(Path(tmp.name), 1)
        names = subprocess.check_output(['xcrun', 'nm', '-uj', cls.exe], timeout=10).splitlines()
        denied = (b'_getrusage', b'_task_info', b'_mach_task_self_', b'_mach_timebase_info',
                  b'_host_processor_info', b'_clock_gettime_nsec_np', b'_usleep')
        if set(names).intersection(denied):
            raise AssertionError('Unexpected live API import')

    def check(self, *cases):
        env = dict(os.environ, HOME=str(self.exe.parent), TMPDIR=str(self.exe.parent))
        output = subprocess.check_output([self.exe], input=b''.join(cases), env=env,
                                         cwd=self.exe.parent, timeout=10)
        rows = [json.loads(s) for s in output.splitlines()]
        self.assertEqual(len(rows), len(cases))
        for row in rows:
            self.assertLessEqual(row['requests'], 4)
            if row['status'] == 'repeat':
                continue
            pkt = sample()
            pkt.update({k:row[k] for k in ('status','power_state','cpu_events','joint_q12','usage291')})
            pkt['ok'] = pkt['status'] == 'ok'
            PROTO['parse_usage291'](line(pkt))
        return rows

    @staticmethod
    def batch(*, confirm=True, first=0, ms=65000, **kwargs):
        p = SAMPLER['packet']
        rows = [p(t, fault=first if t == 60 else 0) for t in (60,65,70,75) for _ in range(2)]
        rows += [p(80, **kwargs), p(80, **kwargs) if confirm else p(80, ms=80001)]
        return SAMPLER['case'](*rows, ms=ms)

    def test_confirmed_once_and_invalid_raw(self):
        normal, invalid, backward, crossed = self.check(self.batch(), self.batch(fault=33),
                                                        self.batch(fault=34), self.batch(confirm=False))
        self.assertEqual(normal['usage291'], RAW[:-1]+[4])
        self.assertEqual((normal['status'],normal['reads'],normal['requests']), ('ok',10,4))
        self.assertEqual(invalid['usage291'][5], 1010526)
        self.assertEqual(backward['usage291'][8], 0)
        self.assertEqual((crossed['status'],crossed['requests'],crossed['usage291']), ('events',4,None))

    def test_skip_ineligible_without_touching_existing_power(self):
        rows = self.check(*(self.batch(**kw) for kw in
                            (dict(cpu=80000), dict(gpu=80000), dict(battery=43000), dict(speed=99),
                             dict(thermal=2), dict(thermal=3), dict(critical=1), dict(limit=1),
                             dict(duration=249997000))))
        for row in rows:
            self.assertEqual((row['requests'],row['usage291'],row['status']), (0,None,'ok'))
        rows = self.check(self.batch(first=13), self.batch(fault=13), SAMPLER['case'](status=1),
                          SAMPLER['case'](busy=1), SAMPLER['case'](late=0))
        for row in rows:
            self.assertEqual((row['requests'],row['usage291']), (0,None))

    def test_reserve_original_confirmation(self):
        # Nine 250 ms polls precede this query. Keep the final confirmation even
        # when the current group cannot safely consume its full unused budget.
        only, room = self.check(self.batch(ms=2501), self.batch(ms=2751))
        self.assertEqual((only['requests'],only['usage291'],only['status']), (0,None,'ok'))
        self.assertEqual((room['requests'],room['status']), (4,'ok'))

    def test_failure_and_shared_budget(self):
        expected = {20:1,21:2,22:3,23:4,24:1,25:1,26:2,27:4,28:3,29:3,30:3,31:3,
                    40:2,41:1,42:1,43:4}
        rows = self.check(*(self.batch(fault=f) for f in expected))
        for (fault, count), row in zip(expected.items(), rows, strict=True):
            with self.subTest(fault=fault):
                self.assertEqual((row['requests'],row['usage291']), (count, None))
                self.assertEqual(row['status'], 'events' if fault == 42 else 'ok')
        exact, rounded = self.check(self.batch(duration=249993000), self.batch(duration=249993001))
        self.assertEqual(exact['usage291'][-1],4)
        self.assertIsNone(rounded['usage291'])


if __name__ == '__main__':
    unittest.main()
