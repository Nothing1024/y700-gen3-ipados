# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep the app HEIC provider control opt-in and separate from both draw controls."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
BUILD = runpy.run_path(str(APP / 'build.py'))
V17 = dict.fromkeys(('suite', 'phases', 'mtu', 'text_steps', 'orientation',
                     'early_repeat', 'power_state', 'image_pair'), True)
V20 = dict(V17, heic_rgb=True)


class Options(unittest.TestCase):
    def test_rgb_requires_a_single_image_mode(self):
        build = BUILD['build']
        compiler = Mock()
        with patch.dict(build.__globals__, build_executable=compiler):
            for valid in (V17, dict(V17, image_eager=True), V20):
                build(Path('.'), **valid)
                self.assertEqual(compiler.call_args.kwargs, valid)
            rejects = [dict(V20, **{name: False}) for name in V17]
            rejects += [dict(V20, heic_rgb=x) for x in (None, 0, 1, '1')]
            rejects += [dict(V20, **{k: True}) for k in ('text_profile', 'image_eager',
                        'pcm', 'rate', 'text_timing', 'planar', 'resume')]
            for invalid in rejects:
                with self.subTest(flags=invalid), self.assertRaises(ValueError):
                    build(Path('.'), **invalid)
                with self.assertRaises(ValueError):
                    BUILD['build_executable'](None, host=True, **invalid)
            self.assertEqual(compiler.call_count, 3)
        self.assertEqual(BUILD['HEIC_RGB_FLAGS'], ['-DTB_APP_HEIC_RGB=1'])

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
    def test_rgb_worker_compiles_only_in_the_selected_suite(self):
        flags = ['-DTB_APP_' + k.upper() + '=1' for k in V20]
        for target, sdk in (([], 'macosx'), (['-target', 'arm64e-apple-ios27.0'], 'iphoneos')):
            with self.subTest(sdk=sdk):
                cmd = ['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-Wall', '-Wextra', '-Werror',
                       '-fobjc-arc', '-fblocks', '-fsyntax-only', APP / 'TbApp27.m', *flags]
                env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
                subprocess.run(cmd, env=env, check=True, timeout=45)
                for bad in ('IMAGE_EAGER', 'TEXT_PROFILE', 'PCM'):
                    proc = subprocess.run([*cmd, '-DTB_APP_'+bad+'=1'], capture_output=True,
                                          timeout=45, env=env)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(b'error:', proc.stderr)
