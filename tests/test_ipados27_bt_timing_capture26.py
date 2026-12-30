# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Strict opt-in BTT1 timing archive and legacy packet compatibility."""
from pathlib import Path
import copy
import json
import runpy
import socket
import unittest
from unittest.mock import ANY, Mock, patch

def fixture(name):
    return runpy.run_path(str(Path(__file__).with_name('test_ipados27_' + name + '26.py')))

PACK = fixture('thermal_runs_pack')
THERMAL = fixture('thermal_runs_capture')
HOST = fixture('bt_timing_host')
FLAGS = PACK['CHAIN'] + [PACK['DETAIL']]
OPTION = '--bt-timing'
KEY = 'bt_timing'
ERROR = KEY + '_history_invalid'
TIMES = THERMAL['TIMES']


class TimingPack(unittest.TestCase):
    reject = PACK['HARNESS']['PrefetchPack'].reject

    @classmethod
    def setUpClass(cls):
        cls.harness = PACK['HARNESS']['PrefetchPack']
        cls.harness.setUpClass()
        cls.pack, cls.live, cls.external = cls.harness.pack, cls.harness.live, cls.harness.external
        cls.gate = cls.pack['gate']

    def test_only_managed(self):
        gate = self.gate
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        base = [f'{k}={v}' for k, v in gate.REQUIRED.items()] + features + (
            'autoreset=95 tb-live=1 tb-fb=3 tb-g2=2 tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1 '
            'tb-go=1 tb-tp=1 tb-gi=1 tb-th=1').split()
        def check(args):
            gate.validate_args(' '.join(args), init=False, features=features, allow_audio=True)
        check(base)
        check(base + ['tb-bm=1'])
        check(base + ['tb-bm=2'])
        check(base + ['tb-bm=3'])
        for field in ('tb-th=1', 'tb-g2=2', 'tb-live=1', 'tb-fb=3', 'tb-kt=1', 'tb-su=1',
                      'tb-tp=1', 'tb-go=1', 'tb-gi=1', 'tb-sn=1', 'tb-ld=1', 'autoreset=95'):
            self.assertIn(field, base)
            with self.subTest(missing=field), self.assertRaises(ValueError):
                check([k for k in base if k != field] + ['tb-bm=3'])
        for replacement in ('autoreset=0', 'autoreset=90', 'autoreset=96'):
            with self.assertRaises(ValueError):
                check([replacement if k == 'autoreset=95' else k for k in base] + ['tb-bm=3'])
        for key in ('tb-bm', 'tb-bm=1', 'tb-bm=0', 'tb-bm=2', 'tb-bm=3', 'tb-bm=4',
                    'tb-bm=01', 'tb-bm=02', 'tb-bm=03'):
            for full in (False, True):
                with self.assertRaises(ValueError):
                    gate.validate_extra([key], allow_audio=full)
            with self.assertRaises(ValueError):
                check(base[:-1] + [key])
            with self.assertRaises(ValueError):
                check(base + ['tb-bm=1',key])
            with self.assertRaises(ValueError):
                check(base + ['tb-bm=2',key])
            with self.assertRaises(ValueError):
                check(base + ['tb-bm=3',key])
            if key not in ('tb-bm=1', 'tb-bm=2', 'tb-bm=3'):
                with self.assertRaises(ValueError):
                    check(base + [key])

    def test_reader_and_kernel(self):
        for enabled in (False,True):
            args = FLAGS + ([OPTION] if enabled else [])
            reader = Mock(side_effect=lambda path, **kw: dict(binary=path / 'bin/tb321fu-telemetry27'))
            kernel = self.gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0 tb-bm\0'
            with patch.object(self.gate, 'SILENT_KERNEL', kernel):
                _, report, opts = self.harness.simulate(self, args, reader=reader, peaks_kernel=True)
            reader.assert_called_once()
            for row in (reader.call_args.kwargs,report,opts):
                self.assertIs(row['thermal_runs'], True)
                self.assertEqual(row.get(KEY), True if enabled else None)
                self.assertIs(KEY in row,enabled)
            line = report['variants']['live']['kernel_args']
            self.assertEqual([v for v in line.split() if v.startswith('tb-bm')],['tb-bm=1'] if enabled else [])
            def config(data):
                with (patch.object(self.live, 'verify_live_image', return_value='a'*64),
                      patch.object(Path, 'read_bytes', return_value=json.dumps(data).encode())):
                    self.live.config(Path('mock_live.img'))
            for bad in (not enabled,0,1,None,'yes'):
                with self.assertRaises(ValueError):
                    config(dict(report,bt_timing=bad))
            for flag in ('tb-bm','tb-bm=1','tb-bm=0','tb-bm=2'):
                report['variants']['live']['kernel_args'] = line+' '+flag
                with self.assertRaises(ValueError):
                    config(report)
        for missing in FLAGS:
            self.reject(PACK['HARNESS']['BASE'] + PACK['HARNESS']['SINGLE'] +
                        [k for k in FLAGS if k != missing] + [OPTION])
        with (patch.object(self.gate, 'SILENT_KERNEL', self.gate.SILENT_KERNEL+b' tb-gi\0 tb-th\0'),
              self.assertRaisesRegex(SystemExit, 'Bluetooth timing history unavailable')):
            self.harness.simulate(self, FLAGS+[OPTION], peaks_kernel=True)


