# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic SUM4/AUX5/RAD1 + SNS1 through the normal single-boot validator."""
import json
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import unittest
import zlib

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / 'scripts'))
from tb321fu_ipados27_results import DECODER, summarize
import tb321fu_ipados27_backlight as trace
from tb321fu_ipados27_sensor_stats import decode, summarize_counts

fixture = runpy.run_path(str(here / 'test_ipados27_results25.py'))


def record(words):
    data = struct.pack('<63I', *words)
    return data + struct.pack('<I', zlib.crc32(data))


def sample(t, level=1380, writes=1, stage=4, off=0, asleep=0, clipped=0, panel=120007, elapsed=None):
    blob = fixture['snapshot'](t, aux={'panel_mHz': panel})
    p, a, r = [list(struct.unpack_from('<63I', blob, i)) for i in (0, 256, 512)]
    p[3] = a[3] = r[3] = elapsed if elapsed is not None else 1000 * t
    # Fixed SUM4 locations from tb_daily_pack. Do not use the decoder's field order here.
    p[46] = (off << 8) | (asleep << 25) | (clipped << 26)
    p[55] = (stage & 255) << 8
    p[56] = level | (writes << 16)
    p[57] = t
    p[14] = p[13] = t
    raw = record(p)
    a[62] = r[62] = struct.unpack_from('<I', raw, 252)[0]
    return raw + record(a) + record(r)


def sns(blob, count, error=0):
    w = [0] * 63
    w[:4] = struct.unpack('<4I', b'TBG2SNS1' + blob[8:16])
    w[4] = error
    if not error:
        w[5], w[10], w[11] = count, 1, 1
    w[62] = struct.unpack_from('<I', blob, 252)[0]
    return record(w)


