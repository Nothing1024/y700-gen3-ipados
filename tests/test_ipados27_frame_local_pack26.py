# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v18 mode, shared silent MP4 staging, and capture replay checks."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

# Reuse the hardware-free frame pack harness. Never invoke a real tool, SDK or device.
HARNESS = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_prefetch_pack26.py')))
LOCAL = '--frame-local'


class LocalFrame(unittest.TestCase):
    reject = HARNESS['PrefetchPack'].reject

    @classmethod
    def setUpClass(cls):
        cls.harness = HARNESS['PrefetchPack']
        cls.harness.setUpClass()
        cls.pack, cls.live, cls.external = cls.harness.pack, cls.harness.live, cls.harness.external
        # Use the exact names and lengths. Replace only the pinned digests with those
        # of inert synthetic byte strings, so no media or toolchain is needed.
        cls.media = {name: bytes([i]) * size for i, (name, (size, _)) in enumerate(cls.live.av_fixtures().items())}
        cls.expected = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in cls.media.items()}

    def simulate(self, flags=(LOCAL,), *, fixtures=None, stale=None):
        stage = self.pack['stage_live_tools']
        get_media = Mock(return_value=self.media if fixtures is None else fixtures)
        staged = []

        def capture(entries, scratch, **options):
            load = self.pack['runpy'].run_path

            def loader(path):
                tool = load(path)
                return dict(tool, fixtures=get_media) if Path(path).parent.name == 'tb321fu-frame27' else tool

            if stale:
                entries.append((stale, 0o644, b'old'))
            with patch.dict(self.pack, runpy=Mock(run_path=loader)):
                result = stage(entries, scratch, **options)
            staged.extend(entry for entry in entries if entry[0].endswith('.mp4'))
            return result

        with (patch.dict(self.pack, stage_live_tools=capture),
              patch.object(self.pack['gate'], 'av_fixtures', return_value=self.expected)):
            result = self.harness.simulate(self, flags)
        if LOCAL in flags:
            get_media.assert_called_once_with()
            self.assertEqual(sorted(staged), sorted(('wifi-bin/' + k, 0o644, v) for k, v in self.media.items()))
        else:
            get_media.assert_not_called()
            self.assertEqual(staged, [])
        return result

    def options(self, report):
        with (patch.object(self.live, 'verify_live_image', return_value='a'*64),
              patch.object(Path, 'read_bytes', return_value=json.dumps(report).encode())):
            return self.live.config(Path('test_live.img'))

    def test_v13_and_v18_are_distinct(self):
        kwargs, report, opts = self.simulate()
        old, prior, v13 = self.simulate(())
        self.assertEqual(kwargs, dict(old, local=True))
        self.assertEqual(prior['variants'], report['variants'])
        self.assertEqual(opts, dict(v13, frame_local=True))
        self.assertEqual(self.live.PORTS['frame'], 43281)
        self.assertEqual(self.live.enabled_probes(opts), ['frame'])
        self.assertNotIn('frame_local', prior)
        for metadata in (opts, report):
            self.assertIs(metadata['frame_local'], True)
            self.assertIs(metadata['frame_paired_pack'], True)
            self.assertIs(metadata['av_local'], False)
            self.assertIs(metadata['av_marker_stats'], False)
        check = self.live.check_probe_mode
        for t in (0, 45, 50, 55):
            check('frame', dict(version=18, t=t), opts)
        check('frame', dict(version=13, t=45), v13)
        with self.assertRaises(ValueError):
            check('frame', dict(version=18, t=45), v13)
        with self.assertRaises(ValueError):
            check('frame', dict(version=18, t=96), opts)
        for version in (*range(1, 18), 19):
            with self.subTest(version=version), self.assertRaises(ValueError):
                check('frame', dict(version=version, t=45), opts)

    def test_cli_requires_exclusive_single_pass(self):
        full = HARNESS['BASE'] + HARNESS['SINGLE'] + [LOCAL]
        for k in full[:-1]:
            self.reject([a for a in full if a != k])
        for mode in ('--quiet', '--full'):
            self.reject([mode, *full[1:]])
        self.reject(['--autoreset=90' if a == '--autoreset=95' else a for a in full])
        for other in ('--frame-color-pair', '--frame-row-pair', '--frame-neon-pair', '--frame-yuv-gpu',
                      '--frame-yuv-gpu --frame-nv12-prefetch', '--av-local', '--av-probe --av-local',
                      '--video-probe', '--perf-probe', '--app-probe', '--cv-probe', '--draw-probe', '--swdecode-probe'):
            self.reject(full + other.split())

    def test_existing_av_and_yuv_modes(self):
        for flags, version in ((['--frame-yuv-gpu'], 16), (['--frame-yuv-gpu', '--frame-nv12-prefetch'], 17)):
            kwargs, report, image = self.simulate(flags)
            self.assertNotIn('local', kwargs)
            self.assertNotIn('frame_local', report)
            self.assertNotIn('frame_local', image)
            self.live.check_probe_mode('frame', dict(version=version, t=45), image)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode('frame', dict(version=18, t=45), image)
        for sequence in (False, True):
            entries = []
            av = Mock(return_value=Path('mock/bin/tb321fu-av27'))
            tools = {
                'scripts': dict(verified_cdhash=Mock(), sign_launchd_cache=Mock(), merge_launchd_cache=Mock(
                    return_value=dict(original_entries_preserved=True, added_jobs=['reader', 'av']))),
                'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path / 'bin/tb321fu-telemetry27')),
                'tb321fu-av27': dict(build=av, fixtures=lambda: self.media),
            }
            loader = Mock(run_path=lambda path: tools[Path(path).parent.name])
            with (patch.dict(self.pack, runpy=loader, tempfile=Mock(TemporaryDirectory=lambda **_: nullcontext('mock'))),
                  patch.object(self.pack['gate'], 'av_fixtures', return_value=self.expected),
                  patch.object(Path, 'write_bytes'), patch.object(Path, 'read_bytes', return_value=b'')):
                self.pack['stage_live_tools'](entries, 'mock', video=False, av=True, av_local=True, vt_sequence=sequence)
            self.assertEqual(av.call_args.kwargs, dict(local=True, sequence=True) if sequence else dict(local=True))
            self.assertEqual([(n, b) for n, _, b in entries if n.endswith('.mp4')],
                             sorted(('wifi-bin/' + k, v) for k, v in self.media.items()))

    def test_missing_substituted_and_duplicate_files(self):
        one, two = self.media
        body = self.media[one]
        for bad in ({one: body}, {two: self.media[two]}, dict(self.media, extra=b'x'),
                    {one: self.media[two], two: body}, {**self.media, one: body[:-1]},
                    {**self.media, one: bytes([body[0] ^ 1]) + body[1:]},
                    {**self.media, one: None}, {one: body, 'other.mp4': self.media[two]}):
            with self.assertRaisesRegex(ValueError, 'fixtures'):
                self.simulate(fixtures=bad)
        for stale in (one, two, 'extra.mp4', 'extra.MP4'):
            with self.assertRaisesRegex(ValueError, 'pre-existing'):
                self.simulate(stale='wifi-bin/' + stale)

    def test_report_requires_exactly_the_staged_pair(self):
        _, report, _ = self.simulate()
        files = report['addon_files']
        media = ['wifi-bin/' + name for name in self.media]
        for bad in ([name for name in files if name != media[0]], files + media[:1],
                    files + ['wifi-bin/third.mp4'], files + ['wifi-bin/tb321fu-av27-unknown'],
                    files + ['wifi-bin/tb321fu-av27'], files + ['wifi-bin/tb321fu-video27']):
            with self.assertRaises(ValueError):
                self.options(dict(report, addon_files=bad))
        for key in ('frame_local', 'frame_paired_pack', 'frame_single', 'muted_adsp', 'audio_workers_disabled'):
            for bad in (False, 1, None):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    self.options(dict(report, **{key: bad}))
        args = report['variants']['live']['kernel_args']
        for token in ('audio=0', 'adsp=2', 'battery=1', 'tb-live=1'):
            report['variants']['live']['kernel_args'] = args.replace(token, '')
            with self.subTest(token=token), self.assertRaises(ValueError):
                self.options(report)

    def test_replay_without_pack_sidecar_still_requires_all_v18_modes(self):
        _, _, image = self.simulate()
        check = self.live.check_probe_mode
        for key in [k for k in image if k.startswith('frame') and image[k] is True] + ['muted_adsp']:
            for bad in (False, 1, None):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    check('frame', dict(version=18, t=45), dict(image, **{key: bad}))
        for key in ('frame_row_pair', 'frame_neon_pair', 'frame_color_pair', 'frame_yuv_gpu',
                    'frame_nv12_prefetch', 'av_local', 'vt_sequence', 'av_marker_stats',
                    'video', 'app', 'perf', 'av', 'cv', 'draw', 'swdecode'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.live.frame_pack_mode(dict(image, **{key: True}))
        for bad in (dict(seconds=95.0), dict(seconds=90), dict(metal_lab=None)):
            with self.assertRaises(ValueError):
                self.live.frame_pack_mode(dict(image, **bad))

    def test_result_summary_rejects_inconsistent_local_image_before_reading_samples(self):
        _, _, image = self.simulate()
        scripts = HARNESS['SCRIPTS']
        with patch.object(sys, 'path', [str(scripts), *sys.path]):
            summarize = runpy.run_path(str(scripts / 'tb321fu_ipados27_results.py'))['summarize']
        for change in (dict(frame_local=1), dict(frame_paired_pack=False), dict(frame_yuv_gpu=True),
                       dict(av_local=True), dict(frame_single=False)):
            raw = json.dumps(dict(image, **change)).encode()
            with (patch.object(Path, 'read_bytes', side_effect=[raw, b'{}', b'{}', b'{}']),
                  patch.object(Path, 'glob', side_effect=AssertionError('unexpected raw sample read')),
                  self.assertRaises(ValueError)):
                summarize(Path('mock'))


if __name__ == '__main__':
    unittest.main()
