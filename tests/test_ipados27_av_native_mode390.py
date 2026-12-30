# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v26 changes only the second Reader. Host simulation and in-memory fixtures."""
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_plain_mode378 as prev

FLAGS = [*prev.FLAGS, '--av-native389']
MARK = b'TB321FU_AV_NATIVE_389'
WORKER = prev.WORKER + MARK + b'\0'
TRANSFER = {b'_VTPixelTransferSessionCreate', b'_VTPixelTransferSessionTransferImage',
            b'_VTPixelTransferSessionInvalidate', b'_CMBlockBufferGetDataLength', b'_CMBlockBufferCopyDataBytes',
            b'_CVPixelBufferCreate', b'_CVPixelBufferGetBaseAddress', b'_CVPixelBufferGetBytesPerRow'}
IMPORTS = prev.IMPORTS | TRANSFER
pair = prev.pair


class NativeMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prev.PlainMode.setUpClass()
        cls.base = prev.PlainMode()
        cls.gate, cls.gates, cls.live = cls.base.gate, cls.base.gates, cls.base.live

    def simulate(self, worker=WORKER):
        with patch.object(prev, 'FLAGS', FLAGS):
            return self.base.simulate(worker)

    def test_same_files_one_extra_option_and_exact_version(self):
        old, report25, cfg25 = self.base.simulate()
        build, report, cfg = self.simulate()
        self.assertTrue(pair.same(build, old | dict(native389=True)))
        for before, after in ((report25, report), (cfg25, cfg)):
            self.assertNotIn('av_native389', before)
            self.assertTrue(pair.same(after, before | dict(av_native389=True)))
        self.assertEqual(self.live.enabled_probes(cfg), ['av'])
        self.assertEqual(cfg['seconds'], 95)
        self.assertIs(cfg['muted_adsp'], True)
        self.live.check_probe_mode('av', dict(version=26, t=45), cfg)
        for options, version, t in [(cfg25, 26, 45), (cfg, 26, 96),
                                    *((cfg, v, 45) for v in [*range(1, 26), 27, 26.0, True])]:
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=version, t=t), options)

    def test_cli_and_stage(self):
        flags = prev.sync.PRIOR.modes.BASE + ['--av-probe', *FLAGS]
        for k in flags[:-1]:
            self.gates.reject([f for f in flags if f != k])
        self.gates.reject(flags[:-1] + ['--av-native38'])
        for extra in [*FLAGS, '--av-player349', '--av-idr', '--av-sync271', '--vt-sequence', '--app-probe',
                      '--autoreset=90', '--extra-arg=vt-direct=1']:
            self.gates.reject(flags + [extra])
        options = dict.fromkeys(('av', *(k[2:].replace('-', '_') for k in FLAGS)), True)
        pack = self.base.sync_mode.pack
        with patch.dict(pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for bad in [dict(av_plain377=False), dict(av_reader329=False), dict(av_player349=True),
                        *(dict(av_native389=v) for v in (1, 0, 'yes', None))]:
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([], None, video=False, **(options | bad))

    def test_unambiguous_metadata_before_any_observation(self):
        _, report, cfg = self.simulate()
        for validate, data in ((self.gate.hevc_main_report, report), (self.gates.options, report),
                               (self.live.av_hd_mode, cfg)):
            for key in ('av_native389', 'av_plain377', 'av_reader329', 'av_hevc_main_lab', 'av_hd_hevc'):
                for value in (False, 1, None):
                    with self.assertRaises(ValueError):
                        validate(data | {key: value})
                if key != 'av_native389':
                    with self.assertRaises(ValueError):
                        validate({k: v for k, v in data.items() if k != key})
            for key in ('av_player349', 'av_idr', 'av_sync271', 'av_other'):
                for value in (True, False):
                    with self.assertRaises(ValueError):
                        validate(data | {key: value})

    def test_worker_and_transfer_only_imports(self):
        with self.assertRaises(ValueError):
            self.base.simulate(WORKER)
        for bad in (prev.WORKER, WORKER[:-1], WORKER + MARK + b'\0', WORKER.replace(MARK, b'x' + MARK),
                    WORKER.replace(prev.TOKENS[0], b''), WORKER.replace(prev.prev.READER, b'')):
            with self.assertRaises(ValueError):
                self.gate.check_av_sync271_worker(bad, False, reader329=True, plain377=True, native389=True)
        for names in [*(IMPORTS - {k} for k in TRANSFER), IMPORTS | {b'_kVTTest'},
                      IMPORTS | {b'_VTDecompressionSessionDecodeFrame'}, IMPORTS | {b'_VTPixelTransferSessionTest'}]:
            with patch.object(pair, 'decoder_imports', return_value=names), self.assertRaises(ValueError):
                pair.verify_reader329_imports(WORKER, plain377=True, native389=True)
        with patch.object(pair, 'decoder_imports', return_value=IMPORTS), self.assertRaises(ValueError):
            pair.verify_reader329_imports(WORKER, plain377=True)

    def test_addon_rechecks_marker_and_imports(self):
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        binary, hevc = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME
        fixture = prev.sync.PRIOR.compare.CompareTests.addon_fixture
        for worker, names, ok in ((WORKER, IMPORTS, True), (prev.WORKER, IMPORTS, False),
                                  (WORKER, prev.IMPORTS, False)):
            raw, info = fixture({binary: 0o755}, **{binary: worker, hevc: prev.sync.PRIOR.MOVIE,
                                prev.CLIP: self.gate.plain377_asset(), 'wifi-bin/tb321fu-telemetry27': b'reader'})
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'MAIN720_SHA', prev.sync.DIGEST),
                  patch.object(pair, 'decoder_imports', return_value=names)):
                if ok:
                    pair.addon(raw, report | info, None)
                else:
                    with self.assertRaises(ValueError):
                        pair.addon(raw, report | info, None)


if __name__ == '__main__':
    unittest.main()
