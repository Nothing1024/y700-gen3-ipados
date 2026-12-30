# SPDX-License-Identifier: BSD-2-Clause-Patent
"""IDL2 is an explicit option sharing IDL1's length, never a format guess."""
import copy
import json
from pathlib import Path
import runpy
import struct
import unittest
from unittest.mock import Mock, patch
import zlib

C = runpy.run_path(str(Path(__file__).with_name('test_ipados27_idle_detail_capture26.py')))
B = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_commit_capture47.py')))
PAIR = '--idle-pairs'
FLAGS = [*B['ARGS'], PAIR]


def row(magic, raw, words):
    body = magic + raw[8:16] + struct.pack('<10I', *words) + raw[252:256]
    return body + struct.pack('<I', zlib.crc32(body))


def pairs(anchor):
    # Cores 5 and 6 have opposite orders. Only CPU5's endpoints
    # satisfy the bound. The incomplete events are on the same tick.
    return row(b'TBG2IDL2', anchor, [1, 0x2000, 0x4060, 2, 30, 0x2060, 54, 2, 0x60, 44])


def gov(anchor):
    return row(b'TBG2GOV1', anchor, [1, 123, 5000000, 4, 10, 2, 0, 0, 0, 1])


class PairCapture(unittest.TestCase):
    def test_gate_and_image(self):
        case = B['T']['TimingPack']()
        case.setUpClass()
        for field in ('--idle-detail', '--thermal-peaks', '--governor-stats'):
            case.reject([x for x in FLAGS if x != field])
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path/'bin/tb321fu-telemetry27'))
        base = case.gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0 tb-bm\0 TBG2BTT2\0 TBG2BTT3\0'
        with patch.object(case.gate, 'SILENT_KERNEL', base), self.assertRaisesRegex(SystemExit, 'adjacent idle'):
            case.harness.simulate(case, FLAGS, reader=reader, peaks_kernel=True)
        reader.assert_not_called()
        with patch.object(case.gate, 'SILENT_KERNEL', base + b' TBG2IDL2\0'):
            _, report, opts = case.harness.simulate(case, FLAGS, reader=reader, peaks_kernel=True)
        for info in (report, opts):
            for flag in ('idle_pairs', 'idle_detail', 'bt_timing', 'bt_accept', 'bt_commit', 'thermal_runs'):
                self.assertIs(info[flag], True)
        self.assertNotIn('idle_pairs', reader.call_args.kwargs)
        line = report['variants']['live']['kernel_args']
        self.assertEqual([x for x in line.split() if x.startswith('tb-gi')], ['tb-gi=2'])
        features = case.gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        required = ' '.join(f'{k}={v}' for k, v in case.gate.REQUIRED.items())
        case.gate.validate_args(required + ' ' + line, init=False, features=features, allow_audio=True)

        def invalid(report):
            with (patch.object(Path, 'read_bytes', return_value=json.dumps(report).encode()),
                  self.assertRaises(ValueError)):
                case.live.config(Path('mock_live.img'))

        for bad in (None, False, 1, 0, 'yes'):
            invalid(dict(report, idle_pairs=bad))
            invalid(dict(report, idle_detail=bad))
        for token in ('tb-gi=1', 'tb-gi=2 tb-gi=2', 'tb-gi=3', 'tb-gi=02', ''):
            modified = copy.deepcopy(report)
            modified['variants']['live']['kernel_args'] = line.replace('tb-gi=2', token)
            invalid(modified)
        for bad in (None, 1, True):
            with self.assertRaises(ValueError):
                case.pack['stage_live_tools']([], None, video=False, idle_pairs=bad)

    def fixture(self):
        case = C['IdleCapture']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.opts['idle_pairs'] = True
        case.save('image', case.opts)
        case.detail = b''.join(pairs(a) for a in case.base.shots.values())
        case.base.gov = b''.join(gov(a) for a in case.base.shots.values())
        return case

    def test_published_and_downgrade(self):
        case = self.fixture()
        live, replay = case.capture()
        self.assertTrue(replay['capture_and_probes_ok'])
        self.assertEqual(live['idle_detail'], replay['idle_detail'])
        w, = replay['idle_detail']['windows']
        self.assertEqual(w['regress_then_outside_mask'], 32)
        self.assertEqual(w['outside_then_regress_mask'], 64)
        self.assertEqual(w['regress_then_outside_bounded_mask'], 32)
        self.assertEqual(w['outside_then_regress_bounded_mask'], 0)
        self.assertEqual((w['unavailable_mask'], w['regressed_mask'], w['outside_mask']), (0, 96, 96))
        self.assertEqual(case.path.read_bytes(), case.detail)
        case.save('image', dict(case.opts, idle_pairs=False))
        with self.assertRaises(ValueError):
            C['summarize'](case.root)
        case.save('image', case.opts)
        case.path.write_bytes(b''.join(C['idle'](a) for a in case.base.shots.values()))
        with self.assertRaises(ValueError):
            C['summarize'](case.root)

    def test_one_wrong_magic_cannot_be_repaired_away(self):
        case = self.fixture()
        old = b''.join(C['idle'](a) for a in case.base.shots.values())

        def mismatch(i, t, raw):
            return raw[:-len(old)] + old if t == 30 else raw

        _, result = case.capture(mismatch)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertGreater(result['diagnostics'][C['ERROR']], 0)
        self.assertTrue(result['idle_detail']['complete'])
        self.assertEqual(case.path.read_bytes(), case.detail)
