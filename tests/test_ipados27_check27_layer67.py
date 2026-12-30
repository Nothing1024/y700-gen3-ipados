# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline only. No AVPlayer, video decode, display, audio endpoint or device."""
import os
from pathlib import Path
import plistlib
import runpy
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
BUILD = runpy.run_path(str(APP / 'layer_build.py'))
SOURCE = (APP / 'Check27Layer.m').read_text()


class Layer(unittest.TestCase):
    def test_manual_boundaries(self):
        for forbidden in (' play]', 'playImmediately', 'setRate:', 'AVPlayerItemVideoOutput',
                          'AVAudio', 'NSLog', 'NSURLSession', 'IOSurface', 'CVPixelBufferCreate',
                          'setVolume:', 'UIPasteboard', 'writeToFile:', 'NSUserDefaults', 'AVCapture'):
            self.assertNotIn(forbidden, SOURCE)
        self.assertEqual(SOURCE.count('copyDisplayedPixelBuffer]'), 1)
        self.assertIn('AVAssetReferenceRestrictionForbidAll', SOURCE)
        for term in ('cancelPendingSeeks', 'replaceCurrentItemWithPlayerItem:nil', '_layer.player = nil',
                     'removeFromSuperlayer', 'cancelLoading', 'sceneWillResignActive:', 'sceneDidDisconnect:',
                     'UIWindowDidResignKeyNotification', 'UIWindowDidBecomeHiddenNotification', 'cool()',
                     'didReceiveMemoryWarning', 'task != _task', 'tracks.count != (video ? 1u : 0u)'):
            self.assertIn(term, SOURCE)
        for term in ('player.muted = YES', 'player.volume = 0', 'player.allowsExternalPlayback = NO',
                     '[player pause]'):
            self.assertLess(SOURCE.index(term), SOURCE.index('[player replaceCurrentItemWithPlayerItem:item]'))
        self.assertNotIn('Check27Layer', (APP / BUILD['PBX']).read_text())
        self.assertIn('AVPlayer', (APP / 'verify.py').read_text())

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS SDK')
    def test_export_closed_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dest = root / 'App'
            with self.assertRaises(ValueError):
                BUILD['export'](APP / 'MustNotBeCreated')
            BUILD['export'](dest)
            with self.assertRaises(ValueError):
                BUILD['export'](dest)
            movies = sorted(dest.glob('*.mp4'))
            self.assertEqual([p.stat().st_size for p in movies], [123661, 101798])
            project = plistlib.loads((dest / BUILD['PBX']).read_bytes())
            objs = project['objects']
            phase, = [o for o in objs.values() if o['isa'] == 'PBXSourcesBuildPhase']
            self.assertEqual([objs[objs[k]['fileRef']]['path'] for k in phase['files']], ['Check27Layer.m'])
            for key in (BUILD['PBX'], 'PrivacyInfo.xcprivacy', 'MovieFixtures.h', 'Info.plist',
                        'Check27Layer.m', 'Check27Layer.h', *(p.name for p in movies)):
                p = dest / key
                saved = p.read_bytes()
                p.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    BUILD['verify'](dest)
                p.write_bytes(saved)
            fake = dest / 'extra.mp4'
            fake.write_bytes(b'')
            with self.assertRaises(ValueError):
                BUILD['verify'](dest)
            fake.unlink()
            p = movies[0]
            other = root / p.name
            p.rename(other)
            p.symlink_to(other)
            with self.assertRaises(ValueError):
                BUILD['verify'](dest)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS SDK')
    def test_policy_and_fake_buffers(self):
        # Exercise production comparison, time gates, file binding and CRC loop.
        # No real CV buffer, AVFoundation, scene or UI. All bytes are synthetic.
        f = SOURCE.index('struct Movie {')
        g = SOURCE.index('static BOOL cool(')
        h = SOURCE.index('static NSURL *verifyMovie(')
        j = SOURCE.index('static UILabel *label(')
        unit = (MOCK + SOURCE[f:g] + SOURCE[h:j].replace('NSBundle.mainBundle.resourceURL',
                 'bundleURL') + DRIVER)
        self.assertNotIn('AVPlayer', unit)
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d).resolve()
            root = tmp / 'App'
            BUILD['export'](root)
            env = dict(os.environ, TMPDIR=d)
            env.pop('SDKROOT', None)
            exe = tmp / 'state'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-O1', '-Werror',
                            '-Wall', '-Wextra', '-x', 'objective-c', '-', '-I', root, '-framework', 'Foundation',
                            '-lz', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-o', exe],
                           input=unit.encode(), cwd=d, env=env, timeout=30, check=True)
            subprocess.run([exe], cwd=root, env=env, check=True, timeout=6)


