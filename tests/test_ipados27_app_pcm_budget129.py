# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure synthetic v9–14 PCM and orientation deadline validation, no frameworks or endpoints."""
import json
from pathlib import Path
import runpy
import unittest

PARSE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27/protocol.py'))['parse_app']


def packet(version, t, remaining=0, pcm='ok'):
    def done(us):
        return dict(state='done', queue_us=100, call_us=us-100)

    # The first pair may take at most 750 ms. A late start uses the same
    # 750 ms for the whole suite, including text and any PCM work.
    text = 500000 if t >= 75 else 1500000
    cap = 750000 if t >= 75 else 2250000
    stages = dict(sqlite=done(100000), pdf=done(cap-text-100000), text=done(text-remaining))
    row = dict(platform='ipados', version=version, status='ok', ok=True, t=t, cpu_mc=62000,
               js_result=774368, js_ok=True, rgba_checked=8192, rgba_errors=0, png_bytes=125,
               png_checked=8192, png_errors=0, path='unsatisfied', callbacks=1, late=None,
               uses_wifi=False, ipv4=False, ipv6=False, dns=False, en0='present', en0_up=True,
               en0_running=False, en0_ipv4=False, en0_ipv6=False, var_status='ok',
               var_total_mib=64000, var_available_mib=8000, jpeg_checked=512, jpeg_errors=0,
               jpeg_max_error=1, media=dict(status='ok', type=128, flags=1, errno=0),
               mtu=dict(status='ok', errno=0, get=1500, current=1500, min=1500, max=1500),
               suite=dict(ok=True, sqlite=dict(status='ok', rows=2),
                          text=dict(status='ok', glyphs=6, missing=0, layout=True),
                          pdf=dict(status='ok', checked=8192, errors=0)),
               text_steps=31, phases=stages)
    if version == 14:
        ok = pcm == 'ok'
        row.update(ok=ok, status='ok' if ok else 'orientation',
                   orientation=dict(status=pcm, mask=255 if ok else 0, checked=1024 if ok else 0,
                                    errors=0, max_error=int(ok)))
    elif version >= 9:
        ok = pcm == 'ok'
        row.update(ok=ok, status='ok' if ok else 'pcm',
                   pcm=dict(status=pcm, code=-50 if pcm == 'create_float' else 0,
                            float_checked=16 if ok else 0, float_errors=0,
                            int_checked=16 if ok else 0, int_errors=0))
        def follow(n, **extra):
            return dict(status='ok' if ok else 'skipped', code=0, passes=2 if ok else 0,
                        checked=n if ok else 0, errors=0, **extra)
        if version >= 10:
            row['rate'] = follow(960)
        if version >= 11:
            row['text_timing'] = [[1, None] for _ in range(5)]
        if version >= 12:
            row['planar'] = follow(256, blocks=12 if ok else 0)
        if version >= 13:
            row['resume'] = follow(882, partial=0)
    return row


def parse(obj):
    return PARSE((json.dumps(obj, separators=(',', ':')) + '\n').encode('ascii'))


class PcmDeadline(unittest.TestCase):
    def test_completed_or_attempted_pcm_requires_some_remaining_time(self):
        for version in range(9, 14):
            for t in (45, 50, 55, 75, 80, 85):
                for pcm in ('ok', 'create_float'):
                    with self.subTest(version=version, t=t, pcm=pcm), self.assertRaises(ValueError):
                        parse(packet(version, t, pcm=pcm))

    def test_allow_budget_and_a_nonzero_remainder(self):
        for version in range(9, 14):
            for t in (45, 50, 55, 75, 80, 85):
                for left, pcm in ((0, 'budget'), (1, 'ok'), (1, 'create_float'), (100000, 'budget')):
                    row = packet(version, t, left, pcm)
                    self.assertEqual(parse(row), row)

    def test_budgeted_text_skips_pcm_and_old_boundary_stays_valid(self):
        for t in (45, 75):
            old = packet(8, t)
            self.assertEqual(parse(old), old)
            row = packet(13, t, pcm='skipped')
            row.update(status='suite', text_steps=0, text_timing=[None]*5)
            row['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
            row['phases']['text'].update(state='not_started', queue_us=None, call_us=None)
            self.assertEqual(parse(row), row)


class OrientationDeadline(unittest.TestCase):
    def test_image_stage_uses_the_same_absolute_deadline(self):
        for t in (45, 50, 55, 75, 80, 85):
            for state in ('ok', 'source', 'pixels'):
                def report(left):
                    row = packet(14, t, left, state)
                    if state == 'pixels':
                        row['orientation'].update(checked=128, errors=1, max_error=4)
                    return row
                with self.subTest(t=t, state=state), self.assertRaises(ValueError):
                    parse(report(0))
                self.assertEqual(parse(report(1)), report(1))
            row = packet(14, t, 0, 'budget')
            self.assertEqual(parse(row), row)

    def test_stopped_image_stage_keeps_skip_and_empty_duration(self):
        for t in (45, 85):
            row = packet(14, t, 0, 'skipped')
            row.update(status='suite', text_steps=0)
            row['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
            row['phases']['text'].update(state='not_started', queue_us=None, call_us=None)
            self.assertEqual(parse(row), row)


if __name__ == '__main__':
    unittest.main()
