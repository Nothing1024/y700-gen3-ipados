# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Mock-only v21 pack and replay gates with the pinned silent motion files."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

LOCAL = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_local_pack26.py')))
V20 = ['--frame-local', '--frame-paced', '--frame-deadlines']
V21 = V20 + ['--frame-motion']


class FrameMotion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = LOCAL['LocalFrame']()
        cls.base.setUpClass()
        cls.motion = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27/motion.py'))
        cls.clips = cls.motion['fixtures']()

    def simulate(self, clips=None, stale=None):
        pack = self.base.pack
        stage = pack['stage_live_tools']
        media = Mock(return_value=self.clips if clips is None else clips)

        def capture(entries, scratch, **options):
            load = pack['runpy'].run_path

            def loader(path):
                if Path(path).name == 'reorder.py':
                    return runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27/reorder.py'))
                if Path(path).name == 'motion.py':
                    return self.motion
                tool = load(path)
                return dict(tool, fixtures=media) if Path(path).parent.name == 'tb321fu-frame27' else tool

            if stale:
                entries.append((stale, 0o644, b'old'))
            with patch.dict(pack, runpy=Mock(run_path=loader)):
                return stage(entries, scratch, **options)

        with patch.dict(pack, stage_live_tools=capture):
            result = self.base.harness.simulate(self.base, V21)
        if '--frame-reorder' in V21:
            media.assert_called_once_with(motion=True, reorder=True)
        else:
            media.assert_called_once_with(motion=True)
        return result

    def test_motion_is_opt_in_and_bound_to_v21(self):
        old, prior, image = self.base.simulate(V20)
        new, report, opts = self.simulate()
        self.assertNotIn('motion', old)
        self.assertNotIn('frame_motion', prior)
        self.assertNotIn('frame_motion', image)
        self.assertEqual(new, dict(old, motion=True))
        self.assertEqual(opts, dict(image, frame_motion=True))
        self.assertEqual(prior['variants'], report['variants'])
        for row, key in ((new, 'motion'), (opts, 'frame_motion'), (report, 'frame_motion')):
            self.assertIs(row[key], True)
        self.assertEqual(sorted(f for f in report['addon_files'] if f.endswith('.mp4')),
                         sorted('wifi-bin/' + k for k in self.clips))
        check = self.base.live.check_probe_mode
        for selected, version in ((image, 20), (opts, 21)):
            for t in (0, 45):
                check('frame', dict(t=t, version=version), selected)
            for bad in {18, 19, 20, 21, 22} - {version}:
                with self.assertRaises(ValueError):
                    check('frame', dict(t=45, version=bad), selected)

    def test_cli_stage_and_replay_require_explicit_deadlines(self):
        harness = LOCAL['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + V21
        for flag in full[:-1]:
            self.base.reject([arg for arg in full if arg != flag])
        stage = self.base.pack['stage_live_tools']
        with self.assertRaises(ValueError):
            stage([], None, video=False, frame_motion=True)
        _, report, opts = self.simulate()
        for bad in (0, 1, None, 'true'):
            with self.assertRaises(ValueError):
                stage([], None, video=False, frame_motion=bad)
            with self.assertRaises(ValueError):
                self.base.options(dict(report, frame_motion=bad))
            with self.assertRaises(ValueError):
                self.base.live.frame_pack_mode(dict(opts, frame_motion=bad))
        for key in ('frame_deadlines', 'frame_paced', 'frame_local', 'frame_paired_pack', 'muted_adsp'):
            with self.assertRaises(ValueError):
                self.base.options({k:v for k,v in report.items() if k != key})
            with self.assertRaises(ValueError):
                self.base.live.frame_pack_mode(dict(opts, **{key:False}))

    def test_only_the_motion_pair_in_pack_and_report(self):
        old = self.base.media
        first, second = self.clips
        body = self.clips[first]
        _, report, _ = self.simulate()
        other = [f for f in report['addon_files'] if not f.endswith('.mp4')]
        for bad in (old, self.clips | old, {second:self.clips[second]},
                    {first:body, next(iter(old)):next(iter(old.values()))}, self.clips | {'third.mp4':b'x'}):
            with self.assertRaises(ValueError):
                self.simulate(bad)
            with self.assertRaises(ValueError):
                self.base.options(dict(report, addon_files=other + ['wifi-bin/' + k for k in bad]))
        for bad in (body[:-1], bytes([body[0]^1]) + body[1:]):
            with self.assertRaises(ValueError):
                self.simulate(self.clips | {first:bad})
        for stale in ('wifi-bin/' + first, 'wifi-bin/' + next(iter(old)), 'other/extra.MP4'):
            with self.assertRaises(ValueError):
                self.simulate(stale=stale)
            with self.assertRaises(ValueError):
                self.base.options(dict(report, addon_files=report['addon_files'] + [stale]))
        with self.assertRaises(ValueError):
            self.base.options(dict(report, frame_motion=False))
        with self.assertRaises(ValueError):
            self.base.simulate(V20, fixtures=self.clips)


if __name__ == '__main__':
    unittest.main()
