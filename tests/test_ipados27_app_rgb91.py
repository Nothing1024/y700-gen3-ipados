# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic application v20 wire checks. No image decoding or device access."""
import json
from pathlib import Path
import runpy
import unittest


APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
parse_app = runpy.run_path(str(APP / 'protocol.py'))['parse_app']


def line(data):
    return (json.dumps(data, separators=(',', ':')) + '\n').encode('ascii')


def rgb(stage='rgbOK'):
    image = dict(stage=stage, checked=0, changed=0, errors=0, peak_rgb=0,
                 create_us=0, copy_us=0, elapsed_us=0)
    if stage in ('skipped', 'budget', 'stopped', 'exception'):
        return image
    image['elapsed_us'] = 300
    if stage in ('calibration', 'source', 'container'):
        return image
    image['create_us'] = 80
    if stage in ('decode', 'rgbLayout', 'provider'):
        return image
    image['copy_us'] = 120
    if stage in ('rgbOK', 'rgbPixels'):
        image.update(checked=8192, changed=1024, peak_rgb=1)
    if stage == 'rgbPixels':
        image.update(errors=5, peak_rgb=3)
    return image


def packet(stage='rgbOK'):
    """A fresh v20 dictionary. Use line(packet()) for one terminated probe record."""
    path = dict(path='unsatisfied', callbacks=1, cpu_mc=65000, en0='present',
                en0_up=True, en0_running=False, en0_ipv4=False, en0_ipv6=False,
                ipv4=False, ipv6=False, dns=False, uses_wifi=False)
    webp = dict(stage='ok', late=False, checked=512, changed=0, errors=0,
                peak_rgb=0, alpha_errors=0, elapsed_us=100)
    if stage == 'skipped':
        webp.update(stage='budget', late=True, checked=0, elapsed_us=0)
    success = stage == 'rgbOK'
    status = 'ok' if success else 'webp' if stage == 'skipped' else 'heic_rgb'
    return dict(
        version=20, platform='ipados', t=45, status=status, ok=success, **path, late=dict(path, t=55),
        js_ok=True, js_result=774368, rgba_checked=8192, rgba_errors=0, png_bytes=100,
        png_checked=8192, png_errors=0, jpeg_checked=512, jpeg_errors=0, jpeg_max_error=1,
        var_status='unavailable', var_total_mib=None, var_available_mib=None,
        media=dict(status='ok', errno=0, type=128, flags=1),
        mtu=dict(status='ok', errno=0, get=1500, current=1500, min=1500, max=1500),
        suite=dict(ok=True, sqlite=dict(status='ok', rows=2),
                   pdf=dict(status='ok', checked=8192, errors=0),
                   text=dict(status='ok', glyphs=6, missing=0, layout=True)),
        phases={name: dict(state='done', queue_us=2, call_us=1000) for name in ('sqlite', 'pdf', 'text')},
        text_steps=31, orientation=dict(status='ok', checked=1024, errors=0, mask=255, max_error=1),
        power_state=[[t, t*1000, 65000, 55000, 100, 1, 0, 50] for t in range(60, 85, 5)]
                    if success else [None]*5,
        webp=webp, heic_rgb=rgb(stage))


EMPTY = ('skipped', 'budget', 'stopped', 'exception')
PRE_CREATE = ('calibration', 'source', 'container')
PRE_COPY = ('decode', 'rgbLayout', 'provider')
POST_COPY = ('copy', 'length', 'rgbPixels', 'rgbOK')
STAGES = EMPTY + PRE_CREATE + PRE_COPY + POST_COPY
PIXELS = ('checked', 'changed', 'errors', 'peak_rgb')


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
    data['webp'].update(stage='skipped', late=False)
    return data


def legacy(version):
    data = packet()
    del data['heic_rgb']
    data['version'] = version
    if version == 19:
        del data['webp']
        data['text_timing'] = [[10, 20], [20, None], [900, 200], [50, 20], [0, 0]]
    else:
        data['heic'] = dict(data['webp'], checked=8192, changed=1024, peak_rgb=1)
        if version == 18:
            data['heic'].update(create_us=50, fill_rgb=0, fill_alpha=0, fill_rgba=0)
    return data


