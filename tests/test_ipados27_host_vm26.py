# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline app-side memory samples. No real transport or system calls."""
import json
from pathlib import Path
import runpy
import struct
import sys
import unittest
from unittest import mock
import zlib

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / 'scripts'))
import tb321fu_ipados27_sensor_stats as stats
import tb321fu_ipados27_host_vm as vm
import tb321fu_ipados27_live as live
from tb321fu_ipados27_results import summarize

fixture = runpy.run_path(str(TESTS / 'test_ipados27_startup_capture26.py'))
snapshot = fixture['cpu']['snapshot']


def frame(primary, **changes):
    t, = struct.unpack_from('<I', primary, 8)
    buf = bytearray(fixture['counts'](primary))
    buf[:8] = b'TBG2SNS2'
    struct.pack_into('<14I', buf, 68, t*1000+234, 53, 4096, 0, 0,
                     100000-t, 1357, 2800, 4600, 71000, 1103+t, 1267, 0, 162)
    struct.pack_into('<9Q', buf, 124, 2**34+t*2, 754000+t*50, t*3, t,
                     200, 100, 0, 0, 2**33+t*400)
    for key, value in changes.items():
        struct.pack_into('<I', buf, int(key[1:])*4, value)
    struct.pack_into('<I', buf, 252, zlib.crc32(buf[:252]))
    return bytes(buf)


def row(t, **kw):
    primary = snapshot(t)
    return stats.decode(frame(primary, **kw), primary, host_vm=True)


class VmChecks(unittest.TestCase):
    def test_wire_and_strict_version(self):
        primary = snapshot(30)
        good = frame(primary)
        reading = row(30)['host_vm']
        self.assertEqual(reading['pages']['free'], 99970)
        self.assertEqual(reading['counters']['zero_fill'], 2**34+60)
        self.assertEqual(reading['expired_cpu_us'], 2**33+12000)
        for blob, mode in [(good, False), (fixture['counts'](primary), True),
                           (good[:-1], True), (frame(snapshot(35)), True),
                           (good[:-4]+bytes(4), True), (frame(primary, w49=1), True),
                           (frame(primary, w61=1), True), (frame(primary, w19=0), True),
                           (frame(primary, w19=3), True),
                           (frame(primary, w20=5), True), (frame(primary, w21=5), True)]:
            with self.subTest(mode=mode, data=blob[:8]), self.assertRaises(ValueError):
                stats.decode(blob, primary, host_vm=mode)

    def test_valid_time_deltas_and_rollover(self):
        rows = [row(t) for t in range(30, 95, 5)]
        report = vm.summarize(rows, 95)
        self.assertTrue(report['complete'])
        delta = report['intervals'][0]
        self.assertEqual((delta['elapsed_ms'], delta['delta']['zero_fill'],
                          delta['change_pages']['free'], delta['expired_cpu_us']), (5000, 10, -5, 2000))
        rows[0] = row(30, w17=2**32-2000)
        rows[1] = row(35, w17=3000)
        self.assertEqual(vm.summarize(rows[:2], 95)['intervals'][0]['elapsed_ms'], 5000)
        for partial in ([],rows[:2],rows[1:],rows[2:-1],rows[:1]+rows[2:]):
            self.assertFalse(vm.summarize(partial, 95)['complete'])

    def test_missing_groups_and_discontinuities(self):
        failed = row(35, w19=0, w20=5, **{'w'+str(i): 0 for i in range(22,47)})
        self.assertNotIn('pages', failed['host_vm'])
        self.assertIn('expired_cpu_us', failed['host_vm'])
        expired = row(35, w21=5, w47=0, w48=0)
        self.assertNotIn('expired_cpu_us', expired['host_vm'])
        self.assertIn('pages', expired['host_vm'])
        normal = [row(t) for t in range(40, 95, 5)]
        for issue in (failed, expired, row(35, w19=16384),
                      row(35, w17=200), row(35, w17=30234), row(35, w31=2),
                      row(35, w47=1), row(35, w18=6000000)):
            result = vm.summarize([row(30), issue]+normal, 95)
            self.assertFalse(result['complete'])
            self.assertTrue(any(not x['comparable'] for x in result['intervals']))
        with self.assertRaises(ValueError):
            vm.summarize([row(30),row(30)], 95)
        self.assertFalse(vm.summarize([row(30),row(40)],95)['intervals'][0]['comparable'])


class HostVmCapture(unittest.TestCase):
    def setUp(self):
        self.boot = fixture['StartupCapture']('test_complete_replay')
        self.boot.setUp()
        self.addCleanup(self.boot.doCleanups)
        self.root = self.boot.root
        self.boot.opts['host_vm'] = True
        (self.root/'image.json').write_text(json.dumps(self.boot.opts))

    def capture(self, wire):
        with mock.patch.dict(self.boot.capture.__globals__, counts=wire):
            return self.boot.capture()

    def test_replay_and_strict_scope(self):
        saved = self.capture(frame)
        result = summarize(self.root)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(result['host_vm'], saved['host_vm'])
        self.assertNotIn('host_vm', result['sensors']['observations'][0])
        for field in ('host_vm', 'startup_stats', 'sensor_stats', 'load_stats', 'kernel_time'):
            (self.root/'image.json').write_text(json.dumps(dict(self.boot.opts, **{field:False})))
            with self.assertRaises(ValueError):
                summarize(self.root)
        (self.root/'image.json').write_text(json.dumps(self.boot.opts))
        saved['host_vm']['observations'][5]['pages']['free'] += 1
        (self.root/'live.json').write_text(json.dumps(saved))
        with self.assertRaisesRegex(ValueError, 'host statistics differ'):
            summarize(self.root)

    def test_failed_read_does_not_erase_other_evidence(self):
        def failed_one(raw):
            if struct.unpack_from('<I', raw, 8)[0] == 35:
                return frame(raw, w21=5, w47=0, w48=0)
            return frame(raw)
        self.capture(failed_one)
        saved = summarize(self.root)
        self.assertEqual(saved['host_vm']['failed_s'], [35])
        self.assertFalse(saved['capture_and_probes_ok'])
        self.assertTrue(saved['sensors']['complete'] and saved['startup']['complete'])
        self.assertEqual(len(saved['samples_s']), 18)

    def test_mode_requires_startup(self):
        flags = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                     early_telemetry=True, load_stats=True, sensor_stats=True, kernel_time=True,
                     startup_stats=True, host_vm=True, addon_files=['wifi-bin/tb321fu-telemetry27'])
        args = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1'
        with mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            for cmd, change in ((args, {}), (args, dict(host_vm=1)),
                                (args.replace('tb-su=1', ''), dict(startup_stats=False))):
                (self.root/'t_report.json').write_text(json.dumps(dict(
                    flags, **change, variants=dict(live=dict(kernel_args=cmd)))))
                if change:
                    with self.assertRaises(ValueError):
                        live.config(self.root/'t_live.img')
                else:
                    self.assertTrue(live.config(self.root/'t_live.img')['host_vm'])


if __name__ == '__main__':
    unittest.main()
