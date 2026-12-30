# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only the explicit manual 720p client can select a first-access profile."""
import os
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
LEGACY = runpy.run_path(str(CHECK / 'delivery_build.py'))
PROFILES = (1, 3, 7, 15, 527, 1551, 3599, 7695, 7951, 16143, 32527, 65295, 130831, 261903, 524047, 48911)


class Manual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = runpy.run_path(str(CHECK / 'delivery_access_build.py'))

    def test_every_step_changes_one_client_setting(self):
        values = tuple(self.tool['PROFILES'].values())
        self.assertEqual(values, PROFILES)
        for old, new in zip(values, values[1:-1]):
            self.assertEqual((new ^ old).bit_count(), 1)
            self.assertTrue((old & new) == old)
        self.assertEqual(values[-1] ^ self.tool['PROFILES']['block'], 32768)
        self.assertEqual(values[-1] ^ self.tool['PROFILES']['inline'], 16384)

    def test_only_explicit_named_standalone_720p(self):
        for bad in (None, '', 'Inline', 1, True, '1', '524047', 'inline ', '../record'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.tool['sources'](bad)
        for shared in (True, False):
            for main in (True, False):
                files = LEGACY['sources'](pool_shared=shared, main720=main)
                self.assertFalse(any('168' in Path(f).stem for f in files if not f.endswith('.mp4')))
                self.assertNotIn(b'CHECK27_DELIVERY_ACCESS168=', files[LEGACY['PBX']])

    def test_profiles_use_the_same_silent_movie_and_worker(self):
        base = LEGACY['sources'](main720=True)
        movie, = [k for k in base if k.endswith('.mp4')]
        key = self.tool['PBX']
        for name, n in self.tool['PROFILES'].items():
            with self.subTest(profile=name):
                files = self.tool['sources'](name)
                self.assertEqual({k for k in files if k.endswith('.mp4')}, {movie})
                for k in (movie, 'HD97Reader.m', 'HD97Pixel.m', 'HD97VT.m', 'HDMedia82.h', LEGACY['PRIVACY']):
                    self.assertEqual(files[k], base[k])
                self.assertNotIn('UIBackgroundModes', plistlib.loads(files['Info.plist']))
                doc = plistlib.loads(files[key])
                objs = doc['objects']
                target, = [objs[k] for k in objs[doc['rootObject']]['targets']]
                self.assertFalse(target['dependencies'])
                for k in objs[target['buildConfigurationList']]['buildConfigurations']:
                    cfg = objs[k]['buildSettings']
                    self.assertEqual([s for s in cfg['OTHER_CFLAGS'] if s.startswith('-DCHECK27')],
                                     ['-DCHECK27_DELIVERY_MAIN720147=1', '-DCHECK27_DELIVERY_ACCESS168=' + str(n)])
                    self.assertNotIn('CODE_SIGN_ENTITLEMENTS', cfg)
                    self.assertNotIn('DEVELOPMENT_TEAM', cfg)

    def test_export_rejects_another_profile_changed_header_movie_or_extra_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'First'
            self.tool['export'](p, 'inline')
            check = self.tool['verify']
            check(p, 'inline')
            with self.assertRaises(ValueError):
                check(p, 'format')
            with self.assertRaises(ValueError):
                self.tool['export'](p, 'inline')
            for f in (p / 'HD168Port.h', p / 'HD168Input.h', next(p.glob('*.mp4')), p / self.tool['PBX']):
                old = f.read_bytes()
                f.write_bytes(bytes([old[0] ^ 1]) + old[1:])
                with self.assertRaises(ValueError):
                    check(p, 'inline')
                f.write_bytes(old)
            (p / 'other').touch()
            with self.assertRaises(ValueError):
                check(p, 'inline')

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_rejects_unknown_mode_hub_shared_and_timed_mix(self):
        sdk = ['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64-apple-ios27.0', '-fblocks',
               '-fobjc-arc', '-fobjc-arc-exceptions', '-fsyntax-only', '-fno-modules', '-x', 'objective-c',
               '-I', str(CHECK), '-']
        for flags in (['-DCHECK27_DELIVERY_ACCESS168=15'], ['-DCHECK27_DELIVERY_ACCESS168=65', '-DCHECK27_DELIVERY_MAIN720147=1'],
                      *[['-DCHECK27_DELIVERY_ACCESS168=15', '-DCHECK27_DELIVERY_MAIN720147=1', '-D'+flag+'=1']
                        for flag in ('CHECK27_VIDEO_HUB', 'CHECK27_DELIVERY_SHARED120', 'TB_AV_IDR101')]):
            result = subprocess.run(sdk+flags, input=b'#include "HD97.h"\n', capture_output=True,
                                    env={k:v for k,v in os.environ.items() if k != 'SDKROOT'})
            self.assertNotEqual(result.returncode, 0)
            self.assertRegex(result.stderr, rb'(access|standalone|720p)')

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_unsigned_sdk_link_and_wrong_profile(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app = root / 'Access'
            self.tool['export'](app, 'inline')
            binary = self.tool['build'](app, root, 'inline')
            for wrong in ('record', 'format', 'support'):
                with self.assertRaises(ValueError):
                    self.tool['audit'](binary, wrong)
            with self.assertRaises(ValueError):
                LEGACY['audit'](binary)


if __name__ == '__main__':
    unittest.main()
