# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Managed TSENS run counts and compatibility with existing muted images."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

HARNESS = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_prefetch_pack26.py')))
CHAIN = ('--sensor-stats --load-stats --kernel-time --startup-stats --host-vm '
         '--host-sched --governor-stats --thermal-peaks --idle-detail').split()
DETAIL = '--thermal-runs'


class ThermalRunsPack(unittest.TestCase):
    reject = HARNESS['PrefetchPack'].reject

    @classmethod
    def setUpClass(cls):
        cls.harness = HARNESS['PrefetchPack']
        cls.harness.setUpClass()
        cls.pack, cls.live, cls.external = cls.harness.pack, cls.harness.live, cls.harness.external
        cls.gate = cls.pack['gate']

    def test_gate_rejects_manual_and_inconsistent_flags(self):
        gate = self.gate
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        base = [f'{k}={v}' for k, v in gate.REQUIRED.items()] + features + (
            'autoreset=95 tb-live=1 tb-fb=3 tb-g2=2 tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1 tb-go=1 tb-tp=1 tb-gi=1').split()

        def check(args):
            gate.validate_args(' '.join(args), init=False, features=features, allow_audio=True)

        check(base)
        check(base + ['tb-th=1'])
        for flag in ('tb-th', 'tb-th=1', 'tb-th=0', 'tb-th=2', 'tb-th=01'):
            for full in (False, True):
                with self.assertRaises(ValueError):
                    gate.validate_extra([flag], allow_audio=full)
            with self.assertRaises(ValueError):
                check(base[:-1] + [flag])
            if flag != 'tb-th=1':
                with self.assertRaises(ValueError):
                    check(base + [flag])
        with self.assertRaises(ValueError):
            check(base + ['tb-th=1', 'tb-th=1'])

    def test_dependencies_checked_before_build(self):
        full = HARNESS['BASE'] + HARNESS['SINGLE'] + CHAIN + [DETAIL]
        for missing in HARNESS['BASE'][:4] + CHAIN:
            self.reject([k for k in full if k != missing])
        self.reject(['--autoreset=90' if k == '--autoreset=95' else k for k in full])
        with (patch.object(self.gate, 'SILENT_KERNEL', self.gate.SILENT_KERNEL + b' tb-gi\0'),
              self.assertRaisesRegex(SystemExit, 'thermal runs history unavailable')):
            self.harness.simulate(self, CHAIN + [DETAIL], peaks_kernel=True)

    def test_reader_metadata_and_legacy_capture(self):
        for enabled in (False, True):
            reader = Mock(side_effect=lambda path, **kw: dict(binary=path / 'bin/tb321fu-telemetry27'))
            with patch.object(self.gate, 'SILENT_KERNEL', self.gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0'):
                _, report, opts = self.harness.simulate(
                    self, CHAIN + ([DETAIL] if enabled else []), reader=reader, peaks_kernel=True)
            reader.assert_called_once()
            for row in (reader.call_args.kwargs, report, opts):
                self.assertIs(row['idle_detail'], True)
                if enabled:
                    self.assertIs(row['thermal_runs'], True)
                else:
                    self.assertNotIn('thermal_runs', row)
            line = report['variants']['live']['kernel_args']
            self.assertEqual([a for a in line.split() if a.startswith('tb-th')], ['tb-th=1'] if enabled else [])

            def config(data):
                with (patch.object(self.live, 'verify_live_image', return_value='a'*64),
                      patch.object(Path, 'read_bytes', return_value=json.dumps(data).encode())):
                    self.live.config(Path('mock_live.img'))

            for bad in (not enabled, 0, 1, None, 'true'):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    config(dict(report, thermal_runs=bad))
            for key in ('idle_detail', 'thermal_peaks', 'host_sched_on_tick', 'early_telemetry', 'muted_adsp'):
                with self.assertRaises(ValueError):
                    config(dict(report, **{key: False}))
            for flag in ('tb-th', 'tb-th=0', 'tb-th=1', 'tb-th=2'):
                report['variants']['live']['kernel_args'] = line + ' ' + flag
                with self.assertRaises(ValueError):
                    config(report)


if __name__ == '__main__':
    unittest.main()
