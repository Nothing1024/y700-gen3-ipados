# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v21 pack, binary readback and capture binding using only synthetic records."""
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / 'test_ipados27_app_rgb_capture91.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_jpeg_protocol102.py'))
with patch.object(sys, 'path', [str(TESTS), *sys.path]):
    COMPARE = runpy.run_path(str(TESTS / 'test_ipados27_compare25.py'))
MODE = '--app-jpeg420'
packet = WIRE['packet']
summarize = OLD['RAW']['summarize']


class JPEGBinding(unittest.TestCase):
    pack = OLD['RGBCapture'].pack
    replay = OLD['RGBCapture'].replay

    @classmethod
    def setUpClass(cls):
        OLD['RGBCapture'].setUpClass()
        cls.gates = OLD['RGBCapture'].gates

    def test_explicit_version_keeps_v16_options_and_payload_list(self):
        base, report, old = self.pack()
        args, meta, opts = self.pack(MODE)
        self.assertEqual(base, dict.fromkeys(OLD['SUITE'], True))
        self.assertEqual(args, base | dict(jpeg420=True))
        self.assertEqual(opts, old | dict(app_jpeg420=True))
        self.assertEqual(meta, report | dict(app_jpeg420=True))
        self.assertEqual(self.gates.options(report | dict(app_jpeg420=False)), old)
        for flags in ((), (OLD['PAIR'],), (OLD['PAIR'], '--app-image-eager'),
                      ('--app-text-profile',), (OLD['PAIR'], OLD['MODE'])):
            args, meta, cfg = self.pack(*flags)
            self.assertNotIn('jpeg420', args)
            self.assertNotIn('app_jpeg420', meta)
            self.assertNotIn('app_jpeg420', cfg)
            with self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', packet(), cfg)
        for version in range(1, 21):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.gates.live.check_probe_mode('app', dict(version=version, t=45), opts)

    def test_cli_staging_and_metadata_rejection(self):
        full = OLD['CLI']['BASE'] + OLD['APP'] + [MODE]
        for flag in [*OLD['APP'], '--muted', '--live-telemetry', '--live-only']:
            self.gates.reject([item for item in full if item != flag])
        for flag in (OLD['PAIR'], '--app-text-profile', '--app-pcm', '--autoreset=90',
                     '--video-probe', '--av-probe', '--cv-probe', '--frame-probe', '--swdecode-probe'):
            self.gates.reject(full + [flag])
        for flag in (OLD['MODE'], '--app-image-eager'):
            self.gates.reject(full + [OLD['PAIR'], flag])

        args, report, opts = self.pack(MODE)
        stage = self.gates.pack['stage_live_tools']
        params = dict(video=False, app=True, **{'app_' + k: True for k in args})
        c, _ = self.replay(opts, None)
        bad = [dict(app_jpeg420=v) for v in (0, 1, None, 'true', [])]
        bad += [{'app_' + k: False} for k in OLD['SUITE']]
        bad += [{'app_' + k: True} for k in ('pcm', 'image_pair', 'image_eager', 'heic_rgb', 'text_profile')]
        for changes in bad:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | changes))
                with self.assertRaises(ValueError):
                    self.gates.options(report | changes)
                c.save('image', opts | changes)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for changes in (dict(muted_adsp=False), dict(seconds=95.0), dict(seconds=90), dict(app=False)):
            c.save('image', opts | changes)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        live = report['variants']['live']
        kernel = live['kernel_args']
        for key in ('audio=0', 'battery=1', 'adsp=2', 'autoreset=95'):
            fallback = 'autoreset=90' if key == 'autoreset=95' else ''
            for replacement in (fallback, key + ' ' + key):
                live['kernel_args'] = kernel.replace(key, replacement)
                with self.assertRaises(ValueError):
                    self.gates.options(report)

    def test_binary_mode_must_match(self):
        pair = COMPARE['pair']
        exe = 'wifi-bin/tb321fu-app27'
        token = b'TB321FU_APP_JPEG420_102\x00'
        def check(body, mode=0o755, **delta):
            flags = dict.fromkeys(('app_' + k for k in OLD['SUITE']), True)
            flags.update(app_media=True, muted_adsp=True, app_jpeg420=True)
            payload = {} if body is None else {exe: body}
            blob, meta = COMPARE['CompareTests'].addon_fixture({exe: mode}, **payload)
            with patch.object(pair, 'code_hash', return_value='5'*40):
                return pair.addon(blob, meta | flags | delta, None)

        check(token)
        check(b'legacy', app_jpeg420=False)
        for body, changes in ((None, {}), (b'legacy', {}), (token[:-1], {}), (token, dict(mode=0o644)),
                              (token, dict(app_jpeg420=False)), (token, dict(app_jpeg420=1)),
                              (token, dict(app_power_state=False)), (token, dict(app_text_profile=True)),
                              (token + b'heic_rgb\x00', {})):
            with self.assertRaises(ValueError):
                check(body, **changes)

    def test_replay_preserves_failure_and_missing_data(self):
        _, _, opts = self.pack(MODE)
        rows = [packet(k) for k in ('ok', 'pixels', 'budget', 'skipped', 'decode', 'stopped')]
        rows.extend(WIRE['inactive'](k) for k in ('snapshot', 'thermal'))
        for row in rows:
            with self.subTest(status=row['status'], stage=row['jpeg420']['stage']):
                _, report = self.replay(opts, row)
                self.assertIs(report['capture_and_probes_ok'], row['status'] == 'ok')
                self.assertEqual(report['app']['jpeg420'], row['jpeg420'])
                self.assertEqual(report['app']['status'], row['status'])
                self.assertIs(report['app_power_state']['complete'], row['status'] == 'ok')
        _, missing = self.replay(opts, None)
        self.assertIsNone(missing['app'])
        self.assertFalse(missing['capture_and_probes_ok'])
        for t in (45, 55):
            _, mismatch = self.replay(opts, packet(), t)
            self.assertFalse(mismatch['app']['temperature_matches'])
            self.assertFalse(mismatch['capture_and_probes_ok'])
        _, late = self.replay(opts, packet(), 70)
        self.assertEqual(late['app_power_state']['mismatch_s'], [70])

    def test_raw_binding_and_old_capture(self):
        _, _, opts = self.pack(MODE)
        _, _, old = self.pack()
        legacy = packet()
        del legacy['jpeg420']
        legacy['version'] = 16
        self.assertTrue(self.replay(old, legacy)[1]['capture_and_probes_ok'])
        for settings, record in ((old, packet()), (opts, legacy), (opts, OLD['packet']()),
                                 (old, packet() | dict(version=16)), (opts, legacy | dict(version=21))):
            with self.assertRaises(ValueError):
                self.replay(settings, record)
        c, _ = self.replay(opts, packet())
        changed = packet()
        changed['jpeg420']['elapsed_us'] += 1
        (c.folder / 'app.jsonl').write_bytes(WIRE['line'](changed))
        with self.assertRaises(ValueError):
            summarize(c.folder)


if __name__ == '__main__':
    unittest.main()
