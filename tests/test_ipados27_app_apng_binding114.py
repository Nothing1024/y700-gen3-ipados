# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v22 APNG option, synthetic addon and capture replay checks."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
JPEG = runpy.run_path(str(TESTS / 'test_ipados27_jpeg_binding102.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_app_apng114.py'))
fixture = runpy.run_path(str(TESTS / 'test_ipados27_app_anim_fixture114.py'))['fixture']
OLD, COMPARE, summarize = JPEG['OLD'], JPEG['COMPARE'], JPEG['summarize']
packet = WIRE['packet']
MODE = '--app-apng'


class APNGBinding(unittest.TestCase):
    pack = JPEG['JPEGBinding'].pack
    replay = JPEG['JPEGBinding'].replay

    @classmethod
    def setUpClass(cls):
        JPEG['JPEGBinding'].setUpClass()
        cls.gates = JPEG['JPEGBinding'].gates

    def test_standalone_v16_extension_preserves_all_previous_profiles(self):
        base, report, before = self.pack()
        args, meta, opts = self.pack(MODE)
        self.assertEqual(args, base | dict(apng=True))
        self.assertEqual(meta, report | dict(app_apng=True))
        self.assertEqual(opts, before | dict(app_apng=True))
        self.assertFalse(self.gates.live.app_jpeg420_mode(opts))
        self.assertEqual(self.gates.options(meta | dict(app_apng=False)), before)
        self.assertEqual(self.gates.options(meta | dict(app_jpeg420=False)), opts)
        for flags in ((), (OLD['PAIR'],), (OLD['PAIR'], '--app-image-eager'),
                      ('--app-text-profile',), (OLD['PAIR'], OLD['MODE']), (JPEG['MODE'],)):
            original, saved, config = self.pack(*flags)
            self.assertIs(self.gates.live.app_jpeg420_mode(config), JPEG['MODE'] in flags)
            self.assertNotIn('apng', original)
            self.assertNotIn('app_apng', saved)
            self.assertNotIn('app_apng', config)
            self.assertEqual(self.gates.options(saved | dict(app_apng=False)), config)
            with self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', packet(), config)
        for version in range(1, 22):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', dict(version=version, t=45), opts)

    def test_cli_and_incomplete_capture_require_exact_parents(self):
        full = OLD['CLI']['BASE'] + OLD['APP'] + [MODE]
        for flag in [*OLD['APP'], '--muted', '--live-telemetry', '--live-only']:
            self.gates.reject([item for item in full if item != flag])
        for flag in (JPEG['MODE'], OLD['PAIR'], '--app-text-profile', '--app-pcm', '--autoreset=90',
                     '--video-probe', '--av-probe', '--cv-probe', '--frame-probe', '--swdecode-probe'):
            self.gates.reject(full + [flag])
        for flag in (OLD['MODE'], '--app-image-eager'):
            self.gates.reject(full + [OLD['PAIR'], flag])

        args, report, opts = self.pack(MODE)
        stage = self.gates.pack['stage_live_tools']
        params = dict(video=False, app=True, **{'app_' + k: True for k in args})
        c, missing = self.replay(opts, None)
        self.assertFalse(missing['capture_and_probes_ok'])
        self.assertIsNone(missing['app'])
        bad = [dict(app_apng=v) for v in (0, 1, 0.0, None, 'true', [])]
        bad += [{'app_' + k: False} for k in OLD['SUITE']]
        bad += [{'app_' + k: True} for k in ('pcm', 'rate', 'text_timing', 'planar', 'resume',
                                             'image_pair', 'image_eager', 'heic_rgb', 'text_profile', 'jpeg420')]
        bad += [dict(app_jpeg420=0), dict(app_power_state=1)]
        for delta in bad:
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
            for replacement in ('', key + ' ' + key):
                live['kernel_args'] = kernel.replace(key, replacement)
                with self.assertRaises(ValueError):
                    self.gates.options(report)

    def test_binary_fields_and_exact_fixture_are_version_bound(self):
        pair = COMPARE['pair']
        exe = 'wifi-bin/tb321fu-app27'
        markers = (b'TB321FU_APP_APNG_114\x00', b',"apng":{', b'"var_read_only":', b'"copy_errors":', b'"over_errors":')
        png = fixture()
        self.assertEqual(len(png), 530)
        self.assertEqual(pair.sha(png), pair.APNG_SHA)
        other = png[:100] + bytes([png[100] ^ 1]) + png[101:]
        body = b'\0'.join((*markers, png, other))

        def check(data, mode=0o755, **delta):
            flags = dict.fromkeys(('app_' + k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_apng=True)
            payload = {} if data is None else {exe: data}
            blob, meta = COMPARE['CompareTests'].addon_fixture({exe: mode}, **payload)
            with patch.object(pair, 'code_hash', return_value='5'*40):
                return pair.addon(blob, meta | flags | delta, None)

        check(body)
        check(other, app_apng=False)
        for token in (*markers, png):
            with self.subTest(token=token[:24]):
                for bad in (body.replace(token, bytes(len(token))), body + token):
                    with self.assertRaises(ValueError):
                        check(bad)
                with self.assertRaises(ValueError):
                    check(other + token, app_apng=False)
        for conflict in (b'TB321FU_APP_JPEG420_102\0', b'jpeg420\0', b'"jpeg420":', b'heic_rgb\0',
                         b'heic\0', b'webp\0', b'"text_timing":', b'"pcm":', b'"rate":', b'"planar":', b'"resume":'):
            with self.assertRaises(ValueError):
                check(body + conflict)
        for bad in (None, body.replace(png, other), body.replace(markers[0], markers[0][:-1] + b'X')):
            with self.assertRaises(ValueError):
                check(bad)
        for delta in (dict(mode=0o644), dict(app_apng=False), dict(app_apng=1), dict(muted_adsp=False),
                      dict(app_power_state=False), dict(app_text_profile=True), dict(app_jpeg420=True)):
            with self.assertRaises(ValueError):
                check(body, **delta)

    def test_distinct_image_storage_and_gate_outcomes(self):
        _, _, opts = self.pack(MODE)
        rows = [packet(k, frames=2) for k in WIRE['STAGES']]
        rows += [packet(read_only=v) for v in (True, None)]
        rows += [packet('pixels', read_only=True), packet('skipped', read_only=None)]
        rows += [WIRE['inactive'](k) for k in ('snapshot', 'thermal')]
        for row in rows:
            with self.subTest(status=row['status'], stage=row['apng']['stage'], ro=row['var_read_only']):
                _, result = self.replay(opts, row)
                self.assertIs(result['capture_and_probes_ok'], row['status'] == 'ok')
                self.assertIs(result['app_power_state']['complete'], row['status'] == 'ok')
                self.assertEqual(result['app']['status'], row['status'])
                self.assertEqual(result['app']['apng'], row['apng'])
                self.assertIs(result['app']['var_read_only'], row['var_read_only'])
                self.assertNotIn('jpeg420', result['app'])
        for t in (45, 55):
            _, mismatch = self.replay(opts, packet(), t)
            self.assertFalse(mismatch['app']['temperature_matches'])
            self.assertFalse(mismatch['capture_and_probes_ok'])
        _, late = self.replay(opts, packet(), 70)
        self.assertEqual(late['app_power_state']['mismatch_s'], [70])
        self.assertFalse(late['app_power_state']['complete'])

    def test_version_and_saved_content_cannot_be_swapped(self):
        _, _, opts = self.pack(MODE)
        _, _, old = self.pack()
        _, _, jpeg = self.pack(JPEG['MODE'])
        plain = JPEG['packet']()
        del plain['jpeg420']
        plain['version'] = 16
        self.assertTrue(self.replay(old, plain)[1]['capture_and_probes_ok'])
        self.assertTrue(self.replay(jpeg, JPEG['packet']())[1]['capture_and_probes_ok'])
        for config, raw in ((old, packet()), (jpeg, packet()), (opts, plain), (opts, JPEG['packet']()),
                            (opts, OLD['packet']()), (old, packet() | dict(version=16))):
            with self.assertRaises(ValueError):
                self.replay(config, raw)
        c, _ = self.replay(opts, packet())
        copied = json.loads((c.folder / 'live.json').read_bytes())
        copied['probes']['app']['var_read_only'] = 0
        c.save('live', copied)
        with self.assertRaises(ValueError):
            summarize(c.folder)
        c, _ = self.replay(opts, packet())
        changed = packet()
        changed['apng']['delay_us'][0] += 1
        (c.folder / 'app.jsonl').write_bytes(WIRE['line'](changed))
        with self.assertRaises(ValueError):
            summarize(c.folder)


if __name__ == '__main__':
    unittest.main()
