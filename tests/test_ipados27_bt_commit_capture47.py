# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The BTT3 batch mark belongs to the first acceptance only."""
import copy
import json
from pathlib import Path
import runpy
import socket
import unittest
from unittest.mock import ANY, Mock, patch

Q = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_accept_capture45.py')))
T, KEY, update, triple = (Q[k] for k in ('T', 'KEY', 'update', 'triple'))
TIMING = Q['TIMING']
BATCH = TIMING.BTT3
ARGS = [*Q['ARGS'], '--bt-commit']
COMMIT = 'first_ext_commit_us'
UNKNOWN = 'commit_unknown'


def packet(anchor):
    queue = Q['packet'](anchor)
    t = int.from_bytes(anchor[8:12], 'little')
    return update(b'TBG2BTT3' + queue[8:32] + bytes(4) + queue[32:], {8: 17200099 if t >= 20 else 0})


class BatchWire(unittest.TestCase):
    def test_known_unknown_and_before_start(self):
        self.assertEqual((BATCH.ROW_BYTES, BATCH.HISTORY_BYTES), (48, 864))
        self.assertEqual(BATCH.FIELDS, (*TIMING.BTT2.FIELDS, COMMIT))
        origin = triple(20)
        raw = packet(origin)
        # Only the linked pair has an ordering constraint. The first TX
        # and OK counters can describe different commands from this batch.
        for accept, commit, flags in ((0, 0, 0), (55, 55, 0), (19999999, 80000, 0), (20000999, 20000999, 0),
                                      (44, 0, 16), (0, 0, 24), (0, 0, 40), (77, 0, 32)):
            r = BATCH.decode(update(raw, {7: accept, 8: commit, 9: flags}), origin)
            s = BATCH.summarize_rows([r], 95)
            self.assertEqual(r[COMMIT], commit)
            self.assertEqual(r[UNKNOWN], flags >> 5)
            self.assertEqual(s[UNKNOWN], flags >> 5)
            self.assertEqual(s['pre_start_mask'], flags & 31)
            self.assertEqual(COMMIT in s['first_seen_s'], bool(commit or flags & 16))
            self.assertEqual(COMMIT in s['unobserved'], not (commit or flags & 16))
            self.assertEqual(s['timestamps_us'].get(COMMIT), commit or None)
        self.assertEqual(BATCH.summarize_rows([], 95)[UNKNOWN], 0)
        for accept, commit, flags in ((0, 1, 0), (11, 12, 0), (11, 0, 0), (11, 1, 16), (0, 1, 8),
                                      (99, 1, 32), (0, 0, 32), (0, 0, 8), (0, 0, 16), (0, 0, 56),
                                      (99, 0, 48), (0, 0, 64), (0, 0, 0x80000000), (20001000, 1, 0)):
            with self.assertRaises(ValueError):
                BATCH.decode(update(raw, {7: accept, 8: commit, 9: flags}), origin)
        for wrong in (None, False, 0.0, -1, 2, 1 << 31):
            r = BATCH.decode(raw, origin)
            r[UNKNOWN] = wrong
            with self.assertRaises(ValueError):
                BATCH.summarize_rows([r], 95)
        for data in (Q['packet'](origin), raw[4:], raw+bytes(1), update(raw, {10: 0}), raw[:-4]+bytes(4)):
            with self.assertRaises(ValueError):
                BATCH.decode(data, origin)
        for legacy in (TIMING.BTT1, TIMING.BTT2):
            with self.assertRaises(ValueError):
                legacy.decode(raw, origin)

    def test_immutable_first_batch(self):
        a, b = triple(20), triple(25)
        known = [BATCH.decode(packet(u), u) for u in (a, b)]
        unknown = [BATCH.decode(update(packet(u), {8: 0, 9: 32}), u) for u in (a, b)]
        for rows in (known, unknown):
            BATCH.summarize_rows(rows, 95)
        for bad in ([known[0], unknown[1]], [unknown[0], known[1]],
                    [known[0], dict(known[1], first_ext_commit_us=17000000)],
                    [unknown[0], dict(unknown[1], pre_start_mask=16, commit_unknown=0)]):
            with self.assertRaises(ValueError):
                BATCH.summarize_rows(bad, 95)

    def test_explicit_options_and_kernel(self):
        case = T['TimingPack']()
        case.setUpClass()
        for missing in ('--bt-accept', '--bt-timing', '--thermal-runs'):
            case.reject([a for a in ARGS if a != missing])
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path/'bin/tb321fu-telemetry27'))
        base = case.gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0 tb-bm\0 TBG2BTT2\0'
        with patch.object(case.gate, 'SILENT_KERNEL', base), self.assertRaisesRegex(SystemExit, 'batch history'):
            case.harness.simulate(case, ARGS, reader=reader, peaks_kernel=True)
        reader.assert_not_called()
        with patch.object(case.gate, 'SILENT_KERNEL', base + b' TBG2BTT3\0'):
            _, report, opts = case.harness.simulate(case, ARGS, reader=reader, peaks_kernel=True)
        for flag in ('bt_timing', 'bt_accept', 'bt_commit'):
            for obj in (reader.call_args.kwargs, report, opts):
                self.assertIs(obj[flag], True)
        line = report['variants']['live']['kernel_args']
        self.assertEqual([a for a in line.split() if a.startswith('tb-bm')], ['tb-bm=3'])
        # The pack fixture mocks the image builder. Exercise its final
        # argument contract as well, with the usual mandatory prefix.
        features = case.gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        required = ' '.join(f'{k}={v}' for k, v in case.gate.REQUIRED.items())
        case.gate.validate_args(required + ' ' + line, init=False, features=features, allow_audio=True)


        def reject(data):
            with (patch.object(Path, 'read_bytes', return_value=json.dumps(data).encode()),
                  self.assertRaises(ValueError)):
                case.live.config(Path('mock_live.img'))

        for bad in (None, 1, 0, False, 'yes'):
            reject(dict(report, bt_commit=bad))
            reject(dict(report, bt_accept=bad))
        for bad in ('tb-bm=1', 'tb-bm=2', 'tb-bm=4', 'tb-bm=3 tb-bm=2', 'tb-bm=03', ''):
            changed = copy.deepcopy(report)
            changed['variants']['live']['kernel_args'] = line.replace('tb-bm=3', bad)
            reject(changed)
        for bad in (None, 1, True):
            with self.assertRaises(ValueError):
                case.pack['stage_live_tools']([], None, video=False, bt_commit=bad)


