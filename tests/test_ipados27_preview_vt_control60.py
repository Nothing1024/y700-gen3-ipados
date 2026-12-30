# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the post-failure controls without a movie, decoder, surface or display."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'
MOCK = r'''
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#include <assert.h>

enum Fault { Good, NoSurface, AutoSurface, Create, EmptyPool, Allocate, EmptyBuffer,
             Plane, Pitch, Cancel, LateBlack, LatePool, LateBuffer, LateRelease, Budget };
static enum Fault fault;
static unsigned calls, creates, takes;
static CFTypeRef pool, buffer;
static double now;
@interface Clock : NSObject
@end
@implementation Clock
+ (instancetype)processInfo { return [Clock new]; }
- (double)systemUptime { return now; }
- (NSProcessInfoThermalState)thermalState { return NSProcessInfoThermalStateNominal; }
@end
static OSStatus property(VTSessionRef s, CFStringRef key, CFAllocatorRef a, void *out) {
    assert(!s && !a && out && calls < 2);
    assert(key == (calls ? kVTDecompressionPropertyKey_PixelBufferPool :
                           kVTDecompressionPropertyKey_PixelBufferPoolIsShared));
    ++calls;
    return 0; // Neither property provided. Still run independent controls.
}
static OSStatus mockBlack(VTDecompressionSessionRef s, CVPixelBufferRef *out) {
    assert(!s && !*out && calls == 2);
    ++calls;
    if (fault == LateBlack) now += .051;
    return -15595;
}
static CVReturn makePool(CFAllocatorRef a, CFDictionaryRef options, CFDictionaryRef attrs,
                         CVPixelBufferPoolRef *out) {
    assert(!a && !options && !*out && !pool && !buffer && calls == 3 && creates < 2);
    NSDictionary *d = (__bridge NSDictionary *)attrs;
    assert(d.count == 3 + creates);
    assert([d[(__bridge id)kCVPixelBufferWidthKey] isEqual:@1280]);
    assert([d[(__bridge id)kCVPixelBufferHeightKey] isEqual:@720]);
    assert([d[(__bridge id)kCVPixelBufferPixelFormatTypeKey] isEqual:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)]);
    id request = d[(__bridge id)kCVPixelBufferIOSurfacePropertiesKey];
    assert(creates ? [request isEqual:@{}] : !request);
    ++creates;
    if (fault == EmptyPool && creates == 1) return 0;
    *out = (CVPixelBufferPoolRef)(pool = CFRetain(CFSTR("pool")));
    if (fault == LatePool) now += .051;
    return fault == Create && creates == 1 ? -7001 : 0;
}
static CVReturn getBuffer(CFAllocatorRef a, CVPixelBufferPoolRef p, CVPixelBufferRef *out) {
    assert(!a && !*out && p && p == pool && !buffer);
    ++takes;
    if (fault == EmptyBuffer && creates == 2) return 0;
    *out = (CVPixelBufferRef)(buffer = CFRetain(kCFBooleanTrue));
    if (fault == LateBuffer) now += .051;
    return fault == Allocate && creates == 2 ? -7002 : 0;
}
static void drop(CFTypeRef obj) {
    if (obj == buffer) buffer = NULL;
    else {
        assert(obj == pool && !buffer);
        pool = NULL;
        if (fault == LateRelease) now += .051;
    }
    CFRelease(obj);
}
#define NSProcessInfo Clock
#define VTSessionCopyProperty property
#define VTDecompressionSessionCopyBlackPixelBuffer mockBlack
#define CVPixelBufferPoolCreate makePool
#define CVPixelBufferPoolCreatePixelBuffer getBuffer
#define CVPixelBufferPoolGetTypeID CFStringGetTypeID
#define CVPixelBufferGetTypeID CFBooleanGetTypeID
#define CVPixelBufferGetWidth(b) 1280
#define CVPixelBufferGetHeight(b) 720
#define CVPixelBufferGetPixelFormatType(b) NV12
#define CVPixelBufferIsPlanar(b) YES
#define CVPixelBufferGetPlaneCount(b) (fault == Plane ? 1 : 2)
#define CVPixelBufferGetWidthOfPlane(b,p) (1280u >> (p))
#define CVPixelBufferGetHeightOfPlane(b,p) (720u >> (p))
#define CVPixelBufferGetBytesPerRowOfPlane(b,p) (fault == Pitch && (p) ? 1279 : 1280)
#define CVPixelBufferGetIOSurface(b) (fault == AutoSurface || (creates == 2 && fault != NoSurface))
#define CFRelease drop
#import "PreviewVT.m"

static void run(enum Fault f, unsigned made, unsigned taken, NSString *message) {
    calls = creates = takes = 0;
    now = 1.; fault = f;
    NSString *text = poolReport(NULL, ^BOOL { return fault != Cancel || !creates; }, f == Budget ? 4. : 7.);
    assert(!pool && !buffer && creates == made && takes == taken);
    assert([text containsString:message]);
    if (f == Good) assert([text containsString:@"输出池 未提供，黑帧 失败 -15595"]);
    if (f == Create || f == EmptyPool) assert([text containsString:@"显式请求 IOSurface 取缓冲区 720p 420v 有 IOSurface"]);
    if (f >= Cancel && f < Budget) assert([text containsString:@"显式请求 IOSurface 未测"]);
}
int main(void) {
    @autoreleasepool {
        run(Good,2,2,@"普通 取缓冲区 720p 420v 无 IOSurface\n显式请求 IOSurface 取缓冲区 720p 420v 有 IOSurface");
        run(NoSurface,2,2,@"显式请求 IOSurface 取缓冲区 720p 420v 无 IOSurface");
        run(AutoSurface,2,2,@"普通 取缓冲区 720p 420v 有 IOSurface");
        run(Create,2,1,@"普通 建池失败 -7001");
        run(EmptyPool,2,1,@"普通 建池返回 0 但为空");
        run(Allocate,2,2,@"显式请求 IOSurface 取缓冲区 失败 -7002");
        run(EmptyBuffer,2,2,@"显式请求 IOSurface 取缓冲区 返回 0 但为空");
        run(Plane,2,2,@"平面数异常");
        run(Pitch,2,2,@"平面布局异常");
        run(Cancel,1,0,@"普通 建池超时");
        run(LateBlack,0,0,@"黑帧 超时");
        run(LatePool,1,0,@"普通 建池超时");
        run(LateBuffer,1,1,@"普通 取缓冲区超时");
        run(LateRelease,1,1,@"普通 取缓冲区超时");
        run(Budget,0,0,@"独立池未测");
    }
}
'''


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDK')
class PoolControl(unittest.TestCase):
    def test_independent_allocations(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            env = dict(os.environ, TMPDIR=directory, CLANG_MODULE_CACHE_PATH=directory)
            env.pop('SDKROOT', None)
            (tmp / 'Fixtures.h').write_text(
                'static const uint8_t data0[1]={0}, data1[1]={0};\n'
                'static const struct Clip clips[2] = {0};\n')
            (tmp / 'mock.m').write_text(MOCK)
            cmd = ['xcrun', '--sdk', 'macosx', 'clang', '-I', APP, '-I', tmp, '-Wall', '-Wextra',
                   '-Werror', '-fobjc-arc', '-fno-autolink', '-DCHECK27_PREVIEW=1',
                   '-DCHECK27_PREVIEW_VT_POOL=1', 'mock.m', '-framework', 'Foundation',
                   '-framework', 'CoreVideo', '-framework', 'CoreMedia', '-framework', 'VideoToolbox',
                   '-lz', '-o', 'mock']
            subprocess.run(cmd, check=True, cwd=tmp, env=env, timeout=30)
            subprocess.run([tmp / 'mock'], check=True, cwd=tmp, env=env, timeout=5)


if __name__ == '__main__':
    unittest.main()
