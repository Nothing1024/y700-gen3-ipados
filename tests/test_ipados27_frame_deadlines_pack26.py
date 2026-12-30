# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in v20 gates using the existing mock-only local preview harness."""
from pathlib import Path
import runpy
import unittest

LOCAL = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_local_pack26.py')))
V19 = ['--frame-local', '--frame-paced']
V20 = V19 + ['--frame-deadlines']


class FrameDeadlines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = LOCAL['LocalFrame']()
        cls.base.setUpClass()

    def test_only_v20_passes_true_and_accepts_version_20(self):
        old, report, image = self.base.simulate(V19)
        new, timed, opts = self.base.simulate(V20)
        self.assertNotIn('deadlines', old)
        self.assertNotIn('frame_deadlines', report)
        self.assertNotIn('frame_deadlines', image)
        self.assertEqual(new, dict(old, deadlines=True))
        self.assertEqual(opts, dict(image, frame_deadlines=True))
        self.assertEqual(timed['variants'], report['variants'])
        self.assertEqual(timed['addon_files'], report['addon_files'])
        for row, key in ((new, 'deadlines'), (timed, 'frame_deadlines'), (opts, 'frame_deadlines')):
            self.assertIs(row[key], True)
        check = self.base.live.check_probe_mode
        for selected, version in ((image, 19), (opts, 20)):
            check('frame', dict(t=0, version=version), selected)
            check('frame', dict(t=45, version=version), selected)
            for wrong in {18, 19, 20, 21} - {version}:
                with self.assertRaises(ValueError):
                    check('frame', dict(t=45, version=wrong), selected)

    def test_explicit_pacing_and_strict_booleans(self):
        harness = LOCAL['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + V20
        for flag in full[:-1]:
            self.base.reject([arg for arg in full if arg != flag])
        stage = self.base.pack['stage_live_tools']
        with self.assertRaises(ValueError):
            stage([], None, video=False, frame_deadlines=True)
        _, report, image = self.base.simulate(V20)
        for bad in (0, 1, None, 'true'):
            with self.assertRaises(ValueError):
                stage([], None, video=False, frame_deadlines=bad)
            with self.assertRaises(ValueError):
                self.base.options(dict(report, frame_deadlines=bad))
            with self.assertRaises(ValueError):
                self.base.live.frame_pack_mode(dict(image, frame_deadlines=bad))
        for key in ('frame_paced', 'frame_local', 'muted_adsp', 'frame_paired_pack'):
            with self.assertRaises(ValueError):
                self.base.options({k:v for k,v in report.items() if k != key})
            with self.assertRaises(ValueError):
                self.base.live.frame_pack_mode(dict(image, **{key:False}))


if __name__ == '__main__':
    unittest.main()