class AppRGB(unittest.TestCase):
    def accept(self, data):
        self.assertEqual(parse_app(line(data)), data)

    def reject(self, data):
        with self.assertRaises(ValueError):
            parse_app(line(data))

    def test_records_and_nested_types(self):
        for stage in STAGES:
            row = packet(stage)
            self.accept(row)
            for name, original in row['heic_rgb'].items():
                item = row['heic_rgb'].copy()
                del item[name]
                with self.subTest(stage=stage, removed=name):
                    self.reject(dict(row, heic_rgb=item))
                for value in (None, False, True, {}, [], -1, 1.0, str(original) if name != 'stage' else 'ok'):
                    with self.subTest(stage=stage, name=name, value=value):
                        self.reject(dict(row, heic_rgb=dict(item, **{name: value})))
            for key in ('late', 'alpha_errors', 'fill_rgb', 'fill_alpha', 'fill_rgba'):
                self.reject(dict(row, heic_rgb=dict(row['heic_rgb'], **{key: 0})))
        for bad in (None, 0, {}, [], 'rgbOK'):
            self.reject(dict(packet(), heic_rgb=bad))
        raw = line(packet())
        self.assertEqual(parse_app(raw.rjust(4096)), packet())
        for bad in (raw.rjust(4097), raw[:-1], raw + raw, raw[:-1] + b'\r\n',
                    raw.replace(b'"stage":"rgbOK"', b'"stage":"rgbOK","stage":"rgbOK"')):
            with self.assertRaises(ValueError):
                parse_app(bad)

    def test_legacy_separation(self):
        for version in (17, 18, 19):
            old = legacy(version)
            self.accept(old)
            self.reject(dict(old, version=20))
            self.reject(dict(old, heic_rgb=rgb()))
            self.reject(dict(packet(), version=version))
            self.reject(dict(old, ok=False, status='heic_rgb', power_state=[None]*5))
        for key in ('heic', 'text_timing', 'pcm', 'rate', 'planar', 'resume'):
            self.reject(dict(packet(), **{key: None}))
        for key in ('webp', 'heic_rgb', 'orientation', 'power_state', 'text_steps', 'late'):
            data = packet()
            del data[key]
            self.reject(data)
        self.reject(dict(packet('rgbPixels'), status='heic'))
        self.reject(dict(packet('rgbPixels'), status='ok', ok=True))

    def test_stage_boundaries_and_rounded_clocks(self):
        for stage in EMPTY:
            for key in (*PIXELS, 'create_us', 'copy_us', 'elapsed_us'):
                data = packet(stage)
                data['heic_rgb'][key] = 1
                self.reject(data)
        for stage in PRE_CREATE + PRE_COPY + POST_COPY:
            row = packet(stage)
            item = row['heic_rgb']
            for elapsed in (1, 250000):
                create = elapsed if stage in PRE_COPY + POST_COPY else 0
                copy = 1 if stage in POST_COPY else 0
                short = dict(item, elapsed_us=elapsed, create_us=create, copy_us=copy)
                self.accept(dict(row, heic_rgb=short))
                self.reject(dict(row, heic_rgb=dict(short, create_us=elapsed + 1)))
                self.reject(dict(row, heic_rgb=dict(short, copy_us=elapsed + 1)))
            for elapsed in (0, 250001):
                self.reject(dict(row, heic_rgb=dict(item, elapsed_us=elapsed)))
            self.reject(dict(row, heic_rgb=dict(item, create_us=0 if item['create_us'] else 1)))
            self.reject(dict(row, heic_rgb=dict(item, copy_us=0 if item['copy_us'] else 1)))
            if stage in POST_COPY:
                self.accept(dict(row, heic_rgb=dict(item, create_us=1, copy_us=300)))
                self.reject(dict(row, heic_rgb=dict(item, create_us=2, copy_us=300)))
            if stage not in ('rgbPixels', 'rgbOK'):
                for key in PIXELS:
                    self.reject(dict(row, heic_rgb=dict(item, **{key: 1})))
                self.reject(dict(row, heic_rgb=dict(item, checked=8192)))

    def test_fixed_tile_difference_bounds(self):
        # Exact reference triples in AppRGB91.h, ignoring each unused fourth byte.
        targets = ((48, 32, 8), (212, 196, 173), (80, 64, 40), (240, 224, 201),
                   (151, 135, 111), (60, 44, 20), (182, 166, 142), (114, 98, 75))
        channels = [v for tile in targets for v in tile]
        self.assertEqual((min(channels), max(channels)), (8, 240))
        worst = max(abs(v - endpoint) for v in channels for endpoint in (0, 255))
        self.assertEqual(worst, 247)
        for stage, changed, errors, peak in (('rgbOK', 0, 0, 0), ('rgbOK', 8192, 0, 1),
                                            ('rgbPixels', 1, 1, 2), ('rgbPixels', 8192, 8192, worst)):
            row = packet(stage)
            row['heic_rgb'].update(changed=changed, errors=errors, peak_rgb=peak)
            self.accept(row)
            for count in (0, 1, 8191, 8193):
                self.reject(dict(row, heic_rgb=dict(row['heic_rgb'], checked=count)))
        for stage, changed, errors, peak in (('rgbOK', 0, 0, 1), ('rgbOK', 1, 0, 0),
                                            ('rgbOK', 1, 0, 2), ('rgbOK', 1, 1, 2),
                                            ('rgbOK', 8193, 0, 1), ('rgbPixels', 2, 1, 1),
                                            ('rgbPixels', 1, 2, 2), ('rgbPixels', 1, 0, 1),
                                            ('rgbPixels', 1, 0, 3), ('rgbPixels', 1, 1, worst + 1)):
            row = packet(stage)
            row['heic_rgb'].update(changed=changed, errors=errors, peak_rgb=peak)
            self.reject(row)

    def test_webp_and_first_failure(self):
        for stage in STAGES:
            if stage == 'skipped':
                continue
            self.reject(dict(packet('skipped'), heic_rgb=rgb(stage)))
        self.reject(dict(packet('budget'), heic_rgb=rgb('skipped')))
        # The preceding WebP still validates all four components, including alpha.
        failed = packet('skipped')
        failed['webp'].update(stage='pixels', checked=512, late=False, elapsed_us=1,
                              changed=1, errors=1, alpha_errors=1)
        self.accept(failed)
        self.reject(dict(failed, status='heic_rgb'))
        self.reject(dict(failed, webp=dict(failed['webp'], alpha_errors=0)))
        for elapsed in (0, 100001):
            self.reject(dict(packet(), webp=dict(packet()['webp'], elapsed_us=elapsed)))
        x = packet('rgbPixels')
        x.update(status='mtu', mtu=dict(x['mtu'], status='mismatch', get=1499))
        self.accept(x)
        self.reject(dict(x, status='heic_rgb'))
        for reason in ('snapshot', 'thermal'):
            row = inactive(reason)
            self.accept(row)
            self.reject(dict(row, heic_rgb=rgb('budget')))
            self.reject(dict(row, heic_rgb=rgb('rgbOK')))

    def test_early_repeat_and_power_gate(self):
        for t in (45, 50):
            self.accept(dict(packet(), t=t))
            self.accept(dict(packet('budget'), t=t))
        for t in (40, 55, 75, 80):
            self.reject(dict(packet(), t=t))
        for t in (50, 75, 80):
            self.reject(dict(packet(), late=dict(packet()['late'], t=t)))
        self.reject(dict(packet(), late=dict(packet()['late'], cpu_mc=80000)))
        self.reject(dict(packet(), late=None))
        self.accept(dict(packet(), status='repeat', ok=False, late=None, power_state=[None]*5))
        self.accept(dict(packet('budget'), late=None))
        self.reject(dict(packet('budget'), status='repeat', late=None))
        self.reject(dict(packet('rgbPixels'), power_state=packet()['power_state']))
        self.reject(dict(packet(), power_state=[None]*4))


if __name__ == '__main__':
    unittest.main()
