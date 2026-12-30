# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v26. Synthetic power, CPU and self-time APIs only."""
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

OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_usage291.py')))
APP, BUILD, PROTO, RAW, line = (OLD[k] for k in ('APP', 'BUILD', 'PROTO', 'RAW', 'line'))
MODE = dict(OLD['OPTIONS'], usage291=True, usage320=True)


def sample(stage='ok'):
    row = OLD['sample'](stage)
    row['usage320'] = row.pop('usage291')
    return dict(row, version=26)


def records():
    return {t: dict(compact=dict(version=4, t=t, sampleCount=t//5, elapsedMs=t*1000,
                                 powerValid=7, cpuMaxMC=65000, gpuMC=55000, batteryMC=28000),
                    auxiliaryTerminal=dict(thermalStage=2, thermalSamples=t*10, thermalOverCrit=0,
                                           thermalCritActive=0, speedLimitPct=100))
            for t in range(40, 81, 5)}


class Usage320(unittest.TestCase):
    def test_opt_in_and_marker_separation(self):
        with patch.object(subprocess, 'run', side_effect=AssertionError('Unexpected build')):
            for entry in (BUILD['build'], BUILD['build_executable']):
                for key in MODE.keys() - {'usage320'}:
                    with self.assertRaises(ValueError):
                        entry('.', **(MODE | {key: False}))
                for value in (None, 1, 0, 'true', {}):
                    with self.assertRaises(ValueError):
                        entry('.', **dict(MODE, usage320=value))
        received = []
        with patch.dict(BUILD['build'].__globals__, build_executable=lambda *a, **kw: received.append(kw)):
            BUILD['build']('.', **MODE)
        self.assertEqual(received, [MODE])
        tokens = (*OLD['MARKERS'], OLD['EXTRA'][0], b'TB321FU_APP_USAGE_320', b',"usage320":')
        blob = b'\0'.join(tokens) + b'\0'
        check = BUILD['_check_irq_reader']
        check(blob, usage291=True, usage320=True)
        for token in tokens:
            for bad in (blob.replace(token, b''), blob + token + b'\0'):
                with self.assertRaises(ValueError):
                    check(bad, usage291=True, usage320=True)
        for kwargs in ({}, dict(usage291=True), dict(usage320=True)):
            with self.assertRaises(ValueError):
                check(blob, **kwargs)
        for wrong in (b'usage291', OLD['EXTRA'][1], b'usage320'):
            with self.assertRaises(ValueError):
                check(blob + wrong, usage291=True, usage320=True)
        with tempfile.TemporaryDirectory() as td:
            flags = ['--'+k.replace('_', '-') for k in MODE]
            def cli(opts):
                argv = ['build', '--output', str(Path(td)/'app'), '--host', *opts]
                with patch.object(sys, 'argv', argv):
                    runpy.run_path(str(APP/'build.py'), run_name='__main__')
            def fake(cmd, **kwargs):
                for mode in ('291', '320'):
                    self.assertEqual(cmd.count('-DTB_APP_USAGE'+mode+'=1'), 1)
                Path(cmd[-1]).write_bytes(blob)
            with patch.object(subprocess, 'run', side_effect=fake):
                cli(flags)
            for opts in (flags + ['--usage320'], flags[:-1] + ['--usage32'],
                         flags[:-2] + ['--usage320'], flags + ['--usage32']):
                with patch.object(subprocess, 'run', side_effect=AssertionError), \
                        redirect_stderr(StringIO()), self.assertRaises(SystemExit) as stop:
                    cli(opts)
                self.assertEqual(stop.exception.code, 2)

    def test_wire_version_slot_and_budget(self):
        parse = PROTO['parse_usage320']
        for stage in ('ok', 'repeat', 'storage', 'apng', 'thermal', 'snapshot', 'query', 'missing'):
            row = sample(stage)
            self.assertEqual(parse(line(row)), row)
            with self.assertRaises(ValueError):
                PROTO['parse_usage291'](line(row))
            if stage != 'ok':
                with self.assertRaises(ValueError):
                    parse(line(dict(row, usage320=RAW)))
        budget = dict(OLD['EVENTS']['V22']['packet']('skipped'), version=26, cpu_events=[None]*5,
                      joint_q12=[None]*4, usage320=None)
        self.assertEqual(parse(line(budget))['status'], 'orientation')
        with self.assertRaises(ValueError):
            parse(line(dict(budget, usage320=RAW)))
        row = sample()
        row['power_state'][-1][2:5] = [93100, 81000, 68]  # the t80 passive event is still mandatory
        self.assertEqual(parse(line(row).rjust(4095)), row)
        parse(line(dict(row, usage320=RAW[:-1]+[249940])))
        for wire in (line(row).rjust(4096), line(row)[:-1], line(OLD['sample']()),
                     line(dict(row, usage291=None)), line(dict(row, version=26.0)),
                     line(row).replace(b'"usage320":', b'"usage320":null,"usage320":'),
                     line(dict(row, usage320=RAW[:-1]+[249941])), line(dict(row, usage320=[True]+RAW[1:]))):
            with self.assertRaises(ValueError):
                parse(wire)
        for i, value in ((2,80000), (3,80000), (4,99), (5,2)):
            row = sample()
            row['power_state'][0][i] = value
            parse(line(dict(row, usage320=None)))
            with self.assertRaises(ValueError):
                parse(line(row))

    def test_binding_and_classification(self):
        match, summary = PROTO['usage320_matches'], PROTO['usage320_summary']
        row = sample()
        self.assertTrue(match(row, records()))
        self.assertFalse(match(OLD['sample'](), records()))
        for t in range(40, 81, 5):
            data = records()
            del data[t]
            self.assertFalse(match(row, data))
        for t, k, v in ((60,'thermalOverCrit',1), (60,'thermalCritActive',1), (60,'batteryMC',43000),
                        (60,'batteryMC',0), (60,'thermalSamples',550), (55,'cpuMaxMC',66000),
                        (55,'elapsedMs',52999), (45,'cpuMaxMC',65100), (80,'speedLimitPct',99)):
            data = records()
            data[t]['compact' if k in data[t]['compact'] else 'auxiliaryTerminal'][k] = v
            self.assertFalse(match(row, data))
        data = records()
        data[60]['compact'].update(powerValid=3, batteryMC=0)
        self.assertTrue(match(row, data))
        data[60]['auxiliaryTerminal']['thermalOverCrit'] = 1
        self.assertTrue(match(dict(row, usage320=None), data))
        self.assertEqual(summary(None, bound=False), 'missing')
        self.assertEqual(summary(dict(row, usage320=None), bound=True), 'missing')
        self.assertEqual(summary(row, bound=False), 'unbound')
        self.assertEqual(summary(row, bound=True), 'corrected-only')
        with self.assertRaises(ValueError):
            summary(OLD['sample'](), bound=True)
        with self.assertRaises(ValueError):
            summary(row, bound=1)


