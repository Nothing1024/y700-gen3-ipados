# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v12 packet tests. Reuse the v11 synthetic fixture, never run a toolchain."""
import json
from pathlib import Path
import runpy
import unittest


V11 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_full720_26.py')))
PARSE, MEMORY, BLOCKS, STEPS, line = (V11[k] for k in ('PARSE', 'MEMORY', 'BLOCKS', 'STEPS', 'line'))
STRIPE = 1280 * 180 * 4
FRAME = 4 * STRIPE
STOPS = ('readback', 'unpack', 'metal', 'timeout', 'thermal', 'snapshot')


def prefix(last='done', **kwargs):
    return V11['prefix'](12, last, **kwargs)


def failed(r):
    return next(row for row in r['clips'] + r['baseline'] if row['failed_frame'] >= 0)


def report(stop=None, offset=0, *, stage='readback', stripes=1):
    r = V11['report'](11, stop, offset)
    r['version'] = 12
    for c in r['clips']:
        n = c['drawn']
        c.update(notify_calls=4*n, max_notify_us=2500 if n else 0)
    if stop:
        r.update(status=stage, stage='driver' if stage == 'metal' else 'ok')
        c = failed(r)
        c.update(stage=stage, checked=c['drawn']*FRAME + stripes*STRIPE,
                 mismatches=STRIPE if stage == 'readback' else 0)
    return r


def upper_bound():
    # Saturate widths even where two values cannot both be large. Include
    # all 24 progress lines and the final newline at the largest v12 widths.
    r = json.loads(V11['upper_bound']().splitlines()[-1])
    r['version'] = 12
    for c in r['clips'] + r['baseline']:
        c['mismatches'] = STRIPE
    for c in r['clips']:
        c.update(notify_immediate=120, notify_fallback=120)
    return prefix(sample=(55,150000,-40000), us=37999999) + line(r)


