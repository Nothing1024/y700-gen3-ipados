# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check v17 CLI, builder kwargs, emitted report and live reader entirely in memory."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
BASE = '--muted --live-only --live-telemetry --autoreset=95 --extra-arg=tb-g2=2 --metal-lab=small'.split()
SINGLE = ('--frame-probe --frame-progress --frame-deferred --frame-compact --frame-all --frame-profile '
          '--frame-pair --frame-poll --frame-notify --frame-full-res --frame-stripes --frame-single').split()
GPU = '--frame-yuv-gpu'
AHEAD = '--frame-nv12-prefetch'


class PrefetchPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Avoid loading a reference tree, even on hosts that have it installed.
        cls.external = {key: Mock() for key in ('unixnu', 'unixnu.config', 'inject_gpu_adt')}
        cls.external['unixnu'].runtime.seed_uuid.return_value = 'MOCK'
        with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]), patch.dict(sys.modules, cls.external):
            import tb321fu_ipados27_live as live
            cls.live = live
            cls.pack = runpy.run_path(str(SCRIPTS / 'pack-tb321fu-ipados27-gate2.py'))['main'].__globals__

    def test_invalid_combinations_stop_before_build(self):
        full = BASE + SINGLE + [GPU, AHEAD]
        for args in ([k for k in full if k != omit] for omit in full[:-1]):
            self.reject(args)
        for other in ('--frame-row-pair', '--frame-neon-pair', '--frame-color-pair', '--perf-probe', '--app-probe'):
            self.reject(full + [other])

    def reject(self, args):
        with (self.subTest(args=args), patch.object(sys, 'argv', ['pack', *args]),
              patch.object(self.pack['gate'], 'validate_extra', side_effect=AssertionError('unexpected build')),
              redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err):
            self.pack['main']()
        self.assertEqual(err.exception.code, 2)

    def simulate(self, extra, *, reader=None, gov_kernel=True, peaks_kernel=False):
        # Exercise main -> build_images -> stage_live_tools. No input or output
        # files, SDK, firmware, tool invocation, signing or image construction.
        frame = Mock(side_effect=lambda path, **kw: path / 'bin/tb321fu-frame27')
        tools = {
            'scripts': dict(verified_cdhash=Mock(), sign_launchd_cache=Mock(),
                            merge_launchd_cache=Mock(return_value=dict(original_entries_preserved=True,
                                                                      added_jobs=['reader', 'frame']))),
            'tb321fu-telemetry27': dict(build=reader or (lambda path: dict(binary=path / 'bin/tb321fu-telemetry27'))),
            'tb321fu-frame27': dict(build=frame),
        }
        loader = Mock(run_path=lambda name: tools[Path(name).parent.name])
        metal = Mock(CACHE=Path('cache'), VARIANTS=('small',), revision=Mock(return_value='mock'),
                     verify=Mock(return_value=Path('cache/metal')))
        addon = Mock()
        variant = Mock(side_effect=lambda kind, args, *a, **kw: dict(
            image_bytes=0, image_mib=0, image_sha256='a'*64, kernel_args=' '.join(args), kernel_args_len=1))

        def collect(*_):
            files = [entry[0] for entry in addon.call_args.args[1]]
            return dict(addon_files=files, addon_bytes=0, addon_sha256='a'*64,
                        metal_executable_sha256='b'*64, addon_cdhashes=[])

        def read_bytes(path):
            if path == self.pack['KERNEL_PATH']:
                return (self.pack['gate'].SILENT_KERNEL + b' MOCK snapshot27 S,tb321fu_sensorcounts27\0'
                        b'S,tb321fu_loadhistory27\0early27\0tb-kt\0tb-su\0' +
                        (b'tb-go\0' if gov_kernel else b'') + (b'tb-tp\0' if peaks_kernel else b''))
            if path.name == 'bundle-receipt.json':
                return json.dumps(dict(signed_executable_sha256='b'*64)).encode()
            return b''

        mocks = dict(metal_lab=metal, runpy=loader, pack_lock=lambda _: nullcontext(), FD_SIZE=0,
                     tempfile=Mock(TemporaryDirectory=Mock(return_value=nullcontext('mock'))),
                     resolve_pack_build_id=lambda: 'test', add_dir_entries=Mock(), sha_file=lambda _: 'a'*64,
                     write_ngpuadd2=addon, verify_and_collect_cdhashes=collect, build_variant=variant,
                     build_bootshim=Mock(return_value=b''), build_owner_trust=Mock(return_value=(
                         dict(final_modules=0, appended_cdhashes=[]), 'a'*64)))
        with (patch.dict(sys.modules, self.external), patch.dict(self.pack, mocks), redirect_stdout(StringIO()),
              patch.object(sys, 'argv', ['pack', *BASE, *SINGLE, *extra]),
              patch.object(Path, 'exists', return_value=True), patch.object(Path, 'is_file', return_value=True),
              patch.object(Path, 'is_dir', return_value=False), patch.object(Path, 'mkdir'),
              patch.object(Path, 'read_text', side_effect=['CONFIG_XNU_OWNER_DATA_VOLUME_UUID="MOCK"',
                                                           '{"directories":{}}', '{"directories":{}}']),
              patch.object(Path, 'read_bytes', read_bytes), patch.object(Path, 'write_bytes'),
              patch.object(Path, 'write_text', autospec=True) as save):
            self.pack['main']()
        frame.assert_called_once()
        variant.assert_called_once()
        self.assertEqual(variant.call_args.args[0], 'live')
        save.assert_called_once()
        path, report = save.call_args.args
        self.assertEqual(path.name, 'tb321fu_ipados27_gate2_report.json')
        with (patch.object(self.live, 'verify_live_image', return_value='a'*64),
              patch.object(Path, 'read_bytes', return_value=report.encode())):
            opts = self.live.config(path.with_name('tb321fu_ipados27_gate2_live.img'))
        return frame.call_args.kwargs, json.loads(report), opts

    def test_governor_requires_entire_chain_and_matching_kernel(self):
        chain = ('--sensor-stats --load-stats --kernel-time --startup-stats --host-vm '
                 '--host-sched --governor-stats').split()
        full = BASE + SINGLE + chain
        for omit in BASE[:4] + chain[:-1]:
            self.reject([arg for arg in full if arg != omit])
        for value in ['tb-go', 'tb-go=0', 'tb-go=1', 'tb-go=2']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.pack['gate'].validate_extra([value])
        with self.assertRaisesRegex(SystemExit, 'governor window timing unavailable'):
            self.simulate(chain, gov_kernel=False)
        for enabled in (False, True):
            reader = Mock(side_effect=lambda path, **kw: dict(binary=path / 'bin/tb321fu-telemetry27'))
            _, report, opts = self.simulate(chain if enabled else chain[:-1], reader=reader, gov_kernel=enabled)
            reader.assert_called_once()
            for values in (reader.call_args.kwargs, report, opts):
                self.assertIs(values['host_sched'], True)
                self.assertNotIn('thermal_peaks', values)
                if enabled:
                    self.assertIs(values['governor_stats'], True)
                else:
                    self.assertNotIn('governor_stats', values)
            args = report['variants']['live']['kernel_args'].split()
            self.assertEqual([arg for arg in args if arg.startswith('tb-go')], ['tb-go=1'] if enabled else [])

    def test_sensor_peak_chain(self):
        chain = ('--sensor-stats --load-stats --kernel-time --startup-stats --host-vm '
                 '--host-sched --governor-stats --thermal-peaks').split()
        for omit in BASE[:4] + chain[:-1]:
            self.reject([arg for arg in BASE + SINGLE + chain if arg != omit])
        for value in ('tb-tp', 'tb-tp=0', 'tb-tp=1', 'tb-tp=2'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.pack['gate'].validate_extra([value])
        with self.assertRaisesRegex(SystemExit, 'TSENS peak history unavailable'):
            self.simulate(chain)
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path / 'bin/tb321fu-telemetry27'))
        _, report, opts = self.simulate(chain, reader=reader, peaks_kernel=True)
        reader.assert_called_once()
        for values in (reader.call_args.kwargs, report, opts):
            for key in ('host_sched', 'governor_stats', 'thermal_peaks'):
                self.assertIs(values[key], True)
        args = report['variants']['live']['kernel_args'].split()
        self.assertEqual([arg for arg in args if arg.startswith('tb-tp')], ['tb-tp=1'])
        self.assertIs(report['audio_workers_disabled'], True)

    def test_build_and_replayed_metadata_agree(self):
        for version, extra in ((13, []), (15, ['--frame-row-pair']), (16, [GPU]), (17, [GPU, AHEAD])):
            with self.subTest(version=version):
                kwargs, report, opts = self.simulate(extra)
                for key, active in (('yuv_gpu', GPU in extra), ('nv12_prefetch', AHEAD in extra)):
                    for obj, name in ((kwargs, key), (report, 'frame_'+key), (opts, 'frame_'+key)):
                        if active:
                            self.assertIs(obj[name], True)
                        else:
                            self.assertNotIn(name, obj)
                for key in ('progress', 'deferred', 'compact', 'all_frames', 'profile', 'pair', 'poll',
                            'notify', 'full_res', 'stripes', 'single'):
                    self.assertIs(kwargs[key], True)
                self.assertIs(opts.get('frame_paired_pack', False), version != 15)
                self.assertIs(report['audio_workers_disabled'], True)
                self.assertIs(opts['muted_adsp'], True)
                self.assertEqual(opts['seconds'], 95)
                self.live.check_probe_mode('frame', dict(t=45, version=version), opts)
                for other in {13,15,16,17} - {version}:
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode('frame', dict(t=45, version=other), opts)


if __name__ == '__main__':
    unittest.main()
