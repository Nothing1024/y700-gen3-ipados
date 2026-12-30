# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay fixed synthetic 9016-byte packets. No real device or transport."""
import copy
from pathlib import Path
import runpy
import socket
import struct
import unittest
from unittest import mock
import zlib

GOV = runpy.run_path(str(Path(__file__).with_name('test_ipados27_governor_capture26.py')))
live, summarize, TIMES, SNS3 = (GOV[k] for k in ('live', 'summarize', 'TIMES', 'SNS3'))
ERROR = 'thermal_peaks_history_invalid'


def packet(raw, generation, peak=78000, *, bad_anchor=False):
    anchor = int.from_bytes(raw[252:256], 'little') ^ int(bad_anchor)
    values = [peak]*8 if generation else [0]*8
    body = b'TBG2TMP1' + raw[8:16] + struct.pack('<I8iI', generation, *values, anchor)
    return body + struct.pack('<I', zlib.crc32(body))


class PeakCapture(unittest.TestCase):
    def setUp(self):
        self.base = GOV['GovernorCapture']()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.root, self.save = self.base.root, self.base.save
        self.opts = self.base.opts | dict(thermal_peaks=True)
        self.save('image', self.opts)
        self.path = self.root/'thermal_peaks_history.bin'

    def capture(self, change=None, *, start=5, missing_anchor=False, unpublished=False, repeat=False):
        b = self.base
        shots = {}
        for t, raw in b.shots.items():
            aux = GOV['CPU']['update'](raw[256:512], {48:2, 49:0 if unpublished else t})
            shots[t] = raw[:256] + aux + raw[512:]
        thermal = b''.join(packet(s, 0 if unpublished else t) for t,s in shots.items())
        requests = []
        for i,t in enumerate(([start] if repeat else [])+[t for t in TIMES if t >= start]):
            data = shots[t] + SNS3['frame'](shots[t]) + b.cpu + b.startup + b.gov + thermal
            self.assertEqual(len(data), 9016)
            requests.append(('snapshot_thermal_peaks', change(i,t,data) if change else data))
            if t == 30:
                early = b''.join(bytes(768) if missing_anchor and k == 5 else shots[k] for k in TIMES[:5])
                requests.append(('early', early))
        route = mock.Mock(phase=2, port=4)
        route.seen.side_effect = lambda _: setattr(route, 'phase', 2 if requests else -1)
        expected = [mock.call(route, kind) for kind, _ in requests]
        with (mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=lambda *_: requests.pop(0)[1]) as read,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            result = live.observe_once(route, self.opts, self.root, None)
        self.assertEqual(read.call_args_list, expected)
        self.assertEqual((self.root/'load_history.bin').read_bytes(), b.cpu)
        self.assertEqual((self.root/'startup_history.bin').read_bytes(), b.startup)
        report = summarize(self.root)
        self.assertFalse(report['faults'])
        self.assertTrue(report['fresh'] and report['silent'])
        for name in ('governor','thermal_peaks'):
            self.assertEqual(report[name], result[name])
        if not missing_anchor:
            self.assertTrue(all(report[k]['complete'] for k in ('sensors','host_sched','host_vm','load','startup')))
        return result, report

    def test_image_flags_and_exact_kernel_option(self):
        args = ('autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 '
                'tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1 tb-go=1')
        options = dict(early_telemetry=True, audio_workers_disabled=True, kernel_sha256='a'*64,
                       addon_files=['wifi-bin/tb321fu-telemetry27'], governor_stats=True,
                       **dict.fromkeys(GOV['DEPENDENCIES'], True))

        def parse(cmd, **changes):
            self.save('mock_report', options | changes | dict(variants=dict(live=dict(kernel_args=cmd))))
            return live.config(self.root/'mock_live.img')

        with mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            self.assertNotIn('thermal_peaks', parse(args))
            self.assertNotIn('thermal_peaks', parse(args, thermal_peaks=False))
            valid = args + ' tb-tp=1'
            self.assertIs(parse(valid, thermal_peaks=True)['thermal_peaks'], True)
            for bad in (False, 1, 0, None, 'true'):
                with self.assertRaises(ValueError):
                    parse(valid, thermal_peaks=bad)
            for suffix in ('', ' tb-tp', ' tb-tp=0', ' tb-tp=2', ' tb-tp=1 tb-tp=1', ' tb-tp=1 tb-tp=0'):
                with self.assertRaises(ValueError):
                    parse(args + suffix, thermal_peaks=True)
            for key in ('governor_stats', 'early_telemetry', 'audio_workers_disabled', *GOV['DEPENDENCIES']):
                with self.assertRaises(ValueError):
                    parse(valid, thermal_peaks=True, **{key:False})
            with self.assertRaises(ValueError):
                parse(valid.replace('tb-go=1',''), thermal_peaks=True, governor_stats=False)

    def test_same_port_one_exact_read(self):
        route = mock.Mock()
        route.match.return_value = 42
        with (mock.patch.object(live.usb, 'mux_socket') as mux,
              mock.patch.object(live.usb, 'call', side_effect=[{}, dict(MessageType='Result',Number=0)]) as ask,
              mock.patch.object(live.usb, 'exact', return_value=bytes(9016)) as read):
            self.assertEqual(len(live.get_payload(route, 'snapshot_thermal_peaks')), 9016)
        self.assertEqual((mux.call_count, ask.call_count), (2,2))
        self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
        read.assert_called_once_with(mock.ANY, 9016)

    def test_strict_replay_and_independent_peaks(self):
        observed, r = self.capture()
        self.assertTrue(r['capture_and_probes_ok'])
        self.assertEqual(self.path.stat().st_size, 1080)
        self.assertEqual(self.base.path.read_bytes(), self.base.gov)
        self.assertEqual(r['sampled_peaks']['cpuMaxMC']['milliC'], 55000)
        self.assertEqual(r['thermal_peaks']['cpu_peak_mc'], 78000)
        self.assertEqual(r['thermal_peaks']['gpu_peak_mc'], 78000)
        # Only the exact TMP1 archive may bypass the tNNN.bin file-name check.
        extra = self.root/'thermal_other.bin'
        extra.write_bytes((self.root/'t090.bin').read_bytes())
        with self.assertRaises(ValueError):
            summarize(self.root)
        extra.unlink()
        for opts in (dict(thermal_peaks=False), dict(thermal_peaks=1), dict(governor_stats=False), dict(seconds=90)):
            self.save('image', self.opts | opts)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('image', self.opts)
        for value in (-1, False, None, 0.0):
            self.save('live', observed | dict(read_diagnostics={ERROR:value}))
            with self.assertRaises(ValueError):
                summarize(self.root)
        bad = copy.deepcopy(observed)
        bad['thermal_peaks']['cpu_peak_mc'] = 78000.0
        self.save('live', bad)
        with self.assertRaises(ValueError):
            summarize(self.root)
        self.save('live', observed)
        for data in (bytes(1080), bytes(1079), bytes(1081)):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.path.unlink()
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_legacy_governor_rejects_extra_files_and_fields(self):
        self.save('image', self.base.opts)
        observed, r = self.base.capture()
        self.assertNotIn('thermal_peaks', r)
        for bad in (dict(thermal_peaks=None), dict(read_diagnostics={ERROR:0})):
            self.save('live', observed | bad)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('live', observed)
        self.path.write_bytes(bytes(1080))
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_corrupt_governor_does_not_discard_thermal(self):
        def corrupt(i,t,raw):
            return raw[:7935]+bytes([raw[7935]^1])+raw[7936:]
        _, r = self.capture(corrupt)
        self.assertEqual(r['diagnostics'], {GOV['INVALID']:18})
        self.assertFalse(r['governor']['complete'] or r['capture_and_probes_ok'])
        self.assertTrue(r['thermal_peaks']['complete'])

    def test_thermal_errors_stay_visible_after_recovery(self):
        def corrupt(i,t,raw):
            if t == 25:
                return raw[:-1]+bytes([raw[-1]^1])
            if t == 45:
                k = 7936 + 8*60
                return raw[:k]+packet(self.base.shots[t], t+1)+raw[k+60:]
            return raw
        _, r = self.capture(corrupt)
        self.assertEqual(r['diagnostics'], {ERROR:2})
        self.assertTrue(r['governor']['complete'] and r['thermal_peaks']['complete'])
        self.assertFalse(r['capture_and_probes_ok'])

    def test_late_early_anchor_and_unbound_slots(self):
        wrong = packet(self.base.shots[5], 5, bad_anchor=True)
        def substitute(i,t,raw):
            return raw[:7936]+(wrong if not i else bytes(60))+raw[7996:]
        _, r = self.capture(substitute, start=30)
        self.assertEqual(r['thermal_peaks']['missing_s'], [5])
        self.assertEqual(r['diagnostics'], {ERROR:1})
        self.assertTrue(r['governor']['complete'])
        self.assertFalse(r['capture_and_probes_ok'])

    def test_unbound_keeps_both_archives(self):
        _, r = self.capture(start=30, missing_anchor=True)
        self.assertEqual(r['diagnostics'], {})
        for name in ('governor','thermal_peaks'):
            self.assertEqual(r[name]['unbound_s'], [5])
        self.assertFalse(r['capture_and_probes_ok'])

    def test_missing_slot_keeps_other_archives(self):
        _, r = self.capture(lambda i,t,raw: raw[:-60]+bytes(60))
        self.assertTrue(r['governor']['complete'])
        self.assertEqual(r['thermal_peaks']['missing_s'], [90])
        self.assertNotIn(ERROR, r['diagnostics'])
        self.assertFalse(r['capture_and_probes_ok'])

    def test_missing_read_and_unavailable_peak(self):
        _, r = self.capture(unpublished=True)
        self.assertTrue(r['governor']['complete'])
        self.assertFalse(r['capture_and_probes_ok'] or r['thermal_peaks']['complete'])
        self.assertIsNone(r['thermal_peaks']['cpu_peak_mc'])
        self.assertEqual(r['thermal_peaks']['unpublished_s'], list(TIMES))
        self.assertNotIn(ERROR, r['diagnostics'])

    def test_fill_at_existing_tick_without_extra_request(self):
        def fill(i,t,raw):
            if i == 0:
                return raw[:7936]+bytes(1080)
            return raw if i == 1 else raw[:7936]+bytes(60)+raw[7996:]
        _, r = self.capture(fill, repeat=True)
        self.assertTrue(r['capture_and_probes_ok'])
        self.assertEqual(r['thermal_peaks']['samples_s'], list(TIMES))


if __name__ == '__main__':
    unittest.main()
