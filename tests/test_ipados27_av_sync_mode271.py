# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Gate v21 on the full v20 lab mode, paired kernel and worker. All build and IO steps are doubles."""
from hashlib import sha256
from inspect import Parameter, signature
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import test_ipados27_av_port_mode228 as port

PRIOR = port.prior
PAIR = PRIOR.compare.pair
LAB = '--av-hevc-main-lab'
SYNC = '--av-sync271'
FLAGS = PRIOR.CHAIN + PRIOR.STEPS + port.STEPS + [LAB, SYNC]
KERNEL = b'vtsync27\0S,tb321fu_vtsync27\0'
MARK = b'TB321FU_AV_SYNC_271'
WORKER = b'\0' + MARK + b'\0sync271\0kern.tb321fu.vtsync27\0'
BAD_WORKERS = (b'', WORKER * 2, WORKER.replace(MARK, MARK+b'x'), WORKER.replace(MARK, b'x'+MARK),
               WORKER.replace(b'sync271', b'other'), WORKER.replace(b'vtsync27', b'wrong'), WORKER[:-1])
DIGEST = sha256(PRIOR.MOVIE).hexdigest()


class SyncMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port.PortMode.setUpClass()
        cls.old = port.PortMode()
        cls.gates, cls.pack, cls.live, cls.gate = cls.old.gates, cls.old.pack, cls.old.live, cls.old.gate

    def simulate(self, enabled=True, *, marker=KERNEL, worker=WORKER):
        gate = self.gate
        kernel = gate.SILENT_KERNEL + b' ' + gate.HEVC_MAIN_MARKER + marker
        stage = self.pack['stage_live_tools']

        def fake_worker(*args, **kwargs):
            read = Path.read_bytes
            with patch.object(Path, 'read_bytes', lambda p: worker if p.name == 'tb321fu-av27' else read(p)):
                return stage(*args, **kwargs)

        with (patch.dict(self.pack, stage_live_tools=fake_worker), patch.object(gate, 'SILENT_KERNEL', kernel),
              patch.object(gate, 'MAIN720_SHA', DIGEST), patch.object(gate, 'main720_asset', return_value=PRIOR.MOVIE)):
            return self.gates.simulate(*(FLAGS if enabled else FLAGS[:-1]), kind='av')

    def test_one_extra_mode_no_new_boot_arguments(self):
        before, base, old = self.old.simulate(20, lab=True)
        build, meta, opts = self.simulate()
        self.assertTrue(PAIR.same(build, before | dict(sync271=True)))
        self.assertNotEqual(meta['kernel_sha256'], base['kernel_sha256'])
        self.assertTrue(PAIR.same(meta, base | dict(av_sync271=True, kernel_sha256=meta['kernel_sha256'])))
        self.assertTrue(PAIR.same(opts, old | dict(av_sync271=True, kernel_sha256=meta['kernel_sha256'])))
        self.assertEqual(self.live.enabled_probes(opts), ['av'])
        self.assertEqual(opts['seconds'], 95)
        self.assertIs(self.gate.hevc_main_report(meta), True)
        for mode, selected in ((old, 20), (opts, 21)):
            self.live.check_probe_mode('av', dict(version=selected, t=45), mode)
            for version in set(range(1, 23)) - {selected}:
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('av', dict(version=version, t=45), mode)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('av', dict(version=selected, t=96), mode)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode('av', dict(version=21.0, t=45), opts)
        self.assertNotIn('av_sync271', old)
        self.assertNotIn('av_sync271', base)
        self.assertNotIn('sync271', before)

    def test_complete_cli_and_staging_chain(self):
        params = signature(self.pack['stage_live_tools']).parameters
        self.assertIn('av_sync271', params)
        self.assertIs(params['av_sync271'].kind, Parameter.KEYWORD_ONLY)
        self.assertIs(params['av_sync271'].default, False)
        flags = PRIOR.modes.BASE + ['--av-probe'] + FLAGS
        for flag in flags[:-1]:
            self.gates.reject([k for k in flags if k != flag])
        for extra in (SYNC, '--av-delivery', '--app-probe', '--frame-probe', '--no-iris', '--vt-sequence',
                      '--autoreset=90', '--extra-arg=vt-direct=1', '--extra-arg=vt-hevc=1'):
            self.gates.reject(flags + [extra])
        self.gates.reject(flags[:-1] + ['--av-sync'])
        self.gates.reject(flags + ['--av-sync'])
        required = dict.fromkeys(('av', *(k[2:].replace('-', '_') for k in FLAGS)), True)
        with patch.dict(self.pack, runpy=Mock(run_path=Mock(side_effect=AssertionError('unexpected build')))):
            for key in required:
                if key != 'av_sync271':
                    with self.assertRaises(ValueError):
                        self.pack['stage_live_tools']([], None, video=False,
                                                       **{k: v for k, v in required.items() if k != key})
            for key in ('av_sync271', 'av_record227', 'av_hevc_main_lab'):
                for bad in (0, 1, None, 'true', []):
                    with self.assertRaises(ValueError):
                        self.pack['stage_live_tools']([], None, video=False, **(required | {key: bad}))

    def test_metadata_rejected_before_any_receipt(self):
        _, base, old = self.old.simulate(20, lab=True)
        for validator, obj in ((self.gate.hevc_main_report, base), (self.gates.options, base),
                               (self.live.av_hd_mode, old)):
            selected = obj | dict(av_sync271=True)
            validator(selected)
            for key in ('av_record227', 'av_port227', 'av_async215', 'av_wait215', 'av_surface185',
                        'av_main720', 'av_eligibility', 'av_shared', 'av_hevc_main_lab', 'muted_adsp', 'av_sync271'):
                if key != 'av_sync271':
                    with self.assertRaises(ValueError):
                        validator({k: val for k, val in selected.items() if k != key})
                for bad in (False, 0, 1, None, 'true', []):
                    with self.subTest(fn=validator.__name__, key=key, bad=bad), self.assertRaises(ValueError):
                        validator(selected | {key: bad})
        for bad in (dict(seconds=90), dict(video=True), dict(app=True), dict(av_delivery=True), dict(vt_fixture=True)):
            with self.assertRaises(ValueError):
                self.live.av_hd_mode(old | dict(av_sync271=True) | bad)
        _, no_lab, _ = self.old.simulate(20)
        with self.assertRaises(ValueError):
            self.gates.options(no_lab | dict(av_sync271=True, av_hevc_main_lab=True))

    def test_pack_requires_matching_kernel_and_worker(self):
        for bad in (b'', KERNEL[:-1], KERNEL.replace(b'\0S,', b'\0xS,'), KERNEL * 2):
            with self.assertRaisesRegex(SystemExit, 'SYNC271'):
                self.simulate(marker=bad)
        with self.assertRaisesRegex(SystemExit, 'SYNC271'):
            self.simulate(False, worker=b'')
        for bad in BAD_WORKERS:
            with self.assertRaises(ValueError):
                self.simulate(worker=bad)
        with self.assertRaises(ValueError):
            self.simulate(False, marker=b'')

    def test_embedded_worker_and_session_callback_imports(self):
        _, base, _ = self.old.simulate(20, lab=True)
        del base['metal_executable_sha256']
        binary, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + PAIR.MAIN720_NAME
        imports = {port.FRAME, port.WAIT, b'_VTIsHardwareDecodeSupported', b'_CVPixelBufferGetIOSurface',
                   b'_kCVPixelBufferIOSurfacePropertiesKey'}
        tokens = (b'AVAssetReaderTrackOutput', *sorted(imports), b'reader_us', b'vt_us', b'pixel_status',
                  b'hardware_status', b'handoff', b'counters', b'kern.tb321fu.vtraster27', b'kern.tb321fu.vtdelivery27',
                  b'shared_status', b'_kVTDecompressionPropertyKey_PixelBufferPoolIsShared', b'eligibility',
                  b'decodable', PAIR.MAIN720_NAME.encode(), DIGEST.encode(), b'TB321FU_AV_SURFACE_185',
                  b'surface_requested', b'has_surface', b'TB321FU_AV_WAIT_215', b'TB321FU_AV_ASYNC_215',
                  port.PORT, port.RECORD)

        def check(enabled, extra, names=imports):
            body = b'\0'.join((*tokens, b'')) + extra
            data, info = PRIOR.compare.CompareTests.addon_fixture(
                {binary: 0o755}, **{binary: body, clip: PRIOR.MOVIE, 'wifi-bin/tb321fu-telemetry27': b'reader'})
            meta = base | info | (dict(av_sync271=True) if enabled else {})
            with (patch.object(PAIR, 'code_hash', return_value='5'*40), patch.object(PAIR, 'MAIN720_SHA', DIGEST),
                  patch.object(PAIR, 'decoder_imports', return_value=names)):
                PAIR.addon(data, meta, None)

        check(False, b'')
        check(True, WORKER)
        for bad in BAD_WORKERS:
            with self.assertRaises(ValueError):
                check(True, bad)
        with self.assertRaises(ValueError):
            check(False, WORKER)
        for names in (imports - {port.WAIT}, imports - {port.FRAME}, imports | {port.BLOCK}):
            with self.assertRaises(ValueError):
                check(True, WORKER, names)

    def test_clock_thermal_and_power_gates_unchanged(self):
        _, _, opts = self.old.simulate(20, lab=True)
        selected = opts | dict(av_sync271=True)
        receipt = dict(version=21, t=45, status='vt', cpu_mc=60000)
        self.live.check_probe_mode('av', receipt, selected)

        def capture(t):
            return dict(compact=dict(version=4, sampleCount=t//5, t=t, powerValid=7, elapsedMs=t*1000,
                                     cpuMaxMC=60000, gpuMC=55000, batteryMC=34000),
                        auxiliaryTerminal=dict(thermalStage=2, thermalSamples=t//5, irisObserved=1,
                                               thermalOverCrit=0, thermalCritActive=0, speedLimitPct=100))
        self.assertTrue(self.live.av_hd_matches(receipt, [capture(40), capture(45)]))
        self.assertFalse(self.live.av_hd_matches(receipt, [capture(45)]))
        for section, field, value in (('compact', 'gpuMC', 80000), ('compact', 'batteryMC', 43000),
                                      ('compact', 'cpuMaxMC', 59999), ('compact', 'elapsedMs', 47001),
                                      ('auxiliaryTerminal', 'speedLimitPct', 99),
                                      ('auxiliaryTerminal', 'thermalOverCrit', 1)):
            point = capture(45)
            point[section][field] = value
            self.assertFalse(self.live.av_hd_matches(receipt, [capture(40), point]))


if __name__ == '__main__':
    unittest.main()
