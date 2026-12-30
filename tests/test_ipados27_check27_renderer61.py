# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic state and project export only. No layer, display, media or FFmpeg build."""
import os
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
VERIFY = runpy.run_path(str(APP / 'verify.py'))
STATE = r'''
#include <assert.h>
#include "Check27Renderer.h"
static Check27Action at(Check27Receipt r, double t) {
    return Check27Next(r,t,10.,16.,true,false,false,true);
}
int main(void) {
    Check27Receipt r = {0};
    assert(at(r,10.) == Check27Enqueue);
    assert(Check27Next(r,10.,10.,16.,true,false,true,true)==Check27Pending);
    assert(at(r,11.5) == Check27NoReceipt);
    r.submitted = r.rendering = true;
    assert(Check27Next(r,11.,10.,16.,true,false,false,false)==Check27Pending);
    assert(at(r,11.5)==Check27NoReceipt);
    r.ready = true;
    assert(at(r,11.)==Check27Copy);
    r.paused = true;
    for (r.reads=0; r.reads<Check27CopyLimit; ++r.reads) {
        assert(at(r,11.)==Check27Copy);
        assert(at(r,11.5)==Check27NoReceipt);
    }
    assert(at(r,11.)==Check27Pending);
    assert(at(r,11.5)==Check27NoReceipt);
    r.returned = true;
    r.actual = 1;
    assert(at(r,11.5)==Check27NoReceipt);
    r.matched = true;
    assert(at(r,11.5)==Check27NoReceipt);
    r.expected = 1;
    assert(at(r,11.)==Check27Pending);
    assert(at(r,11.5)==Check27Verified);
    assert(at(r,16.)==Check27Abort && at(r,9.999)==Check27Abort);
    assert(at(r,NAN)==Check27Abort && at(r,INFINITY)==Check27Abort);
    assert(Check27Next(r,11.5,10.,16.,true,false,false,false)==Check27NoReceipt);
    assert(Check27Next(r,11.5,10.,16.,false,false,false,true)==Check27Abort);
    assert(Check27Next(r,11.5,10.,16.,true,true,false,true)==Check27Abort);
    assert(Check27Next(r,11.5,10.,16.,true,false,true,true)==Check27Abort);
    ++r.reads;
    assert(at(r,11.5)==Check27Abort);
    // No combination of a partial receipt, missing read or unequal CRC can pass.
    for (unsigned m=0;m<256;++m) {
        Check27Receipt s={.submitted=m&1,.rendering=m&2,.ready=m&4,.paused=m&8,
                          .returned=m&16,.matched=m&32,.reads=!!(m&64),
                          .expected=17,.actual=(m&128)?17:18};
        assert((at(s,11.5)==Check27Verified)==(m==255));
    }
}
'''


class Renderer(unittest.TestCase):
    def test_control_crc(self):
        dark, light = bytes([48])*640, bytes([192])*640
        raw = (dark + light)*360 + (light + dark)*360 + bytes([128])*(1280*360)
        self.assertEqual(len(raw), 1382400)
        self.assertIn(f'0x{zlib.crc32(raw):08x}u', (APP / 'Check27Renderer.m').read_text())

    def test_opt_in(self):
        parse = VERIFY['parse_options']
        self.assertFalse(parse([]).preview_renderer)
        self.assertFalse(parse(['--preview-vt-pool']).preview_renderer)
        args = parse(['--preview-renderer'])
        self.assertTrue(args.preview and args.preview_renderer)
        self.assertFalse(args.preview_local or args.preview_vt_pool)
        with self.assertRaises(ValueError):
            VERIFY['verify_project'](renderer=True)
        with self.assertRaises(ValueError):
            VERIFY['build'](None, False, renderer=True)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_only_returned_verified_pixels(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / 'clock'
            env = dict(os.environ, TMPDIR=root)
            env.pop('SDKROOT', None)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-I', APP,
                            '-DCHECK27_PREVIEW=1', '-DCHECK27_PREVIEW_RENDERER=1', '-', '-o', exe],
                           text=True, input=STATE, cwd=root, env=env, timeout=15, check=True)
            subprocess.run([exe], cwd=root, env=env, timeout=3, check=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'plutil required')
    def test_export_without_media_or_libraries(self):
        # Stub only the unrelated decoder cache, leaving Check27 project writing, source
        # copies, resource phase, privacy check and both build configurations intact.
        with tempfile.TemporaryDirectory() as root:
            tmp = Path(root).resolve()
            fake = dict(LAB=tmp / 'lab', RELEASE='stub', ARCHIVES=(),
                        run=lambda cmd: subprocess.check_output(cmd, text=True, timeout=5))
            load = runpy.run_path
            with mock.patch.object(runpy, 'run_path', return_value=fake):
                export = load(str(APP / 'preview_build.py'))['private_project']
            export.__globals__['fixture_header'] = lambda **kw: '/* No media */'
            cache = tmp / 'stub'
            cache.mkdir()
            (cache / 'COPYING.LGPLv2.1').write_text('test fixture')
            verify = VERIFY['verify_project']
            self.assertNotIn('Check27Renderer.m', verify())
            with self.assertRaises(ValueError):
                export(tmp / 'invalid', tmp, renderer=1)
            plain = export(tmp / 'plain', tmp)
            self.assertNotIn('Check27Renderer.m', verify(plain))
            self.assertFalse((plain / 'Check27Renderer.h').exists())
            for vt_pool in (False, True):
                opts = dict(vt_pool=vt_pool, renderer=True)
                folder = export(tmp / str(vt_pool), tmp, **opts)
                self.assertEqual(verify(folder, **opts)[-1], 'Check27Renderer.m')
                with self.assertRaises(ValueError):
                    verify(folder, vt_pool=vt_pool)
                with self.assertRaises(ValueError):
                    verify(folder, renderer=1)
                project = folder / 'Check27.xcodeproj/project.pbxproj'
                original = project.read_bytes()
                for key in ('GCC_PREPROCESSOR_DEFINITIONS', 'OTHER_LDFLAGS'):
                    tree = plistlib.loads(original)
                    objects = tree['objects']
                    target, = objects[tree['rootObject']]['targets']
                    configs = objects[objects[target]['buildConfigurationList']]['buildConfigurations']
                    values = objects[configs[-1]]['buildSettings'][key]
                    values.remove('AVFoundation' if key == 'OTHER_LDFLAGS' else 'CHECK27_PREVIEW_RENDERER=1')
                    project.write_bytes(plistlib.dumps(tree))
                    with self.assertRaises(ValueError):
                        verify(folder, **opts)
                project.write_bytes(original)
                (folder / 'Check27Renderer.h').write_text('wrong')
                with self.assertRaises(ValueError):
                    verify(folder, **opts)


if __name__ == '__main__':
    unittest.main()
