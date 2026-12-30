# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v24 selects paused player output. All workers, media and kernel inputs are doubles."""
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_reader_mode334 as prev

fmt, sync, pair = prev.fmt, prev.sync, prev.pair
FLAG = '--av-player349'
FLAGS = [*prev.FLAGS[:-1], FLAG]
OLD = [*prev.OLD, 'reader329']
MARK = b'TB321FU_AV_PLAYER_349'
SELECTORS = (b'pause', b'isMuted', b'volume', b'rate', b'timeControlStatus',
             b'allowsExternalPlayback', b'isExternalPlaybackActive', b'suppressesPlayerRendering',
             b'setMuted:', b'setVolume:', b'setSuppressesPlayerRendering:', b'setAllowsExternalPlayback:',
             b'seekToTime:toleranceBefore:toleranceAfter:completionHandler:', b'hasNewPixelBufferForItemTime:',
             b'copyPixelBufferForItemTime:itemTimeForDisplay:')
TOKENS = (MARK, b'player_us', b'pixel_status', b'handoff', b'counters', b'kern.tb321fu.vtdelivery27',
          b'kern.tb321fu.vtraster27', *SELECTORS)
IMPORTS = {b'_OBJC_CLASS_$_AVPlayer', b'_OBJC_CLASS_$_AVPlayerItem', b'_OBJC_CLASS_$_AVPlayerItemVideoOutput',
           b'_CVPixelBufferLockBaseAddress', b'_CVPixelBufferUnlockBaseAddress', b'_CVPixelBufferGetBaseAddressOfPlane',
           b'_CVPixelBufferGetBytesPerRowOfPlane', b'_CVPixelBufferGetWidthOfPlane', b'_CVPixelBufferGetHeightOfPlane',
           b'_CVPixelBufferGetPlaneCount', b'_sysctlbyname'}
WORKER = fmt.WORKER + b'\0'.join((*TOKENS, pair.MAIN720_NAME.encode(), sync.DIGEST.encode(), *sorted(IMPORTS), b''))


class PlayerMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prev.ReaderMode.setUpClass()
        cls.reader = prev.ReaderMode()
        cls.gates, cls.gate, cls.live = cls.reader.gates, cls.reader.gate, cls.reader.live
        cls.sync_mode = cls.reader.old.prev

    def simulate(self, *, marker=fmt.KERNEL, worker=WORKER):
        with patch.object(sync, 'FLAGS', FLAGS):
            return self.sync_mode.simulate(marker=marker, worker=worker)

    def test_only_reader_replaced(self):
        old_build, old_report, old_cfg = self.reader.simulate()
        build, report, cfg = self.simulate()
        self.assertTrue(pair.same(build, dict(local=True, hd=True, hd_hevc=True, player349=True)))
        for old, new, key in ((old_build, build, 'reader329'), (old_report, report, 'av_reader329'),
                              (old_cfg, cfg, 'av_reader329')):
            self.assertIs(old[key], True)
            self.assertTrue(pair.same(new, {k.replace('reader329', 'player349'): v for k, v in old.items()}))
        self.assertEqual(self.live.enabled_probes(cfg), ['av'])
        self.assertEqual(cfg['seconds'], 95)
        self.assertIs(cfg['muted_adsp'], True)
        self.assertIs(self.gate.hevc_main_report(report), True)
        self.assertIs(self.live.av_eligibility_mode(cfg), False)
        for options, version in ((old_cfg, 23), (cfg, 24)):
            self.live.check_probe_mode('av', dict(version=version, t=45), options)
            for bad in [*set(range(1, 26)) - {version}, True, float(version), str(version)]:
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('av', dict(version=bad, t=45), options)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=version, t=96), options)

    def test_no_new_pixel_and_unchanged_window(self):
        _, _, cfg = self.simulate()
        _, _, old = self.reader.simulate()
        prior = prev.reader.packet('count')
        row = {k: v for k, v in prior['results'][0].items() if k in ('handoff', 'sync271', 'format305')}
        row.update(player_us=170000, player=dict(status='no_new', error=0, file_bytes=2735, tracks=True,
                                                ready=True, seek=True, has_new=False, image=None))
        packet = prior | dict(version=24, results=[row], status='player')
        parsed = self.live.parse_probe('av', prev.reader.line(packet), cfg)
        self.live.check_probe_mode('av', parsed, cfg)
        self.assertIs(parsed['ok'], False)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode('av', parsed, old)
        for error in (packet | dict(ok=True), packet | dict(version=23), prior | dict(version=24)):
            with self.assertRaises(ValueError):
                self.live.parse_probe('av', prev.reader.line(error), cfg)

        def point(t):
            return dict(compact=dict(version=4, sampleCount=t//5, t=t, powerValid=7, elapsedMs=t*1000,
                                     cpuMaxMC=67000, gpuMC=55000, batteryMC=34000),
                        auxiliaryTerminal=dict(thermalStage=2, thermalSamples=t//5, irisObserved=1,
                                               thermalOverCrit=0, thermalCritActive=0, speedLimitPct=100))
        self.assertTrue(self.live.av_hd_matches(parsed, [point(40), point(45)]))
        self.assertFalse(self.live.av_hd_matches(parsed, [point(45)]))
        for section, key, value in (('compact', 'gpuMC', 80000), ('compact', 'batteryMC', 43000),
                                    ('compact', 'elapsedMs', 47001), ('compact', 'cpuMaxMC', 66999),
                                    ('auxiliaryTerminal', 'speedLimitPct', 99),
                                    ('auxiliaryTerminal', 'thermalOverCrit', 1)):
            current = point(45)
            current[section][key] = value
            self.assertFalse(self.live.av_hd_matches(parsed, [point(40), current]))

    def test_exact_cli_and_stage(self):
        av = ['--av-probe', *FLAGS]
        flags = sync.PRIOR.modes.BASE + av
        for key in flags[:-1]:
            self.gates.reject([k for k in flags if k != key])
        for key in av:
            self.gates.reject([key[:-1] if k == key else k for k in flags])
        for key in [*av, *('--av-' + k for k in OLD), '--app-probe', '--no-iris', '--vt-sequence',
                    '--autoreset=90', '--extra-arg=vt-direct=1', '--extra-arg=vt-hevc=1']:
            self.gates.reject(flags + [key])
        required = dict.fromkeys(('av', *(k[2:].replace('-', '_') for k in FLAGS)), True)
        pack = self.sync_mode.pack
        with patch.dict(pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            def reject(**changes):
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([], None, video=False, **(required | changes))
            for key in required:
                for bad in (0, 1, None, [], 'true'):
                    reject(**{key: bad})
                if key != 'av_player349':
                    reject(**{key: False})
            for key in OLD:
                for bad in (True, 0, None):
                    reject(**{'av_' + key: bad})

    def test_metadata_without_receipt(self):
        _, report, cfg = self.simulate()
        for validate, obj, probe in ((self.gate.hevc_main_report, report, 'av_probe'),
                                     (self.gates.options, report, 'av_probe'),
                                     (self.live.av_hd_mode, cfg, 'av')):
            validate(obj)
            for key in ('av_player349', 'av_hevc_main_lab', 'av_local', 'av_hd', 'av_hd_hevc', probe, 'muted_adsp'):
                with self.assertRaises(ValueError):
                    validate({k: v for k, v in obj.items() if k != key})
                for bad in (False, 1, None, 'yes', []):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        validate(obj | {key: bad})
            for key in [*OLD, 'unrecognized']:
                for bad in (True, False, 1, None):
                    with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                        validate(obj | {'av_' + key: bad})
            for bad in (True, 0, None):
                with self.assertRaises(ValueError):
                    validate(obj | dict(av_marker_stats=bad))
            for bad in (True, False):
                with self.assertRaises(ValueError):
                    validate(obj | {'av' if probe == 'av_probe' else 'av_probe': bad})
        for bad in (90, 95.0):
            with self.assertRaises(ValueError):
                self.live.av_hd_mode(cfg | dict(seconds=bad))
        for extra in ('wifi-bin/' + pair.HD_HEVC_NAME, 'extra.MP4', 'wifi-bin/tb321fu-app27'):
            with self.assertRaises(ValueError):
                self.gate.hevc_main_report(report | dict(addon_files=report['addon_files'] + [extra]))

    def test_worker_counters_and_muting(self):
        for marker in (b'', sync.KERNEL, fmt.KERNEL[len(sync.KERNEL):], fmt.KERNEL[:-1],
                       fmt.KERNEL + sync.KERNEL, fmt.KERNEL + b'TB321FU_VT_FORMAT305'):
            with self.assertRaises(SystemExit):
                self.simulate(marker=marker)
        check = self.gate.check_av_sync271_worker
        check(WORKER, False, player349=True)
        for options in ((False, False, False, 1), (False, False, True, True), (True, True, False, True)):
            with self.assertRaises(ValueError):
                check(WORKER, *options)
        for token in (*TOKENS, sync.MARK, b'TB321FU_AV_FORMAT_305', b'kern.tb321fu.vtsync27', b'sync271', b'format305'):
            for bad in (WORKER.replace(token, b''), WORKER + token + b'\0',
                        WORKER.replace(token + b'\0', token + b'x')):
                with self.subTest(token=token), self.assertRaises(ValueError):
                    check(bad, False, player349=True)
        # Mach-O symbol suffixes may contain the same text and are not selectors.
        check(WORKER + b'display\0' + b''.join(b'symbol_' + k + b'\0' for k in SELECTORS),
              False, player349=True)
        for key in SELECTORS:
            for replacement in (b'name_' + key, key + b'\0' + key):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    check(WORKER.replace(key, replacement), False, player349=True)
        for key in (prev.READER, b'reader_us', b'has_surface', b'surface_requested', b'TB321FU_AV_WAIT_215',
                    b'play', b'setRate:', b'prerollAtRate:completionHandler:', b'playImmediatelyAtRate:', b'vt_us'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(WORKER + key + b'\0', False, player349=True)
        with self.assertRaises(ValueError):
            self.simulate(worker=prev.WORKER)
        with self.assertRaises(ValueError):
            self.reader.simulate(worker=WORKER)

    def test_embedded_program_and_only_pinned_clip(self):
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        binary, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME

        def check(body=WORKER, names=IMPORTS, media=sync.PRIOR.MOVIE, mode=0o755):
            data, info = sync.PRIOR.compare.CompareTests.addon_fixture(
                {binary: mode}, **{binary: body, clip: media, 'wifi-bin/tb321fu-telemetry27': b'collector'})
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', sync.DIGEST),
                  patch.object(pair, 'decoder_imports', return_value=names)):
                pair.addon(data, report | info, None)

        check()
        for key in IMPORTS:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(names=IMPORTS - {key})
        for key in (b'_VTIsHardwareDecodeSupported', b'_VTDecompressionSessionDecodeFrame',
                    b'_kVTDecompressionPropertyKey_Test', b'_kCVPixelBufferIOSurfacePropertiesKey',
                    b'_CMBlockBufferCopyDataBytes', b'_CMSampleBufferGetImageBuffer', b'_CVPixelBufferGetIOSurface',
                    b'_OBJC_CLASS_$_AVPlayerLayer', b'_OBJC_CLASS_$_AVSampleBufferDisplayLayer',
                    b'_OBJC_CLASS_$_AVAssetReader', b'_OBJC_CLASS_$_AVAssetReaderTrackOutput'):
            with self.subTest(key=key), self.assertRaises(ValueError):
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
