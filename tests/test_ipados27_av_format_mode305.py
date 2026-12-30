# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The two sets of three counters are optional. They never establish pixel validity."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_ipados27_av_sync_mode271 as previous

FLAG = '--av-format305'
KERNEL = previous.KERNEL + b'Timed iPadOS 27 decoder synchronization results TB321FU_VT_FORMAT305\0'
WORKER = previous.WORKER + b'TB321FU_AV_FORMAT_305\0format305\0'


class FormatMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        previous.SyncMode.setUpClass()
        cls.prev = previous.SyncMode()
        cls.live, cls.gate, cls.gates = cls.prev.live, cls.prev.gate, cls.prev.gates

    def simulate(self, *, marker=KERNEL, worker=WORKER):
        with patch.object(previous, 'FLAGS', [*previous.FLAGS, FLAG]):
            return self.prev.simulate(marker=marker, worker=worker)

    def test_same_clip_and_submission(self):
        old, base, options = self.prev.simulate()
        worker, report, config = self.simulate()
        self.assertTrue(previous.PAIR.same(worker, old | dict(format305=True)))
        delta = dict(av_format305=True, kernel_sha256=report['kernel_sha256'])
        self.assertNotEqual(base['kernel_sha256'], report['kernel_sha256'])
        self.assertTrue(previous.PAIR.same(report, base | delta))
        self.assertTrue(previous.PAIR.same(config, options | delta))
        self.assertEqual(self.live.enabled_probes(config), ['av'])
        self.assertTrue(config['muted_adsp'] and config['av_sync271'] and config['av_hevc_main_lab'])
        self.assertEqual(config['seconds'], 95)
        receipt = dict(version=22, status='vt', t=45)
        self.live.check_probe_mode('av', receipt, config)
        for bad in [*range(1, 22), 22.0, True, 23]:
            with self.subTest(version=bad), self.assertRaises(ValueError):
                self.live.check_probe_mode('av', receipt | dict(version=bad), config)
        for wrong, row in [(options, receipt), (config, receipt | dict(t=96))]:
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', row, wrong)

    def test_no_partial_modes(self):
        flags = previous.PRIOR.modes.BASE + ['--av-probe'] + previous.FLAGS
        for missing in [previous.SYNC, previous.LAB, '--av-record227', '--muted', '--av-async215']:
            self.gates.reject([k for k in flags if k != missing] + [FLAG])
        for extra in [(FLAG, FLAG), ('--av-format',), (FLAG, '--app-probe'), (FLAG, '--autoreset=90')]:
            self.gates.reject(flags + list(extra))
        _, meta, opts = self.simulate()
        for validator, obj in [(self.gate.hevc_main_report, meta), (self.gates.options, meta),
                               (self.live.av_hd_mode, opts)]:
            validator(obj)
            for key in ['av_format305', 'av_sync271', 'av_record227', 'av_hevc_main_lab', 'muted_adsp']:
                if key != 'av_format305':
                    with self.assertRaises(ValueError):
                        validator({k: v for k, v in obj.items() if k != key})
                for bad in [False, 1, None, 'yes', []]:
                    with self.subTest(key=key, value=bad), self.assertRaises(ValueError):
                        validator(obj | {key: bad})
        for args in [dict(av_format305=True), dict(av_format305=1, av_sync271=True)]:
            with self.assertRaisesRegex(ValueError, 'format counters'):
                self.prev.pack['stage_live_tools']([], None, video=False, **args)

    def test_mismatched_kernel_or_tool(self):
        for bad in [previous.KERNEL, KERNEL[:-1], KERNEL.replace(b' TB321FU', b'xTB321FU'),
                    KERNEL + b'TB321FU_VT_FORMAT305', KERNEL + b' TB321FU_VT_FORMAT305\0']:
            with self.subTest(bad=bad), self.assertRaisesRegex(SystemExit, 'FORMAT305'):
                self.simulate(marker=bad)
        with self.assertRaisesRegex(SystemExit, 'FORMAT305'):
            self.prev.simulate(marker=KERNEL)
        for bad in [previous.WORKER, *previous.BAD_WORKERS, WORKER[:-1], WORKER + b'format305',
                    WORKER.replace(b'FORMAT_305', b'FORMAT_306'), WORKER.replace(b'\0format', b'xformat')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.simulate(worker=bad)
        with self.assertRaises(ValueError):
            self.prev.simulate(worker=WORKER)

    def test_builder_gate(self):
        source = (Path(__file__).resolve().parents[1] / 'scripts/build-tb321fu-ipados27.py').read_text()
        start = source.index('vt_fixture = os.environ')
        checks = source[start:source.index('diag_obj = compile_cpp(', start)]

        def require(ok, msg):
            if not ok:
                raise ValueError(msg)

        for sync in ('0', '1'):
            for value in (None, '0', '1', 'yes', '2', ''):
                env = dict(TB321FU_IPADOS27_HEVC_MAIN_LAB='1', TB321FU_IPADOS27_VT_SYNC271=sync)
                if value is not None:
                    env['TB321FU_IPADOS27_VT_FORMAT305'] = value
                ns = dict(os=SimpleNamespace(environ=env), require=require)
                if value not in (None, '0', '1') or (value == '1' and sync == '0'):
                    with self.assertRaises(ValueError):
                        exec(checks, ns)
                else:
                    exec(checks, ns)
                    expected = ('-DTB321FU_VT_FORMAT305=1',) if value == '1' else ()
                    self.assertEqual(ns['format305_flags'], expected)
        self.assertLess(source.index('src.write_text(stage_sync('), source.index('Tb321fuVtFormat305.patch'))
        self.assertIn('sync271_sources.append(format_patch)', source)
