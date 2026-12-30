# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v25 self CPU time uses the v24 workload. All records here are synthetic."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
PREV = runpy.run_path(str(TESTS / 'test_ipados27_app_irq170.py'))
BASE = PREV['BASE']
OLD = PREV['OLD']
FLAGS = (*PREV['FLAGS'], '--app-usage291')
LINE = PREV['LINE']
FIXED = [625, 12, 9_600_000, 4_800_000, 0, 500_000, 0, 250_000, 9_600_015, 4_800_015, 16]


def usage(value=FIXED):
    return dict(PREV['joint'](), version=25, usage291=value)


class UsageWire301(unittest.TestCase):
    pack = BASE['EventsBinding'].pack
    replay = BASE['EventsBinding'].replay

    @classmethod
    def setUpClass(cls):
        BASE['EventsBinding'].setUpClass()
        cls.gates = BASE['EventsBinding'].gates

    def test_opt_in_and_mandatory_workload(self):
        args, meta, opts = self.pack(*FLAGS)
        v24, old, prev = self.pack(*PREV['FLAGS'])
        self.assertEqual(args, dict(v24, usage291=True))
        self.assertEqual(meta, dict(old, app_usage291=True))
        self.assertEqual(opts, dict(prev, app_usage291=True))
        self.assertEqual(self.gates.options(dict(meta, app_usage291=False)), prev)
        self.assertEqual(opts['seconds'], 95)
        self.assertIs(opts['muted_adsp'], True)
        full = OLD['CLI']['BASE'] + OLD['APP'] + list(FLAGS)
        for key in [*PREV['FLAGS'], *OLD['APP'], '--muted', '--live-only', '--live-telemetry']:
            self.gates.reject([x for x in full if x != key])
        for flag in (FLAGS[-1], '--autoreset=90', '--app-pcm', '--av-probe', '--video-probe'):
            self.gates.reject(full + [flag])
        self.gates.reject(full[:-1] + ['--app-usag'])
        self.gates.reject(full + ['--app-usag'])
        stage = self.gates.pack['stage_live_tools']
        extra = dict(video=False, app=True, **{'app_'+k: True for k in args})
        for bad in [dict(app_usage291=x) for x in (0, 1, None, 'true', [])] + [
                dict(app_irq_observe157=False), dict(app_cpu_events=False)]:
            with self.assertRaises(ValueError):
                stage([], None, **(extra | bad))
            with self.assertRaises(ValueError):
                self.gates.options(meta | bad)
            with self.assertRaises(ValueError):
                self.gates.live.parse_probe('app', LINE(usage()), opts | bad)
        with self.assertRaises(ValueError):
            self.gates.options(meta | dict(usage291=FIXED))

    def test_binary_and_imports_match_selected_app(self):
        compare = BASE['COMPARE']
        pair = compare['pair']
        exe = 'wifi-bin/tb321fu-app27'
        legacy = b'\0'.join((b'TB321FU_APP_APNG_114\0', b',"apng":{', b'"var_read_only":',
                             b'"copy_errors":', b'"over_errors":', BASE['APNG']['fixture'](),
                             b'TB321FU_APP_CPU_EVENTS_115\0', b',"cpu_events":[',
                             b'TB321FU_APP_IRQ_OBSERVE_157\0', b',"joint_q12":['))
        tag, field = b'TB321FU_APP_USAGE_291\0', b',"usage291":'
        body = b'\0'.join((legacy, tag, field))
        imports = {b'_task_info', b'_getrusage', b'_mach_timebase_info', b'_mach_task_self_'}
        def check(content, active=True, names=imports):
            flags = dict.fromkeys(('app_'+k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_apng=True, app_cpu_events=True,
                         app_irq_observe157=True)
            if active:
                flags['app_usage291'] = True
            blob, metadata = compare['CompareTests'].addon_fixture({exe:0o755}, **{exe:content})
            with patch.object(pair, 'code_hash', return_value='5'*40), \
                    patch.object(pair, 'decoder_imports', return_value=names):
                pair.addon(blob, metadata | flags, None)
        check(legacy, False)
        check(body)
        for missing in imports:
            with self.assertRaises(ValueError):
                check(body, names=imports - {missing})
        for bad in (legacy, legacy+tag, body+tag, body+field, body+b'usage291',
                    body.replace(field, b'"usage291":null'), body.replace(tag, tag[:-1]+b'X'),
                    body.replace(b',"joint_q12":[', b'')):
            with self.assertRaises(ValueError):
                check(bad)
        for bad in (body, legacy+tag, legacy+field, legacy+b'usage291'):
            with self.assertRaises(ValueError):
                check(bad, False)

    def test_replay_same_anchors_and_distinct_outcomes(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, prev = self.pack(*PREV['FLAGS'])
        _, v24 = self.replay(prev, PREV['joint']())
        self.assertNotIn('app_usage291', v24)
        c, row = self.replay(opts, usage())
        self.assertIs(row['capture_and_probes_ok'], True)
        self.assertEqual(row['app_irq157'], v24['app_irq157'])
        self.assertEqual(row['app_usage291'], 'corrected-only')
        snapshots = json.loads((c.folder/'live.json').read_bytes())['snapshots']
        match = self.gates.live.app_events_match
        self.assertTrue(match(usage(), snapshots, irq_observe157=True, usage291=True))
        self.assertFalse(match(usage(), snapshots, irq_observe157=True))
        self.assertFalse(match(usage(), snapshots, usage291=True))
        self.assertFalse(match(usage(), snapshots, irq_observe157=True, usage291=1))
        self.assertFalse(match(usage(), snapshots+snapshots, irq_observe157=True, usage291=True))
        self.assertFalse(match(usage([1]), snapshots, irq_observe157=True, usage291=True))
        for t in (45, 55, 60, 65, 70, 75, 80):
            _, bad = self.replay(opts, usage(), t)
            self.assertIs(bad['capture_and_probes_ok'], False)
            self.assertEqual(bad['app_irq157']['state'], 'unbound')
            self.assertEqual(bad['app_usage291'], 'unbound')
        _, missing = self.replay(opts, None)
        self.assertIs(missing['capture_and_probes_ok'], False)
        self.assertEqual(missing['app_usage291'], 'missing')
        self.assertEqual(missing['app_irq157']['state'], 'missing')
        for val, label in ((None, 'missing'), (FIXED[:5]+[505263, 0, 252631]+FIXED[8:], 'old-only'),
                           ([1, 1]+FIXED[2:], 'unsupported-timebase')):
            _, separate = self.replay(opts, usage(val))
            self.assertIs(separate['capture_and_probes_ok'], True)
            self.assertEqual(separate['app_usage291'], label)
            self.assertEqual(separate['app_irq157'], v24['app_irq157'])

    def test_no_stale_or_cross_file_substitution(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, prev = self.pack(*PREV['FLAGS'])
        live = self.gates.live
        self.assertEqual(live.parse_probe('app', LINE(usage()), opts), usage())
        for row, flags in ((usage(), prev), (PREV['joint'](), opts),
                           (dict(usage(), version=24), opts), (usage([]), opts)):
            with self.assertRaises(ValueError):
                live.parse_probe('app', LINE(row), flags)
            with self.assertRaises(ValueError):
                self.replay(flags, row)
        c, _ = self.replay(opts, usage())
        data = (c.folder/'live.json').read_bytes()
        for where in ('', 'read_diagnostics', 'probes', 'transport'):
            for key in ('app_usage291', 'usage291'):
                obj = json.loads(data)
                (obj.setdefault(where, {}) if where else obj)[key] = FIXED
                c.save('live', obj)
                with self.assertRaises(ValueError):
                    PREV['summarize'](c.folder)
        obj = json.loads(data)
        obj['probes']['app']['usage291'][0] = 625.0
        c.save('live', obj)
        with self.assertRaises(ValueError):
            PREV['summarize'](c.folder)