class BatchCapture(unittest.TestCase):
    def setUp(self):
        case = T['TimingCapture']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case = case
        case.runs.opts = dict(case.runs.opts, bt_accept=True, bt_commit=True)
        case.save('image', case.runs.opts)
        self.history = b''.join(packet(s) for s in case.runs.base.shots.values())

    def test_one_receive_and_strict_replay(self):
        live = T['THERMAL']['live']
        route = Mock()
        route.match.return_value = 42
        with (patch.object(live.usb, 'mux_socket') as mux,
              patch.object(live.usb, 'call', side_effect=[{}, dict(MessageType='Result', Number=0)]) as ask,
              patch.object(live.usb, 'exact', return_value=bytes(12256)) as read):
            self.assertEqual(len(live.get_payload(route, 'snapshot_bt_commit')), 12256)
            read.assert_called_once_with(ANY, 12256)
            self.assertEqual((mux.call_count, ask.call_count), (2, 2))
            self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
        case = self.case
        observed, result = case.runs.capture(timing=self.history)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(observed[KEY], result[KEY])
        self.assertEqual(result[KEY]['timestamps_us'][COMMIT], 17200099)
        self.assertEqual(case.path.read_bytes(), self.history)
        for bad in (False, None, 1, 0, 'yes'):
            case.save('image', dict(case.runs.opts, bt_commit=bad))
            with self.assertRaises(ValueError):
                T['THERMAL']['summarize'](case.root)
        case.save('image', case.runs.opts)
        case.path.write_bytes(b''.join(Q['packet'](s) for s in case.runs.base.shots.values()))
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