MOCK = r'''
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <assert.h>
#include <zlib.h>
#include "Check27Layer.h"
static NSURL *bundleURL;
static unsigned calls, cancelAt, locks, unlocks;
static BOOL live(NSProgress *task, double start) {
    assert(task && start==10.);
    return ++calls!=cancelAt;
}
typedef struct {
    uint32_t fmt;
    size_t w,h,count,pitch;
    uint8_t *planes[2];
    int lock,unlock;
} *CVPixelBufferRef;
typedef uint32_t OSType;
typedef int CVReturn;
#define kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange 875704438u
#define kCVPixelBufferLock_ReadOnly 1
#define CFGetTypeID(p) (1)
#define CVPixelBufferGetTypeID() (1)
#define CVPixelBufferGetPixelFormatType(p) ((p)->fmt)
#define CVPixelBufferGetWidth(p) ((p)->w)
#define CVPixelBufferGetHeight(p) ((p)->h)
#define CVPixelBufferIsPlanar(p) ((p)->count>0)
#define CVPixelBufferGetPlaneCount(p) ((p)->count)
#define CVPixelBufferGetWidthOfPlane(p,i) ((p)->w>>(i))
#define CVPixelBufferGetHeightOfPlane(p,i) ((p)->h>>(i))
#define CVPixelBufferGetBytesPerRowOfPlane(p,i) ((p)->pitch)
#define CVPixelBufferGetBaseAddressOfPlane(p,i) ((p)->planes[i])
#define CVPixelBufferLockBaseAddress(p,f) (assert((f)==1),++locks,(p)->lock)
#define CVPixelBufferUnlockBaseAddress(p,f) (assert((f)==1),++unlocks,(p)->unlock)
'''

DRIVER = r'''
int main(void) { @autoreleasepool {
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
    bundleURL = [NSURL fileURLWithPath:NSFileManager.defaultManager.currentDirectoryPath isDirectory:YES];
    for (unsigned i=0;i<2;i++) {
        NSURL *file=verifyMovie(i,task,10.);
        assert(file);
        // Modify only this private test export, not the board's inputs.
        int fd=open(file.fileSystemRepresentation,O_WRONLY);
        uint8_t bad=movies[i].bytes[9]^1;
        assert(fd>=0 && pwrite(fd,&bad,1,9)==1 && !close(fd));
        assert(!verifyMovie(i,task,10.));
    }
    assert(!verifyMovie(2,task,10.));
    assert(layerTarget(0,true,0,600,0) && layerTarget(13,true,260,600,0));
    assert(!layerTarget(13,false,260,600,0) && !layerTarget(13,true,259,600,0));
    assert(!layerTarget(13,true,260,600,1) && !layerTarget(1,true,1,30,0));
    assert(!layerTarget(0,true,0,0,0) && !layerTarget(13,true,INT64_MAX,INT32_MAX,0));
    assert(!layerWithin(NAN,10.) && !layerWithin(9.999,10.) && !layerWithin(16.,10.));
    LayerReceipt r={.pinned=true,.tracks=true,.prepared=true,.located=true,.ready=true};
    for (int mask=0;mask<8;mask++)
        assert(layerMayRead(r,10.25,10.,10.,mask&1,mask&2,mask&4)==(mask==7));
    assert(!layerMayRead(r,10.249,10.,10.,true,true,true));
    assert(!layerMayRead(r,16.,10.,10.,true,true,true));
    r.requested=true;
    assert(!layerMayRead(r,10.4,10.,10.,true,true,true));
    for(unsigned mask=0;mask<4096;mask++) {
        LayerReceipt s={mask&1,mask&2,mask&4,mask&8,mask&16,mask&32,mask&64,mask&128,
                        mask&256,mask&512,mask&1024,99,mask&2048?99:98};
        assert(layerMatched(s)==(mask==4095));
    }
    static uint8_t y[720][1344],uv[360][1344];
    __typeof__(*(CVPixelBufferRef)0) p={875704438u,1280,720,2,1344,{y[0],uv[0]},0,0};
    uLong crc=0;
    for(unsigned j=0;j<1080;j++) {
        uint8_t *row=j<720?y[j]:uv[j-720];
        memset(row,(uint8_t)(j*3),1280);
        memset(row+1280,63,64);
        crc=crc32(crc,row,1280);
    }
    r.received=r.returned=r.sameTime=true;
    r.expected=(uint32_t)crc;
    assert(!readImage(&p,task,10.,&r) && layerMatched(r));
    for (int i=0;i<10;i++) {
        __typeof__(p) bad=p;
        LayerReceipt test=r;
        test.checked=test.geometry=false;
        locks=unlocks=calls=cancelAt=0;
        switch(i) {
            case 0: bad.w=1279;break;
            case 1: bad.count=1;break;
            case 2: bad.fmt++;break;
            case 3: bad.pitch=1279;break;
            case 4: bad.pitch=16385;break;
            case 5: bad.lock=-54;break;
            case 6: bad.unlock=-54;break;
            case 7: bad.planes[1]=NULL;break;
            case 8: cancelAt=5;break;
            case 9: uv[359][1279]^=1;break;
        }
        assert(readImage(&bad,task,10.,&test) && !layerMatched(test));
        assert(locks==(i>=5) && unlocks==(i>=6) && test.checked==(i==9));
    }
} }
'''

if __name__ == '__main__':
    unittest.main()
