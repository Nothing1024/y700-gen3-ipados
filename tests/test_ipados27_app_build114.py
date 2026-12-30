# SPDX-License-Identifier: BSD-2-Clause-Patent
"""APNG uses the ordinary v16 path, without any other image suite."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
BUILD = runpy.run_path(str(APP / 'build.py'))
BASE = dict.fromkeys(('suite', 'phases', 'mtu', 'text_steps', 'orientation',
                      'early_repeat', 'power_state'), True)
MODE = dict(BASE, apng=True)


class AppAPNGBuild(unittest.TestCase):
    def test_opt_in(self):
        build = BUILD['build']
        compiler = Mock()
        with patch.dict(build.__globals__, build_executable=compiler):
            for valid in (BASE, MODE, dict(BASE, jpeg420=True), dict(BASE, image_pair=True, heic_rgb=True)):
                build(Path('.'), **valid)
                self.assertEqual(compiler.call_args.kwargs, valid)
            self.assertEqual(compiler.call_count, 4)
        self.assertEqual(BUILD['APNG_FLAGS'], ['-DTB_APP_APNG=1'])

    def test_reject_mixed_modes_before_build(self):
        reject = [dict(MODE, **{key: False}) for key in BASE]
        reject += [dict(MODE, apng=v) for v in (1, 0, None, [], 'on')]
        reject += [dict(MODE, **{key: True}) for key in ('image_pair', 'image_eager', 'heic_rgb', 'jpeg420',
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
            for extra in ('-UTB_APP_POWER_STATE', '-DTB_APP_TEXT_PROFILE=1', '-DTB_APP_IMAGE_PAIR=1',
                          '-DTB_APP_JPEG420=1'):
                p = subprocess.run([*cmd, extra], env=env, capture_output=True, timeout=45)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b'APNG requires', p.stderr)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires the macOS SDK')
    def test_wire_and_volume_boundaries(self):
        protocol = runpy.run_path(str(APP / 'protocol.py'))
        source = Path(__file__).with_name('ipados27_app_wire114.m')
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'wire'
            flags = [f'-DTB_APP_{key.upper()}=1' for key in MODE]
            cmd = ['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                   '-O2', '-fobjc-arc', '-fblocks', '-I', APP, source, *flags, *BUILD['LIBS'],
                   '-framework', 'CoreText', '-lsqlite3', '-o', exe]
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            subprocess.run(cmd, env=env, check=True, timeout=45)
            rows = [json.loads(line) for line in subprocess.check_output([exe], timeout=10).splitlines()]
        self.assertEqual(len(rows), 20)
        for i, row in enumerate(rows):
            item = row['apng']
            index, step = divmod(i, 5)
            self.assertEqual(item['stage'], ('skipped', 'budget', 'render', 'pixels', 'ok')[step])
            self.assertIs(row['var_read_only'], (False, True, None, None)[index])
            self.assertEqual(item['delay_us'], ([None] * 3, [None] * 3, [0, None, None],
                                                [10000000] * 3, [80000, 130000, 210000])[step])
            row.update(t=45, phases={}, var_status='ok' if index < 2 else 'unavailable',
                       orientation={'status': 'ok' if step else 'skipped'})
            protocol['_apng'](row)