@unittest.skipUnless(sys.platform == 'darwin', 'requires Mac Foundation for local doubles')
class Sampler320(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        sampler = OLD['SAMPLER']
        stub = sampler['BASE']['compile_stub']
        source = '#include <mach/mach.h>\n#include <mach/mach_time.h>\n#include <sys/resource.h>\n'
        source += sampler['BASE']['HOST'].replace('static uint64_t now, previous;',
                                                   'static uint64_t now, previous; static unsigned rewindAt;')
        source = source.replace('    return now;', '    return rewindAt && !--rewindAt ? now-1 : now;')
        source = source.replace('r.late.anchor.elapsed==55000', '(r.late.anchor.elapsed==55000 || '
                                'r.late.anchor.elapsed==52999)')
        flags = '#define TB_APP_IRQ_OBSERVE157 1\n#define TB_APP_USAGE291 1\n#define TB_APP_USAGE320 1\n'
        inc = '#include "AppPowerState56.h"'
        # All four self calls precede the t60 base. No call runs inside an IRQ interval.
        query = sampler['QUERY'].replace('static unsigned attempts;', 'static unsigned attempts, requests;')
        query = query.replace('++attempts;', '''
    if (index == 0 && requests == 4 && !current->fault) {
        assert(left == 250000 - (current->duration + 999) / 1000 - 4);
    }
    ++attempts;''')
        query = query.replace('now += 2500;', 'now += 2500; if(current->fault == 44) rewindAt = 2;')
        doubles = OLD['DOUBLES'].replace('static unsigned requests;', '').replace(
            'current->data[8] == 80 && attempts == 5', 'current->data[8] == 60 && !attempts && lows == 1')
        source = source.replace(inc, flags + query + doubles + inc)
        source = source.replace('reads=infos=thermals=lows=0;', 'reads=infos=thermals=lows=attempts=requests=0;')
        start = source.index('        printf(')
        output = OLD['OUTPUT'].replace('usage291', 'usage320').replace(
            'requests\\":%u', 'attempts\\":%u,\\"requests\\":%u').replace('status, requests', 'status, attempts, requests')
        source = source[:start] + output + source[source.index('\n    }', start):]
        with patch.dict(stub.__globals__, HOST=source):
            cls.exe = stub(Path(tmp.name), 1)
        names = subprocess.check_output(['xcrun', 'nm', '-uj', cls.exe], timeout=10).splitlines()
        if set(names).intersection((b'_getrusage', b'_task_info', b'_mach_task_self_', b'_mach_timebase_info',
                                    b'_host_processor_info', b'_clock_gettime_nsec_np', b'_usleep')):
            raise AssertionError('Unexpected live API import')

    @staticmethod
    def batch(*, cross=None, failed=None, hot_end=False, rewind=None, options=None, **first):
        sampler = OLD['SAMPLER']
        rows = []
        for t in (60,65,70,75,80):
            kw = first.copy() if t == 60 else {}
            if t == 80 and hot_end:
                kw.update(cpu=93100, speed=68)
            if t == failed:
                kw.update(fault=13)
            if t == rewind:
                kw.update(fault=44)
            p = sampler['packet'](t, **kw)
            rows.extend((p, p if t != cross else sampler['packet'](t, ms=t*1000+1)))
        return sampler['case'](*rows, **(options or {}))

    def check(self, *cases):
        env = dict(os.environ, HOME=str(self.exe.parent), TMPDIR=str(self.exe.parent))
        data = subprocess.check_output([self.exe], input=b''.join(cases), env=env,
                                       cwd=self.exe.parent, timeout=10)
        rows = [json.loads(s) for s in data.splitlines()]
        self.assertEqual(len(rows), len(cases))
        for row in rows:
            self.assertLessEqual(row['requests'], 4)
            if row['status'] == 'repeat':
                continue
            pkt = sample()
            pkt.update({k:row[k] for k in ('status','power_state','cpu_events','joint_q12','usage320')})
            pkt['ok'] = row['status'] == 'ok'
            PROTO['parse_usage320'](line(pkt))
        return rows

    def test_one_read_before_baseline_and_all_confirmations(self):
        full, hot = self.check(self.batch(), self.batch(hot_end=True))
        for r in (full, hot):
            self.assertEqual((r['status'], r['attempts'], r['requests'], r['reads']), ('ok',5,4,10))
            self.assertEqual(r['usage320'], RAW[:-1]+[4])
        self.assertEqual(hot['power_state'][-1][2:5], [93100,51000,68])
        for mode in ('cross','failed'):
            rows = self.check(*(self.batch(**{mode:t}) for t in (60,65,70,75,80)))
            for i, r in enumerate(rows):
                self.assertEqual((r['status'], r['attempts'], r['requests'], r['usage320']),
                                 ('events', i+1, 4, None))

    def test_original_work_gates_and_cool_first_only(self):
        rows = self.check(*(self.batch(**kw) for kw in
                            (dict(cpu=80000), dict(gpu=80000), dict(battery=43000), dict(speed=99),
                             dict(thermal=2), dict(critical=1), dict(limit=1))))
        for r in rows:
            self.assertEqual((r['status'],r['attempts'],r['requests'],r['usage320']), ('ok',5,0,None))
        for r in self.check(*(self.batch(options=kw) for kw in
                               (dict(busy=1), dict(status=1), dict(late=0), dict(ms=500))),
                            self.batch(count=550), self.batch(ms=62001)):
            self.assertEqual((r['attempts'], r['requests'], r['usage320']), (0,0,None))

    def test_confirmation_clock_and_anchor_age(self):
        rows = self.check(*(self.batch(rewind=t) for t in (60,65,70,75,80)))
        for r in rows:
            self.assertEqual((r['status'], r['usage320']), ('events', None))
        p = OLD['SAMPLER']['packet']
        stale, = self.check(self.batch().replace(p(55), p(55, ms=52999), 1))
        self.assertEqual((stale['status'],stale['attempts'],stale['requests'],stale['usage320']),
                         ('ok',5,0,None))

    def test_budget_and_error_do_not_retry(self):
        exact, rounded, long, expired = self.check(self.batch(duration=249993000),
                                                   self.batch(duration=249993001),
                                                   self.batch(fault=41), self.batch(fault=42))
        self.assertEqual((exact['status'], exact['usage320'][-1]), ('ok',4))
        for r in (rounded, long, expired):
            self.assertEqual((r['status'],r['usage320']), ('events',None))
        for r in self.check(*(self.batch(fault=f) for f in (20,21,22,23,25,27,30,43))):
            self.assertEqual((r['status'],r['attempts'],r['usage320']), ('ok',5,None))
