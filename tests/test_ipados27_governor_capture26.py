# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host-only GOV1 replay. No board, network or privileged host operations."""
import copy
import json
from pathlib import Path
import runpy
import socket
import struct
import unittest
from unittest import mock
import zlib

SNS3 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_host_sched26.py')))
live, summarize = (SNS3[k] for k in ('live', 'summarize'))
CPU, SYS = (SNS3['SNS2']['fixture'][k] for k in ('cpu', 'startup'))
TIMES = tuple(range(5, 95, 5))
DEPENDENCIES = ('muted_adsp', 'sensor_stats', 'load_stats', 'kernel_time', 'startup_stats',
                'host_vm', 'host_sched', 'host_sched_on_tick')
INVALID = 'governor_history_invalid'


def packet(raw, *, seq=1, age=123, wrong_anchor=False):
    fields = (seq, age, 5000000, 2, 12000, 1, 1, 5, 0, 0) if seq else (0,)*10
    anchor = int.from_bytes(raw[252:256], 'little') ^ int(wrong_anchor)
    body = b'TBG2GOV1' + raw[8:16] + struct.pack('<11I', *fields, anchor)
    return body + struct.pack('<I', zlib.crc32(body))


class GovernorCapture(unittest.TestCase):
    def setUp(self):
        self.base = SNS3['SchedCapture']()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.root, self.save = self.base.root, self.base.save
        self.opts = self.base.boot.opts | dict(early=True, muted_adsp=True, host_sched_on_tick=True,
                                               governor_stats=True)
        self.save('image', self.opts)
        self.shots = {t: CPU['snapshot'](t, radio={4: 1}) for t in TIMES}
        self.cpu = b''.join(CPU['update'](CPU['packet'](s), {1: 0x32555043, 7: i*1000+1})
                            for i, s in enumerate(self.shots.values()))
        self.startup = b''.join(SYS['packet'](s) for s in self.shots.values())
        self.gov = b''.join(packet(s) for s in self.shots.values())
        self.path = self.root / 'governor_history.bin'

    def capture(self, change=None, *, start=5, early_missing=False, repeat=False):
        times = ([start] if repeat else []) + [t for t in TIMES if t >= start]
        early = b''.join(self.shots[t] if t != 5 or not early_missing else bytes(768) for t in TIMES[:5])
        route = mock.Mock(phase=2, port=4)
        frames = []
        for i, t in enumerate(times):
            raw = self.shots[t]
            frame = raw + SNS3['frame'](raw) + self.cpu + self.startup + self.gov
            self.assertEqual(len(frame), 7936)
            frames.append(('snapshot_governor', change(i, t, frame) if change else frame))
            if t == 30:
                frames.append(('early', early))
        expected = [mock.call(route, name) for name, _ in frames]

        def payload(_, kind):
            name, data = frames.pop(0)
            self.assertEqual(kind, name)
            return data

        route.seen.side_effect = lambda _: setattr(route, 'phase', 2 if frames else -1)
        with (mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=payload) as read,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            result = live.observe_once(route, self.opts, self.root, None)
        self.assertEqual(read.call_args_list, expected)
        self.assertEqual((self.root/'load_history.bin').read_bytes(), self.cpu)
        self.assertEqual((self.root/'startup_history.bin').read_bytes(), self.startup)
        report = summarize(self.root)
        self.assertEqual(report['governor'], result['governor'])
        self.assertFalse(report['faults'])
        self.assertTrue(report['fresh'] and report['silent'])
        if not early_missing:
            self.assertTrue(all(report[k]['complete'] for k in ('sensors','host_vm','host_sched','load','startup')))
        return result, report

    def test_options_and_kernel_binding(self):
        flags = dict(kernel_sha256='b'*64, audio_workers_disabled=True, early_telemetry=True,
                     governor_stats=True, addon_files=['wifi-bin/tb321fu-telemetry27'],
                     **dict.fromkeys(DEPENDENCIES, True))
        args = ('autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 '
                'tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1 tb-go=1')

        def config(cmd=args, **changes):
            self.save('mock_report', flags | changes | dict(variants=dict(live=dict(kernel_args=cmd))))
            return live.config(self.root/'mock_live.img')

        with mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            self.assertIs(config()['governor_stats'], True)
            self.assertNotIn('governor_stats', config(args.replace(' tb-go=1',''), governor_stats=False))
            for key in (*DEPENDENCIES, 'audio_workers_disabled', 'early_telemetry', 'governor_stats'):
                for bad in (False, 1, None):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        config(**{key:bad})
            for bad in ('', 'tb-go=0', 'tb-go=2', 'tb-go=1 tb-go=1', 'tb-go=1 tb-go=0', 'tb-go'):
                with self.assertRaises(ValueError):
                    config(args.replace('tb-go=1',bad))
            for part in args.split():
                with self.assertRaises((ValueError, StopIteration)):
                    config(args.replace(part, 'autoreset=90' if part.startswith('autoreset=') else ''))

    def test_same_route_one_exact_read(self):
        for name, size in (('snapshot',768), ('snapshot_sensors',1024), ('snapshot_load',4480),
                           ('snapshot_startup',6784), ('snapshot_governor',7936)):
            route = mock.Mock()
            route.match.return_value = 42
            with (mock.patch.object(live.usb, 'mux_socket') as mux,
                  mock.patch.object(live.usb, 'call', side_effect=[{}, dict(MessageType='Result',Number=0)]) as ask,
                  mock.patch.object(live.usb, 'exact', return_value=bytes(size)) as exact):
                self.assertEqual(len(live.get_payload(route, name)), size)
            self.assertEqual(mux.call_count, 2)
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
            exact.assert_called_once_with(mock.ANY, size)

    def test_complete_and_strict_raw_replay(self):
        observed, report = self.capture()
        self.assertTrue(report['capture_and_probes_ok'])
        self.assertEqual(self.path.read_bytes(), self.gov)
        self.assertNotIn(INVALID, report['diagnostics'])
        self.assertEqual(report['governor']['window_count'], 1)
        self.assertEqual(report['governor']['samples_s'], list(TIMES))
        for key in (*DEPENDENCIES, 'early', 'governor_stats'):
            for bad in (False, 1):
                self.save('image', self.opts | {key:bad})
                with self.assertRaises(ValueError):
                    summarize(self.root)
        self.save('image', self.opts)
        for bad in (-1, False, None, 0.0):
            self.save('live', dict(observed, read_diagnostics={INVALID:bad}))
            with self.assertRaises(ValueError):
                summarize(self.root)
        for bad in (True, 1.0):
            altered = copy.deepcopy(observed)
            altered['governor']['window_count'] = bad
            self.save('live', altered)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('live', observed)
        for wrong in (bytes(1152), self.gov[:1151], self.gov+bytes(1)):
            self.path.write_bytes(wrong)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.path.unlink()
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_old_mode_rejects_extra_payload_or_flag(self):
        old = self.base.capture()
        self.save('image', self.base.boot.opts)
        self.assertNotIn('governor', summarize(self.root))
        for changes in (dict(governor=None), dict(read_diagnostics={INVALID:0})):
            self.save('live', old | changes)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('live', old)
        self.path.write_bytes(self.gov)
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_corruption_is_independent_and_sticky(self):
        def corrupt(i, t, raw):
            if t == 20:
                return raw[:-1]+bytes([raw[-1]^1])
            if t == 40:
                return raw[:6784]+packet(self.shots[5], age=122)+self.gov[64:]
            return raw
        _, result = self.capture(corrupt)
        self.assertTrue(result['governor']['complete'])
        self.assertEqual(result['diagnostics'], {INVALID:2})
        self.assertFalse(result['capture_and_probes_ok'])

    def test_missing_on_first_reply_can_fill_at_same_tick(self):
        def fill(i, t, raw):
            if not i:
                return raw[:6784]+bytes(1152)
            if i > 1:
                return raw[:6784]+bytes(64)+self.gov[64:]
            return raw
        _, result = self.capture(fill, repeat=True)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(self.path.read_bytes(), self.gov)

    def test_missing_slot_is_not_a_healthy_window(self):
        _, result = self.capture(lambda i,t,raw: raw[:-64]+bytes(64))
        self.assertEqual(result['governor']['missing_s'], [90])
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertNotIn(INVALID, result['diagnostics'])

    def test_unpublished_distinct_from_missing(self):
        unpublished = b''.join(packet(s, seq=0) for s in self.shots.values())
        _, result = self.capture(lambda i,t,raw: raw[:6784]+unpublished)
        self.assertEqual(result['governor']['unpublished_s'], list(TIMES))
        self.assertEqual(result['governor']['missing_s'], [])
        self.assertFalse(result['capture_and_probes_ok'])

    def test_later_primary_anchor_rejects_only_bad_slot(self):
        wrong = packet(self.shots[5], wrong_anchor=True)
        _, result = self.capture(lambda i,t,raw: raw[:6784]+(wrong if not i else bytes(64))+self.gov[64:], start=30)
        self.assertEqual(result['diagnostics'], {INVALID:1})
        self.assertEqual(self.path.read_bytes(), bytes(64)+self.gov[64:])
        self.assertEqual(result['governor']['missing_s'], [5])
        self.assertFalse(result['capture_and_probes_ok'])

    def test_unbound_early_slot_is_retained(self):
        _, result = self.capture(start=30, early_missing=True)
        self.assertEqual(self.path.read_bytes(), self.gov)
        self.assertEqual(result['governor']['unbound_s'], [5])
        self.assertNotIn(INVALID, result['diagnostics'])
        self.assertFalse(result['capture_and_probes_ok'])


if __name__ == '__main__':
    unittest.main()
