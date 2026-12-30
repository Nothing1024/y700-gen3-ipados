# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Observe and replay the optional 6784-byte fixed boot snapshot."""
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
import tb321fu_ipados27_gate2 as gate
from tb321fu_ipados27_results import summarize

cpu = runpy.run_path(str(TESTS / 'test_ipados27_load_stats26.py'))
startup = runpy.run_path(str(TESTS / 'test_ipados27_startup_stats26.py'))
counts = runpy.run_path(str(TESTS / 'test_ipados27_sensor_counts26.py'))['counts']


class StartupCapture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.opts = dict(seconds=95, load_stats=True, kernel_time=True, sensor_stats=True,
                         startup_stats=True, video=False, perf=False)
        for name in ('before', 'after'):
            (self.root / (name + '.json')).write_text(json.dumps(dict(build='24A446', ok=True,
                sda17_header_matches_backup=True, data=dict(generation=1, seed_identity_sha256='test',
                                                           pages=45, present_pages=20))))
        (self.root / 'image.json').write_text(json.dumps(self.opts))

    def capture(self, corrupt=False):
        route = mock.Mock(phase=2, port=4)
        shots = [cpu['snapshot'](t, radio={4: 1}) for t in range(5, 95, 5)]
        data = b''.join(cpu['update'](cpu['packet'](raw), {1: 0x32555043, 7: i*1000+1})
                        for i, raw in enumerate(shots))
        tail = b''.join(startup['packet'](raw) for raw in shots)
        frames = [raw + counts(raw) + data + tail for raw in shots]
        self.assertEqual(len(frames[0]), 6784)
        frames.insert(0, shots[0] + counts(shots[0]) + bytes(5760))
        if corrupt:
            frames[1] = frames[1][:-1] + bytes([frames[1][-1] ^ 1])
        route.seen.side_effect = lambda _: setattr(route, 'phase', 2 if frames else -1)
        with (mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=lambda *_: frames.pop(0)) as read,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            result = live.observe_once(route, self.opts, self.root, None)
        self.assertEqual(read.call_args_list, [mock.call(route, 'snapshot_startup')] * 19)
        self.assertEqual((self.root / 'load_history.bin').read_bytes(), data)
        self.assertEqual((self.root / 'startup_history.bin').read_bytes(), tail)
        self.assertTrue(result['load']['complete'] and result['startup']['complete'])
        return result

    def test_complete_replay(self):
        live_result = self.capture()
        result = summarize(self.root)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(result['startup'], live_result['startup'])
        file = self.root / 'startup_history.bin'
        file.write_bytes(bytes(2304))
        with self.assertRaisesRegex(ValueError, 'differ'):
            summarize(self.root)
        file.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing'):
            summarize(self.root)

    def test_bad_then_recovered_keeps_failure(self):
        live_result = self.capture(corrupt=True)
        self.assertEqual(live_result['read_diagnostics']['startup_history_invalid'], 1)
        self.assertFalse(summarize(self.root)['capture_and_probes_ok'])

    def test_flags(self):
        with self.assertRaises(ValueError):
            gate.validate_extra(['tb-su=1'])
        flags = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                     early_telemetry=True, load_stats=True, sensor_stats=True, kernel_time=True,
                     startup_stats=True, addon_files=['wifi-bin/tb321fu-telemetry27'])
        args = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1'
        with mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            for cmd, change in ((args, {}), (args, dict(startup_stats=1)), (args, dict(startup_stats=False)),
                                (args.replace('tb-kt=1', ''), dict(kernel_time=False)),
                                (args.replace('tb-su=1', ''), {}), (args+' tb-su=1', {})):
                (self.root/'t_report.json').write_text(json.dumps(dict(flags, **change,
                                                        variants=dict(live=dict(kernel_args=cmd)))))
                if change or cmd != args:
                    with self.assertRaises(ValueError):
                        live.config(self.root/'t_live.img')
                else:
                    self.assertTrue(live.config(self.root/'t_live.img')['startup_stats'])
