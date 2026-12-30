# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic end-to-end checks for the v26 first-event CPU sample."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

OLD_WIRE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_usage_wire301.py')))
PREV, BASE, OLD = (OLD_WIRE[k] for k in ('PREV', 'BASE', 'OLD'))
FLAGS = (*OLD_WIRE['FLAGS'], '--app-usage320')
FIXED, LINE = OLD_WIRE['FIXED'], OLD_WIRE['LINE']
MODE = dict(irq_observe157=True, usage291=True, usage320=True)


def usage(value=FIXED):
    return dict(PREV['joint'](), version=26, usage320=value)


class UsageWire325(unittest.TestCase):
    pack = BASE['EventsBinding'].pack
    replay = BASE['EventsBinding'].replay

    @classmethod
    def setUpClass(cls):
        BASE['EventsBinding'].setUpClass()
        cls.gates = BASE['EventsBinding'].gates

    def test_full_chain_of_opt_ins_and_strict_cli(self):
        args, meta, opts = self.pack(*FLAGS)
        v25, old, prev = self.pack(*OLD_WIRE['FLAGS'])
        self.assertEqual(args, dict(v25, usage320=True))
        self.assertEqual(meta, dict(old, app_usage320=True))
        self.assertEqual(opts, dict(prev, app_usage320=True))
        self.assertEqual(self.gates.options(dict(meta, app_usage320=False)), prev)
        self.assertEqual(opts['seconds'], 95)
        self.assertIs(opts['muted_adsp'], True)
        full = OLD['CLI']['BASE'] + OLD['APP'] + list(FLAGS)
        for key in [*OLD_WIRE['FLAGS'], *OLD['APP'], '--muted', '--live-only', '--live-telemetry']:
            self.gates.reject([x for x in full if x != key])
        for flag in (FLAGS[-1], FLAGS[-2], '--autoreset=90', '--app-pcm', '--av-probe', '--video-probe'):
            self.gates.reject(full + [flag])
        self.gates.reject(full[:-1] + ['--app-usage32'])
        stage = self.gates.pack['stage_live_tools']
        extra = dict(video=False, app=True, **{'app_'+k: True for k in args})
        for bad in [dict(app_usage320=x) for x in (0, 1, None, 'true', [])] + [
                dict(app_usage291=False), dict(app_irq_observe157=False), dict(app_cpu_events=False)]:
            with self.assertRaises(ValueError):
                stage([], None, **(extra | bad))
            with self.assertRaises(ValueError):
                self.gates.options(meta | bad)
            with self.assertRaises(ValueError):
                self.gates.live.parse_probe('app', LINE(usage()), opts | bad)
        for field in ('app_usage320_samples', 'usage320', 'usage291'):
            with self.assertRaises(ValueError):
                self.gates.options(meta | {field: FIXED})

    def test_both_markers_one_output_field_and_no_new_imports(self):
        compare = BASE['COMPARE']
        pair = compare['pair']
        exe = 'wifi-bin/tb321fu-app27'
        legacy = b'\0'.join((b'TB321FU_APP_APNG_114\0', b',"apng":{', b'"var_read_only":',
                             b'"copy_errors":', b'"over_errors":', BASE['APNG']['fixture'](),
                             b'TB321FU_APP_CPU_EVENTS_115\0', b',"cpu_events":[',
                             b'TB321FU_APP_IRQ_OBSERVE_157\0', b',"joint_q12":['))
        tag, field = b'TB321FU_APP_USAGE_291\0', b',"usage291":'
        first, second = b'TB321FU_APP_USAGE_320\0', b',"usage320":'
        old = b'\0'.join((legacy, tag, field))
        body = b'\0'.join((legacy, tag, first, second))
        imports = {b'_task_info', b'_getrusage', b'_mach_timebase_info', b'_mach_task_self_'}

        def check(content, early=True, names=imports):
            flags = dict.fromkeys(('app_'+k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_apng=True, app_cpu_events=True,
                         app_irq_observe157=True, app_usage291=True)
            if early:
                flags['app_usage320'] = True
            blob, metadata = compare['CompareTests'].addon_fixture({exe: 0o755}, **{exe: content})
            with patch.object(pair, 'code_hash', return_value='5'*40), \
                    patch.object(pair, 'decoder_imports', return_value=names):
                pair.addon(blob, metadata | flags, None)

        check(old, False)
        check(body)
        for missing in imports:
            with self.assertRaises(ValueError):
                check(body, names=imports - {missing})
        for token in (tag, first, second):
            for bad in (body + token, body.replace(token, b'')):
                with self.assertRaises(ValueError):
                    check(bad)
        for bad in (old, body+field, body+b'usage291', body+b'usage320', body+first[:-1],
                    body.replace(first, first[:-1]+b'X'), body.replace(b',"joint_q12":[', b'')):
            with self.assertRaises(ValueError):
                check(bad)
        for bad in (body, old+first, old+second, old+b'usage320'):
            with self.assertRaises(ValueError):
                check(bad, False)

    def test_minimal_projection_and_old_rows_unchanged(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, prev = self.pack(*OLD_WIRE['FLAGS'])
        _, v25 = self.replay(prev, OLD_WIRE['usage']())
        self.assertNotIn('app_usage320', v25)
        self.assertNotIn('app_usage320_samples', v25)
        c, row = self.replay(opts, usage())
        self.assertIs(row['capture_and_probes_ok'], True)
        self.assertEqual(row['app_irq157'], v25['app_irq157'])
        self.assertNotIn('app_usage291', row)
        self.assertEqual(row['app_usage320'], 'corrected-only')
        snapshots = json.loads((c.folder/'live.json').read_bytes())['snapshots']
        fields = {'compact': 'version t sampleCount elapsedMs powerValid cpuMaxMC gpuMC batteryMC',
                  'auxiliaryTerminal': 'thermalStage thermalSamples thermalOverCrit thermalCritActive speedLimitPct'}
        self.assertEqual(row['app_usage320_samples'],
                         [{k: {n: s[k][n] for n in keys.split() if n in s[k]} for k, keys in fields.items()}
                          for s in snapshots if 40 <= s['compact']['t'] <= 85])
        self.assertEqual([s['compact']['t'] for s in row['app_usage320_samples']],
                         [t for t in row['samples_s'] if 40 <= t <= 85])

    def test_binding_all_anchors_and_additional_first_event_gate(self):
        _, _, opts = self.pack(*FLAGS)
        c, _ = self.replay(opts, usage())
        snapshots = json.loads((c.folder/'live.json').read_bytes())['snapshots']
        match = self.gates.live.app_events_match
        self.assertTrue(match(usage(), snapshots, **MODE))
        for bad in (dict(usage291=False), dict(irq_observe157=False), dict(usage320=1), dict(usage320=False)):
            self.assertFalse(match(usage(), snapshots, **(MODE | bad)))
        self.assertFalse(match(usage(), snapshots+snapshots, **MODE))
        self.assertFalse(match(usage([1]), snapshots, **MODE))
        self.assertFalse(match(OLD_WIRE['usage'](), snapshots, **MODE))
        for k in ('thermalOverCrit', 'thermalCritActive'):
            changed = json.loads(json.dumps(snapshots))
            next(s for s in changed if s['compact']['t'] == 60)['auxiliaryTerminal'][k] = 1
            self.assertFalse(match(usage(), changed, **MODE))
            self.assertTrue(match(usage(None), changed, **MODE))
        for t in (45, 55, 60, 65, 70, 75, 80):
            _, bad = self.replay(opts, usage(), t)
            self.assertIs(bad['capture_and_probes_ok'], False)
            self.assertEqual(bad['app_irq157']['state'], 'unbound')
            self.assertEqual(bad['app_usage320'], 'unbound')

    def test_missing_and_unusable_times_do_not_get_reclassified(self):
        _, _, opts = self.pack(*FLAGS)
        _, missing = self.replay(opts, None)
        self.assertIs(missing['capture_and_probes_ok'], False)
        self.assertEqual(missing['app_usage320'], 'missing')
        self.assertEqual(missing['app_irq157']['state'], 'missing')
        self.assertEqual(missing['app_usage320_samples'], [])
        for val, label in ((None, 'missing'), (FIXED[:5]+[505263, 0, 252631]+FIXED[8:], 'old-only'),
                           ([1, 1]+FIXED[2:], 'unsupported-timebase')):
            _, separate = self.replay(opts, usage(val))
            self.assertIs(separate['capture_and_probes_ok'], True)
            self.assertEqual(separate['app_usage320'], label)
            self.assertEqual(bool(separate['app_usage320_samples']), val is not None)

    def test_refuse_v25_substitution_or_external_sample_injection(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, prev = self.pack(*OLD_WIRE['FLAGS'])
        live = self.gates.live
        self.assertEqual(live.parse_probe('app', LINE(usage()), opts), usage())
        for row, flags in ((usage(), prev), (OLD_WIRE['usage'](), opts), (PREV['joint'](), opts),
                           (dict(usage(), usage291=FIXED), opts), (dict(usage(), version=25), opts), (usage([]), opts)):
            with self.assertRaises(ValueError):
                live.parse_probe('app', LINE(row), flags)
            with self.assertRaises(ValueError):
                self.replay(flags, row)
        c, _ = self.replay(opts, usage())
        data = (c.folder/'live.json').read_bytes()
        for where in ('', 'read_diagnostics', 'probes', 'transport'):
            for key in ('app_usage320', 'usage320', 'app_usage320_samples'):
                obj = json.loads(data)
                (obj.setdefault(where, {}) if where else obj)[key] = FIXED
                c.save('live', obj)
                with self.assertRaises(ValueError):
                    PREV['summarize'](c.folder)
        obj = json.loads(data)
        obj['probes']['app']['usage320'][0] = 625.0
        c.save('live', obj)
        with self.assertRaises(ValueError):
            PREV['summarize'](c.folder)
