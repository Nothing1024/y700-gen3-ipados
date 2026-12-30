# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reuse the in-memory v18 movie harness to exercise the opt-in v19 mode."""
from pathlib import Path
import runpy
import unittest

LOCAL = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_local_pack26.py')))
FLAGS = [LOCAL['LOCAL'], '--frame-paced']


class PacedFrame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = LOCAL['LocalFrame']()
        cls.base.setUpClass()
        cls.live = cls.base.live

    def test_pacing_is_the_only_v18_difference(self):
        old, report, image = self.base.simulate()
        new, paced, opts = self.base.simulate(FLAGS)
        self.assertNotIn('paced', old)
        self.assertNotIn('frame_paced', report)
        self.assertNotIn('frame_paced', image)
        self.assertEqual(new, dict(old, paced=True))
        self.assertEqual(paced['variants'], report['variants'])
        self.assertEqual(paced['addon_files'], report['addon_files'])
        self.assertEqual(opts, dict(image, frame_paced=True))
        for row, key in ((new, 'paced'), (paced, 'frame_paced'), (opts, 'frame_paced')):
            self.assertIs(row[key], True)
        for selected, version in ((image, 18), (opts, 19)):
            self.live.check_probe_mode('frame', dict(t=0, version=version), selected)
            self.live.check_probe_mode('frame', dict(t=45, version=version), selected)
            for wrong in set(range(1, 21)) - {version}:
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    self.live.check_probe_mode('frame', dict(t=45, version=wrong), selected)

    def test_requires_explicit_local_and_complete_v18_chain(self):
        harness = LOCAL['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + FLAGS
        for flag in full[:-1]:
            self.base.reject([a for a in full if a != flag])
        for extra in ('--frame-row-pair', '--frame-yuv-gpu', '--av-probe', '--video-probe', '--perf-probe'):
            self.base.reject(full + [extra])
        stage = self.base.pack['stage_live_tools']
        for bad in (1, 0, None, 'true', True):
            with self.assertRaises(ValueError):
                stage([], None, video=False, frame_paced=bad)
        _, report, image = self.base.simulate(FLAGS)
        for key in ('frame_paced', 'frame_local'):
            for value in (0, 1, 'true', None):
                with self.assertRaises(ValueError):
                    self.base.options(dict(report, **{key: value}))
                with self.assertRaises(ValueError):
                    self.live.frame_pack_mode(dict(image, **{key: value}))
        for key in ('frame_local', 'frame_single', 'frame_paired_pack', 'muted_adsp'):
            for opts in (dict(image, **{key: False}), {k: v for k, v in image.items() if k != key}):
                with self.assertRaises(ValueError):
                    self.live.frame_pack_mode(opts)
        with self.assertRaises(ValueError):
            self.base.options({k: v for k, v in report.items() if k != 'frame_local'})


if __name__ == '__main__':
    unittest.main()
