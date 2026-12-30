# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v21 app packets. No media framework, device or network required."""
import json
import math
from pathlib import Path
import runpy
import unittest


APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
parse_app = runpy.run_path(str(APP / 'protocol.py'))['parse_app']
EMPTY = ('skipped', 'budget', 'stopped', 'exception')
PREP = ('source', 'type', 'count', 'decode', 'layout', 'memory', 'context', 'render', 'guard')
STAGES = EMPTY + PREP + ('ok', 'pixels')


def line(data):
    return (json.dumps(data, separators=(',', ':')) + '\n').encode('ascii')


def packet(stage='ok'):
    """Fresh v21 wire dictionary. A skipped JPEG follows a failed orientation check."""
    path = dict(path='unsatisfied', callbacks=1, cpu_mc=65000, en0='present',
                en0_up=True, en0_running=False, en0_ipv4=False, en0_ipv6=False,
                ipv4=False, ipv6=False, dns=False, uses_wifi=False)
    image = dict(stage=stage, checked=8192 if stage in ('ok', 'pixels') else 0,
                 errors=1 if stage == 'pixels' else 0, alpha_errors=0,
                 peak_rgb=4 if stage == 'pixels' else 1 if stage == 'ok' else 0,
                 elapsed_us=0 if stage in EMPTY else 300)
    success = stage == 'ok'
    status = 'ok' if success else 'orientation' if stage == 'skipped' else 'jpeg420'
    orientation = (dict(status='budget', checked=0, errors=0, mask=0, max_error=0)
                   if stage == 'skipped' else dict(status='ok', checked=1024, errors=0, mask=255, max_error=1))
    return dict(
        version=21, platform='ipados', t=45, status=status, ok=success, **path, late=dict(path, t=55),
        js_ok=True, js_result=774368, rgba_checked=8192, rgba_errors=0, png_bytes=100,
        png_checked=8192, png_errors=0, jpeg_checked=512, jpeg_errors=0, jpeg_max_error=1,
        var_status='unavailable', var_total_mib=None, var_available_mib=None,
        media=dict(status='ok', errno=0, type=128, flags=1),
        mtu=dict(status='ok', errno=0, get=1500, current=1500, min=1500, max=1500),
        suite=dict(ok=True, sqlite=dict(status='ok', rows=2),
                   pdf=dict(status='ok', checked=8192, errors=0),
                   text=dict(status='ok', glyphs=6, missing=0, layout=True)),
        phases={name: dict(state='done', queue_us=2, call_us=1000) for name in ('sqlite', 'pdf', 'text')},
        text_steps=31, orientation=orientation, jpeg420=image,
        power_state=[[t, t*1000, 65000, 55000, 100, 1, 0, 50] for t in range(60, 85, 5)]
                    if success else [None]*5)


def inactive(reason):
    data = packet('skipped')
    data.update(status=reason, t=85 if reason == 'thermal' else 0,
                cpu_mc=80000 if reason == 'thermal' else 0,
                late=None, path='skipped', callbacks=0, en0='skipped', en0_up=False,
                js_ok=False, js_result=0, rgba_checked=0, png_bytes=0, png_checked=0,
                jpeg_checked=0, jpeg_max_error=0, var_status='skipped',
                media=dict(status='skipped', errno=0, type=None, flags=None),
                mtu=dict(status='skipped', errno=0, get=None, current=None, min=None, max=None),
                suite=dict(ok=False, sqlite=dict(status='skipped', rows=0),
                           pdf=dict(status='skipped', checked=0, errors=0),
                           text=dict(status='skipped', glyphs=0, missing=0, layout=False)),
                phases={k: dict(state='skipped', queue_us=None, call_us=None) for k in data['phases']},
                text_steps=0, orientation=dict(status='skipped', mask=0, checked=0, errors=0, max_error=0))
    return data


