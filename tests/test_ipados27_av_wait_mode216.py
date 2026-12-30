# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v17/v18 mode selection with memory-only pack, capture and import fixtures."""
from hashlib import sha256
from inspect import Parameter, signature
import unittest
from unittest.mock import Mock, patch

import test_ipados27_compare25 as compare
import test_ipados27_video_negotiation_gates26 as modes

CHAIN = '--av-local --av-hd --av-hd-hevc --av-idr --av-handoff --av-shared --av-eligibility --av-main720'.split()
STEPS = ['--av-surface185', '--av-wait215', '--av-async215']
KEYS = ('av_surface185', 'av_wait215', 'av_async215')
MOVIE = b'X' * 2735


class WaitMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        modes.NegotiationGates.setUpClass()
        cls.gates = modes.NegotiationGates()
        cls.pack, cls.live = cls.gates.pack, cls.gates.live
        cls.gate = cls.pack['gate']

    def simulate(self, version=16, lab=False):
        gate = self.gate
        kernel = gate.SILENT_KERNEL + (b' ' + gate.HEVC_MAIN_MARKER if lab else b'')
        flags = CHAIN + STEPS[:version-15] + (['--av-hevc-main-lab'] if lab else [])
        stage = Mock(wraps=self.pack['stage_live_tools'])
        with (patch.dict(self.pack, stage_live_tools=stage), patch.object(gate, 'SILENT_KERNEL', kernel),
              patch.object(gate, 'MAIN720_SHA', sha256(MOVIE).hexdigest()),
              patch.object(gate, 'main720_asset', return_value=MOVIE) as load):
            build, report, opts = self.gates.simulate(*flags, kind='av')
        load.assert_called_once_with()
        self.assertEqual([x for x in report['addon_files'] if x.endswith('.mp4')], ['wifi-bin/' + gate.MAIN720_NAME])
        for k in KEYS:
            if k not in report:
                self.assertNotIn(k, stage.call_args.kwargs)
            else:
                self.assertIs(stage.call_args.kwargs[k], True)
        return build, report, opts

    def test_additive_flags_only_and_exact_version(self):
        for lab in (False, True):
            base, meta, previous = self.simulate(15, lab)
            for k in KEYS:
                self.assertNotIn(k[3:], base)
                self.assertNotIn(k, meta)
                self.assertNotIn(k, previous)
            for v in range(15, 19):
                with self.subTest(version=v, lab=lab):
                    build, report, opts = self.simulate(v, lab) if v > 15 else (base, meta, previous)
                    delta = dict.fromkeys(KEYS[:v-15], True)
                    self.assertTrue(compare.pair.same(build, base | {k[3:]: True for k in delta}))
                    self.assertTrue(compare.pair.same(report, meta | delta))
                    self.assertTrue(compare.pair.same(opts, previous | delta))
                    self.assertIs(self.gate.hevc_main_report(report), lab)
                    self.assertEqual(self.live.enabled_probes(opts), ['av'])
                    self.live.check_probe_mode('av', {'version': v, 't': 45}, opts)
                    for other in set(range(14, 20)) - {v}:
                        with self.assertRaises(ValueError):
                            self.live.check_probe_mode('av', {'version': other, 't': 45}, opts)

    def test_cli_and_stage_require_the_whole_chain(self):
        params = signature(self.pack['stage_live_tools']).parameters
        for key in KEYS:
            self.assertIs(params[key].kind, Parameter.KEYWORD_ONLY)
            self.assertIs(params[key].default, False)
        flags = modes.BASE + ['--av-probe'] + CHAIN + STEPS
        for arg in flags[:-1]:
            self.gates.reject([k for k in flags if k != arg])
        for extra in ('--vt-sequence', '--no-iris', '--av-delivery', '--autoreset=90',
                      '--app-probe', '--frame-probe', '--extra-arg=vt-direct=1'):
            self.gates.reject([*flags, extra])
        required = dict.fromkeys(('av', 'av_local', 'av_hd', 'av_hd_hevc', 'av_idr', 'av_handoff',
                                  'av_shared', 'av_eligibility', 'av_main720', *KEYS), True)
        with patch.dict(self.pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for key in KEYS:
                for bad in (0, 1, None, 'true', [], *(() if key == 'av_async215' else (False,))):
                    with self.subTest(key=key, value=bad), self.assertRaises(ValueError):
                        self.pack['stage_live_tools']([], None, video=False, **(required | {key: bad}))

    def test_archived_settings_checked_without_any_result(self):
        _, report, opts = self.simulate()
        delta = dict(av_wait215=True, av_async215=True)
        report.update(delta)
        opts.update(delta)
        self.assertTrue(compare.pair.same(self.gates.options(report), opts))
        for key in (*KEYS, 'av_main720', 'av_eligibility', 'av_shared', 'av_idr'):
            for bad in (0, 1, False, None, 'true', []):
                for validator, obj in ((self.gate.hevc_main_report, report), (self.gates.options, report),
                                       (self.live.av_hd_mode, opts)):
                    with self.subTest(key=key, value=bad, fn=validator.__name__), self.assertRaises(ValueError):
                        validator(obj | {key: bad})
            if key != 'av_async215':
                for validator, obj in ((self.gate.hevc_main_report, report), (self.live.av_hd_mode, opts)):
                    with self.assertRaises(ValueError):
                        validator({k: v for k, v in obj.items() if k != key})
        for key in ('av_wait215', 'av_async215'):
            for validator in (self.gate.hevc_main_report, self.live.av_hd_mode):
                with self.assertRaises(ValueError):
                    validator({key: True})
        for change in (dict(app=True), dict(av_delivery=True), dict(muted_adsp=False), dict(seconds=90)):
            with self.assertRaises(ValueError):
                self.live.av_hd_mode(opts | change)

    def test_wait_requires_the_matching_image_version(self):
        _, _, v16 = self.simulate()
        for delta in (dict(av_wait215=True), dict(av_wait215=True, av_async215=True)):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', {'version': 16, 't': 45}, v16 | delta)

    def test_only_the_matching_worker_and_imports(self):
        pair = compare.pair
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        binary, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME
        digest = sha256(MOVIE).hexdigest()
        wait, async_ = b'TB321FU_AV_WAIT_215', b'TB321FU_AV_ASYNC_215'
        block = b'_VTDecompressionSessionDecodeFrameWithOutputHandler'
        waiter = b'_VTDecompressionSessionWaitForAsynchronousFrames'
        support = b'_VTIsHardwareDecodeSupported'
        v16 = (support, block, b'_CVPixelBufferGetIOSurface', b'_kCVPixelBufferIOSurfacePropertiesKey')
        tokens = (b'AVAssetReaderTrackOutput', *v16, b'reader_us', b'vt_us', b'pixel_status', b'hardware_status',
                  b'handoff', b'counters', b'kern.tb321fu.vtraster27', b'kern.tb321fu.vtdelivery27', b'shared_status',
                  b'_kVTDecompressionPropertyKey_PixelBufferPoolIsShared', b'eligibility', b'decodable',
                  pair.MAIN720_NAME.encode(), digest.encode(), b'TB321FU_AV_SURFACE_185', b'surface_requested',
                  b'has_surface')

        def check(v, marks, imports):
            # Literal function names alone cannot satisfy the import requirements.
            body = b'\0'.join((*tokens, *((waiter,) if v >= 17 else ()), *marks, b''))
            blob, desc = compare.CompareTests.addon_fixture({binary: 0o755},
                **{binary: body, clip: MOVIE, 'wifi-bin/tb321fu-telemetry27': b'reader'})
            meta = report | desc | dict.fromkeys(KEYS[:v-15], True)
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', digest),
                  patch.object(pair, 'decoder_imports', return_value=set(imports))):
                pair.addon(blob, meta, None)

        for v, marks in ((16, ()), (17, (wait,)), (18, (wait, async_))):
            imports = (*v16, waiter) if v > 16 else v16
            check(v, marks, imports)
            cases = ((), (wait,), (async_,), (wait, async_), marks + (wait,), marks + (async_,),
                     (b'prefix'+wait, *marks[1:]), (wait, b'prefix'+async_), (wait, async_+b'suffix'))
            for bad in sorted(set(cases) - {marks}):
                with self.subTest(v=v, marks=bad), self.assertRaises(ValueError):
                    check(v, bad, imports)
            with self.assertRaises(ValueError):
                check(v, marks, set(imports) ^ {waiter})
            if v > 16:
                with self.assertRaises(ValueError):
                    check(v, marks, set(imports) - {block})
