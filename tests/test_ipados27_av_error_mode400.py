# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in numeric Reader errors. Simulated jobs, tools, imports and in-memory media."""
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_native_mode390 as native

sync, pair = native.prev.sync, native.pair
FLAGS = [*native.FLAGS, '--av-error399']
MARK = b'TB321FU_AV_ERROR_399'
WORKER = native.WORKER + MARK + b'\0'


class ErrorMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        native.NativeMode.setUpClass()
        cls.old = native.NativeMode()
        cls.gate, cls.gates, cls.live = cls.old.gate, cls.old.gates, cls.old.live

    def simulate(self, worker=WORKER):
        with patch.object(native, 'FLAGS', FLAGS):
            return self.old.simulate(worker)

    def test_only_error_option_and_matching_receipt(self):
        old, report26, cfg26 = self.old.simulate()
        build, report, cfg = self.simulate()
        self.assertTrue(pair.same(build, old | dict(error399=True)))
        for before, after in ((report26, report), (cfg26, cfg)):
            self.assertNotIn('av_error399', before)
            self.assertTrue(pair.same(after, before | dict(av_error399=True)))
        self.assertEqual(self.live.enabled_probes(cfg), ['av'])
        self.assertEqual(cfg['seconds'], 95)
        self.assertIs(cfg['muted_adsp'], True)
        self.live.check_probe_mode('av', dict(version=27, t=45), cfg)
        for options, v, t in [(cfg26, 27, 45), (cfg, 27, 96),
                              *((cfg, x, 45) for x in [*range(1, 27), 28, 27.0, True])]:
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=v, t=t), options)

    def test_cli_and_direct_staging(self):
        flags = sync.PRIOR.modes.BASE + ['--av-probe', *FLAGS]
        for flag in flags[:-1]:
            self.gates.reject([f for f in flags if f != flag])
        self.gates.reject(flags[:-1] + ['--av-error39'])
        for extra in [*FLAGS, '--av-player349', '--av-idr', '--av-sync271', '--vt-sequence', '--app-probe',
                      '--autoreset=90', '--extra-arg=vt-direct=1']:
            self.gates.reject(flags + [extra])
        options = dict.fromkeys(('av', *(f[2:].replace('-', '_') for f in FLAGS)), True)
        pack = self.gates.pack
        with patch.dict(pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for bad in [dict(av_native389=False), dict(av_plain377=False), dict(av_reader329=False),
                        *(dict(av_error399=v) for v in (1, 0, 'yes', None))]:
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([], None, video=False, **(options | bad))

    def test_metadata_without_receipt(self):
        _, report, cfg = self.simulate()
        for validate, data in ((self.gate.hevc_main_report, report), (self.gates.options, report),
                               (self.live.av_hd_mode, cfg)):
            for key in ('av_error399', 'av_native389', 'av_plain377', 'av_reader329', 'av_hevc_main_lab'):
                for value in (False, 1, None):
                    with self.assertRaises(ValueError):
                        validate(data | {key: value})
                if key != 'av_error399':
                    with self.assertRaises(ValueError):
                        validate({k: v for k, v in data.items() if k != key})
            for key in ('av_player349', 'av_idr', 'av_sync271', 'av_other'):
                for value in (True, False):
                    with self.assertRaises(ValueError):
                        validate(data | {key: value})

    def test_worker_and_unchanged_imports(self):
        with self.assertRaises(ValueError):
            self.old.simulate(WORKER)
        for bad in (native.WORKER, WORKER[:-1], WORKER + MARK + b'\0', WORKER.replace(MARK, b'x' + MARK),
                    WORKER.replace(native.MARK, b''), WORKER.replace(native.prev.TOKENS[0], b'')):
            with self.assertRaises(ValueError):
                self.gate.check_av_sync271_worker(bad, False, reader329=True, plain377=True, native389=True,
                                                  error399=True)
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        binary, hevc = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME
        media = {native.prev.CLIP: self.gate.plain377_asset(), hevc: sync.PRIOR.MOVIE,
                 'wifi-bin/tb321fu-telemetry27': b'reader'}
        for worker, names, ok in ((WORKER, native.IMPORTS, True), (native.WORKER, native.IMPORTS, False),
                                  (WORKER, native.IMPORTS | {b'_VTDecompressionSessionDecodeFrame'}, False)):
            raw, info = sync.PRIOR.compare.CompareTests.addon_fixture({binary: 0o755}, **media, **{binary: worker})
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', sync.DIGEST),
                  patch.object(pair, 'decoder_imports', return_value=names)):
                if ok:
                    pair.addon(raw, report | info, None)
                else:
                    with self.assertRaises(ValueError):
                        pair.addon(raw, report | info, None)


if __name__ == '__main__':
    unittest.main()
