# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A shared upload is opt-in on top of the shared render target."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PRIOR = runpy.run_path(str(HERE / 'test_ipados27_frame_linear42.py'))
BASE = runpy.run_path(str(HERE / 'test_ipados27_frame_reorder26.py'))
BUILD = BASE['build']
FLAGS = dict(PRIOR['FLAGS'], linear_upload=True)


class SharedInput(unittest.TestCase):
    def test_requires_full_v26(self):
        for key in FLAGS.keys() - {'linear_upload'}:
            with self.subTest(key=key), self.assertRaises(ValueError):
                BUILD['build_executable'](None, host=True, **(FLAGS | {key: False}))
        for bad in (None, 0, 1, 'yes'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                BUILD['build_executable'](None, host=True, **(FLAGS | {'linear_upload': bad}))
        bad = subprocess.run([sys.executable, '-B', PRIOR['TOOL'] / 'build.py', '--host', '--linear-upload', '--output', 'unused'],
                             capture_output=True, timeout=8)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b'--linear-upload requires --linear-target', bad.stderr)

    def test_staging_descriptor_and_replay(self):
        helper = BASE['pack']
        motion = helper['FrameMotion']()
        motion.setUpClass()
        base = motion.base
        prior = [*helper['V21'], '--frame-rows180', '--frame-lead', '--frame-reader-wake',
                 '--frame-reorder', '--frame-linear-target']
        new = [*prior, '--frame-linear-upload']
        clips = BUILD['fixtures'](motion=True, reorder=True)
        with patch.dict(motion.simulate.__globals__, V21=prior):
            old, before, opts = motion.simulate(clips=clips)
        with patch.dict(motion.simulate.__globals__, V21=new):
            current, after, now = motion.simulate(clips=clips)
        self.assertEqual(current, dict(old, linear_upload=True))
        self.assertEqual(now, dict(opts, frame_linear_upload=True))
        self.assertEqual(before['variants'], after['variants'])
        self.assertEqual(before['addon_files'], after['addon_files'])
        self.assertNotIn('frame_linear_upload', before)
        self.assertIs(after['frame_linear_upload'], True)
        for selected, version in ((opts, 26), (now, 27)):
            for candidate in (25, 26, 27, 28):
                check = base.live.check_probe_mode
                if candidate == version:
                    check('frame', dict(t=45, version=candidate), selected)
                else:
                    with self.assertRaises(ValueError):
                        check('frame', dict(t=45, version=candidate), selected)
        for bad in (None, 0, 1, 'yes'):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_linear_upload=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([], None, video=False, frame_linear_upload=bad)
        with self.assertRaises(ValueError):
            base.pack['stage_live_tools']([], None, video=False, frame_linear_upload=True)
        for flag in prior:
            with self.assertRaises(ValueError):
                base.options(dict(after, **{flag[2:].replace('-', '_'): False}))
        harness = helper['LOCAL']['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + new
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg != flag])

    @unittest.skipUnless(PRIOR['MAC'] and (PRIOR['LAB'] / 'receipt.json').exists(), 'Verified host required')
    def test_silent_metal_and_stream_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, raw in BUILD['fixtures'](motion=True, reorder=True).items():
                (work / name).write_bytes(raw)
            exe = BUILD['build_executable'](work / 'app', host=True, **FLAGS)
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            proc = subprocess.run([exe, '--host-test'], capture_output=True, env=env, timeout=12)
        self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout[-280:]))
        self.assertLessEqual(len(proc.stdout), 4096)
        parse = PRIOR['WIRE']['_parse_stream']
        result = parse(proc.stdout, host=True)
        self.assertEqual((result['version'], result['stripes'], result['ok']), (27, 4, True))
        for row in result['clips']:
            self.assertEqual((row['drawn'], row['commands'], row['checked']), (30, 120, 110592000))
            self.assertEqual(row['source_crc32'], row['output_crc32'])
            self.assertEqual((row['submitted'], row['b_frames'], row['eof']), (31, 14, True))
        lines = proc.stdout.splitlines(keepends=True)
        short = parse(b''.join(lines[:-1]), host=True)
        self.assertEqual((short['ok'], short['status'], short['version']), (False, 'interrupted', 27))
        for wrong in (b'26', b'28'):
            with self.assertRaises(ValueError):
                parse(proc.stdout.replace(b'"v":27', b'"v":' + wrong, 1), host=True)
            with self.assertRaises(ValueError):
                parse(proc.stdout.replace(b'"version":27', b'"version":' + wrong), host=True)
        with self.assertRaises(ValueError):
            parse(proc.stdout, host=False)


if __name__ == '__main__':
    unittest.main()
