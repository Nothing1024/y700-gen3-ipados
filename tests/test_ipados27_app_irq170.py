# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in v24 CPU diagnostics. Synthetic packets only, no signing, boot images or device IO."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
APP = TESTS.parent / 'tools/tb321fu-app27'
BASE = runpy.run_path(str(TESTS / 'test_ipados27_app_events_binding115.py'))
OLD = BASE['OLD']
FLAGS = (*BASE['FLAGS'], '--app-irq-observe157')
SWITCH = '-DTB_APP_IRQ_OBSERVE157=1'
WIRE = BASE['WIRE']['WIRE']
LINE = BASE['WIRE']['line']
packet = BASE['packet']
summarize = BASE['summarize']
Q = [512, 540, 575, 600]


def joint(stage='ok', **kw):
    row = packet(stage, **kw)
    values = [q if event and event[0] == 'ok' and all(event[3:6]) else None
              for q, event in zip(Q, row['cpu_events'][1:], strict=True)]
    return dict(row, version=24, joint_q12=values)


class StopBeforeCompile(Exception):
    pass


class IrqWire170(unittest.TestCase):
    pack = BASE['EventsBinding'].pack
    replay = BASE['EventsBinding'].replay

    @classmethod
    def setUpClass(cls):
        BASE['EventsBinding'].setUpClass()
        cls.gates = BASE['EventsBinding'].gates

    def test_flags_through_pack_config_and_compiler_command(self):
        kwargs, meta, opts = self.pack(*FLAGS)
        old, previous, legacy = self.pack(*BASE['FLAGS'])
        self.assertEqual(kwargs, dict(old, irq_observe157=True))
        self.assertEqual(meta, dict(previous, app_irq_observe157=True))
        self.assertEqual(opts, dict(legacy, app_irq_observe157=True))
        self.assertEqual(self.gates.options(dict(meta, app_irq_observe157=False)), legacy)
        self.assertEqual(opts['seconds'], 95)
        self.assertIs(opts['muted_adsp'], True)
        build = runpy.run_path(str(APP/'build.py'))['build']
        def argv(params, cli=False):
            with (tempfile.TemporaryDirectory() as td,
                  patch('subprocess.run', side_effect=StopBeforeCompile) as stop):
                with self.assertRaises(StopBeforeCompile):
                    if cli:
                        args = ['--'+k.replace('_', '-') for k in params if params[k]]
                        with patch.object(sys, 'argv', ['build', '--output', str(Path(td)/'x'), *args]):
                            runpy.run_path(str(APP/'build.py'), run_name='__main__')
                    else:
                        build(Path(td), **params)
                stop.assert_called_once()
                cmd = stop.call_args.args[0]
                self.assertEqual(cmd[:4], ['xcrun', '--sdk', 'iphoneos', 'clang'])
                self.assertNotIn('SDKROOT', stop.call_args.kwargs['env'])
                return cmd[:-1]
        a, b = argv(old), argv(kwargs)
        self.assertNotIn(SWITCH, a)
        self.assertEqual(b.count(SWITCH), 1)
        self.assertEqual([x for x in b if x != SWITCH], a)
        self.assertEqual(a, argv(dict(old, irq_observe157=False)))
        self.assertEqual(a, argv(old, cli=True))
        self.assertEqual(b, argv(kwargs, cli=True))

    def test_no_implicit_or_combined_mode(self):
        args, meta, opts = self.pack(*FLAGS)
        full = OLD['CLI']['BASE'] + OLD['APP'] + list(FLAGS)
        for key in [*BASE['FLAGS'], *OLD['APP'], '--muted', '--live-only', '--live-telemetry']:
            self.gates.reject([x for x in full if x != key])
        for flag in ('--app-irq-observe157', '--autoreset=90', '--app-pcm', '--av-probe', '--video-probe'):
            self.gates.reject(full+[flag])
        self.gates.reject(full[:-1]+['--app-irq-obs'])
        stage = self.gates.pack['stage_live_tools']
        extra = dict(video=False, app=True, **{'app_'+k: True for k in args})
        build = runpy.run_path(str(APP/'build.py'))['build']
        for bad in [dict(irq_observe157=x) for x in (0, 1, None, 'true', [])] + [dict(cpu_events=False)]:
            delta = {'app_'+k:v for k,v in bad.items()}
            with self.assertRaises(ValueError):
                stage([], None, **(extra | delta))
            with self.assertRaises(ValueError):
                self.gates.options(meta | delta)
            with self.assertRaises(ValueError):
                build(None, **(args | bad))
            with self.assertRaises(ValueError):
                self.gates.live.parse_probe('app', LINE(joint()), opts | delta)
        for field in ('joint_q12', 'app_irq157'):
            with self.assertRaises(ValueError):
                self.gates.options(meta | {field: None})
        with patch('subprocess.run', side_effect=AssertionError('unexpected compile')):
            for args in (['--irq-observe157'], ['--irq-observe15', '--cpu-events']):
                with (patch.object(sys, 'argv', ['build','--output','x',*args]),
                      redirect_stderr(StringIO()), self.assertRaises(SystemExit)):
                    runpy.run_path(str(APP/'build.py'), run_name='__main__')

    def test_binary_markers_only_in_selected_app(self):
        compare = BASE['COMPARE']
        pair = compare['pair']
        exe = 'wifi-bin/tb321fu-app27'
        legacy = b'\0'.join((b'TB321FU_APP_APNG_114\0', b',"apng":{', b'"var_read_only":',
                             b'"copy_errors":', b'"over_errors":', BASE['APNG']['fixture'](),
                             b'TB321FU_APP_CPU_EVENTS_115\0', b',"cpu_events":['))
        marker, field = b'TB321FU_APP_IRQ_OBSERVE_157\0', b',"joint_q12":['
        body = b'\0'.join((legacy, marker, field))
        def check(content, active=True):
            flags = dict.fromkeys(('app_'+k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_apng=True, app_cpu_events=True)
            if active:
                flags['app_irq_observe157'] = True
            blob, metadata = compare['CompareTests'].addon_fixture({exe:0o755}, **{exe:content})
            with patch.object(pair, 'code_hash', return_value='5'*40):
                pair.addon(blob, metadata | flags, None)
        check(legacy, False)
        check(body)
        precheck = runpy.run_path(str(APP/'build.py'))['_check_irq_reader']
        precheck(body)
        for bad in (legacy, body+field, body+marker, body+b'joint_q12', body+marker[:-1],
                    body.replace(field,b'"joint_q12":null'), body.replace(marker, marker[:-1]+b'X'),
                    body.replace(b',"cpu_events":[', b'')):
            with self.assertRaises(ValueError):
                check(bad)
            with self.assertRaises(ValueError):
                precheck(bad)
        for bad in (body, legacy+marker, legacy+field, legacy+b'joint_q12'):
            with self.assertRaises(ValueError):
                check(bad, False)

    def test_v24_envelope_and_budget(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, old = self.pack(*BASE['FLAGS'])
        live = self.gates.live
        row = joint()
        raw = LINE(row)
        self.assertEqual(live.parse_probe('app', raw.rjust(4095), opts), row)
        for wire, config in ((raw,None), (raw,old), (LINE(packet()),opts), (raw.rjust(4096),opts),
                             (raw+raw,opts), (raw.replace(b'{',b'{"joint_q12":null,',1),opts)):
            with self.assertRaises(ValueError):
                live.parse_probe('app', wire, config)
        for bad in (None, [], [True]*4, [512.0]*4, [511]*4, [768]*4, [None]*4, Q+[600]):
            with self.assertRaises(ValueError):
                live.parse_probe('app', LINE(dict(row, joint_q12=bad)), opts)
        for mutation in (dict(version=23), dict(version=24.0), dict(app_irq157={}), dict(app_irq_observe157=True)):
            with self.assertRaises(ValueError):
                live.parse_probe('app', LINE(row | mutation), opts)
        for i in range(5):
            row = joint()
            row['cpu_events'][i][1] = 250000-row['power_state'][i][7]
            self.assertEqual(live.parse_probe('app', LINE(row), opts), row)
            row['cpu_events'][i][1] += 1
            with self.assertRaises(ValueError):
                live.parse_probe('app', LINE(row), opts)
        for row, options in ((packet(),opts), (joint(),old), (dict(packet(),joint_q12=Q),old)):
            with self.assertRaises(ValueError):
                live.check_probe_mode('app', row, options)

    def test_small_totals_reject_unattainable_joint_values(self):
        row = joint()
        row['cpu_events'][1][3:] = [1, 1, 1, 1]
        # Three events can reach only one, two or three distinct slots.
        for value in (512, 1024, 1366, 2000, 2049, 3000, 4095):
            row['joint_q12'][0] = value
            with self.assertRaises(ValueError):
                WIRE['parse_irq157'](LINE(row))
        for value in (1365, 2048, 4096):
            row['joint_q12'][0] = value
            self.assertEqual(WIRE['parse_irq157'](LINE(row)), row)

    def test_verified_capture_and_missing_or_bad_anchors(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, old = self.pack(*BASE['FLAGS'])
        _, legacy = self.replay(old, packet())
        self.assertNotIn('app_irq157', legacy)
        c, full = self.replay(opts, joint())
        self.assertIs(full['capture_and_probes_ok'], True)
        self.assertEqual(full['app_irq157'], dict(state='complete', missing_end_s=[],
                         intervals=[dict(from_s=60+5*i, to_s=65+5*i, q12=q) for i,q in enumerate(Q)]))
        rows = json.loads((c.folder/'live.json').read_bytes())['snapshots']
        match = self.gates.live.app_events_match
        self.assertTrue(match(joint(), rows, irq_observe157=True))
        self.assertFalse(match(joint(), rows))
        self.assertFalse(match(packet(), rows, irq_observe157=True))
        self.assertFalse(match(dict(joint(), joint_q12=[1]*4), rows, irq_observe157=True))
        self.assertFalse(match(joint(), rows+rows, irq_observe157=True))
        for t in (45,55,60,65,70,75,80):
            _, bad = self.replay(opts, joint(), t)
            self.assertIs(bad['capture_and_probes_ok'], False)
            self.assertEqual(bad['app_irq157'], dict(state='unbound',intervals=[],missing_end_s=[65,70,75,80]))
        _, missing = self.replay(opts, None)
        self.assertIs(missing['capture_and_probes_ok'], False)
        self.assertEqual(missing['app_irq157']['state'], 'missing')
        self.assertFalse(missing['app_irq157']['intervals'])

    def test_failure_prefix_and_true_zero_have_distinct_states(self):
        _, _, opts = self.pack(*FLAGS)
        for stage in (*BASE['WIRE']['FAILURES'], 'missing', 'power_missing', 'apng', 'storage',
                      'repeat','snapshot','thermal'):
            _, bad = self.replay(opts, joint(stage))
            self.assertIs(bad['capture_and_probes_ok'], False)
            self.assertEqual(bad['app_irq157']['state'], 'unbound')
            self.assertFalse(bad['app_irq157']['intervals'])
        for n in (1,4):
            row = joint()
            for j in range(n):
                row['cpu_events'][j+1][4+j%2] = 0
                with self.assertRaises(ValueError):
                    WIRE['parse_irq157'](LINE(row))
                row['joint_q12'][j] = None
            _, partial = self.replay(opts, row)
            self.assertIs(partial['capture_and_probes_ok'], True)
            data = partial['app_irq157']
            self.assertEqual(data['state'], 'partial' if n==1 else 'unavailable')
            self.assertEqual(data['missing_end_s'], [65,70,75,80][:n])
            self.assertEqual([p['q12'] for p in data['intervals']], Q[n:])

    def test_no_stale_or_duplicate_fields_or_cross_file_substitution(self):
        _, _, opts = self.pack(*FLAGS)
        c, _ = self.replay(opts, joint())
        original = (c.folder/'live.json').read_bytes()
        for where in ('', 'read_diagnostics', 'probes','transport'):
            for key in ('app_irq157','app_irq_observe157','joint_q12'):
                data = json.loads(original)
                (data.setdefault(where,{}) if where else data)[key] = {}
                c.save('live',data)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        data = json.loads(original)
        anchor = next(r for r in data['snapshots'] if r['compact']['t']==65)
        anchor['compact']['t'] = 65.0
        c.save('live',data)
        with self.assertRaises(ValueError):
            summarize(c.folder)
        for value in (520, 512.0, True):
            data = json.loads(original)
            data['probes']['app']['joint_q12'][0] = value
            c.save('live',data)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        (c.folder/'live.json').write_bytes(original)
        for name,field in (('live.json','probes'),('image.json','app_irq_observe157')):
            f = c.folder/name
            clean = f.read_bytes()
            f.write_bytes(clean.replace(b'{', b'{"'+field.encode()+b'":null,',1))
            with self.assertRaises(ValueError):
                summarize(c.folder)
            f.write_bytes(clean)
        self.assertTrue(summarize(c.folder)['capture_and_probes_ok'])
