# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The detailed JPEG uses the ordinary v16 path, without any other image suite."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
BUILD = runpy.run_path(str(APP / 'build.py'))
BASE = dict.fromkeys(('suite', 'phases', 'mtu', 'text_steps', 'orientation',
                      'early_repeat', 'power_state'), True)
MODE = dict(BASE, jpeg420=True)


class JpegBuild(unittest.TestCase):
    def test_opt_in(self):
        build = BUILD['build']
        compiler = Mock()
        with patch.dict(build.__globals__, build_executable=compiler):
            for valid in (BASE, MODE, dict(BASE, image_pair=True, heic_rgb=True)):
                build(Path('.'), **valid)
                self.assertEqual(compiler.call_args.kwargs, valid)
            self.assertEqual(compiler.call_count, 3)
        self.assertEqual(BUILD['JPEG420_FLAGS'], ['-DTB_APP_JPEG420=1'])

    def test_reject_mixed_modes_before_build(self):
        reject = [dict(MODE, **{key: False}) for key in BASE]
        reject += [dict(MODE, jpeg420=v) for v in (1, 0, None, [], 'on')]
        reject += [dict(MODE, **{key: True}) for key in ('image_pair', 'image_eager', 'heic_rgb',
                   'text_profile', 'pcm', 'text_timing', 'rate', 'planar', 'resume')]
        for args in reject:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    BUILD['build'](None, **args)
                with self.assertRaises(ValueError):
                    BUILD['build_executable'](None, host=True, **args)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
    def test_suite_and_compiler_guards(self):
        flags = ['-DTB_APP_' + key.upper() + '=1' for key in MODE]
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        for sdk, target in (('macosx', []), ('iphoneos', ['-target', 'arm64e-apple-ios27.0'])):
            cmd = ['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-Wall', '-Wextra', '-Werror',
                   '-fobjc-arc', '-fblocks', '-fsyntax-only', APP / 'TbApp27.m', *flags]
            subprocess.run(cmd, env=env, check=True, timeout=45)
            for extra in ('-UTB_APP_POWER_STATE', '-DTB_APP_TEXT_PROFILE=1', '-DTB_APP_IMAGE_PAIR=1'):
                p = subprocess.run([*cmd, extra], env=env, capture_output=True, timeout=45)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b'JPEG 4:2:0 requires', p.stderr)
