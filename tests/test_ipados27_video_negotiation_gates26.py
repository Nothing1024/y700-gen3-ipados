# SPDX-License-Identifier: BSD-2-Clause-Patent
"""VideoToolbox negotiation gates. All builds, bundles and transport are mocked."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import plistlib
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
BASE = '--muted --live-only --live-telemetry --autoreset=95 --extra-arg=tb-g2=2'.split()
VIDEO = '--video-probe'
MODE = '--video-negotiation'


class NegotiationGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Avoid loading a reference tree, even on hosts that have it installed.
        cls.external = {key: Mock() for key in ('unixnu', 'unixnu.config', 'inject_gpu_adt')}
        cls.external['unixnu'].runtime.seed_uuid.return_value = 'MOCK'
        with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]), patch.dict(sys.modules, cls.external):
            import tb321fu_ipados27_live as live
            cls.live = live
            cls.pack = runpy.run_path(str(SCRIPTS / 'pack-tb321fu-ipados27-gate2.py'))['main'].__globals__

        cls.build = runpy.run_path(str(SCRIPTS.parent / 'tools/tb321fu-video27/build.py'))['build'].__globals__

    def reject(self, args):
        with (self.subTest(args=args), patch.object(sys, 'argv', ['pack', *args]),
              patch.object(self.pack['gate'], 'validate_extra', side_effect=AssertionError('unexpected build')),
              redirect_stderr(StringIO()), self.assertRaises(SystemExit) as err):
            self.pack['main']()
        self.assertEqual(err.exception.code, 2)

    def simulate(self, *extra, kind='video'):
        # Exercise main -> build_images -> stage_live_tools. No input or output
        # files, SDK, firmware, tool invocation, signing or image construction.
        self.assertIn(kind, ('video', 'cv', 'swdecode', 'av'))
        binary = f'tb321fu-{kind}27'
        builder = Mock(side_effect=lambda path, **kw: path / 'bin' / binary)
        tools = {
            'scripts': dict(verified_cdhash=Mock(), sign_launchd_cache=Mock(),
                            merge_launchd_cache=Mock(return_value=dict(original_entries_preserved=True,
                                                                      added_jobs=['reader', kind]))),
            'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path / 'bin/tb321fu-telemetry27')),
            binary: dict(build=builder),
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
                return self.pack['gate'].SILENT_KERNEL + b' MOCK snapshot27 early27'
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
              patch.object(sys, 'argv', ['pack', *BASE, f'--{kind}-probe', *extra]),
              patch.object(Path, 'exists', return_value=True), patch.object(Path, 'is_file', return_value=True),
              patch.object(Path, 'is_dir', return_value=False), patch.object(Path, 'mkdir'),
              patch.object(Path, 'read_text', side_effect=['CONFIG_XNU_OWNER_DATA_VOLUME_UUID="MOCK"',
                                                           '{"directories":{}}', '{"directories":{}}']),
              patch.object(Path, 'read_bytes', read_bytes), patch.object(Path, 'write_bytes', autospec=True) as plist,
              patch.object(Path, 'write_text', autospec=True) as save):
            self.pack['main']()
        plist.assert_called_once()
        self.assertEqual(plistlib.loads(plist.call_args.args[1])['ProgramArguments'],
                         ['/usr/libexec/' + binary, '--timed-probe'])
        builder.assert_called_once()
        variant.assert_called_once()
        self.assertEqual(variant.call_args.args[0], 'live')
        save.assert_called_once()
        path, report = save.call_args.args
        self.assertEqual(path.name, 'tb321fu_ipados27_gate2_report.json')
        report = json.loads(report)
        return builder.call_args.kwargs, report, self.options(report)

    def options(self, report):
        with (patch.object(self.live, 'verify_live_image', return_value='a'*64),
              patch.object(Path, 'read_bytes', return_value=json.dumps(report).encode())):
            return self.live.config(Path('test_live.img'))

    def test_report_and_default_kernel_arguments(self):
        kwargs, report, options = self.simulate(MODE)
        self.assertEqual(kwargs, dict(negotiation=True))
        for obj in (report, options):
            self.assertIs(obj['video_negotiation'], True)
        self.assertEqual(options['seconds'], 95)
        self.assertIs(options['video'], True)
        self.assertIs(options['muted_adsp'], True)
        self.assertFalse(self.live.enabled_probes(options))
        for flags, expected in (([], {}), (['--async-video'], dict(async_decode=True)),
                                (['--video-software'], dict(compare_software=True))):
            called, old_report, old_options = self.simulate(*flags)
            self.assertEqual(called, expected)
            self.assertNotIn('video_negotiation', old_report)
            self.assertNotIn('video_negotiation', old_options)
            self.assertEqual(old_report['variants'], report['variants'])

    def test_exclusive_95s_muted_request(self):
        full = BASE + [VIDEO, MODE]
        for missing in full[:-1]:
            self.reject([k for k in full if k != missing])
        for substitute in ('--quiet', '--full'):
            self.reject([substitute, *full[1:]])
        self.reject(['--autoreset=90' if k == '--autoreset=95' else k for k in full])
        for other in ('--async-video', '--video-software', '--vt-fixture', '--vt-sequence',
                      '--no-iris', '--app-probe', '--perf-probe', '--cv-probe', '--av-probe',
                      '--draw-probe', '--swdecode-probe', '--frame-probe',
                      '--extra-arg=vt-direct=2', '--extra-arg=tb-vf=1'):
            self.reject(full + [other])

    def test_bad_reports(self):
        _, report, _ = self.simulate(MODE)
        for key in ('async_video', 'video_software', 'vt_fixture', 'vt_sequence'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.options(dict(report, **{key: True}))
        for value in (1, 0, None, 'true'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.options(dict(report, video_negotiation=value))
        for key in ('audio_workers_disabled', 'muted_adsp'):
            for value in (False, 1):
                with self.assertRaises(ValueError):
                    self.options(dict(report, **{key: value}))
        files = report['addon_files']
        for bad in ([f for f in files if not f.endswith('/tb321fu-video27')],
                    files + ['wifi-bin/tb321fu-cv27'], files + ['wifi-bin/tb321fu-app27']):
            with self.assertRaises(ValueError):
                self.options(dict(report, addon_files=bad))
        args = report['variants']['live']['kernel_args']
        for k in ('audio=0', 'adsp=2', 'battery=1', 'tb321fu-iris33=1', 'tb-live=1'):
            report['variants']['live']['kernel_args'] = args.replace(k, '')
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.options(report)
        for bad in ('vt-direct=2', 'tb-vf=3', 'audio=1', 'autoreset=90'):
            report['variants']['live']['kernel_args'] = args + ' ' + bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.options(report)

    def test_per_clip_mode_and_capture_replay(self):
        _, _, opts = self.simulate(MODE)
        rows = [dict(probe='negotiation', codec=codec, height=192, frames=3, ok=True)
                for codec in (264, 265)]
        check = self.live.video_for_image
        with patch.object(self.live, 'parse_video', return_value=rows) as parse:
            self.assertIs(check(b'test', opts), rows)
            parse.assert_called_once_with(b'test')
            for changes in (dict(video_negotiation=False), dict(video_negotiation=1),
                            dict(video=False), dict(seconds=95.0), dict(muted_adsp=False),
                            dict(app=True), dict(async_video=True), dict(vt_fixture=True),
                            dict(vt_sequence=True), dict(video_software=True)):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    check(b'test', dict(opts, **changes))
            for i in range(len(rows)):
                for bad in ({}, dict(probe='software'), dict(rows[i], fixture=[0] * 8)):
                    parse.return_value = [bad if j == i else r for j, r in enumerate(rows)]
                    with self.assertRaises(ValueError):
                        check(b'test', opts)
            parse.return_value = []
            with self.assertRaises(ValueError):
                check(b'test', opts)
            parse.side_effect = ValueError('malformed video')
            with self.assertRaisesRegex(ValueError, 'malformed video'):
                check(b'test', opts)

    def test_unchanged_transport(self):
        self.assertEqual(self.live.PORTS['video'], 43272)
        reader = Mock()
        reader.recv.side_effect = [b'a' * 4095, b'\n', b'']
        self.assertEqual(self.live.read_probe(reader, 'video'), b'a' * 4095 + b'\n')
        reader.recv.side_effect = [b'a' * 4096, b'\n']
        with self.assertRaisesRegex(ValueError, 'Oversized'):
            self.live.read_probe(reader, 'video')

    def test_build_flags_without_toolchain(self):
        fixtures = dict(header=lambda _: '', CLIPS=Mock(read_bytes=lambda: b'{}'))
        spy = Mock(side_effect=InterruptedError)
        with (patch.dict(self.build, PINS={}, runpy=Mock(run_path=lambda _: fixtures),
                         tempfile=Mock(TemporaryDirectory=Mock(return_value=nullcontext('mock'))),
                         subprocess=Mock(run=spy)), patch.object(Path, 'mkdir'), patch.object(Path, 'write_text')):
            for kwargs, flag in ((dict(negotiation=True), '-DTB_VIDEO_NEGOTIATION=1'),
                                 (dict(async_decode=True), '-DTB_VIDEO_ASYNC=1'),
                                 (dict(compare_software=True), '-DTB_VIDEO_COMPARE=1'), ({}, None)):
                spy.reset_mock()
                with self.assertRaises(InterruptedError):
                    self.build['build']('mock', **kwargs)
                spy.assert_called_once()
                cmd = spy.call_args.args[0]
                self.assertEqual(cmd[:4], ['xcrun', '--sdk', 'iphoneos', 'clang'])
                self.assertEqual([k for k in cmd if str(k).startswith('-DTB_VIDEO_')], [flag] if flag else [])
            with self.assertRaises(InterruptedError):
                self.build['build_executable']('mock', host=True, negotiation=True)
            self.assertEqual(spy.call_args.args[0][:5],
                             ['xcrun', '--sdk', 'macosx', 'clang', '-DTB_VIDEO_NEGOTIATION=1'])
            spy.reset_mock()
            for bad in (dict(negotiation=True, async_decode=True), dict(negotiation=True, compare_software=True),
                        dict(negotiation=0), dict(negotiation=1), dict(negotiation=None)):
                with self.assertRaises(ValueError):
                    self.build['build']('mock', **bad)
            spy.assert_not_called()

    def test_cli_rejects_competing_build_modes_before_reading_fixtures(self):
        tool = self.build['__file__']
        for flag in ('--async-decode', '--compare-software'):
            with (patch.object(sys, 'argv', [tool, MODE, '--output', 'mock', flag]),
                  redirect_stderr(StringIO()), patch.object(Path, 'read_bytes') as read,
                  self.assertRaises(SystemExit) as err):
                runpy.run_path(tool, run_name='__main__')
            self.assertEqual(err.exception.code, 2)
            read.assert_not_called()


if __name__ == '__main__':
    unittest.main()
