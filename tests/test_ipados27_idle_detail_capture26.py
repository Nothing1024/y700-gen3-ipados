# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline IDL1 packet reception, checkpoint recovery and independent replay."""
import copy
from pathlib import Path
import runpy
import socket
import struct
import unittest
from unittest import mock
import zlib

TMP = runpy.run_path(str(Path(__file__).with_name('test_ipados27_thermal_peaks_capture26.py')))
live, summarize, TIMES, SNS3 = (TMP[k] for k in ('live', 'summarize', 'TIMES', 'SNS3'))
ERROR = 'idle_detail_history_invalid'


def idle(raw, seq=1, *, wrong=False, excess=100):
    anchor = int.from_bytes(raw[252:256], 'little') ^ int(wrong)
    fields = (seq, 0, 0, 0, 0, 1, excess, 0, 0, 0) if seq else (0,)*10
    body = b'TBG2IDL1' + raw[8:16] + struct.pack('<11I', *fields, anchor)
    return body + struct.pack('<I', zlib.crc32(body))


class IdleCapture(unittest.TestCase):
    def setUp(self):
        self.thermal = TMP['PeakCapture']()
        self.thermal.setUp()
        self.addCleanup(self.thermal.doCleanups)
        self.base = self.thermal.base
        self.root, self.save = self.base.root, self.base.save
        self.opts = self.thermal.opts | dict(idle_detail=True)
        self.save('image', self.opts)
        self.path = self.root/'idle_detail_history.bin'
        self.detail = b''.join(idle(s) for s in self.base.shots.values())

    def capture(self, change=None, *, start=5, missing_anchor=False, repeat=False):
        b = self.base
        shots = {t: s[:256] + TMP['GOV']['CPU']['update'](s[256:512], {48:2,49:t}) + s[512:]
                 for t,s in b.shots.items()}
        thermal = b''.join(TMP['packet'](s,t) for t,s in shots.items())
        requests = []
        for i,t in enumerate(([start] if repeat else []) + [k for k in TIMES if k >= start]):
            data = shots[t] + SNS3['frame'](shots[t]) + b.cpu + b.startup + b.gov + thermal + self.detail
            self.assertEqual(len(data), 10168)
            requests.append(('snapshot_idle_detail', change(i,t,data) if change else data))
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
            observed = live.observe_once(route, self.opts, self.root, None)
        self.assertEqual(read.call_args_list, expected)
        self.assertEqual((self.root/'load_history.bin').read_bytes(), b.cpu)
        self.assertEqual((self.root/'startup_history.bin').read_bytes(), b.startup)
        self.assertEqual(self.thermal.path.read_bytes(), thermal)
        summary = summarize(self.root)
        self.assertFalse(summary['faults'])
        self.assertTrue(summary['fresh'] and summary['silent'])
        for key in ('governor','thermal_peaks','idle_detail'):
            self.assertEqual(observed[key], summary[key])
        return observed, summary

    def test_one_read_and_legacy_packet_sizes(self):
        for kind, size in (('snapshot',768), ('snapshot_sensors',1024), ('snapshot_load',4480),
                           ('snapshot_startup',6784), ('snapshot_governor',7936),
                           ('snapshot_thermal_peaks',9016), ('snapshot_idle_detail',10168)):
            route = mock.Mock()
            route.match.return_value = 42
            with (self.subTest(kind=kind), mock.patch.object(live.usb,'mux_socket') as mux,
                  mock.patch.object(live.usb,'call',side_effect=[{},dict(MessageType='Result',Number=0)]) as ask,
                  mock.patch.object(live.usb,'exact',return_value=bytes(size)) as read):
                self.assertEqual(len(live.get_payload(route,kind)), size)
            self.assertEqual((mux.call_count, ask.call_count), (2,2))
            self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
            read.assert_called_once_with(mock.ANY, size)

    def test_complete_and_strict_replay(self):
        observed, result = self.capture()
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(result['diagnostics'], {})
        self.assertEqual(self.path.read_bytes(), self.detail)
        self.assertEqual(self.base.path.read_bytes(), self.base.gov)
        self.assertEqual(result['idle_detail']['samples_s'], list(TIMES))
        for changes in (dict(idle_detail=False), dict(idle_detail=1), dict(thermal_peaks=False),
                        dict(seconds=90), dict(host_sched_on_tick=False)):
            self.save('image', self.opts | changes)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('image', self.opts)
        for count in (False, -1, 0.0, None):
            self.save('live', observed | dict(read_diagnostics={ERROR:count}))
            with self.assertRaises(ValueError):
                summarize(self.root)
        bad = copy.deepcopy(observed)
        bad['idle_detail']['observations'][0]['seq'] = True
        self.save('live', bad)
        with self.assertRaises(ValueError):
            summarize(self.root)
        self.save('live', observed)
        for bad_raw in (bytes(1152), self.detail[:-1], self.detail+b'\0'):
            self.path.write_bytes(bad_raw)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.path.unlink()
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_prior_image_cannot_claim_idle_detail(self):
        self.save('image', self.thermal.opts)
        observed, result = self.thermal.capture()
        self.assertNotIn('idle_detail', result)
        for bad in (dict(read_diagnostics={ERROR:0}), dict(idle_detail=None)):
            self.save('live', observed | bad)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('live', observed)
        self.path.write_bytes(self.detail)
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_mismatched_governor_retains_both_summaries_and_vetoes_success(self):
        self.detail = b''.join(idle(s,seq=2) for s in self.base.shots.values())
        observed, result = self.capture()
        self.assertTrue(result['governor']['complete'] and result['idle_detail']['complete'])
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertEqual(result['diagnostics'], {ERROR:1})
        self.assertEqual(self.path.read_bytes(), self.detail)
        for diagnostics in ({}, {ERROR:0}):
            self.save('live', observed | dict(read_diagnostics=diagnostics))
            with self.assertRaises(ValueError):
                summarize(self.root)

    def test_recovered_checksum_length_and_wrong_anchor_remain_failures(self):
        def corrupt(i,t,raw):
            if t == 10:
                return raw[:-1] + bytes([raw[-1]^1])
            if t == 20:
                return raw[:-1]
            if t == 30:
                return raw+b'\0'
            if t == 40:
                pos = 9016 + 7*64
                return raw[:pos] + idle(self.base.shots[t],wrong=True) + raw[pos+64:]
            return raw
        _, result = self.capture(corrupt)
        self.assertTrue(result['governor']['complete'] and result['thermal_peaks']['complete'])
        self.assertTrue(result['idle_detail']['complete'])
        self.assertEqual(result['diagnostics'], {ERROR:4})
        self.assertFalse(result['capture_and_probes_ok'])

    def test_missing_detail_does_not_invalidate_governor(self):
        _, result = self.capture(lambda i,t,raw: raw[:-64]+bytes(64))
        self.assertTrue(result['governor']['complete'] and result['thermal_peaks']['complete'])
        self.assertEqual(result['idle_detail']['missing_s'], [90])
        self.assertEqual(result['diagnostics'], {})
        self.assertFalse(result['capture_and_probes_ok'])

    def test_missing_governor_does_not_discard_idle_detail(self):
        _, result = self.capture(lambda i,t,raw: raw[:6784]+bytes(1152)+raw[7936:])
        self.assertTrue(result['idle_detail']['complete'] and result['thermal_peaks']['complete'])
        self.assertFalse(result['governor']['complete'] or result['capture_and_probes_ok'])
        self.assertEqual(result['diagnostics'], {})

    def test_missing_anchor_stays_unbound(self):
        _, result = self.capture(start=30, missing_anchor=True)
        for key in ('governor','thermal_peaks','idle_detail'):
            self.assertEqual(result[key]['unbound_s'], [5])
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertEqual(result['diagnostics'], {})

    def test_repeat_can_supply_a_missing_first_slot(self):
        def fill(i,t,raw):
            return raw if i == 1 else raw[:9016]+bytes(64)+raw[9080:]
        _, result = self.capture(fill, repeat=True)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(self.path.read_bytes(), self.detail)


if __name__ == '__main__':
    unittest.main()
