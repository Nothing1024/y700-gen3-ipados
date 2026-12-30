# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v11 CoreText stage timing, image selection and offline replay."""
from pathlib import Path
import runpy
import unittest

TESTS = Path(__file__).resolve().parent
V10 = runpy.run_path(str(TESTS / 'test_ipados27_rate_protocol26.py'))
parse, line, rate, pcm = (V10[k] for k in ('parse', 'line', 'rate', 'pcm'))
OLD = V10['V9']['V8']['V7']['V5']['OLD']
MODES = ('app_media', 'app_suite', 'app_phases', 'app_mtu', 'app_text_steps', 'app_pcm',
         'app_rate', 'app_text_timing')
CAPTURE = runpy.run_path(str(TESTS / 'test_ipados27_capture_modes26.py'))
RAW = runpy.run_path(str(TESTS / 'test_ipados27_results25.py'))
snapshot, summarize = RAW['snapshot'], RAW['summarize']


def record(**changes):
    timings = [[400, 10], [100, None], [250, 251], [0, 0], [50, 25]]
    return V10['row'](rate(), version=11, text_timing=timings, cpu_mc=55000) | changes


def stopped(state, mask, completed, stage='budget'):
    r = record(ok=False, status='suite', text_steps=mask,
               text_timing=[[10, None] if completed & (1 << i) else None for i in range(5)])
    r['suite'].update(ok=False, text=dict(status=stage, glyphs=0, missing=0, layout=False))
    r['phases']['text'] = dict(state=state, queue_us=None if state == 'not_started' else 10,
                               call_us=100 if state in ('call_timeout', 'done') else None)
    if state != 'done':
        r.update(pcm=pcm('skipped', f=0, i=0), rate=rate('skipped', passes=0, checked=0))
    return r


def skipped(status, t, cpu):
    r = stopped('not_started', 0, 0)
    r.update(status=status, t=t, cpu_mc=cpu, path='skipped', callbacks=0, en0='skipped', en0_up=False,
             js_ok=False, js_result=0, png_bytes=0, png_checked=0, rgba_checked=0, jpeg_checked=0,
             jpeg_max_error=0, var_status='skipped', var_total_mib=None, var_available_mib=None,
             media=OLD['media']('skipped', None, None),
             mtu=dict(status='skipped', errno=0, get=None, current=None, min=None, max=None))
    r['suite']['text']['status'] = 'skipped'
    r['suite'].update(sqlite=dict(status='skipped', rows=0), pdf=dict(status='skipped', checked=0, errors=0))
    r['phases'] = {k: dict(state='skipped', queue_us=None, call_us=None) for k in r['phases']}
    return r


class TimingProtocol(unittest.TestCase):
    def reject(self, obj):
        with self.assertRaises(ValueError):
            parse(line(obj))

    def slots(self, obj):
        self.assertEqual(parse(line(obj)), obj)
        for bit in range(5):
            timing = obj['text_timing'].copy()
            timing[bit] = [0, None] if timing[bit] is None else None
            self.reject(dict(obj, text_timing=timing))

    def test_version_and_field_scope(self):
        old = V10['row'](rate())
        self.assertEqual(parse(line(old)), old)
        r = record(late=OLD['later']())
        self.slots(r)
        raw = line(r)
        self.assertEqual(parse(raw.rjust(4096)), r)
        for bad in (raw.rjust(4097), raw[:-1], raw + raw,
                    raw.replace(b'"text_timing":', b'"text_timing":null,"text_timing":')):
            with self.assertRaises(ValueError):
                parse(bad)
        self.reject(dict(old, version=11))
        self.reject(dict(r, version=10))
        self.reject(dict(r, version=12))
        self.reject(dict(r, extra=True))
        self.reject(dict(r, late=OLD['later'](text_timing=r['text_timing'])))
        self.reject(dict(r, phases=r['phases'] | {'text_timing': r['text_timing']}))
        self.reject(dict(r, rate=rate(checked=959)))

    def test_exact_timeout_prefixes_and_cleanup(self):
        # Explicit expected completion masks, including early exits to release.
        for entered, completed in ((0,0), (1,0), (3,1), (7,3), (15,7), (17,1), (19,3), (23,7), (31,15)):
            r = stopped('call_timeout', entered, completed)
            self.slots(r)
            self.assertFalse(r['ok'])
            self.reject(dict(r, status='ok', ok=True))
            self.reject(dict(r, pcm=pcm(), rate=rate()))
        for stage, entered in (('font',17), ('line',19), ('line',23), ('runs',31)):
            self.slots(stopped('done', entered, entered, stage))
        for invalid in (True, 31.0, None, -1, 2, 4, 16, 18, 20, 24, 30, 32):
            self.reject(stopped('call_timeout', invalid, 0))

    def test_queue_skip_and_thermal(self):
        for state in ('queue_timeout', 'not_started'):
            self.slots(stopped(state, 0, 0))
            self.reject(stopped(state, 1, 0))
        for reason, t, cpu in (('thermal', 85, 80000), ('snapshot', 0, 0)):
            self.slots(skipped(reason, t, cpu))

    def test_durations_and_budgets(self):
        r = record(text_timing=[[0, None], [0, 1500000], [0, 0], [0, 1], [1500000, 1500000]])
        r['phases']['text'].update(queue_us=0, call_us=1500000)
        self.slots(r)
        self.reject(dict(r, t=75))
        r['phases']['text']['call_us'] -= 1
        self.reject(r)
        r = record(text_timing=[[200, None]]*5)
        self.assertTrue(parse(line(r))['ok'])
        r['phases']['text']['call_us'] = 999
        self.reject(r)
        r = stopped('call_timeout', 31, 15)
        r['phases']['text']['call_us'] = 39
        self.reject(r)
        zero = record(text_timing=[[0, None]]*5)
        zero['phases']['text']['call_us'] = 0
        self.slots(zero)

    def test_exact_array_and_integer_types(self):
        for value in (None, 0, {}, True, '[]', [], [[0,0]]*4, [[0,0]]*6):
            self.reject(record(text_timing=value))
        for pair in (None, {}, '00', True, 0, [], [1], [1,2,3], [None,0], [None,None]):
            self.reject(record(text_timing=[pair]+[[0,0]]*4))
        for bad in (-1, 1500001, 2**64, True, False, 0.0, '0', {}, []):
            for pair in ([bad, 0], [0, bad]):
                self.reject(record(text_timing=[pair]+[[0,0]]*4))


