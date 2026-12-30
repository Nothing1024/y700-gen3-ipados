# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT2 is explicit. BTT1 archives, timing landmarks and receive sizes stay distinct."""
from pathlib import Path
import copy
import json
import runpy
import socket
import unittest
from unittest.mock import ANY, Mock, patch


T = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_timing_capture26.py')))
TIMING = T['HOST']['timing']
QUEUE = TIMING.BTT2
update = T['HOST']['update']
triple = T['HOST']['triple']
KEY = T['KEY']
ARGS = [*T['FLAGS'], T['OPTION'], '--bt-accept']


def packet(anchor):
    t = int.from_bytes(anchor[8:12], 'little')
    ms = int.from_bytes(anchor[12:16], 'little')
    primary = int.from_bytes(anchor[252:256], 'little')
    return update(b'TBG2BTT2' + bytes(36), {2: t, 3: ms, 4: 5200000 if t >= 10 else 0,
        5: 18300001 if t >= 20 else 0, 6: 18301001 if t >= 20 else 0,
        7: 17200123 if t >= 20 else 0, 9: primary})


class QueueWire(unittest.TestCase):
    def test_exact_format_and_origin(self):
        self.assertEqual((QUEUE.ROW_BYTES, QUEUE.HISTORY_BYTES), (44, 792))
        self.assertEqual(QUEUE.FIELDS, (*TIMING.FIELDS, 'first_ext_accept_us'))
        anchor = triple(20)
        raw = packet(anchor)
        result = QUEUE.decode(raw, anchor)
        self.assertEqual(result['first_ext_accept_us'], 17200123)
        self.assertEqual(QUEUE.decode(update(raw, {7: 20000999}), anchor)['first_ext_accept_us'], 20000999)
        before = QUEUE.decode(update(raw, {7: 0, 8: 8}), anchor)
        summary = QUEUE.summarize_rows([before], 95)
        self.assertEqual(summary['pre_start_mask'], 8)
        self.assertEqual(summary['first_seen_s']['first_ext_accept_us'], 20)
        self.assertNotIn('first_ext_accept_us', summary['timestamps_us'])
        with self.assertRaises(ValueError):
            TIMING.decode(raw, anchor)
        for bad in (raw[:-1], raw + bytes(1), raw[:40], b'TBG2BTT1'+raw[8:], raw[:-4]+bytes(4),
                    update(raw, {7: 20001000}), update(raw, {8: 8}), update(raw, {8: 16}),
                    update(raw, {9: 1})):
            with self.assertRaises(ValueError):
                QUEUE.decode(bad, anchor)
        for field in ('first_ext_accept_us', 'pre_start_mask'):
            with self.assertRaises(ValueError):
                QUEUE.summarize_rows([result | {field: True}], 95)
        for val in (0, 1, 17200124):
            with self.assertRaises(ValueError):
                QUEUE.summarize_rows([result, dict(result, first_ext_accept_us=val, t=25, elapsed_ms=25000)], 95)

    def test_merge_without_downgrade(self):
        h = b''.join(packet(triple(t)) for t in T['TIMES'])
        prefix = QUEUE.merge(QUEUE.EMPTY, h, 15)
        self.assertEqual(prefix, h[:132] + bytes(15*44))
        self.assertEqual(QUEUE.merge(prefix, h, 90), h)
        for wrong in (TIMING.EMPTY, h[:-4], h + bytes(4)):
            with self.assertRaises(ValueError):
                QUEUE.merge(QUEUE.EMPTY, wrong, 90)
        for wrong in (update(h[:44], {7: 1}), update(h[:44], {2: 10})):
            with self.assertRaises(ValueError):
                QUEUE.merge(prefix, wrong + h[44:], 90)