class TimingCapture(unittest.TestCase):
    def setUp(self):
        self.runs = THERMAL['ThermalRunsCapture']()
        self.runs.setUp()
        self.addCleanup(self.runs.doCleanups)
        self.save, self.root = self.runs.save, self.runs.root
        self.legacy = self.runs.opts
        self.runs.opts = self.legacy | dict(bt_timing=True)
        self.save('image', self.runs.opts)
        self.path = self.root/'bt_timing_history.bin'
        def packet(t,anchor):
            state = (5270000 if t>=10 else 0,12300000 if t>=15 else 0,19700000 if t>=20 else 0)
            row = HOST['observation'](t,state,int.from_bytes(anchor[12:16],'little'))
            return HOST['packet'](anchor,row)
        self.timing = b''.join(packet(t,raw) for t,raw in self.runs.base.shots.items())

    def test_preserve_prefix(self):
        live = THERMAL['live']
        for kind,size in (('snapshot_thermal_runs',11392), ('snapshot_bt_timing',12112)):
            route = Mock()
            route.match.return_value = 42
            with (patch.object(live.usb,'mux_socket') as mux,
                  patch.object(live.usb,'call',side_effect=[{},dict(MessageType='Result',Number=0)]) as ask,
                  patch.object(live.usb,'exact',return_value=bytes(size)) as read):
                self.assertEqual(len(live.get_payload(route,kind)),size)
            self.assertEqual((mux.call_count,ask.call_count),(2,2))
            self.assertEqual(ask.call_args.args[1]['PortNumber'],socket.htons(43271))
            read.assert_called_once_with(ANY,size)

    def test_complete_and_strict_replay(self):
        observed, result = self.runs.capture(timing=self.timing)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(observed[KEY],result[KEY])
        self.assertEqual(result[KEY]['samples_s'],list(TIMES))
        self.assertEqual(result['diagnostics'],{})
        self.assertEqual(self.path.read_bytes(),self.timing)
        self.assertEqual(self.runs.path.read_bytes(),self.runs.detail)
        for changes in (dict(bt_timing=False),dict(bt_timing=1),dict(thermal_runs=False),dict(seconds=90)):
            self.save('image', self.runs.opts | changes)
            with self.assertRaises(ValueError):
                THERMAL['summarize'](self.root)
        self.save('image',self.runs.opts)
        altered = copy.deepcopy(observed)
        altered[KEY]['complete'] = 1
        self.save('live',altered)
        with self.assertRaises(ValueError):
            THERMAL['summarize'](self.root)
        self.save('live',observed)
        self.path.unlink()
        with self.assertRaises(ValueError):
            THERMAL['summarize'](self.root)

    def test_legacy_rejects_unannounced_tail(self):
        self.runs.opts = self.legacy
        self.save('image',self.legacy)
        observed,result = self.runs.capture()
        self.assertNotIn(KEY,result)
        self.path.write_bytes(self.timing)
        with self.assertRaises(ValueError):
            THERMAL['summarize'](self.root)

    def test_corrupt_tail_keeps_old_archives(self):
        def corrupt(i,t,data):
            if t != 50:
                return data
            pos = 11392+9*40+36
            return data[:pos]+bytes([data[pos]^1])+data[pos+1:]
        observed,result = self.runs.capture(corrupt,timing=self.timing)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertGreater(result['diagnostics'][ERROR],0)
        self.assertEqual(self.runs.path.read_bytes(),self.runs.detail)
        self.assertTrue(result[KEY]['complete'])
        self.assertEqual(self.path.read_bytes(),self.timing)


if __name__ == '__main__':
    unittest.main()