class BacklightTrace(unittest.TestCase):
    def setUp(self):
        self.f = fixture['Results']()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def projected(self):
        return summarize(self.f.folder, backlight_only=True)

    def test_history_unchanged_and_no_other_fields(self):
        frames = [sample(80), sample(85, off=1, asleep=0, panel=0), sample(90, writes=2)]
        self.f.save('image', dict(seconds=95, inert_marker='exclude-me'))
        old = self.f.capture(*frames)
        self.assertTrue(old['capture_and_probes_ok'])
        self.assertNotIn('backlight', old)
        projected = self.projected()
        self.assertEqual(old, summarize(self.f.folder))
        self.assertEqual(set(projected), {'schema', 'capture_and_probes_ok', 'observations'})
        self.assertNotIn('exclude-me', json.dumps(projected))
        self.assertTrue(projected['capture_and_probes_ok'])
        a, b, c = projected['observations']
        self.assertEqual(a, dict(t=80, sampleCount=16, elapsedMs=80000, maxGapMs=5000,
                                 bl=4, brightness=1380, blWrites=1, panelOff=0, asleep=0, pairClipped=0,
                                 touchFrames=80, fp16Latch=80, timing_valid=True, panel_mHz=120007,
                                 alsReadError=None, alsEvents=None, alsQueued=None))
        self.assertEqual([b[k] for k in ('brightness', 'blWrites', 'panelOff', 'asleep', 'panel_mHz')],
                         [1380, 1, 1, 0, 0])
        self.assertEqual((c['brightness'], c['blWrites']), (1380, 2))
        report = trace.describe(projected)
        self.assertEqual([v['write_delta'] for v in report['intervals']], [0, 1])
        self.assertEqual(set(report['unmeasured']), {'backlight_enabled', 'emitted_light',
                                                      'manual_adjustment', 'automatic_adjustment'})
        for invalid in (1, None, 'yes'):
            with self.assertRaises(ValueError):
                summarize(self.f.folder, backlight_only=invalid)

    def test_interval_exclusions_are_not_zero_writes(self):
        self.f.capture(sample(85), sample(90, writes=2))
        src = self.projected()
        a, b = src['observations']
        for change, reason in [
            (dict(t=95, sampleCount=19, elapsedMs=95000), 'missing_primary'),
            (dict(bl=-43), 'worker_not_active'), (dict(bl=3), 'driver_stage_changed'),
            (dict(elapsedMs=89949), 'clock_gap'), (dict(maxGapMs=6000), 'clock_gap'),
            (dict(maxGapMs=65535), 'timing_unknown'),
            (dict(elapsedMs=90001, timing_valid=False), 'timing_unknown'),
            (dict(brightness=0), 'level_unconfirmed'), (dict(panelOff=1), 'panel_signal_conflict'),
            (dict(pairClipped=1), 'packed_field_clipped'), (dict(blWrites=65535), 'write_counter_at_limit'),
            (dict(blWrites=1, brightness=1111), 'level_changed_without_observed_write'),
            *(({k: 0}, 'counter_decreased') for k in ('blWrites', 'touchFrames', 'fp16Latch'))]:
            with self.subTest(change=change):
                one, = trace.describe(dict(src, observations=[a, dict(b, **change)]))['intervals']
                self.assertIsNone(one['write_delta'])
                self.assertIn(reason, one['exclusions'])
        one, = trace.describe(dict(src, capture_and_probes_ok=False))['intervals']
        self.assertIsNone(one['write_delta'])
        for elapsed in (89950, 89999, 90000):
            one, = trace.describe(dict(src, observations=[a, dict(b, elapsedMs=elapsed)]))['intervals']
            self.assertEqual(one['write_delta'], 1)

    def test_absence_partial_als_and_privacy(self):
        self.f.capture(sample(85), sample(90))
        src = self.projected()
        a, b = src['observations']
        first = dict(a, alsReadError=0, alsQueued=1, alsEvents=10)
        second = dict(b, alsReadError=0, alsQueued=1, alsEvents=0)
        one, = trace.describe(dict(src, observations=[first, second]))['intervals']
        self.assertIsNone(one['write_delta'])
        self.assertEqual(trace.describe(dict(src, observations=[a]))['intervals'], [])
        for points in ([], [a, a], [b, a], [a, dict(b, elapsedMs=84000, timing_valid=False)],
                       [dict(a, alsEvents=0)], [dict(a, alsReadError=0, alsEvents=2)],
                       [dict(a, brightness=None)], [dict(a, bl=True)], [dict(a, asleep=0.0)],
                       [dict(a, extra='exclude-me')], [{k: v for k, v in a.items() if k != 'panelOff'}]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                trace.describe(dict(src, observations=points))
        for raw in (json.dumps(dict(src, extra='exclude-me')), '{"schema":1,"schema":1}', ' ' * 65537):
            bad = subprocess.run([sys.executable, '-B', trace.__file__], input=raw,
                                 text=True, capture_output=True, timeout=10)
            self.assertEqual((bad.returncode, bad.stdout), (2, ''))
            self.assertNotIn('exclude-me', bad.stderr)

    def test_single_boot_numeric_cli(self):
        self.f.capture(sample(85), sample(90))
        script = here.parent / 'scripts' / 'tb321fu_ipados27_results.py'
        def invoke(*folders):
            return subprocess.run([sys.executable, '-B', str(script), '--backlight-only', *folders],
                                  text=True, capture_output=True, timeout=15)
        out = invoke(self.f.folder)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), self.projected())
        checked = subprocess.run([sys.executable, '-B', trace.__file__], input=out.stdout,
                                 text=True, capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(checked.stdout), trace.describe(self.projected()))
        self.f.capture(sample(85, clipped=1), sample(90))
        self.assertEqual(invoke(self.f.folder).returncode, 1)
        for args in ((self.f.folder, self.f.folder), (self.f.folder / 'exclude-me',)):
            bad = invoke(*args)
            self.assertEqual((bad.returncode, bad.stdout), (2, ''))
            self.assertNotIn('exclude-me', bad.stderr)

    def test_signed_stage_truncation_and_failed_capture_are_preserved(self):
        old = self.f.capture(sample(80, level=0, stage=-43, elapsed=60),
                             sample(90, writes=65535, asleep=1, clipped=1, panel=0))
        self.assertFalse(old['capture_and_probes_ok'])
        self.assertFalse(self.projected()['capture_and_probes_ok'])
        a, b = self.projected()['observations']
        self.assertEqual((a['bl'], a['brightness'], a['timing_valid']), (-43, 0, False))
        self.assertEqual((b['blWrites'], b['pairClipped'], b['asleep'], b['panelOff']), (65535, 1, 1, 0))

    def test_counter_binding_zero_error_and_missing_are_distinct(self):
        frames = [sample(t) for t in (75, 80, 85, 90)]
        self.f.capture(*frames)
        self.f.save('image', dict(seconds=95, sensor_stats=True))
        points = []
        for blob, count, error in zip(frames[1:], (0, 0, 100), (0, 2, 0)):
            packet = sns(blob, count, error)
            point = decode(packet, blob)
            points.append(point)
            (self.f.folder / f"sns{point['t']:03}.bin").write_bytes(packet)
        self.f.save('live', dict(snapshots=[DECODER['decode_live'](b) for b in frames],
                                 sensors=summarize_counts(points, 95), read_diagnostics={}))
        result = self.projected()
        self.assertEqual([(r['alsEvents'], r['alsReadError'], r['alsQueued']) for r in result['observations']],
                         [(None, None, None), (0, 0, 1), (None, 2, None), (100, 0, 1)])
        self.assertTrue(result['capture_and_probes_ok'])
        (self.f.folder / 'sns090.bin').write_bytes(sns(sample(90, level=999), 100))
        with self.assertRaises(ValueError):
            self.projected()

    def test_crc_aux_binding_and_live_rechecks_still_required(self):
        a, b = sample(85), sample(90)
        self.f.capture(a, b)
        path = self.f.folder / 't090.bin'
        for bad in (b[:227] + bytes([b[227] ^ 1]) + b[228:],
                    b[:256] + sample(90, level=999)[256:], sample(90, level=999)):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                self.projected()


if __name__ == '__main__':
    unittest.main()
