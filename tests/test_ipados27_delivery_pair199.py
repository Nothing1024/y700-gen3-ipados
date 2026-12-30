# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One manual route pair per fresh process. Never sign or run an iPad app."""
import os
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
APPLE = sys.platform == 'darwin' and shutil.which('xcrun')
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
PAIR = '-DCHECK27_DELIVERY_PAIR199=1'
MAIN = '-DCHECK27_DELIVERY_MAIN720147=1'


class Pair199(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = runpy.run_path(str(CHECK / 'delivery_pair_build.py'))
        cls.static = runpy.run_path(str(CHECK / 'delivery_access_build.py'))

    def test_isolated_fixed_movie_explicit_frontend(self):
        pair = self.pair['sources']()
        self.assertEqual(self.pair['NAME'], 'Check27Pair199')
        self.assertEqual(self.pair['flags'](), (MAIN, PAIR))
        for name in ('record', 'wait', 'async', 'surface'):
            original = self.static['sources'](name)
            self.assertEqual(set(pair) - set(original),
                             {self.pair['PBX'], 'HD199Selection.m', 'HD199Menu.h'})
            self.assertEqual(set(original) - set(pair), {self.static['PBX']})
            for path in set(pair).intersection(original) - {'Info.plist'}:
                self.assertEqual(pair[path], original[path], path)
            self.assertNotIn(PAIR.encode(), original[self.static['PBX']])
        info = plistlib.loads(pair['Info.plist'])
        self.assertNotIn('UIBackgroundModes', info)
        self.assertFalse(info['UIApplicationSceneManifest'].get('UIApplicationSupportsMultipleScenes', False))
        self.assertNotIn('CFBundleURLTypes', info)
        project = plistlib.loads(pair[self.pair['PBX']])
        objects = project['objects']
        target, = [objects[k] for k in objects[project['rootObject']]['targets']]
        self.assertFalse(target['dependencies'])
        for k in objects[target['buildConfigurationList']]['buildConfigurations']:
            settings = objects[k]['buildSettings']
            self.assertEqual(settings['PRODUCT_BUNDLE_IDENTIFIER'], 'org.example.TB321FU.Check27.Pair199')
            self.assertEqual([v for v in settings['OTHER_CFLAGS'] if v.startswith('-D')], [MAIN, PAIR])
            self.assertTrue({'CODE_SIGN_ENTITLEMENTS', 'DEVELOPMENT_TEAM'}.isdisjoint(settings))
        menu = pair['HD199Menu.h']
        for blocked in (b'begin:', b'HD97Copy', b'NSUserDefaults', b'UIApplicationMain',
                        b'openURL', b'dispatch_after', b'NSLog', b'AudioServices', b'performSelector'):
            self.assertNotIn(blocked, menu)

    def test_drift_and_wrong_export(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'Pair'
            self.pair['export'](root)
            self.pair['verify'](root)
            with self.assertRaises(ValueError):
                self.static['verify'](root, 'surface')
            with self.assertRaises(ValueError):
                self.pair['export'](root)
            for k in ('HD199Selection.m', 'HD199Menu.h', 'HD168Plan.h', 'HD168Receive.h',
                      'Check27Delivery.m', self.pair['PBX'], next(root.glob('*.mp4')).name):
                fp = root / k
                original = fp.read_bytes()
                fp.write_bytes(original + b'\n')
                with self.assertRaises(ValueError, msg=k):
                    self.pair['verify'](root)
                fp.write_bytes(original)
            (root / 'unlisted').touch()
            with self.assertRaises(ValueError):
                self.pair['verify'](root)

    @unittest.skipUnless(APPLE, 'Apple SDK required')
    def test_only_the_standalone_pair_can_select(self):
        sdk = ['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64-apple-ios27.0',
               '-fsyntax-only', '-fblocks', '-fno-modules', '-fobjc-arc', '-x', 'objective-c',
               '-I', str(CHECK), '-']
        for flags in ([PAIR], [MAIN, PAIR[:-1] + '0'], [MAIN, PAIR[:-1] + '2'],
                      *[[MAIN, PAIR, '-D' + name] for name in
                        ('CHECK27_DELIVERY_ACCESS168=15', 'CHECK27_DELIVERY_SHARED120=1',
                         'CHECK27_PROCESS_CPU186=1', 'CHECK27_VIDEO_HUB=1', 'TB_AV_SURFACE185=1',
                         'TB_AV_IDR101=1')]):
            with self.subTest(flags=flags):
                result = subprocess.run(sdk + flags, input=b'#import "HD97.h"\n',
                                        env=ENV, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, rb'Pair199|standalone|720p')

    @unittest.skipUnless(APPLE, 'Apple SDK required')
    def test_mode_is_shared_once_and_cannot_be_reinterpreted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main = root / 'Selection.m'
            main.write_text(SELECTOR)
            worker = root / 'Worker.m'
            worker.write_text(WORKER)
            binary = root / 'select'
            cmd = ['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-fblocks', '-fno-modules',
                   '-Wall', '-Wextra', '-Werror', '-O2', '-I', str(CHECK), MAIN, PAIR,
                   str(main), str(worker), str(CHECK / 'HD199Selection.m'),
                   '-framework', 'Foundation', '-o', str(binary)]
            subprocess.run(cmd, env=ENV, check=True)
            for arg in ('1', '3', '7', '15', 'race'):
                subprocess.run([str(binary), arg], env=ENV, check=True, timeout=10)

    @unittest.skipUnless(APPLE, 'Apple SDK required')
    def test_unoptimized_link_preserves_the_original_sample(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.pair['export'](root / 'Debug')
            binary = self.pair['build'](root / 'Debug', root, debug=True)
            names = self.pair['SYSTEM']['sdk_imports'](binary, self.pair['BASE']['FRAMEWORKS'])
            self.assertTrue({'_CMBlockBufferCreateWithMemoryBlock', '_CMBlockBufferReplaceDataBytes',
                             '_CMPropagateAttachments', '_CMSampleBufferCreateReady',
                             '_CMVideoFormatDescriptionCreateFromHEVCParameterSets',
                             '_VTIsHardwareDecodeSupported'}.isdisjoint(names))
            with self.assertRaises(ValueError):
                self.pair['build'](root / 'Debug', root, debug=1)

    @unittest.skipUnless(APPLE, 'Apple SDK required')
    def test_unsigned_link_has_only_the_expected_channels(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.pair['export'](root / 'Pair')
            binary = self.pair['build'](root / 'Pair', root)
            self.assertIn(b'check27.pair199.1-3-7-15\0', binary.read_bytes())
            self.assertNotIn(b'check27.access.', binary.read_bytes())
            for profile in ('record', 'wait', 'async', 'surface'):
                with self.assertRaises(ValueError):
                    self.static['audit'](binary, profile)
            self.static['export'](root / 'Static', 'surface')
            fixed = self.static['build'](root / 'Static', root, 'surface')
            with self.assertRaises(ValueError):
                self.pair['audit'](fixed)


WORKER = r'''
#import "HD97.h"
unsigned worker(void) {
    unsigned mode = HD199Mode();
    for (unsigned bit = 2; bit <= (1U << 20); bit <<= 1)
        assert(!!HD168Has(bit) == !!(mode & bit));
    return mode;
}
'''

SELECTOR = r'''
#import "HD97.h"
#include <stdatomic.h>
extern unsigned worker(void);
static const unsigned values[] = {1, 3, 7, 15};
static atomic_uint wins;
int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc == 2 && !worker() && !HD199Matches(@1));
        for (unsigned i = 0; i < 65536; ++i)
            if (i != 1 && i != 3 && i != 7 && i != 15) assert(!HD199Choose(i));
        assert(!HD199Choose(UINT_MAX) && !HD199Choose(524047) && !worker());
        if (!strcmp(argv[1], "race")) {
            dispatch_apply(48, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^(size_t i) {
                if (HD199Choose(values[i % 4])) atomic_fetch_add(&wins, 1);
                assert(worker());
            });
            assert(atomic_load(&wins) == 1);
        } else {
            unsigned mode = (unsigned)atoi(argv[1]);
            assert(HD199Choose(mode) && worker() == mode);
        }
        unsigned fixed = worker();
        assert(HD199Matches(@(fixed)));
        assert(!HD199Matches(nil) && !HD199Matches(@YES) && !HD199Matches(@NO));
        assert(!HD199Matches(@"1") && !HD199Matches(NSNull.null) && !HD199Matches(@((double)fixed)));
        assert(!HD199Matches(@(fixed + (1ULL << 32))));
        assert(([HD168Title hasPrefix:[NSString stringWithFormat:@"%u · ", fixed]]));
        for (int i = 0; i < 4; ++i) {
            assert(!HD199Choose(values[i]) && worker() == fixed);
            assert(!!HD199Matches(@(values[i])) == (fixed == values[i]));
        }
    }
    return 0;
}
'''
