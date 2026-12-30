# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v23 uses a decoded reader with the v22 clip and observers, without a VT submission."""
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_format_mode305 as fmt
import test_ipados27_av_reader329 as reader

sync = fmt.previous
pair = sync.PAIR
FLAG = '--av-reader329'
FLAGS = ['--av-local', '--av-hd', '--av-hd-hevc', sync.LAB, FLAG]
OLD = ('delivery idr handoff shared eligibility main720 surface185 wait215 async215 '
       'port227 record227 sync271 format305').split()
READER = b'TB321FU_AV_READER_329'
IMPORTS = {b'_OBJC_CLASS_$_AVAssetReader', b'_OBJC_CLASS_$_AVAssetReaderTrackOutput',
           b'_CMSampleBufferGetImageBuffer', b'_CVPixelBufferLockBaseAddress',
           b'_CVPixelBufferUnlockBaseAddress', b'_CVPixelBufferGetBaseAddressOfPlane',
           b'_CVPixelBufferGetIOSurface', b'_sysctlbyname'}
WORKER = fmt.WORKER + b'\0'.join((READER, b'reader_us', b'pixel_status', b'has_surface',
                                 b'handoff', b'counters', b'kern.tb321fu.vtdelivery27',
                                 b'kern.tb321fu.vtraster27', pair.MAIN720_NAME.encode(),
                                 sync.DIGEST.encode(), *sorted(IMPORTS), b''))


class ReaderMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fmt.FormatMode.setUpClass()
        cls.old = fmt.FormatMode()
        cls.gates, cls.gate, cls.live = cls.old.gates, cls.old.gate, cls.old.live

    def simulate(self, *, marker=fmt.KERNEL, worker=WORKER):
        with patch.object(sync, 'FLAGS', FLAGS):
            return self.old.prev.simulate(marker=marker, worker=worker)

    def test_reader_only_same_input_and_lab(self):
        _, report22, config22 = self.old.simulate()
        build, report, config = self.simulate()
        self.assertTrue(pair.same(build, reader.OPTS))
        for old, new in ((report22, report), (config22, config)):
            expected = {k: v for k, v in old.items() if k not in {'av_' + key for key in OLD}}
            self.assertTrue(pair.same(new, expected | dict(av_reader329=True)))
        self.assertEqual(self.live.enabled_probes(config), ['av'])
        self.assertEqual(config['seconds'], 95)
        self.assertTrue(config['muted_adsp'])
        self.assertIs(self.gate.hevc_main_report(report), True)
        self.assertIs(self.live.av_eligibility_mode(config), False)
        for status in ('ok', 'count', 'decoded_pts'):
            parsed = reader.P['parse_av'](reader.line(reader.packet(status)))
            self.live.check_probe_mode('av', parsed, config)
            self.assertIs(parsed['ok'], status == 'ok')
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', parsed, config22)
        for bad in [*range(1, 23), True, 23.0, 24]:
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=bad, t=45), config)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode('av', dict(version=23, t=96), config)

    def test_exact_flags_and_staging(self):
        av = ['--av-probe', *FLAGS]
        flags = sync.PRIOR.modes.BASE + av
        for key in flags[:-1]:
            self.gates.reject([k for k in flags if k != key])
        self.gates.reject(flags[:-1] + ['--av-reader'])
        for key in [*av, *('--av-' + k for k in OLD), '--av-hd-hev', '--app-probe',
                    '--no-iris', '--vt-sequence', '--autoreset=90', '--extra-arg=vt-direct=1']:
            self.gates.reject(flags + [key])
        required = dict.fromkeys(('av', *(k[2:].replace('-', '_') for k in FLAGS)), True)
        pack = self.old.prev.pack
        with patch.dict(pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for key in required:
                for bad in (1, None, 'yes', []):
                    with self.assertRaises(ValueError):
                        pack['stage_live_tools']([], None, video=False, **(required | {key: bad}))
                if key != 'av_reader329':
                    with self.assertRaises(ValueError):
                        pack['stage_live_tools']([], None, video=False, **(required | {key: False}))
            for key in OLD:
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([], None, video=False, **(required | {'av_' + key: True}))

    def test_sidecar_and_live_must_be_unambiguous_without_a_reply(self):
        _, report, config = self.simulate()
        for validate, obj, probe in ((self.gate.hevc_main_report, report, 'av_probe'),
                                     (self.gates.options, report, 'av_probe'),
                                     (self.live.av_hd_mode, config, 'av')):
            validate(obj)
            for key in ('av_reader329', 'av_hevc_main_lab', 'av_local', 'av_hd', 'av_hd_hevc',
                        probe, 'muted_adsp'):
                with self.assertRaises(ValueError):
                    validate({k: v for k, v in obj.items() if k != key})
                for bad in (False, 1, None, 'yes', []):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        validate(obj | {key: bad})
            for key in OLD:
                for bad in (True, False, 1, None):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        validate(obj | {'av_' + key: bad})
        for validate, obj in ((self.gate.hevc_main_report, report | dict(av=False)),
                              (self.live.av_hd_mode, config | dict(av_probe=False))):
            with self.assertRaises(ValueError):
                validate(obj)
        for bad in (90, 95.0):
            with self.assertRaises(ValueError):
                self.live.av_hd_mode(config | dict(seconds=bad))
        for extra in ('wifi-bin/' + pair.HD_HEVC_NAME, 'extra.MP4', 'wifi-bin/tb321fu-app27'):
            with self.assertRaises(ValueError):
                self.gate.hevc_main_report(report | dict(addon_files=report['addon_files'] + [extra]))

    def test_kernel_and_worker_match(self):
        for marker in (b'', sync.KERNEL, fmt.KERNEL[len(sync.KERNEL):], fmt.KERNEL[:-1],
                       fmt.KERNEL + sync.KERNEL, fmt.KERNEL + b'TB321FU_VT_FORMAT305'):
            with self.assertRaises(SystemExit):
                self.simulate(marker=marker)
        for token in (READER, sync.MARK, b'TB321FU_AV_FORMAT_305', b'kern.tb321fu.vtdelivery27',
                      b'kern.tb321fu.vtraster27', b'kern.tb321fu.vtsync27', b'handoff', b'format305',
                      b'sync271', b'counters', b'has_surface', b'pixel_status', b'reader_us'):
            for bad in (WORKER.replace(token, b''), WORKER + token + b'\0',
                        WORKER.replace(token + b'\0', token + b'x')):
                with self.subTest(token=token), self.assertRaises(ValueError):
                    self.gate.check_av_sync271_worker(bad, False, False, True)
        with self.assertRaises(ValueError):
            self.simulate(worker=fmt.WORKER)
        with self.assertRaises(ValueError):
            self.old.simulate(worker=WORKER)

    def test_embedded_program_imports_and_clip(self):
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        binary, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME

        def check(body=WORKER, names=IMPORTS, media=sync.PRIOR.MOVIE, mode=0o755):
            data, info = sync.PRIOR.compare.CompareTests.addon_fixture(
                {binary: mode}, **{binary: body, clip: media, 'wifi-bin/tb321fu-telemetry27': b'reader'})
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', sync.DIGEST),
                  patch.object(pair, 'decoder_imports', return_value=names)):
                pair.addon(data, report | info, None)

        check()
        for token in (b'TB321FU_AV_SURFACE_185', b'surface_requested', b'TB321FU_AV_WAIT_215',
                      b'TB321FU_AV_ASYNC_215', b'TB321FU_AV_PORT_227', b'TB321FU_AV_RECORD_227',
                      b'eligibility', b'hardware_status', b'vt_us', pair.HD_HEVC_NAME.encode(),
                      pair.HD_ASSET_NAME.encode(), pair.HD_HEVC_SHA.encode(), pair.HD_ASSET_SHA.encode()):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(body=WORKER + token + b'\0')
        for key in IMPORTS:
            with self.assertRaises(ValueError):
                check(names=IMPORTS - {key})
        for key in (b'_VTIsHardwareDecodeSupported', b'_VTDecompressionSessionDecodeFrame',
                    b'_VTDecompressionSessionDecodeFrameWithOutputHandler', b'_kVTDecompressionPropertyKey_Test',
                    b'_kCVPixelBufferIOSurfacePropertiesKey', b'_CMBlockBufferCopyDataBytes'):
            with self.assertRaises(ValueError):
                check(names=IMPORTS | {key})
        for bad in (sync.PRIOR.MOVIE[:-1], b'Y' * len(sync.PRIOR.MOVIE)):
            with self.assertRaises(ValueError):
                check(media=bad)
        for token in (pair.MAIN720_NAME.encode(), sync.DIGEST.encode()):
            with self.assertRaises(ValueError):
                check(body=WORKER.replace(token, b'MISSING'))
        with self.assertRaises(ValueError):
            check(mode=0o644)


if __name__ == '__main__':
    unittest.main()