class QueuePack(unittest.TestCase):
    def test_required_kernel_and_options(self):
        fixture = T['TimingPack']()
        fixture.setUpClass()
        gate = fixture.gate
        for missing in ARGS[:-1]:
            fixture.reject([a for a in ARGS if a != missing])
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path/'bin/tb321fu-telemetry27'))
        original = gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0 tb-bm\0'
        with patch.object(gate, 'SILENT_KERNEL', original), self.assertRaisesRegex(SystemExit, 'queue history'):
            fixture.harness.simulate(fixture, ARGS, reader=reader, peaks_kernel=True)
        reader.assert_not_called()
        with patch.object(gate, 'SILENT_KERNEL', original + b' TBG2BTT2\0'):
            _, report, opts = fixture.harness.simulate(fixture, ARGS, reader=reader, peaks_kernel=True)
        for row in (reader.call_args.kwargs, report, opts):
            for flag in ('thermal_runs', 'bt_timing', 'bt_accept'):
                self.assertIs(row[flag], True)
        line = report['variants']['live']['kernel_args']
        self.assertEqual([arg for arg in line.split() if arg.startswith('tb-bm')], ['tb-bm=2'])

        def reject(data):
            with (patch.object(fixture.live, 'verify_live_image', return_value='a'*64),
                  patch.object(Path, 'read_bytes', return_value=json.dumps(data).encode()),
                  self.assertRaises(ValueError)):
                fixture.live.config(Path('mock_live.img'))

        for bad in (None, 1, 0, False, 'yes'):
            reject(dict(report, bt_accept=bad))
        for bad in ('tb-bm=1', 'tb-bm=3', 'tb-bm=2 tb-bm=1', 'tb-bm=02', ''):
            changed = copy.deepcopy(report)
            changed['variants']['live']['kernel_args'] = line.replace('tb-bm=2', bad)
            reject(changed)
        for bad in (None, 1, True):
            with self.assertRaises(ValueError):
                fixture.pack['stage_live_tools']([], None, video=False, bt_accept=bad)


class QueueCapture(unittest.TestCase):
    def setUp(self):
        case = T['TimingCapture']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case = case
        case.runs.opts = dict(case.runs.opts, bt_accept=True)
        case.save('image', case.runs.opts)
        self.history = b''.join(packet(s) for s in case.runs.base.shots.values())

    def test_one_receive_and_strict_replay(self):
        live = T['THERMAL']['live']
        route = Mock()
        route.match.return_value = 42
        with (patch.object(live.usb, 'mux_socket') as mux,
              patch.object(live.usb, 'call', side_effect=[{}, dict(MessageType='Result', Number=0)]) as ask,
              patch.object(live.usb, 'exact', return_value=bytes(12184)) as read):
            self.assertEqual(len(live.get_payload(route, 'snapshot_bt_accept')), 12184)
            read.assert_called_once_with(ANY, 12184)
            self.assertEqual((mux.call_count, ask.call_count), (2, 2))
            self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
        case = self.case
        observed, result = case.runs.capture(timing=self.history)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(observed[KEY], result[KEY])
        self.assertEqual(result[KEY]['timestamps_us']['first_ext_accept_us'], 17200123)
        self.assertEqual(case.path.read_bytes(), self.history)
        self.assertEqual(case.runs.path.read_bytes(), case.runs.detail)
        for bad in (False, None, 1, 0, 'yes'):
            case.save('image', dict(case.runs.opts, bt_accept=bad))
            with self.assertRaises(ValueError):
                T['THERMAL']['summarize'](case.root)
        case.save('image', case.runs.opts)
        case.path.write_bytes(case.timing)
        with self.assertRaises(ValueError):
            T['THERMAL']['summarize'](case.root)

    def test_bad_read_preserves_old_histories_but_cannot_pass(self):
        def damaged(i, t, data):
            if t == 30:
                return data[:11392] + self.case.timing
            return data
        _, result = self.case.runs.capture(damaged, timing=self.history)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertGreater(result['diagnostics'][T['ERROR']], 0)
        self.assertTrue(result[KEY]['complete'])
        self.assertEqual(self.case.runs.path.read_bytes(), self.case.runs.detail)


if __name__ == '__main__':
    unittest.main()
