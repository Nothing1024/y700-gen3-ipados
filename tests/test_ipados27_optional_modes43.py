# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep the two opt-in modes distinct from previously captured v11/v25 results."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
AUDIO = runpy.run_path(str(HERE / 'test_ipados27_app_timing_wire26.py'))
MUTED = runpy.run_path(str(HERE / 'test_ipados27_muted_variants26.py'))
FRAME = runpy.run_path(str(HERE / 'test_ipados27_frame_reorder26.py'))


class PlanarCapture(unittest.TestCase):
    def setUp(self):
        self.t = AUDIO['TimingCapture']()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)

    def test_matching_versions_only(self):
        t = self.t
        old = t.image()
        current = t.image(app_planar=True)
        self.assertEqual(current, dict(old, app_planar=True))
        self.assertEqual(old, t.image(app_planar=False))
        for key in AUDIO['MODES']:
            with self.assertRaises(ValueError):
                t.image(app_planar=True, **{key: False})
        for bad in (None, 0, 1, 'yes'):
            with self.assertRaises(ValueError):
                t.image(app_planar=bad)
        for opts, version in ((old, 11), (current, 12)):
            for candidate in range(1, 14):
                check = AUDIO['CAPTURE']['live'].check_probe_mode
                if candidate == version:
                    check('app', dict(t=45, version=candidate), opts)
                else:
                    with self.assertRaises(ValueError):
                        check('app', dict(t=45, version=candidate), opts)

    def test_replay(self):
        t = self.t
        root = t.capture.folder
        opts = t.image(app_planar=True)
        base = AUDIO['record'](late=AUDIO['OLD']['later'](cpu_mc=55000))
        row = dict(base, version=12, planar=dict(status='ok', code=0, passes=2, blocks=12, checked=256, errors=0))
        summary = AUDIO['summarize']
        t.fixture(opts)
        self.assertFalse(summary(root)['capture_and_probes_ok'])
        for audio in (0, 1):
            t.fixture(opts, row, audio=audio)
            result = summary(root)
            self.assertEqual(result['app']['planar'], row['planar'])
            self.assertIs(result['capture_and_probes_ok'], not audio)
        for image, report in ((opts, base), (t.image(), row)):
            t.fixture(image, report)
            with self.assertRaises(ValueError):
                summary(root)
        for k in (*AUDIO['MODES'], 'app_planar'):
            for bad in (1, False):
                t.fixture(dict(opts, **{k: bad}), row)
                with self.assertRaises(ValueError):
                    summary(root)
        data = t.fixture(opts, row)
        data['probes']['app']['planar']['errors'] = False
        t.capture.save('live', data)
        with self.assertRaises(ValueError):
            summary(root)

    def test_cli_and_staging(self):
        args = MUTED['APP'] + ['--app-rate', '--app-text-timing']
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        cli.validate(args + ['--app-planar'])
        cli.validate(args[:-1] + ['--app-planar'], '--app-planar requires --app-text-timing')
        opts = dict.fromkeys(('app', *AUDIO['MODES'][1:]), True)
        stage = cli.module['stage_live_tools']
        for update in ({'app_planar': 1}, {'video': True}, {'frame': True},
                       *({key: False} for key in opts), *({key: 1} for key in opts)):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | dict(app_planar=True, video=False) | update))
        for selected in (False, True):
            class Built(Exception):
                pass
            tool = Mock(side_effect=Built)
            modules = {
                'scripts': dict(verified_cdhash=Mock()),
                'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path/'reader')),
                'tb321fu-app27': dict(build=tool),
            }
            loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
            with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
                stage([], None, video=False, **opts, app_planar=selected)
            expected = dict(suite=True, phases=True, mtu=True, text_steps=True, pcm=True, rate=True, text_timing=True)
            if selected:
                expected['planar'] = True
            self.assertEqual(tool.call_args.kwargs, expected)


class LinearCapture(unittest.TestCase):
    def test_pack_and_replay(self):
        helper = FRAME['pack']
        motion = helper['FrameMotion']()
        motion.setUpClass()
        base = motion.base
        prior = [*helper['V21'], '--frame-rows180', '--frame-lead', '--frame-reader-wake', '--frame-reorder']
        new = [*prior, '--frame-linear-target']
        clips = FRAME['build']['fixtures'](motion=True, reorder=True)
        with patch.dict(motion.simulate.__globals__, V21=prior):
            old, before, opts = motion.simulate(clips=clips)
        with patch.dict(motion.simulate.__globals__, V21=new):
            current, after, now = motion.simulate(clips=clips)
        self.assertEqual(current, dict(old, linear_target=True))
        self.assertEqual(now, dict(opts, frame_linear_target=True))
        self.assertEqual(before['variants'], after['variants'])
        self.assertEqual(before['addon_files'], after['addon_files'])
        self.assertIs(after['frame_linear_target'], True)
        for selected, version in ((opts, 25), (now, 26)):
            for candidate in (24, 25, 26, 27):
                check = base.live.check_probe_mode
                if candidate == version:
                    check('frame', dict(t=45, version=candidate), selected)
                else:
                    with self.assertRaises(ValueError):
                        check('frame', dict(t=45, version=candidate), selected)
        for bad in (None, 0, 1, 'yes'):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_linear_target=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([], None, video=False, frame_linear_target=bad)
        with self.assertRaises(ValueError):
            base.pack['stage_live_tools']([], None, video=False, frame_linear_target=True)
        for flag in prior:
            with self.assertRaises(ValueError):
                base.options(dict(after, **{flag[2:].replace('-', '_'): False}))
        harness = helper['LOCAL']['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + new
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg != flag])


if __name__ == '__main__':
    unittest.main()
