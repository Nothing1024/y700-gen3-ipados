# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v25 adds only the pinned uncompressed control to v23. All jobs and IO are doubles."""
from hashlib import sha256
import unittest
from unittest.mock import Mock, patch
from zlib import crc32

import test_ipados27_av_reader_mode334 as prev

fmt, sync, pair = prev.fmt, prev.sync, prev.pair
FLAGS = [*prev.FLAGS, '--av-plain377']
SHA = '1df419a16f26679a866a69f40e227493a3da3a38df2a8cc3069711cd2443c182'
NAME = 'tb321fu-av27-2vuy-1df419a16f26679a.mov'
CLIP = 'wifi-bin/' + NAME
TOKENS = (b'TB321FU_AV_PLAIN_377', NAME.encode(), SHA.encode(), b'video/quicktime',
          b'byte_match', b'plain377', b'plain_us', b'color')
WORKER = prev.WORKER + b'\0'.join((*TOKENS, b''))
IMPORTS = prev.IMPORTS | {b'_CC_SHA256' + s for s in (b'', b'_Init', b'_Update', b'_Final')}


class PlainMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prev.ReaderMode.setUpClass()
        cls.reader = prev.ReaderMode()
        cls.gates, cls.gate, cls.live = cls.reader.gates, cls.reader.gate, cls.reader.live
        cls.sync_mode = cls.reader.old.prev

    def simulate(self, worker=WORKER):
        with patch.object(sync, 'FLAGS', FLAGS):
            return self.sync_mode.simulate(marker=fmt.KERNEL, worker=worker)

    def test_fixture_and_effective_pixels(self):
        data = self.gate.plain377_asset()
        self.assertEqual((len(data), sha256(data).hexdigest()), (1843941, SHA))
        self.assertEqual(self.gate.PLAIN377_NAME, NAME)
        samples = data[36:36+1843200]
        self.assertEqual(samples[::2], bytes([128])*921600)
        self.assertEqual(crc32(samples[1::2] + bytes([128])*460800), 0x7231fb6d)
        for bad in (data[:-1], b'X' + data[1:], bytearray(data)):
            with patch.object(self.gate, 'plain377_asset', return_value=bad), self.assertRaises(ValueError):
                self.simulate()

    def test_one_reader_job_same_window_one_extra_control(self):
        before, old, old_cfg = self.reader.simulate()
        build, report, cfg = self.simulate()
        self.assertTrue(pair.same(build, before | dict(plain377=True)))
        self.assertEqual(report['addon_files'].count(CLIP), 1)
        files = [name for name in report['addon_files'] if name != CLIP]
        self.assertTrue(pair.same(report | dict(addon_files=files), old | dict(av_plain377=True)))
        self.assertTrue(pair.same(cfg, old_cfg | dict(av_plain377=True)))
        self.assertEqual(self.live.enabled_probes(cfg), ['av'])
        self.assertEqual(cfg['seconds'], 95)
        self.assertIs(cfg['muted_adsp'], True)
        self.assertIs(self.live.av_eligibility_mode(cfg), False)
        self.live.check_probe_mode('av', dict(version=25, t=45), cfg)
        for version in [*range(1, 25), True, 25.0, '25', 26]:
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=version, t=45), cfg)
        for options, t in ((old_cfg, 45), (cfg, 96)):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=25, t=t), options)

    def test_original_failure_survives_control_pixels(self):
        _, _, cfg = self.simulate()
        packet = prev.reader.packet('count') | dict(version=25)
        control = prev.reader.packet('decoded_pts')['results'][0]['reader']
        control.update(file_bytes=1843941)
        control['image'].update(crc=0x7231fb6d, byte_match=True)
        row = packet['results'][0]
        row.update(plain377=control, plain_us=15000)
        parsed = self.live.parse_probe('av', prev.reader.line(packet), cfg)
        self.live.check_probe_mode('av', parsed, cfg)
        self.assertEqual(parsed['status'], 'reader')
        self.assertIs(parsed['ok'], False)
        for bad in (packet | dict(version=23), packet | dict(ok=True),
                    packet | dict(results=[row | dict(plain_us=6000000)]),
                    packet | dict(results=[{k: v for k, v in row.items() if k != 'plain377'}])):
            with self.assertRaises(ValueError):
                self.live.parse_probe('av', prev.reader.line(bad), cfg)

    def test_cli_and_direct_staging(self):
        av = ['--av-probe', *FLAGS]
        flags = sync.PRIOR.modes.BASE + av
        for key in flags[:-1]:
            self.gates.reject([k for k in flags if k != key])
        self.gates.reject(flags[:-1] + ['--av-plain37'])
        for key in [*av, *('--av-' + k for k in prev.OLD), '--av-player349', '--app-probe',
                    '--no-iris', '--vt-sequence', '--autoreset=90', '--extra-arg=vt-direct=1']:
            self.gates.reject(flags + [key])
        required = dict.fromkeys(('av', *(k[2:].replace('-', '_') for k in FLAGS)), True)
        pack = self.sync_mode.pack
        with patch.dict(pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for bad in [dict(av_reader329=False), dict(av_player349=True), dict(av_sync271=True),
                        *(dict(av_plain377=v) for v in (1, 0, 'yes', None))]:
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([], None, video=False, **(required | bad))
            for name in (CLIP, 'other.MOV'):
                with self.assertRaises(ValueError):
                    pack['stage_live_tools']([(name, 0o644, b'')], None, video=False, **required)

    def test_metadata_without_receipt(self):
        _, report, cfg = self.simulate()
        for validate, obj in ((self.gate.hevc_main_report, report), (self.gates.options, report),
                              (self.live.av_hd_mode, cfg)):
            for key in ('av_plain377', 'av_reader329', 'av_hevc_main_lab', 'av_hd_hevc', 'muted_adsp'):
                for bad in (False, 1, None):
                    with self.assertRaises(ValueError):
                        validate(obj | {key: bad})
            for key in [*prev.OLD, 'player349', 'other']:
                for bad in (False, True):
                    with self.assertRaises(ValueError):
                        validate(obj | {'av_' + key: bad})
            for bad in (True, 0, None):
                with self.assertRaises(ValueError):
                    validate(obj | dict(av_marker_stats=bad))
            with self.assertRaises(ValueError):
                validate({k: v for k, v in obj.items() if k != 'av_reader329'})
        with self.assertRaises(ValueError):
            self.gate.hevc_main_report({k: v for k, v in report.items() if k != 'av_plain377'})
        files = report['addon_files']
        for wrong in (files + [CLIP], files + ['other.MOV'], [f for f in files if f != CLIP]):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(addon_files=wrong))

    def test_worker_and_imports(self):
        with self.assertRaises(ValueError):
            self.reader.simulate(worker=WORKER)
        with self.assertRaises(ValueError):
            self.simulate(worker=prev.WORKER)
        for key in TOKENS:
            for bad in (WORKER.replace(key, b''), WORKER + key + b'\0', WORKER.replace(key+b'\0', key+b'x')):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    self.gate.check_av_sync271_worker(bad, False, reader329=True, plain377=True)
        for names in [*(IMPORTS - {k} for k in IMPORTS), IMPORTS | {b'_VTDecompressionSessionDecodeFrame'},
                      IMPORTS | {b'_OBJC_CLASS_$_AVPlayerItemVideoOutput'}]:
            with patch.object(pair, 'decoder_imports', return_value=names), self.assertRaises(ValueError):
                pair.verify_reader329_imports(WORKER, plain377=True)

    def test_embedded_control_size_mode_and_digest(self):
        _, report, _ = self.simulate()
        del report['metal_executable_sha256']
        worker, hevc = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.MAIN720_NAME
        media = self.gate.plain377_asset()

        def check(control, mode=0o644):
            data, meta = sync.PRIOR.compare.CompareTests.addon_fixture(
                {worker: 0o755, CLIP: mode}, **{worker: WORKER, hevc: sync.PRIOR.MOVIE, CLIP: control,
                                              'wifi-bin/tb321fu-telemetry27': b'reader'})
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'MAIN720_SHA', sync.DIGEST),
                  patch.object(pair, 'decoder_imports', return_value=IMPORTS)):
                pair.addon(data, report | meta, None)
        check(media)
        for bad in (media[:-1], media[:37] + b'X' + media[38:]):
            with self.assertRaises(ValueError):
                check(bad)
        with self.assertRaises(ValueError):
            check(media, 0o755)


if __name__ == '__main__':
    unittest.main()
