# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline Check27 privacy manifest and portable header checks."""
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_check27_local_export33.py')))
APP, PROJECT, PREVIEW, VERIFY = (OLD[k] for k in ('APP', 'PROJECT', 'PREVIEW', 'VERIFY'))
NAME = 'PrivacyInfo.xcprivacy'
LOCAL = dict(local=True, motion=True, reorder=True, loop=True)


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('plutil'), 'Requires macOS plutil')
class Manifest(unittest.TestCase):
    def export(self, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        archives = root / 'archives'
        for name in (*PREVIEW['ARCHIVES'], PREVIEW['RELEASE'] + '/COPYING.LGPLv2.1'):
            stub = archives / name
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.touch()
        dest = root / 'Standalone Check27'
        PREVIEW['private_project'](dest, archives, **options)
        for name in ('Check27Touch.h', 'Check27Drag.h', 'Check27Resume.h'):
            self.assertEqual((dest / name).read_bytes(), (APP / name).read_bytes())
        return dest

    def check(self, folder, **options):
        VERIFY['verify_project'](folder, **options)
        path = folder / NAME
        subprocess.run(['plutil', '-lint', '-s', path], timeout=5, check=True)
        data = plistlib.loads(path.read_bytes())
        self.assertIs(data['NSPrivacyTracking'], False)
        self.assertEqual(data['NSPrivacyCollectedDataTypes'], [])
        expected = [('NSPrivacyAccessedAPICategorySystemBootTime', ['35F9.1'])]
        if options.get('local'):
            expected.append(('NSPrivacyAccessedAPICategoryFileTimestamp', ['C617.1']))
        self.assertEqual([(row['NSPrivacyAccessedAPIType'], row['NSPrivacyAccessedAPITypeReasons'])
                          for row in data['NSPrivacyAccessedAPITypes']], expected)

    def test_ordinary_and_in_memory(self):
        self.check(APP)
        for opts in ({}, dict(full_res=True, vt_pool=True)):
            dest = self.export(**opts)
            self.check(dest, **opts)
            self.assertEqual((dest / NAME).read_bytes(), (APP / NAME).read_bytes())
            for name in ('Main.m', 'Check27Touch.h', 'Check27Drag.h', 'Check27Resume.h',
                         'Check27Present.h', 'Check27Present.m'):
                file = dest / name
                original = file.read_bytes()
                self.assertEqual(original, (APP / name).read_bytes())
                # All exports should use the same interaction and display code, including
                # previews without the sample renderer or the lookahead queue.
                for mode in ('stale', 'missing', 'linked'):
                    with self.subTest(options=opts, source=name, mode=mode):
                        file.unlink()
                        try:
                            if mode == 'stale':
                                file.write_bytes(original + b'// previous copy')
                            elif mode == 'linked':
                                file.symlink_to(APP / name)
                            with self.assertRaises(ValueError):
                                VERIFY['verify_project'](dest, **opts)
                        finally:
                            file.unlink(missing_ok=True)
                            file.write_bytes(original)
            self.check(dest, **opts)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Requires local fixture tools')
    def test_only_bundled_movies_need_metadata(self):
        saved = (APP / NAME).read_bytes()
        dest = self.export(**LOCAL)
        self.check(dest, **LOCAL)
        self.assertEqual((APP / NAME).read_bytes(), saved)
        plain = self.export()
        (plain / NAME).write_bytes((dest / NAME).read_bytes())
        (dest / NAME).write_bytes(saved)
        for folder, opts in ((plain, {}), (dest, LOCAL)):
            with self.assertRaisesRegex(ValueError, 'privacy declaration'):
                VERIFY['verify_project'](folder, **opts)

    def test_declared_use_and_presence(self):
        dest = self.export()
        path = dest / NAME
        saved = path.read_bytes()
        for old, new in ((b'35F9.1', b'8FFB.1'), (b'<false/>', b'<integer>0</integer>'),
                         (b'<false/>', b'<true/>'), (b'BootTime', b'BootTimeOther')):
            path.write_bytes(saved.replace(old, new))
            with self.assertRaisesRegex(ValueError, 'privacy declaration'):
                VERIFY['verify_project'](dest)
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'manifest resource'):
            VERIFY['verify_project'](dest)

    def test_exact_resource_membership(self):
        dest = self.export()
        path = dest / PROJECT
        tree = plistlib.loads(path.read_bytes())
        objects = tree['objects']
        target = objects[objects[tree['rootObject']]['targets'][0]]
        phase, = (objects[k] for k in target['buildPhases'] if objects[k]['isa'] == 'PBXResourcesBuildPhase')
        key, = phase['files']
        ref = objects[objects[key]['fileRef']]
        self.assertEqual(ref['path'], NAME)
        for ids, name in (([], NAME), ([key, key], NAME), ([key], 'Support/' + NAME)):
            phase['files'], ref['path'] = ids, name
            path.write_bytes(plistlib.dumps(tree))
            with self.assertRaisesRegex(ValueError, 'resource'):
                VERIFY['verify_project'](dest)


if __name__ == '__main__':
    unittest.main()
