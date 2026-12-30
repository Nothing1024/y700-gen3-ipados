# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline Check27 local project checks. No Xcode build, device, signing or playback."""
import contextlib
import io
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
PREVIEW = runpy.run_path(str(APP / 'preview_build.py'))
VERIFY = runpy.run_path(str(APP / 'verify.py'))
PROJECT = 'Check27.xcodeproj/project.pbxproj'


class Options(unittest.TestCase):
    def test_ahead_requires_local_cpu_path(self):
        parse = VERIFY['parse_options']
        self.assertFalse(parse(['--preview-local']).preview_ahead)
        for args in ([], ['--preview'], ['--preview-full-res'], ['--preview-local', '--preview-metal']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(['--preview-ahead', *args])
        valid = parse(['--preview-local', '--preview-ahead', '--preview-motion',
                       '--preview-reorder', '--preview-loop', '--preview-neon'])
        self.assertTrue(valid.preview_full_res and valid.preview_ahead and valid.preview_loop)
        for config in (dict(ahead=1, local=True), dict(ahead=True, local=1),
                       dict(ahead=True), dict(ahead=True, local=True, metal=True)):
            with self.assertRaises(ValueError):
                PREVIEW['private_project'](None, None, **config)
            with self.assertRaises(ValueError):
                VERIFY['verify_project'](None, **config)
            with self.assertRaises(ValueError):
                VERIFY['build'](None, False, Path('unused'), **config)
        with self.assertRaises(ValueError):
            VERIFY['build'](None, True, Path('unused'), ahead=True, local=True)
        with self.assertRaises(ValueError):
            VERIFY['verify_project'](ahead=True, local=True)

    @unittest.skipUnless(shutil.which('clang'), 'requires a C compiler')
    def test_motion_abi_requires_matching_flags(self):
        reader = APP.parent / 'tb321fu-frame27/TbFrameLocal27.h'
        local = ['CHECK27_PREVIEW', 'CHECK27_PREVIEW_LOCAL', 'CHECK27_PREVIEW_FULL_RES', 'TB_AV_LOCAL']
        flags = local + ['CHECK27_PREVIEW_MOTION', 'TB_FRAME_MOTION']

        def accepts(defs):
            cmd = ['env', '-u', 'SDKROOT', 'clang', '-fblocks', '-fsyntax-only', '-x', 'c',
                   *['-D' + k + '=1' for k in defs], '-include', reader, '-']
            return subprocess.run(cmd, input=b'', capture_output=True, timeout=10).returncode == 0

        self.assertTrue(accepts(flags))
        self.assertTrue(accepts(local))
        self.assertTrue(accepts(['TB_FRAME_MOTION', 'TB_AV_LOCAL']))
        for missing in flags:
            self.assertFalse(accepts([f for f in flags if f != missing]), missing)
        reorder = flags + ['TB_FRAME_REORDER', 'CHECK27_PREVIEW_REORDER']
        self.assertTrue(accepts(reorder))
        self.assertFalse(accepts(reorder + ['TB_FRAME_LOCAL_WAKE']))
        for missing in reorder:
            self.assertFalse(accepts([f for f in reorder if f != missing]), missing)
        self.assertFalse(accepts(['TB_FRAME_MOTION', 'TB_FRAME_REORDER']))
        self.assertTrue(accepts(['TB_FRAME_MOTION', 'TB_FRAME_REORDER', 'TB_FRAME_LOCAL_WAKE']))

    def test_reorder_requires_local_motion(self):
        options = VERIFY['parse_options']
        self.assertFalse(options(['--preview-motion', '--preview-local']).preview_reorder)
        for flags in ([], ['--preview-motion'], ['--preview-local'], ['--preview-full-res', '--preview-neon']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                options(['--preview-reorder', *flags])
        args = options(['--preview-motion', '--preview-local', '--preview-reorder', '--preview-metal'])
        self.assertTrue(args.preview_reorder and args.preview_motion and args.preview_full_res and args.preview_local)
        with self.assertRaises(ValueError):
            PREVIEW['private_project'](None, None, local=True, reorder=True)
        with self.assertRaises(ValueError):
            PREVIEW['host_test'](None, True, local=True, reorder=True)
        with self.assertRaises(ValueError):
            VERIFY['verify_project'](local=True, reorder=True)

    def test_motion_requires_explicit_local(self):
        options = VERIFY['parse_options']
        for flags in ([], ['--preview-neon'], ['--preview-full-res'], ['--preview-metal', '--preview-neon']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                options(['--preview-motion', *flags])
            args = options(['--preview-motion', '--preview-local', *flags])
            self.assertTrue(args.preview_local and args.preview_full_res and args.preview_motion)
        self.assertFalse(options(['--preview-local']).preview_motion)
        with self.assertRaises(ValueError):
            PREVIEW['private_project'](None, None, full_res=True, motion=True)
        with self.assertRaises(ValueError):
            PREVIEW['host_test'](None, True, full_res=True, motion=True)
        with self.assertRaises(ValueError):
            VERIFY['verify_project'](motion=True)

    def test_local_implies_full_resolution_with_or_without_neon_and_metal(self):
        options = VERIFY['parse_options']
        self.assertFalse(options([]).preview_local or options([]).preview_full_res)
        self.assertFalse(options(['--preview-full-res']).preview_local)
        self.assertFalse(options(['--preview-neon']).preview_full_res)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            options(['--preview-metal'])
        for extra in ([], ['--preview-neon'], ['--preview-metal'], ['--preview-metal', '--preview-neon']):
            args = options(['--preview-local', *extra])
            self.assertTrue(args.preview_local and args.preview_full_res)
            self.assertEqual(args.preview_neon, '--preview-neon' in extra)
            self.assertEqual(args.preview_metal, '--preview-metal' in extra)


@unittest.skipUnless(sys.platform == 'darwin' and all(shutil.which(k) for k in ('plutil','ffmpeg','ffprobe')),
                     'Requires macOS project tools and the pinned local ffmpeg')
class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.work = cls.root / 'archives'
        cls.project = cls.root / 'standalone'
        # Archives and the shader are inert placeholders. This suite tests PBX
        # layout and the two actual pinned video-only resources independently.
        for archive in PREVIEW['ARCHIVES']:
            path = cls.work / archive
            path.parent.mkdir(parents=True)
            path.touch()
        source = cls.work / PREVIEW['RELEASE']
        source.mkdir()
        (source / 'COPYING.LGPLv2.1').touch()
        project = PREVIEW['private_project']
        with patch.dict(project.__globals__, preview_shader=lambda p, _: (p/'TbFrameShader27.h').touch()):
            project(cls.project, cls.work, local=True, metal=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.dest = shutil.copytree(self.project, Path(temp.name) / 'Relocated Check27')
        self.tree = plistlib.loads((self.dest / PROJECT).read_bytes())
        objs = self.objects = self.tree['objects']
        self.target = objs[objs[self.tree['rootObject']]['targets'][0]]
        self.resources, = (objs[key] for key in self.target['buildPhases']
                           if objs[key]['isa'] == 'PBXResourcesBuildPhase')

    def verify(self):
        (self.dest / PROJECT).write_bytes(plistlib.dumps(self.tree))
        return VERIFY['verify_project'](self.dest, local=True, metal=True)

    def test_ahead_opt_in_project_and_source(self):
        for enabled in (False, True):
            dest = self.dest.with_name('ahead' + str(enabled))
            PREVIEW['private_project'](dest, self.work, local=True, ahead=enabled)
            def check():
                VERIFY['verify_project'](dest, local=True, ahead=enabled)
            check()
            marker = dest / 'PreviewAhead107.h'
            self.assertEqual(marker.exists(), enabled)
            with self.assertRaises(ValueError):
                VERIFY['verify_project'](dest, local=True, ahead=not enabled)
            tree = plistlib.loads((dest / PROJECT).read_bytes())
            configs = [o['buildSettings'] for o in tree['objects'].values()
                       if 'GCC_PREPROCESSOR_DEFINITIONS' in o.get('buildSettings', {})
                       and 'CHECK27_PREVIEW=1' in o['buildSettings']['GCC_PREPROCESSOR_DEFINITIONS']]
            self.assertEqual(len(configs), 2)
            for config in configs:
                self.assertEqual(config['GCC_PREPROCESSOR_DEFINITIONS'].count('CHECK27_PREVIEW_AHEAD=1'),
                                 int(enabled))
            original = (dest / PROJECT).read_bytes()
            configs[1]['GCC_PREPROCESSOR_DEFINITIONS'].append('CHECK27_PREVIEW_AHEAD=1')
            (dest / PROJECT).write_bytes(plistlib.dumps(tree))
            with self.assertRaises(ValueError):
                check()
            (dest / PROJECT).write_bytes(original)
            marker.write_bytes(b'bad')
            with self.assertRaises(ValueError):
                check()
            if enabled:
                marker.unlink()
                with self.assertRaises(ValueError):
                    check()
                shutil.copyfile(APP / marker.name, marker)
                (dest / 'Main.m').write_text('')
                with self.assertRaises(ValueError):
                    check()

    def test_vt_pool_is_opt_in_for_both_project_configs(self):
        parse = VERIFY['parse_options']
        self.assertFalse(parse(['--preview']).preview_vt_pool)
        self.assertTrue(parse(['--preview-vt-pool']).preview)
        for enabled in (False, True):
            dest = self.dest.with_name('pool' + str(enabled))
            PREVIEW['private_project'](dest, self.work, vt_pool=enabled)
            self.assertIn('PreviewVT.m', VERIFY['verify_project'](dest, vt_pool=enabled))
            with self.assertRaises(ValueError):
                VERIFY['verify_project'](dest, vt_pool=not enabled)
            for name in ('Debug', 'Release'):
                tree = plistlib.loads((dest / PROJECT).read_bytes())
                objects = tree['objects']
                target = objects[objects[tree['rootObject']]['targets'][0]]
                configs = objects[target['buildConfigurationList']]['buildConfigurations']
                config, = (objects[c] for c in configs if objects[c]['name'] == name)
                flags = config['buildSettings']['GCC_PREPROCESSOR_DEFINITIONS']
                flags.append('CHECK27_PREVIEW_VT_POOL=0')
                saved = (dest / PROJECT).read_bytes()
                (dest / PROJECT).write_bytes(plistlib.dumps(tree))
                with self.assertRaises(ValueError):
                    VERIFY['verify_project'](dest, vt_pool=enabled)
                (dest / PROJECT).write_bytes(saved)
        for wrong in (None, 1, '1'):
            with self.assertRaises(ValueError):
                PREVIEW['private_project'](None, None, vt_pool=wrong)
        with self.assertRaises(ValueError):
            VERIFY['verify_project'](vt_pool=True)
        with self.assertRaises(ValueError):
            VERIFY['build'](None, False, vt_pool=True)

    def test_local_and_legacy_exports(self):
        sources = self.verify()
        self.assertEqual(sources[-2:], ['PreviewMetal.m', 'TbFrameLocal27.m'])
        self.assertIn('PreviewVT.m', sources)
        self.assertEqual(sorted(f.stat().st_size for f in self.dest.glob('*.mp4')), [2735, 3559])
        for full in (False, True):
            dest = self.dest.with_name('original' + str(full))
            PREVIEW['private_project'](dest, self.work, full_res=full)
            self.assertNotIn('TbFrameLocal27.m', VERIFY['verify_project'](dest, full_res=full))
            self.assertFalse(list(dest.glob('*.mp4')))
            self.assertFalse((dest / 'Support/MovieFixtures.h').exists())
            self.assertFalse((dest / 'TbFrameLocal27.h').exists())

    def test_motion_resources_tables_and_flags(self):
        self.motion_resources(False)

    def test_reordered_resources_tables_and_flags(self):
        self.motion_resources(True)

    def motion_resources(self, reorder):
        path = self.dest.with_name('Motion')
        PREVIEW['private_project'](path, self.work, local=True, motion=True, reorder=reorder)
        check = VERIFY['verify_project']
        def verify():
            return check(path, local=True, motion=True, reorder=reorder)

        self.assertIn('TbFrameLocal27.m', verify())
        self.assertEqual(sorted(f.stat().st_size for f in path.glob('*.mp4')),
                         [62636, 64164] if reorder else [101798, 123661])
        with self.assertRaises(ValueError):
            check(path, local=True, motion=True, reorder=not reorder)
        vt = path / 'Support/PreviewVTFixtures.h'
        self.assertEqual(vt.exists(), reorder)
        if reorder:
            saved = vt.read_bytes()
            self.assertEqual(saved.decode(), PREVIEW['motion_source']()['header']())
            vt.write_bytes((path / 'Support/Fixtures.h').read_bytes())
            with self.assertRaises(ValueError):
                verify()
            vt.write_bytes(saved)
        with self.assertRaises(ValueError):
            check(path, local=True)
        with self.assertRaises(ValueError):
            check(self.dest, local=True, motion=True, metal=True)
        for name in ('Fixtures.h', 'MovieFixtures.h', 'Preview720Checks.h'):
            header = path / 'Support' / name
            saved = header.read_bytes()
            if reorder and name != 'Preview720Checks.h':
                self.assertIn(b'reorderPTS[30] = {0,2,1,4,3', saved)
                self.assertIn(b'reorderDTS[30] = {-1,0,1,2', saved)
                header.write_bytes(saved.replace(b'{-1,0,1,2', b'{0,0,1,2'))
                with self.assertRaises(ValueError):
                    verify()
            header.write_bytes((self.dest / 'Support' / name).read_bytes())
            with self.assertRaises(ValueError):
                verify()
            header.write_bytes(saved)
        for movie in path.glob('*.mp4'):
            data = movie.read_bytes()
            movie.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            with self.assertRaises(ValueError):
                verify()
            movie.write_bytes(data)
        tree = plistlib.loads((path / PROJECT).read_bytes())
        objects = tree['objects']
        target = objects[objects[tree['rootObject']]['targets'][0]]
        for key in objects[target['buildConfigurationList']]['buildConfigurations']:
            settings = objects[key]['buildSettings']
            flags = settings['GCC_PREPROCESSOR_DEFINITIONS']
            required = ['CHECK27_PREVIEW_FULL_RES=1', 'CHECK27_PREVIEW_MOTION=1', 'TB_FRAME_MOTION=1']
            if reorder:
                required.extend(['CHECK27_PREVIEW_REORDER=1', 'TB_FRAME_REORDER=1'])
            for flag in required:
                for bad in ([f for f in flags if f != flag], flags + [flag[:-1]+'0']):
                    settings['GCC_PREPROCESSOR_DEFINITIONS'] = bad
                    (path / PROJECT).write_bytes(plistlib.dumps(tree))
                    with self.assertRaises(ValueError):
                        verify()
            settings['GCC_PREPROCESSOR_DEFINITIONS'] = flags
        (path / PROJECT).write_bytes(plistlib.dumps(tree))
        verify()

    def test_wrong_phase_and_substituted_path(self):
        ids = self.resources['files']
        for bad in ([ids[0]], [ids[0],ids[0]], ids[::-1]):
            self.resources['files'] = bad
            with self.assertRaises(ValueError):
                self.verify()
        self.resources['files'] = ids
        ref = self.objects[self.objects[ids[0]]['fileRef']]
        ref['path'] = '../' + ref['path']
        with self.assertRaises(ValueError):
            self.verify()

    def test_lost_or_conflicting_local_macros(self):
        for key in self.objects[self.target['buildConfigurationList']]['buildConfigurations']:
            settings = self.objects[key]['buildSettings']
            flags = settings['GCC_PREPROCESSOR_DEFINITIONS']
            for flag in ('TB_AV_LOCAL=1','CHECK27_PREVIEW_LOCAL=1'):
                for bad in ([f for f in flags if f != flag], flags + [flag[:-1]+'0']):
                    settings['GCC_PREPROCESSOR_DEFINITIONS'] = bad
                    with self.assertRaises(ValueError):
                        self.verify()
            settings['GCC_PREPROCESSOR_DEFINITIONS'] = flags

    def test_changed_clip_or_header_and_extra_media(self):
        extra = self.dest / 'other.mp4'
        extra.touch()
        with self.assertRaises(ValueError):
            self.verify()
        extra.unlink()
        one, two = sorted(self.dest.glob('*.mp4'))
        header = self.dest / 'Support/MovieFixtures.h'
        original = header.read_text()
        header.write_text(original.replace(one.name, two.name))
        with self.assertRaises(ValueError):
            self.verify()
        header.write_text(original)
        data = one.read_bytes()
        one.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        with self.assertRaises(ValueError):
            self.verify()
        one.unlink()
        with self.assertRaises(ValueError):
            self.verify()
        one.symlink_to(self.project / one.name)
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == '__main__':
    unittest.main()
