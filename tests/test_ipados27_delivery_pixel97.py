# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the ordinary, read-only 420v checker on a synthetic Mac buffer."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
SOURCE = TOOL / "HD97Pixel.m"
HARNESS = r'''
#import "HD97.h"
#import "HDMedia82.h"
#import <dispatch/dispatch.h>
#include <assert.h>
#include <zlib.h>

// Only the host fixture overrides the first-frame reference and the failure
// points below. Both standalone SDK builds use the actual fixed reference.
static uint32_t actualReference(void) { return HDMedia82CRC1[0]; }
static uint32_t expected[1];
static uint64_t nowNS, deadline;
static NSProcessInfoThermalState heat;
static int locks, unlocks, rows, pending;
enum Fault { Normal, Format, Dimension, Count, Width, Height, NoPlane, Low, High,
             Overlap, Short, Unknown, LockError, UnlockError, LateUnlock };
static enum Fault fault;
@interface TestProcess97 : NSObject
+ (instancetype)processInfo;
- (NSProcessInfoThermalState)thermalState;
@end
@implementation TestProcess97
+ (instancetype)processInfo { static TestProcess97 *p; if (!p) p = [self new]; return p; }
- (NSProcessInfoThermalState)thermalState { return heat; }
@end

static CVReturn lock97(CVPixelBufferRef p, CVPixelBufferLockFlags flags) {
    assert(!pending && flags == kCVPixelBufferLock_ReadOnly);
    ++locks;
    if (fault == LockError) return kCVReturnError;
    CVReturn err = CVPixelBufferLockBaseAddress(p, flags);
    pending = !err;
    return err;
}
static CVReturn unlock97(CVPixelBufferRef p, CVPixelBufferLockFlags flags) {
    assert(pending && flags == kCVPixelBufferLock_ReadOnly);
    pending = 0;
    ++unlocks;
    CVReturn err = CVPixelBufferUnlockBaseAddress(p, flags);
    if (fault == LateUnlock) nowNS = deadline;
    return fault == UnlockError ? kCVReturnError : err;
}
static const void *plane97(CVPixelBufferRef p, size_t i) {
    assert(pending);
    if (i && fault == NoPlane) return NULL;
    return CVPixelBufferGetBaseAddressOfPlane(p, fault == Overlap ? 0 : i);
}
static size_t length97(CVPixelBufferRef p) {
    if (fault == Unknown) return 0;
    if (fault == Short) return 3110399;
    return CVPixelBufferGetDataSize(p);
}
static uLong crc97(uLong prev, const Bytef *p, uInt count) {
    assert(pending);
    if (count) { assert(count == 1920); ++rows; }
    return crc32(prev, p, count);
}
#define HD97NowNS() nowNS
#define NSProcessInfo TestProcess97
#define HDMedia82CRC1 expected
#define CVPixelBufferLockBaseAddress lock97
#define CVPixelBufferUnlockBaseAddress unlock97
#define CVPixelBufferGetBaseAddressOfPlane plane97
#define CVPixelBufferGetDataSize length97
#define CVPixelBufferGetPixelFormatType(p) (fault == Format ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange : CVPixelBufferGetPixelFormatType(p))
#define CVPixelBufferGetWidth(p) (fault == Dimension ? 1921 : CVPixelBufferGetWidth(p))
#define CVPixelBufferGetPlaneCount(p) (fault == Count ? 1 : CVPixelBufferGetPlaneCount(p))
#define CVPixelBufferGetWidthOfPlane(p,i) ((i) && fault == Width ? 1920 : CVPixelBufferGetWidthOfPlane(p,i))
#define CVPixelBufferGetHeightOfPlane(p,i) ((i) && fault == Height ? 539 : CVPixelBufferGetHeightOfPlane(p,i))
#define CVPixelBufferGetBytesPerRowOfPlane(p,i) ((i) && fault == Low ? 1919 : (i) && fault == High ? 16385 : CVPixelBufferGetBytesPerRowOfPlane(p,i))
#define crc32 crc97
#import "HD97Pixel.m"
#undef CVPixelBufferLockBaseAddress
#undef CVPixelBufferUnlockBaseAddress
#undef CVPixelBufferGetBaseAddressOfPlane
#undef CVPixelBufferGetBytesPerRowOfPlane

static void fill(CVPixelBufferRef p, uint8_t padding, BOOL change) {
    assert(!CVPixelBufferLockBaseAddress(p, 0));
    for (unsigned i = 0; i < 2; ++i) {
        uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(p, i);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(p, i);
        assert(base && stride > 1920);
        for (unsigned y = 0; y < (1080u >> i); ++y) {
            uint8_t *line = base + y * stride;
            memset(line, 17*i + y*7, 1920);
            memset(line+1920, padding, stride-1920);
            if (change && i && y == 539) line[1919] ^= 1;
        }
    }
    assert(!CVPixelBufferUnlockBaseAddress(p, 0));
}

static NSDictionary *probe(CVPixelBufferRef p, enum Fault f, HD97Gate gate, NSString *status) {
    fault = f;
    nowNS = 1000000000;
    locks = unlocks = rows = 0;
    NSDictionary *s = nil;
    BOOL ok = HD97Check420(p, deadline, gate, &s);
    assert(!pending && locks <= 1 && unlocks == locks - (f == LockError));
    assert([s[@"status"] isEqual:status] && ![s isKindOfClass:NSMutableDictionary.class]);
    assert(ok == [status isEqual:@"ok"] && [s[@"matched"] boolValue] == ok);
    if (ok || [status isEqual:@"pixels"]) {
        assert(rows == 1620 && [s[@"checked"] unsignedIntValue] == 3110400 && s[@"crc"]);
    } else {
        assert(!s[@"checked"] && !s[@"crc"]);
    }
    return s;
}

static void check(void) {
    deadline = 7000000000ULL;
    HD97Gate yes = ^BOOL{ return YES; };
    CVPixelBufferRef p = NULL;
    NSDictionary *attrs = @{(__bridge NSString *)kCVPixelBufferBytesPerRowAlignmentKey:@512};
    assert(!CVPixelBufferCreate(NULL,1920,1080,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                (__bridge CFDictionaryRef)attrs,&p));
    assert(p && actualReference() == 0x848353e4u);
    expected[0] = actualReference();
    fill(p, 23, NO);
    NSDictionary *s = probe(p, Normal, yes, @"pixels");
    assert([s[@"crc"] unsignedIntValue] == SYNTHETIC_CRC);
    assert([s[@"matrix"] isEqual:@"missing"] && [s[@"primaries"] isEqual:@"missing"]);
    expected[0] = SYNTHETIC_CRC;
    CVBufferSetAttachment(p,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(p,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_SMPTE_C,
                          kCVAttachmentMode_ShouldNotPropagate);
    s = probe(p, Normal, yes, @"ok");
    assert([s[@"matrix"] isEqual:@"709"] && [s[@"primaries"] isEqual:@"other"] &&
           [s[@"transfer"] isEqual:@"missing"] && s.count == 8);
    fill(p, 255, NO);
    heat = NSProcessInfoThermalStateFair;
    CVBufferSetAttachment(p,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    s = probe(p, Normal, yes, @"ok");
    assert([s[@"crc"] unsignedIntValue] == SYNTHETIC_CRC);
    assert([s[@"transfer"] isEqual:@"709"] && [s[@"primaries"] isEqual:@"other"]);
    CVBufferSetAttachment(p,kCVImageBufferTransferFunctionKey,kCFBooleanTrue,kCVAttachmentMode_ShouldPropagate);
    assert([probe(p, Normal, yes, @"ok")[@"transfer"] isEqual:@"other"]);
    fill(p, 255, YES);
    s = probe(p, Normal, yes, @"pixels");
    assert([s[@"crc"] unsignedIntValue] != SYNTHETIC_CRC);
    fill(p, 0, NO);
    probe(NULL, Normal, yes, @"missing");
    probe((__bridge CVPixelBufferRef)@"non-image", Normal, yes, @"type");
    assert(!HD97Check420(p, deadline, yes, NULL));
    NSArray *bad = @[@"format",@"dimensions",@"planes",@"planes",@"planes",@"planes",
                     @"stride",@"stride",@"length",@"length",@"length",@"lock",@"unlock",@"deadline"];
    for (unsigned i=0; i<bad.count; ++i) {
        enum Fault f = (enum Fault)(i+1);
        probe(p, f, yes, bad[i]);
        assert(locks == (f > Count));
        if (f < UnlockError) assert(!rows);
    }
    heat = NSProcessInfoThermalStateSerious;
    probe(p, Normal, yes, @"thermal");
    assert(!locks);
    heat = NSProcessInfoThermalStateNominal;
    probe(p, Normal, nil, @"cancelled");
    probe(p, Normal, ^BOOL{ return rows < 96; }, @"cancelled");
    assert(rows == 96 && unlocks == 1);
    probe(p, Normal, ^BOOL{ return !unlocks; }, @"cancelled");
    assert(rows == 1620 && unlocks == 1);
    probe(p, Normal, ^BOOL{ if (rows) heat = NSProcessInfoThermalStateCritical; return YES; }, @"thermal");
    assert(rows > 0 && rows < 1620 && unlocks == 1);
    heat = NSProcessInfoThermalStateNominal;
    probe(p, Normal, ^BOOL{ if (rows >= 1080) nowNS = deadline; return YES; }, @"deadline");
    assert(rows == 1080 && unlocks == 1);
    probe(p, Normal, ^BOOL{ if (rows) nowNS -= 1; return YES; }, @"deadline");
    probe(p, Normal, ^BOOL{ if (rows) @throw [NSException exceptionWithName:@"stub" reason:nil userInfo:nil];
                           return YES; }, @"exception");
    assert(unlocks == 1);
    deadline++;
    probe(p, Normal, yes, @"deadline");
    assert(!locks);
    CVPixelBufferRelease(p);
}
int main(void) {
    @autoreleasepool {
        NSDictionary *summary;
        assert(!HD97Check420(NULL, 0, nil, &summary) && [summary[@"status"] isEqual:@"worker"]);
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        dispatch_async(dispatch_queue_create("HD97.test", DISPATCH_QUEUE_SERIAL), ^{
            @autoreleasepool { check(); }
            dispatch_semaphore_signal(done);
        });
        assert(!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 5000000000LL)));
    }
}
'''


