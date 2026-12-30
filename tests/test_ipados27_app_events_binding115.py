# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v23 event selector, pinned APNG reader and power anchor replay."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
APNG = runpy.run_path(str(TESTS / 'test_ipados27_app_apng_binding114.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_app_events115.py'))
OLD, COMPARE, summarize = APNG['OLD'], APNG['COMPARE'], APNG['summarize']
packet = WIRE['packet']
MODE = '--app-cpu-events'
FLAGS = (APNG['MODE'], MODE)
POINTS = (60, 65, 70, 75, 80)


class EventsBinding(unittest.TestCase):
    pack = APNG['APNGBinding'].pack
    replay = APNG['APNGBinding'].replay

    @classmethod
    def setUpClass(cls):
        APNG['APNGBinding'].setUpClass()
        cls.gates = APNG['APNGBinding'].gates

    def test_extra_option_is_only_present_on_v23(self):
        old, before, legacy = self.pack(APNG['MODE'])
        args, meta, opts = self.pack(*FLAGS)
        self.assertEqual(args, old | dict(cpu_events=True))
        self.assertEqual(meta, before | dict(app_cpu_events=True))
        self.assertEqual(opts, legacy | dict(app_cpu_events=True))
        self.assertEqual(self.gates.options(meta | dict(app_cpu_events=False)), legacy)
        for flags in ((), (OLD['PAIR'],), (OLD['PAIR'], '--app-image-eager'),
                      ('--app-text-profile',), (OLD['PAIR'], OLD['MODE']),
                      (APNG['JPEG']['MODE'],), (APNG['MODE'],)):
            original, report, config = self.pack(*flags)
            self.assertNotIn('cpu_events', original)
            self.assertNotIn('app_cpu_events', report)
            self.assertNotIn('app_cpu_events', config)
            self.assertEqual(self.gates.options(report | dict(app_cpu_events=False)), config)
            with self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', packet(), config)
        for version in range(1, 23):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', dict(version=version, t=45), opts)

    def test_requires_the_complete_standalone_apng_suite_even_without_terminal(self):
        full = OLD['CLI']['BASE'] + OLD['APP'] + list(FLAGS)
        for flag in [*OLD['APP'], APNG['MODE'], '--muted', '--live-telemetry', '--live-only']:
            self.gates.reject([item for item in full if item != flag])
        for flag in (APNG['JPEG']['MODE'], OLD['PAIR'], '--app-text-profile', '--app-pcm', '--autoreset=90',
                     '--video-probe', '--av-probe', '--cv-probe', '--frame-probe', '--swdecode-probe'):
            self.gates.reject(full + [flag])
        args, report, opts = self.pack(*FLAGS)
        stage = self.gates.pack['stage_live_tools']
        params = dict(video=False, app=True, **{'app_' + k: True for k in args})
        c, missing = self.replay(opts, None)
        self.assertFalse(missing['capture_and_probes_ok'])
        self.assertIsNone(missing['app'])
        self.assertFalse(missing['app_power_state']['complete'])
        invalid = [dict(app_cpu_events=v) for v in (0, 1, 0.0, None, 'true', [])]
        invalid += [{'app_'+k: False} for k in [*OLD['SUITE'], 'apng']]
        invalid += [{'app_'+k: True} for k in ('pcm', 'rate', 'text_timing', 'planar', 'resume',
                                              'image_pair', 'image_eager', 'heic_rgb', 'text_profile', 'jpeg420')]
        invalid += [dict(app_apng=1), dict(app_power_state=1)]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | delta))
                with self.assertRaises(ValueError):
                    self.gates.options(report | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for delta in (dict(muted_adsp=False), dict(seconds=95.0), dict(seconds=90),
                      dict(app=False), dict(app_media=False), dict(cv=True)):
            c.save('image', opts | delta)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        live = report['variants']['live']
        kernel = live['kernel_args']
        for key in ('audio=0', 'battery=1', 'adsp=2', 'autoreset=95'):
            for replacement in ('', key+' '+key):
                live['kernel_args'] = kernel.replace(key, replacement)
                with self.assertRaises(ValueError):
                    self.gates.options(report)

    def test_unique_markers_still_require_the_original_image(self):
        pair = COMPARE['pair']
        exe = 'wifi-bin/tb321fu-app27'
        markers = (b'TB321FU_APP_APNG_114\x00', b',"apng":{', b'"var_read_only":', b'"copy_errors":', b'"over_errors":')
        fixture = APNG['fixture']()
        tag, field = b'TB321FU_APP_CPU_EVENTS_115\x00', b',"cpu_events":['
        legacy = b'\0'.join((*markers, fixture))
        body = b'\0'.join((legacy, tag, field))

        def check(data, mode=0o755, **delta):
            flags = dict.fromkeys(('app_'+k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_apng=True, app_cpu_events=True)
            payload = {} if data is None else {exe: data}
            blob, meta = COMPARE['CompareTests'].addon_fixture({exe: mode}, **payload)
            with patch.object(pair, 'code_hash', return_value='5'*40):
                return pair.addon(blob, meta | flags | delta, None)

        check(body)
        check(legacy, app_cpu_events=False)
        for token in (*markers, fixture, tag, field):
            with self.subTest(token=token[:24]):
                for bad in (body.replace(token, bytes(len(token))), body + token):
                    with self.assertRaises(ValueError):
                        check(bad)
        for extra in (tag, field, b'"cpu_events":null'):
            with self.assertRaises(ValueError):
                check(legacy + extra, app_cpu_events=False)
        for bad in (None, legacy, body.replace(tag, tag[:-1]+b'X'), body.replace(field, b'"cpu_events":['),
                    body + b'TB321FU_APP_JPEG420_102\0', body + b'heic_rgb\0'):
            with self.assertRaises(ValueError):
                check(bad)
        for delta in (dict(mode=0o644), dict(app_cpu_events=False), dict(app_cpu_events=1), dict(muted_adsp=False),
                      dict(app_power_state=False), dict(app_apng=False), dict(app_text_profile=True)):
            with self.assertRaises(ValueError):
                check(body, **delta)

    def test_each_event_needs_its_matching_crc_snapshot_and_power_point(self):
        _, _, opts = self.pack(*FLAGS)
        matches = self.gates.live.app_events_match
        c, valid = self.replay(opts, packet())
        self.assertTrue(valid['capture_and_probes_ok'])
        self.assertEqual(valid['app_power_state']['valid_s'], list(POINTS))
        live = json.loads((c.folder / 'live.json').read_bytes())
        app, rows = live['probes']['app'], live['snapshots']
        self.assertTrue(matches(app, rows))
        self.assertFalse(matches(app, rows+rows))
        self.assertFalse(matches(app, [r for r in rows if r['compact']['t'] != 55]))
        for i, t in enumerate(POINTS):
            with self.subTest(t=t):
                c, result = self.replay(opts, packet(), t)
                current = json.loads((c.folder / 'live.json').read_bytes())
                self.assertFalse(matches(app, current['snapshots']))
                self.assertTrue(result['app']['ok'])
                self.assertTrue(result['app']['temperature_matches'])
                self.assertEqual(result['app_power_state']['mismatch_s'], [t])
                self.assertFalse(result['capture_and_probes_ok'])

                # Remove the synthetic raw anchor and its receipt together.
                current['snapshots'] = [r for r in rows if r['compact']['t'] != t]
                (c.folder / f't{t:03}.bin').unlink()
                c.save('live', current)
                self.assertFalse(matches(app, current['snapshots']))
                missing = summarize(c.folder)
                self.assertEqual(missing['app_power_state']['mismatch_s'], [t])
                self.assertFalse(missing['capture_and_probes_ok'])

                _, partial = self.replay(opts, packet('power_missing', index=i))
                self.assertEqual(partial['app_power_state']['missing_s'], [t])
                self.assertFalse(partial['capture_and_probes_ok'])
                self.assertFalse(matches(partial['app'], rows))

    def test_background_failures_are_distinct_from_sampling_gaps(self):
        _, _, opts = self.pack(*FLAGS)
        for status in (*WIRE['FAILURES'], 'missing', 'apng', 'storage', 'repeat', 'thermal', 'snapshot'):
            row = packet(status)
            with self.subTest(stage=status):
                _, result = self.replay(opts, row)
                self.assertFalse(result['capture_and_probes_ok'])
                self.assertEqual(result['app']['status'], row['status'])
                self.assertEqual(result['app']['cpu_events'], row['cpu_events'])
                self.assertIs(result['app_power_state']['complete'], row['status'] == 'events')
        for t in (45, 55):
            _, mismatch = self.replay(opts, packet(), t)
            self.assertFalse(mismatch['app']['temperature_matches'])
            self.assertFalse(mismatch['capture_and_probes_ok'])

    def test_v22_remains_independent_and_raw_events_cannot_be_changed(self):
        _, _, opts = self.pack(*FLAGS)
        _, _, old = self.pack(APNG['MODE'])
        legacy = APNG['packet']()
        _, previous = self.replay(old, legacy, 70)
        self.assertTrue(previous['capture_and_probes_ok'])
        self.assertFalse(previous['app_power_state']['complete'])
        self.assertNotIn('cpu_events', previous['app'])
        for config, row in ((old, packet()), (opts, legacy), (opts, packet() | dict(version=22))):
            with self.assertRaises(ValueError):
                self.replay(config, row)
        c, _ = self.replay(opts, packet())
        changed = packet()
        changed['cpu_events'][3][1] += 1
        (c.folder / 'app.jsonl').write_bytes(WIRE['line'](changed))
        with self.assertRaises(ValueError):
            summarize(c.folder)


if __name__ == '__main__':
    unittest.main()
