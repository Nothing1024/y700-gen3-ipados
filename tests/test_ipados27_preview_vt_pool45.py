# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only local, pinned, silent video. Never launch the iOS executable."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / 'test_ipados27_preview_vt720.py'))
APP = OLD['APP']
API = {'_VTDecompressionSessionCopyBlackPixelBuffer', '_kVTDecompressionPropertyKey_PixelBufferPool',
       '_kVTDecompressionPropertyKey_PixelBufferPoolIsShared', '_CVPixelBufferPoolCreatePixelBuffer',
       '_CVPixelBufferPoolGetPixelBufferAttributes', '_CVPixelBufferGetIOSurface', '_CVPixelBufferPoolCreate'}


@unittest.skipUnless(sys.platform == 'darwin', 'requires local Apple SDKs and H.264/HEVC support')
class PreviewVTPool(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.env = dict(os.environ, TMPDIR=td.name, CLANG_MODULE_CACHE_PATH=td.name)
        self.env.pop('SDKROOT', None)
        (self.tmp / 'Fixtures.h').write_text(OLD['FIXTURES']())

    def invoke(self, *cmd):
        return subprocess.check_output(cmd, cwd=self.tmp, env=self.env, timeout=40, text=True)

    def build(self, *sources, ios=False, enabled=True):
        exe = self.tmp / ('ios' if ios else 'mac')
        flags = (['-target', 'arm64-apple-ios27.0', '-Wl,-no_adhoc_codesign'] if ios else
                 ['-fsanitize=address,undefined', '-fno-sanitize-recover=all'])
        if enabled:
            flags.append('-DCHECK27_PREVIEW_VT_POOL=1')
        self.invoke('xcrun', '--sdk', 'iphoneos' if ios else 'macosx', 'clang', *flags,
                    '-DCHECK27_PREVIEW=1', '-I', self.tmp, '-I', APP, '-fobjc-arc', '-fno-autolink',
                    '-Wall', '-Wextra', '-Werror', '-Wunguarded-availability-new', '-O2', *sources,
                    '-framework', 'Foundation', '-framework', 'CoreMedia', '-framework', 'CoreVideo',
                    '-framework', 'VideoToolbox', '-lz', '-o', exe)
        names = set(self.invoke('xcrun', 'nm', '-uj', exe).split())
        # Only this host harness substitutes the independent pool constructor.
        # Both real iOS links must continue to enforce the complete import set.
        expected = API if enabled else set()
        if sources == (TESTS / 'ipados27_preview_vt_pool45.m',):
            self.assertFalse(ios)
            expected = expected - {'_CVPixelBufferPoolCreate'}
        self.assertEqual(names & API, expected)
        self.assertFalse(any(name.startswith(('_AV', '_Audio', '_nw_', '_socket', '_connect',
                                             '_sysctl', '_IOSurface', '_getifaddrs', '_fopen', '_open'))
                             for name in names))
        return exe

    def test_unsigned_ios_link_only(self):
        entry = self.tmp / 'entry.m'
        entry.write_text('int main(void) { return 0; }\n')
        for enabled in (False, True):
            exe = self.build(APP / 'PreviewVT.m', entry, ios=True, enabled=enabled)
            self.assertNotIn('LC_CODE_SIGNATURE', self.invoke('xcrun', 'otool', '-l', exe))
            self.assertEqual(self.invoke('xcrun', 'lipo', '-archs', exe).strip(), 'arm64')

    def test_same_session_and_cancellation(self):
        exe = self.build(TESTS / 'ipados27_preview_vt_pool45.m')
        result = self.invoke(exe)
        self.assertEqual(result.count('核验 30/30'), 2)
        self.assertEqual(result.count('输出池 失败 -6662，黑帧 失败 -15595'), 2)
        self.assertEqual(result.count('黑帧 720p 420v'), 2)
        self.assertEqual(result.count('scenario '), 46)


if __name__ == '__main__':
    unittest.main()