class Striped(unittest.TestCase):
    def test_complete_and_legacy(self):
        r = report()
        data = prefix() + line(r)
        self.assertEqual(PARSE(data), r)
        self.assertEqual(tuple(MEMORY(data)), STEPS)
        for rows in (r['clips'], r['baseline']):
            self.assertEqual(sum(c['drawn'] for c in rows), 60)
            self.assertEqual(sum(c['checked'] for c in rows), 221184000)
        self.assertEqual(sum(c['notify_calls'] for c in r['clips']), 240)
        for v in (9, 10, 11):
            old = V11['report'](v)
            self.assertEqual(PARSE(V11['prefix'](v) + line(old)), old)
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(old))
            with self.assertRaises(ValueError):
                PARSE(V11['prefix'](v) + line(r))
        with self.assertRaises(ValueError):
            PARSE(prefix() + line(dict(r, color_us=[[0]*5]*2)))
        with self.assertRaises(ValueError):
            PARSE(prefix() + line(dict(V11['report'](9), version=12)))
        self.assertTrue(V11['WIRE']['_parse_stream'](
            prefix(host=True, sample=(0,0,0), us=7999999) +
            line(dict(r, platform='macos', t=0, cpu_mc=0, gpu_mc=0)), host=True)['ok'])

    def test_every_failure_and_stripe(self):
        for stop in BLOCKS:
            raw = prefix(stop)
            for offset in range(15):
                for stage in STOPS:
                    for j in range(4):
                        count = j + int(stage == 'readback')
                        r = report(stop, offset, stage=stage, stripes=count)
                        self.assertEqual(PARSE(raw + line(r)), r)
                        c = failed(r)
                        self.assertEqual(c['failed_frame'], c['drawn'])
                        # Only bytes advance. Crediting the next frame's
                        # CRC would conceal a failed or unverified stripe.
                        c['readback_crc32'] = V11['WIRE']['FULL_RGBA_PREFIX'][c['codec']-264][c['drawn']+1]
                        with self.assertRaises(ValueError):
                            PARSE(raw + line(r))

    def test_stripe_boundary_rejections(self):
        for stop in BLOCKS:
            raw = prefix(stop)
            for stage in STOPS:
                minimum = STRIPE if stage == 'readback' else 0
                for extra in (-STRIPE, minimum-1, minimum+1, minimum+FRAME, FRAME+STRIPE, 1 << 32):
                    r = report(stop, 14, stage=stage)
                    c = failed(r)
                    c['checked'] = c['drawn']*FRAME + extra
                    with self.assertRaises(ValueError):
                        PARSE(raw + line(r))
                for mismatch in ((0, STRIPE+1, FRAME, True, -1) if stage == 'readback' else (1, True, -1)):
                    r = report(stop, 14, stage=stage)
                    failed(r)['mismatches'] = mismatch
                    with self.assertRaises(ValueError):
                        PARSE(raw + line(r))
                r = report(stop, 14, stage=stage)
                failed(r)['failed_frame'] = -1
                with self.assertRaises(ValueError):
                    PARSE(raw + line(r))
            # A v11 record still requires a whole failed image on readback.
            for count in (1, 2, 3):
                r = V11['report'](11, stop, 14)
                c = failed(r)
                c.update(checked=c['drawn']*FRAME + count*STRIPE, mismatches=1)
                with self.assertRaises(ValueError):
                    PARSE(V11['prefix'](11, stop) + line(r))
        final = report(BLOCKS[-1], 14, stripes=4)
        last = failed(final)
        last['mismatches'] = 1
        self.assertEqual((last['checked'], last['drawn']), (110592000, 29))
        self.assertFalse(PARSE(prefix(BLOCKS[-1]) + line(final))['ok'])

    def test_no_partial_bytes_before_drawing_or_on_inactive_rows(self):
        for i in range(2):
            for j in range(30):
                for stage in ('convert', 'pack', 'timeout'):
                    step, r = V11['during_decode'](i, j, stage)
                    r['version'] = 12
                    if stage == 'timeout':
                        for group in ('clips', 'baseline'):
                            r[group][i]['failed_frame'] = j
                    raw = prefix(step)
                    self.assertEqual(PARSE(raw + line(r)), r)
                    for group in ('clips', 'baseline'):
                        r[group][i]['checked'] = STRIPE
                    with self.assertRaises(ValueError):
                        PARSE(raw + line(r))
        for stop in (None, *BLOCKS):
            r = report(stop)
            raw = prefix(stop or 'done')
            for c in r['clips'] + r['baseline']:
                if c['failed_frame'] < 0:
                    c['checked'] += STRIPE
                    with self.assertRaises(ValueError):
                        PARSE(raw + line(r))
                    c['checked'] -= STRIPE
        # All sources packed, but no drawing block has started.
        r = report(BLOCKS[0], stage='timeout', stripes=0)
        r['stage'] = 'idle'
        failed(r).update(stage='prepared', failed_frame=-1, draw_us=0)
        self.assertEqual(PARSE(prefix('closed') + line(r)), r)
        for group in ('clips', 'baseline'):
            r[group][1].update(stage='timeout', failed_frame=0, checked=STRIPE)
        with self.assertRaises(ValueError):
            PARSE(prefix('hevc-29') + line(r))

    def test_command_counts_and_no_incomplete_timings(self):
        for values in (dict(notify_calls=7680),
                       dict(notify_timeouts=120, notify_fallback=120),
                       dict(notify_immediate=120, notify_calls=0, max_notify_us=0, notify_us=0),
                       dict(notify_immediate=100, notify_calls=20, notify_timeouts=20, notify_fallback=20,
                            max_notify_us=15000)):
            r = report()
            r['clips'][0].update(values)
            self.assertTrue(PARSE(prefix() + line(r))['ok'])
        for values in (dict(notify_calls=119), dict(notify_calls=7681), dict(notify_timeouts=1),
                       dict(notify_immediate=121), dict(notify_fallback=121), dict(notify_us=420001),
                       dict(notify_immediate=1, notify_timeouts=120, notify_fallback=120)):
            r = report()
            r['clips'][1].update(values)
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(r))
        stop = 'notify264-0'
        for key in ('notify_calls', 'notify_immediate', 'notify_fallback', 'notify_timeouts',
                    'notify_us', 'max_notify_us', 'prep_us', 'submit_us', 'wait_us', 'verify_us',
                    'slow_frames', 'max_draw_us', 'max_metal_us', 'slow_metal_frames'):
            r = report(stop, stripes=4)
            c = failed(r)
            self.assertEqual((c['drawn'], c['draw_us']), (0,1))
            c[key] = 1
            with self.assertRaises(ValueError):
                PARSE(prefix(stop) + line(r))
        r = report(stop, 1, stripes=3)
        c = failed(r)
        c.update(notify_immediate=5, notify_calls=0, notify_us=0, max_notify_us=0)
        with self.assertRaises(ValueError):
            PARSE(prefix(stop) + line(r))

    def test_per_frame_metal_and_work_limits(self):
        stop = BLOCKS[0]
        r = report(stop, 1, stripes=4)
        c = failed(r)
        c.update(max_metal_us=999999, wait_us=995999, max_draw_us=1100000, draw_us=1100001,
                 slow_frames=1, slow_metal_frames=1)
        self.assertEqual(PARSE(prefix(stop) + line(r)), r)
        c.update(max_metal_us=1000000, wait_us=996000)
        with self.assertRaises(ValueError):
            PARSE(prefix(stop) + line(r))
        self.assertTrue(PARSE(prefix() + line(dict(report(), elapsed_us=5999999)))['ok'])
        for elapsed in (2739999, 6000000, 38000000):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))
        for sample in ((40,1,1), (45,80000,1), (45,1,80000), (55,0,0)):
            with self.assertRaises(ValueError):
                PARSE(prefix(sample=sample))

    def test_progress_and_maximum_packet(self):
        for stop in STEPS:
            data = prefix(stop)
            self.assertEqual(PARSE(data)['status'], 'interrupted')
            self.assertNotIn('clips', PARSE(data))
            self.assertEqual(tuple(MEMORY(data)), STEPS[:STEPS.index(stop)+1])
        for step in BLOCKS:
            raw = prefix(step) + line(report(step, stage='metal', stripes=3))
            with self.assertRaises(ValueError):
                PARSE(raw.replace(step.encode(), b'wrong'))
        data = prefix() + line(report())
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertEqual(PARSE(data.rjust(4096)), report())
        for bad in (data.rjust(4097), data.replace(b'"v":12', b'"v":11', 1),
                    data.replace(b'"us":25000000', b'"us":38000000', 1), data[:-1]):
            with self.assertRaises(ValueError):
                PARSE(bad)


if __name__ == '__main__':
    unittest.main()