class AppJPEG420(unittest.TestCase):
    def accept(self, row):
        self.assertEqual(parse_app(line(row)), row)

    def reject(self, row):
        with self.assertRaises(ValueError):
            parse_app(line(row))

    def test_exact_fields_types_and_single_line(self):
        for stage in STAGES:
            row = packet(stage)
            self.accept(row)
            for field in row['jpeg420']:
                short = row['jpeg420'].copy()
                del short[field]
                self.reject(dict(row, jpeg420=short))
                for value in (None, True, False, [], {}, -1, 0.0, '1'):
                    with self.subTest(stage=stage, field=field, value=value):
                        self.reject(dict(row, jpeg420=dict(short, **{field: value})))
        for invalid in (None, {}, [], 0, 'ok', dict(packet()['jpeg420'], late=False),
                        dict(packet()['jpeg420'], changed=100), dict(packet()['jpeg420'], stage='timeout')):
            self.reject(dict(packet(), jpeg420=invalid))
        raw = line(packet())
        self.assertEqual(parse_app(raw.rjust(4096)), packet())
        for bad in (raw.rjust(4097), raw[:-1], raw + raw, raw[:-1] + b'\r\n',
                    raw.replace(b'"stage":"ok"', b'"stage":"ok","stage":"ok"')):
            with self.assertRaises(ValueError):
                parse_app(bad)

    def test_measurement_publication(self):
        for stage in STAGES:
            row = packet(stage)
            item = row['jpeg420']
            if stage in EMPTY:
                for key in item.keys() - {'stage'}:
                    self.reject(dict(row, jpeg420=dict(item, **{key: 1})))
                continue
            for elapsed in (1, 100000):
                self.accept(dict(row, jpeg420=dict(item, elapsed_us=elapsed)))
            for elapsed in (0, 100001):
                self.reject(dict(row, jpeg420=dict(item, elapsed_us=elapsed)))
            if stage in PREP:
                for key in item.keys() - {'stage', 'elapsed_us'}:
                    self.reject(dict(row, jpeg420=dict(item, **{key: 1})))
                self.reject(dict(row, jpeg420=dict(item, checked=8192)))
            else:
                for checked in (0, 1, 8191, 8193):
                    self.reject(dict(row, jpeg420=dict(item, checked=checked)))

    def test_serial_budget_and_missing_times(self):
        for t, cap in ((45, 2250000), (55, 2250000), (75, 750000), (85, 750000)):
            for stage in ('ok', 'guard', 'pixels'):
                row = packet(stage)
                row['t'] = t
                if t >= 55:
                    row.update(late=None, ok=False, power_state=[None]*5,
                               status='repeat' if stage == 'ok' else 'jpeg420')
                # Queue time is part of the shared deadline. The rounded
                # sum may reach it exactly, but never one microsecond more.
                row['jpeg420']['elapsed_us'] = 100000
                row['phases']['sqlite'].update(queue_us=300000, call_us=50000)
                row['phases']['pdf'].update(queue_us=100000, call_us=200000)
                row['phases']['text'].update(queue_us=0, call_us=cap-750000)
                self.accept(row)
                row['phases']['pdf']['queue_us'] += 1
                self.reject(row)
                row['jpeg420']['elapsed_us'] -= 1
                self.accept(row)
                row['phases']['text']['call_us'] = None
                self.reject(row)
        # Missing phase durations are legal when work never started. Do
        # not treat a skipped orientation as a completed JPEG operation.
        row = packet('skipped')
        row.update(status='suite', text_steps=0)
        row['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
        row['phases']['text'].update(state='not_started', queue_us=None, call_us=None)
        row['orientation']['status'] = 'skipped'
        self.accept(row)
        self.reject(dict(row, jpeg420=packet('source')['jpeg420']))

    def test_reference_extrema_and_error_union(self):
        # Independently recover the two nonzero AC terms, not the device's lookup table.
        wave = [math.cos((2*i+1)*math.pi/16) for i in range(8)]
        residual = [round((48*x + 32*y)/(4*math.sqrt(2))) for y in wave for x in wave]
        cb, cr = 113-128, 137-128
        offsets = (round(1.402*cr), round(-.344136*cb - .714136*cr), round(1.772*cb))
        rgb = [mean + delta + k for mean in (48, 192, 72, 208, 128, 56, 160, 100)
               for delta in residual for k in offsets]
        self.assertEqual((min(rgb), max(rgb)), (7, 235))
        peak = max(max(rgb), 255-min(rgb))
        for stage in ('ok', 'pixels'):
            row = packet(stage)
            for count, alpha, diff in ((0, 0, 0), (0, 0, 3), (1, 1, 0), (8192, 8192, 3),
                                       (1, 0, 4), (1, 1, peak), (8192, 42, peak)):
                case = dict(row, jpeg420=dict(row['jpeg420'], errors=count, alpha_errors=alpha, peak_rgb=diff))
                (self.accept if bool(count) == (stage == 'pixels') else self.reject)(case)
            for count, alpha, diff in ((0, 0, 4), (1, 0, 3), (2, 1, 0), (1, 2, 4),
                                       (8193, 0, 4), (1, 0, peak+1)):
                self.reject(dict(row, jpeg420=dict(row['jpeg420'], errors=count, alpha_errors=alpha, peak_rgb=diff)))

    def test_orientation_and_inactive_probe(self):
        skipped = packet('skipped')
        for reason in ('thermal', 'snapshot'):
            row = inactive(reason)
            self.accept(row)
            self.reject(dict(row, jpeg420=packet('stopped')['jpeg420']))
            self.reject(dict(row, jpeg420=packet()['jpeg420']))
        for stage in STAGES[1:]:
            self.reject(dict(skipped, jpeg420=packet(stage)['jpeg420']))
        self.reject(dict(packet('source'), jpeg420=skipped['jpeg420']))
        self.reject(dict(skipped, status='jpeg420'))

    def test_failure_priority_and_power(self):
        for stage in STAGES[1:]:
            row = packet(stage)
            failed = dict(row, ok=False, power_state=[None]*5)
            self.reject(dict(failed, status='jpeg420' if stage == 'ok' else 'repeat'))
            early = dict(failed, status='jpeg', jpeg_errors=1, jpeg_max_error=4, late=None)
            self.accept(early)
            self.reject(dict(early, status='jpeg420'))
            suite = dict(row['suite'], ok=False, sqlite=dict(status='open', rows=0))
            self.accept(dict(failed, suite=suite, status='suite'))
            mtu = dict(row['mtu'], get=1400, status='mismatch')
            self.accept(dict(failed, mtu=mtu, status='mtu'))
            self.reject(dict(failed, mtu=mtu, status='jpeg420'))
            self.accept(dict(failed, late=None, status='repeat' if stage == 'ok' else 'jpeg420'))
            if stage != 'ok':
                self.reject(dict(row, power_state=packet()['power_state']))
                self.reject(dict(row, ok=True, status='ok'))
        self.accept(dict(packet(), t=50))
        self.accept(dict(packet(), power_state=[None]*5))
        self.reject(dict(packet(), t=55))
        self.reject(dict(packet('budget'), late=dict(packet()['late'], t=75)))
        self.reject(dict(packet(), late=None))
        self.reject(dict(packet('guard'), status='repeat', late=None))

    def test_v16_fields_only_and_no_legacy_jpeg420(self):
        row = packet()
        old = dict(row, version=16)
        del old['jpeg420']
        self.accept(old)
        self.reject(dict(old, version=21))
        self.reject(dict(old, ok=False, status='jpeg420', power_state=[None]*5))
        for v in range(1, 21):
            self.reject(dict(row, version=v))
        for key in ('jpeg_checked', 'orientation', 'power_state', 'late', 'text_steps'):
            missing = packet()
            del missing[key]
            self.reject(missing)
        for key in ('webp', 'heic', 'heic_rgb', 'text_timing', 'pcm', 'rate', 'planar', 'resume'):
            self.reject(dict(row, **{key: None}))


if __name__ == '__main__':
    unittest.main()
