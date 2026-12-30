# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the observer on synthetic data without a USB connection."""
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / 'scripts'))
import tb321fu_ipados27_live as live

fixtures = runpy.run_path(str(TESTS / 'test_ipados27_sensor_counts26.py'))
snapshot, counts = fixtures['snapshot'], fixtures['counts']


def damaged(raw, position):
    copy = bytearray(raw)
    copy[position] ^= 1
    return bytes(copy)


class SnapshotStages(unittest.TestCase):
    def observe(self, frames, **options):
        route = mock.Mock(phase=2, port=4)
        def seen(node):
            if route.seen.call_count > len(frames):
                route.phase = -1
        route.seen.side_effect = seen
        with (tempfile.TemporaryDirectory() as td,
              mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=frames) as receive,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'),
              mock.patch('builtins.print')):
            root = Path(td)
            result = live.observe_once(route, dict(seconds=95, video=False, perf=False, **options), root, None)
            self.assertEqual(receive.call_count, len(frames))
            return result, {p.name: p.read_bytes() for p in root.glob('*.bin')}

    def test_success_and_normal_wait_have_no_extended_output(self):
        a, b = snapshot(85), snapshot(90)
        result, files = self.observe([None, a, a, b])
        self.assertNotIn('snapshot_errors', result)
        self.assertEqual(result['read_diagnostics'], {'snapshot_wait': 1})
        self.assertEqual(files, {'t085.bin': a, 't090.bin': b})
        self.assertTrue(result['fresh'])

    def test_three_crc_failures_and_cross_binding_no_false_rows(self):
        a, b = snapshot(85), snapshot(90)
        frames = [damaged(a, x) for x in (0, 257, 767)] + [a[:512] + b[512:], b[:-1], b]
        result, files = self.observe(frames)
        self.assertEqual(result['snapshot_errors'], {
            k: dict(count=1, first_after_s=0, last_after_s=0)
            for k in ('primary_crc', 'aux_crc', 'radio_crc', 'binding', 'size')})
        self.assertEqual(result['read_diagnostics'], {'snapshot_ValueError': 5})
        self.assertEqual(files, {'t090.bin': b})
        self.assertFalse(result['fresh'])

    def test_repeated_transport_errors_no_payload_or_exception_detail(self):
        a, b = snapshot(85), snapshot(90)
        err = ValueError('PRIVATE/12345')
        result, files = self.observe([err] * 10 + [a, err, b, err, a])
        self.assertEqual(result['snapshot_errors'], {
            'transport': dict(count=12, first_after_s=0, last_after_s=90),
            'order': dict(count=1, first_after_s=90, last_after_s=90)})
        self.assertNotIn('PRIVATE', json.dumps(result))
        self.assertEqual(result['read_diagnostics'], {'snapshot_ValueError': 13})
        self.assertEqual(files, {'t085.bin': a, 't090.bin': b})

    def test_sensor_failure_and_changed_retry_preserve_original(self):
        a, b, changed = snapshot(85), snapshot(90), snapshot(85, failed_scans=1)
        miss = counts(a, w4=4, **{f'w{i}': 0 for i in range(5, 17)})
        result, files = self.observe([a + miss, a + damaged(counts(a), 130), changed + counts(changed),
                                      a + counts(a), b + counts(b)], sensor_stats=True)
        self.assertEqual(result['snapshot_errors'], {
            k: dict(count=1, first_after_s=85, last_after_s=85) for k in ('sensors', 'repeat')})
        self.assertEqual(result['read_diagnostics'], {'snapshot_ValueError': 2})
        self.assertEqual(files, {'t085.bin': a, 'sns085.bin': counts(a), 't090.bin': b, 'sns090.bin': counts(b)})
        self.assertTrue(result['fresh'])

    def test_disk_failure_does_not_advance_or_disclose_path(self):
        a, b = snapshot(85), snapshot(90)
        write = Path.write_bytes
        def fail_once(p, raw):
            if raw == a:
                raise OSError('PRIVATE/FILENAME')
            return write(p, raw)
        with mock.patch.object(Path, 'write_bytes', fail_once):
            result, files = self.observe([a, b])
        self.assertEqual(result['snapshot_errors'], {
            'primary_write': dict(count=1, first_after_s=0, last_after_s=0)})
        self.assertEqual(result['read_diagnostics'], {'snapshot_OSError': 1})
        self.assertNotIn('PRIVATE', json.dumps(result))
        self.assertEqual(files, {'t090.bin': b})
        self.assertFalse(result['fresh'])