class TimingCapture(unittest.TestCase):
    def setUp(self):
        self.mock_image = CAPTURE['CaptureModes']()
        self.capture = RAW['Results']()
        for fixture in (self.mock_image, self.capture):
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)

    def image(self, **changes):
        return self.mock_image.read('app', **(dict.fromkeys(MODES, True) | changes))

    def fixture(self, opts, row=None, *, audio=0):
        self.capture.save('image', opts)
        data = dict(snapshots=[], probes={}, read_diagnostics={})
        for t in (45, 75, 90):
            raw = snapshot(t, audio=audio)
            (self.capture.folder / f't{t:03}.bin').write_bytes(raw)
            data['snapshots'].append(RAW['DECODER']['decode_live'](raw))
        if row:
            payload = line(row)
            (self.capture.folder / 'app.jsonl').write_bytes(payload)
            data['probes']['app'] = CAPTURE['live'].parse_probe('app', payload, opts)
        self.capture.save('live', data)
        return data

    def test_image_dependencies_and_versions(self):
        self.assertIs(self.image()['app_text_timing'], True)
        self.assertNotIn('app_text_timing', self.image(app_text_timing=False))
        read = self.mock_image.read
        for version in range(4, 12):
            image = read('app', **dict.fromkeys(MODES[:version-3], True))
            if version < 11:
                self.assertNotIn('app_text_timing', image)
            for other in range(1, 12):
                args = ('app', dict(t=45, version=other), image)
                if other == version:
                    CAPTURE['live'].check_probe_mode(*args)
                else:
                    with self.assertRaises(ValueError):
                        CAPTURE['live'].check_probe_mode(*args)
        for key in (*MODES[:-1], 'muted_adsp', 'audio_workers_disabled'):
            for bad in (False, 1):
                with self.assertRaises(ValueError):
                    self.image(**{key: bad})
        for bad in (0, 1, 1.0, None, 'true', [], {}):
            with self.assertRaises(ValueError):
                self.image(app_text_timing=bad)
        for changes in (dict(extra=' audio=1'), dict(addon_files=['wifi-bin/tb321fu-telemetry27']),
                        dict(variants=dict(live=dict(kernel_args='autoreset=90 tb-g2=2 tb-live=1 tb-fb=3 audio=0')))):
            with self.assertRaises(ValueError):
                self.image(**changes)

    def test_raw_summary_and_legacy(self):
        opts = self.image()
        self.fixture(opts)
        self.assertFalse(summarize(self.capture.folder)['capture_and_probes_ok'])
        ok = record(late=OLD['later'](cpu_mc=55000))
        for row, audio, good in ((ok, 0, True), (ok, 1, False), (dict(ok, cpu_mc=55001), 0, False),
                                 (record(late=OLD['later']()), 0, False),
                                 (stopped('call_timeout', 31, 15), 0, False),
                                 (stopped('done', 17, 17, 'font'), 0, False)):
            self.fixture(opts, row, audio=audio)
            result = summarize(self.capture.folder)
            self.assertIs(result['capture_and_probes_ok'], good)
            self.assertEqual(result['app']['text_timing'], row['text_timing'])
        old = self.image(app_text_timing=False)
        legacy = V10['row'](rate(), cpu_mc=55000)
        self.fixture(old, legacy)
        self.assertTrue(summarize(self.capture.folder)['capture_and_probes_ok'])
        for image, row in ((old, ok), (opts, legacy)):
            self.fixture(image, row)
            with self.assertRaises(ValueError):
                summarize(self.capture.folder)

    def test_replay_rechecks_image_and_raw_types(self):
        opts = self.image()
        for change in (*({key: False} for key in MODES), *({key: 1} for key in MODES),
                       dict(seconds=90), dict(muted_adsp=1), dict(app=False), dict(video=True), dict(frame=True)):
            self.fixture(opts | change, record())
            with self.assertRaises(ValueError):
                summarize(self.capture.folder)
        for value in (False, None, 0.0, 1):
            rec = self.fixture(opts, record())
            rec['probes']['app']['text_timing'][3][1] = value
            self.capture.save('live', rec)
            with self.assertRaises(ValueError):
                summarize(self.capture.folder)


if __name__ == '__main__':
    unittest.main()
