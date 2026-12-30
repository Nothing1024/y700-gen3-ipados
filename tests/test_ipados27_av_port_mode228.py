# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v19/v20 CLI, metadata and exact callback imports. All external steps are doubles."""
from hashlib import sha256
from inspect import Parameter, signature
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_wait_mode216 as prior

STEPS = ['--av-port227', '--av-record227']
KEYS = ('av_port227', 'av_record227')
PORT, RECORD = b'TB321FU_AV_PORT_227', b'TB321FU_AV_RECORD_227'
BLOCK = b'_VTDecompressionSessionDecodeFrameWithOutputHandler'
FRAME = b'_VTDecompressionSessionDecodeFrame'
WAIT = b'_VTDecompressionSessionWaitForAsynchronousFrames'


class PortMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prior.WaitMode.setUpClass()
        cls.old = prior.WaitMode()
        cls.gates, cls.pack, cls.live, cls.gate = cls.old.gates, cls.old.pack, cls.old.live, cls.old.gate

    def simulate(self, v, lab=False):
        if v <= 18:
            return self.old.simulate(v, lab)
        flags = prior.CHAIN + prior.STEPS + STEPS[:v-18] + (['--av-hevc-main-lab'] if lab else [])
        kernel = self.gate.SILENT_KERNEL + (b' ' + self.gate.HEVC_MAIN_MARKER if lab else b'')
        stage = Mock(wraps=self.pack['stage_live_tools'])
        with (patch.dict(self.pack, stage_live_tools=stage), patch.object(self.gate, 'SILENT_KERNEL', kernel),
              patch.object(self.gate, 'MAIN720_SHA', sha256(prior.MOVIE).hexdigest()),
              patch.object(self.gate, 'main720_asset', return_value=prior.MOVIE) as load):
            result = self.gates.simulate(*flags, kind='av')
        load.assert_called_once_with()
        self.assertIs(stage.call_args.kwargs['av_port227'], True)
        if v == 20:
            self.assertIs(stage.call_args.kwargs['av_record227'], True)
        else:
            self.assertNotIn('av_record227', stage.call_args.kwargs)
        return result

    def test_only_the_selected_delta_and_receipt_version(self):
        for lab in (False, True):
            base, meta, old = self.simulate(18, lab)
            for k in KEYS:
                self.assertNotIn(k, meta)
                self.assertNotIn(k, old)
                self.assertNotIn(k[3:], base)
            for version in (18, 19, 20):
                build, report, opts = self.simulate(version, lab) if version > 18 else (base, meta, old)
                delta = dict.fromkeys(KEYS[:version-18], True)
                self.assertTrue(prior.compare.pair.same(build, base | {k[3:]: True for k in delta}))
                self.assertTrue(prior.compare.pair.same(report, meta | delta))
                self.assertTrue(prior.compare.pair.same(opts, old | delta))
                self.assertIs(self.gate.hevc_main_report(report), lab)
                self.assertEqual(self.live.enabled_probes(opts), ['av'])
                self.live.check_probe_mode('av', {'version': version, 't': 45}, opts)
                for wrong in set(range(16, 22)) - {version}:
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode('av', {'version': wrong, 't': 45}, opts)

    def test_missing_prerequisites_and_non_boolean_stage_arguments(self):
        params = signature(self.pack['stage_live_tools']).parameters
        for key in KEYS:
            self.assertIs(params[key].kind, Parameter.KEYWORD_ONLY)
            self.assertIs(params[key].default, False)
        flags = prior.modes.BASE + ['--av-probe'] + prior.CHAIN + prior.STEPS + STEPS
        for missing in flags[:-1]:
            self.gates.reject([flag for flag in flags if flag != missing])
        for extra in ('--av-delivery', '--app-probe', '--no-iris', '--vt-sequence',
                      '--autoreset=90', '--extra-arg=vt-direct=1'):
            self.gates.reject(flags + [extra])
        required = dict.fromkeys(('av', 'av_local', 'av_hd', 'av_hd_hevc', 'av_idr', 'av_handoff',
                                  'av_shared', 'av_eligibility', 'av_main720', *prior.KEYS, *KEYS), True)
        with patch.dict(self.pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for key in ('av_async215', *KEYS):
                for bad in (0, 1, None, 'true', [], *(() if key == 'av_record227' else (False,))):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        self.pack['stage_live_tools']([], None, video=False, **(required | {key: bad}))

    def test_reject_malformed_metadata_without_a_result(self):
        _, meta, old = self.simulate(18)
        both = dict.fromkeys(KEYS, True)
        self.assertTrue(prior.compare.pair.same(self.gates.options(meta | both), old | both))
        for validator, obj in ((self.gate.hevc_main_report, meta), (self.gates.options, meta),
                               (self.live.av_hd_mode, old)):
            for k in ('av_main720', *prior.KEYS, *KEYS):
                for bad in (False, 0, 1, None, [], 'true'):
                    with self.subTest(fn=validator.__name__, key=k, bad=bad), self.assertRaises(ValueError):
                        validator(obj | both | {k: bad})
                if k != 'av_record227':
                    with self.assertRaises(ValueError):
                        validator({key: v for key, v in (obj | both).items() if key != k})
        for delta in (dict(av_port227=True), both):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', {'version': 18, 't': 45}, old | delta)

    def test_unique_markers_and_exact_callback_api(self):
        pair = prior.compare.pair
        _, report, _ = self.simulate(18)
        del report['metal_executable_sha256']
        binary, movie = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME
        digest = sha256(prior.MOVIE).hexdigest()
        interfaces = {WAIT, b'_VTIsHardwareDecodeSupported', b'_CVPixelBufferGetIOSurface',
                      b'_kCVPixelBufferIOSurfacePropertiesKey'}
        tokens = (b'AVAssetReaderTrackOutput', *sorted(interfaces), b'reader_us', b'vt_us', b'pixel_status',
                  b'hardware_status', b'handoff', b'counters', b'kern.tb321fu.vtraster27', b'kern.tb321fu.vtdelivery27',
                  b'shared_status', b'_kVTDecompressionPropertyKey_PixelBufferPoolIsShared', b'eligibility',
                  b'decodable', pair.MAIN720_NAME.encode(), digest.encode(), b'TB321FU_AV_SURFACE_185',
                  b'surface_requested', b'has_surface', b'TB321FU_AV_WAIT_215', b'TB321FU_AV_ASYNC_215')

        def check(v, marks, literal, names):
            program = b'\0'.join((*tokens, *marks, literal, b''))
            data, info = prior.compare.CompareTests.addon_fixture({binary: 0o755},
                **{binary: program, movie: prior.MOVIE, 'wifi-bin/tb321fu-telemetry27': b'reader'})
            meta = report | info | dict.fromkeys(KEYS[:v-18], True)
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', digest),
                  patch.object(pair, 'decoder_imports', return_value=names)):
                pair.addon(data, meta, None)

        for v, marks, api, other in ((18, (), BLOCK, FRAME), (19, (PORT,), BLOCK, FRAME),
                                     (20, (PORT, RECORD), FRAME, BLOCK)):
            names = interfaces | {api}
            check(v, marks, api, names)
            bad_marks = {(), (PORT,), (RECORD,), (PORT, RECORD), marks + (PORT,), marks + (RECORD,),
                         (b'x'+PORT, *marks[1:]), (PORT, RECORD+b'x')}
            for bad in sorted(bad_marks - {marks}):
                with self.subTest(v=v, marks=bad), self.assertRaises(ValueError):
                    check(v, bad, api, names)
            # The record symbol is a prefix of the block symbol. Check both directions independently.
            for bad in (names - {WAIT}, interfaces, names | {other}, interfaces | {other},
                        interfaces | {api+b'Extra'}, interfaces | {b'prefix'+api}):
                with self.subTest(v=v, imports=bad), self.assertRaises(ValueError):
                    check(v, marks, api, bad)
            with self.assertRaises(ValueError):
                check(v, marks, other, names)