class Pixels(unittest.TestCase):
    def test_local_read_only_implementation(self):
        text = SOURCE.read_text()
        for token in ("CVBufferSet", "CVBufferRemove", "IOSurface", "CVPixelBufferPool",
                      "CVPixelBufferCreate", "dispatch_", "NSLog", "fopen("):
            self.assertNotIn(token, text)
        for token in ("HDMedia82CRC1[0]", "kCVPixelBufferLock_ReadOnly",
                      "CVBufferCopyAttachment", "@finally"):
            self.assertIn(token, text)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
    def test_fixture(self):
        digest = 0
        for i in range(2):
            for y in range(1080 >> i):
                digest = zlib.crc32(bytes([(17*i+y*7) % 256])*1920, digest)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            exe = Path(tmp) / "fixture"
            sdk = subprocess.check_output(["xcrun", "--sdk", "macosx", "--show-sdk-path"], env=env,
                                          cwd=tmp, text=True, timeout=10).strip()
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-isysroot", sdk, "-fobjc-arc",
                            "-fblocks", "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
                            "-I", TOOL, "-x", "objective-c", "-", f"-DSYNTHETIC_CRC={digest}u",
                            "-framework", "Foundation", "-framework", "CoreVideo", "-framework",
                            "CoreFoundation", "-lz", "-o", exe], input=HARNESS, text=True,
                           check=True, env=env, cwd=tmp, timeout=30)
            subprocess.run([exe], check=True, env=env, cwd=tmp, timeout=10)


if __name__ == "__main__":
    unittest.main()
