# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic VT callback tests. No decoder session, display or media files."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
HARNESS = r'''
#import "HD97.h"
#import <VideoToolbox/VideoToolbox.h>
#import <dispatch/dispatch.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "case %d failed at line %d: %s\n", trial, __LINE__, #x); exit(2); } } while (0)

enum Test {
    Good, Software, Unknown, WrongType, NoProperty, Modifiable,
    NullInput, CancelFirst, Hot, NoTime, BadBudget, NoSession, SessionError,
    CancelCreated, FailedSubmit, Silence, DelayedOnly, Duplicate, ExtraLate, NoImage,
    DecoderError, Dropped, Skip, Async, Interrupted, UnknownFlags, BadPTS, NoDuration,
    Rounded, Epoch, CancelDecoded, HotDecoded, TimeoutDecoded, Backwards, TimeoutQuery,
    PixelMismatch, CancelPixels, FormatError, WrapError, IdentityError, TimeoutWrap,
    ThrowDecode, ThrowPixels, ThrowWrap
};
static enum Test trial;
static unsigned created, invalidated, submitted, queried, checked, packed, released, produced;
static BOOL active;
static NSProcessInfoThermalState heat;
static uint64_t now;
static CMSampleBufferRef input;
static CVPixelBufferRef picture;
static VTDecompressionOutputHandler saved;
static const uint64_t end = 1000000;
static uint64_t fakeNow(void) { return now; }
@interface TestHeat : NSObject
+ (instancetype)processInfo;
- (NSProcessInfoThermalState)thermalState;
@end
@implementation TestHeat
+ (instancetype)processInfo { return [TestHeat new]; }
- (NSProcessInfoThermalState)thermalState { return heat; }
@end

static void releasePlanes(void *ctx, const void *p, size_t n, size_t count, const void *planes[]) {
    CHECK(!ctx && p && n == 3110400 && count == 2 && planes);
    ++released;
    free((void *)p);
}

static CVPixelBufferRef newPicture(void) {
    uint8_t *memory = calloc(1, 3110400);
    CHECK(memory);
    void *planes[] = {memory, memory + 1920*1080};
    size_t w[] = {1920,960}, h[] = {1080,540}, stride[] = {1920,1920};
    CVPixelBufferRef image = NULL;
    CHECK(!CVPixelBufferCreateWithPlanarBytes(NULL,1920,1080,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
            memory,3110400,2,planes,w,h,stride,releasePlanes,NULL,NULL,&image) && image);
    ++produced;
    return image;
}

static OSStatus create(CFAllocatorRef a, CMVideoFormatDescriptionRef f, CFDictionaryRef spec,
                       CFDictionaryRef attrs, const VTDecompressionOutputCallbackRecord *cb,
                       VTDecompressionSessionRef *s) {
    CHECK(!a && !spec && !cb && f == CMSampleBufferGetFormatDescription(input));
    CHECK(active && now < end && !created++ && CFDictionaryGetCount(attrs) == 1);
    CFNumberRef v = CFDictionaryGetValue(attrs, kCVPixelBufferPixelFormatTypeKey);
    int format = 0;
    CHECK(v && CFNumberGetValue(v,kCFNumberIntType,&format) && format == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    if (trial == NoSession) return 0;
    *s = (VTDecompressionSessionRef)CFDataCreate(NULL,NULL,0);
    if (trial == CancelCreated) active = NO;
    return trial == SessionError ? -18 : 0;
}

static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef idr, VTDecodeFrameFlags flags,
                       VTDecodeInfoFlags *out, VTDecompressionOutputHandler handler) {
    CHECK(s && idr == input && !flags && out && handler && !submitted++ && active && now < end);
    saved = [handler copy];
    if (trial == FailedSubmit) return -19;
    if (trial == Silence || trial == DelayedOnly) return 0;
    VTDecodeInfoFlags bits = 0;
    if (trial == Modifiable) bits = kVTDecodeInfo_ImageBufferModifiable;
    if (trial == Dropped) *out = kVTDecodeInfo_FrameDropped;
    if (trial == Skip) bits = kVTDecodeInfo_SkippedLeadingFrameDropped;
    if (trial == Async) *out = kVTDecodeInfo_Asynchronous;
    if (trial == Interrupted) bits = kVTDecodeInfo_FrameInterrupted;
    if (trial == UnknownFlags) bits = 0x80000000u;
    CMTime pts = CMTimeMake(trial == BadPTS, 30000);
    CMTime duration = CMTimeMake(1000, 30000);
    if (trial == NoDuration) duration = kCMTimeInvalid;
    if (trial == Rounded) duration.flags |= kCMTimeFlags_HasBeenRounded;
    if (trial == Epoch) pts.epoch = 1;
    if (trial != NoImage && trial != DecoderError) picture = newPicture();
    handler(trial == DecoderError ? -12911 : 0, bits, picture, pts, duration);
    if (trial == Duplicate) handler(0,0,picture,pts,duration);
    if (picture) CFRelease(picture); // The handler has to retain the sole surviving reference.
    if (trial == CancelDecoded) active = NO;
    if (trial == HotDecoded) heat = NSProcessInfoThermalStateCritical;
    if (trial == TimeoutDecoded) now = end;
    if (trial == Backwards) --now;
    if (trial == ThrowDecode) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    return 0;
}

static OSStatus property(VTSessionRef s, CFStringRef key, CFAllocatorRef a, CFTypeRef *v) {
    CHECK(s && !a && CFEqual(key,CFSTR("hw")) && !queried++ && submitted && active && now < end);
    CHECK(heat == NSProcessInfoThermalStateFair);
    if (trial == TimeoutQuery) now = end;
    if (trial == NoProperty) return 0;
    *v = CFRetain(trial == WrongType ? (CFTypeRef)CFSTR("yes") :
                  trial == Software ? kCFBooleanFalse : kCFBooleanTrue);
    return trial == Unknown ? -21 : 0;
}

static void invalidate(VTDecompressionSessionRef s) {
    CHECK(s && !invalidated++ && created);
    if (trial == ExtraLate || trial == DelayedOnly)
        saved(0,0,NULL,kCMTimeZero,CMTimeMake(1,30));
}

// Exercise the actual verifier on a deliberately wrong synthetic picture.
// It must reject the pixels before any raw sample is packaged.
#define HD97NowNS fakeNow
#define NSProcessInfo TestHeat
#define HD97Check420 realPixelCheck
#import "HD97Pixel.m"
#undef HD97Check420
BOOL HD97Check420(CVPixelBufferRef p, uint64_t deadline, HD97Gate gate, NSDictionary **facts) {
    CHECK(p && p == picture && !released && invalidated && deadline == end && now < end && gate() && !checked++);
    if (trial == ThrowPixels) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    if (trial == CancelPixels) active = NO;
    if (trial == PixelMismatch) return realPixelCheck(p, deadline, gate, facts);
    *facts = @{@"status":@"ok", @"matched":@YES, @"checked":@3110400,
               @"format":@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange), @"crc":@(0x848353e4u),
               @"matrix":@"709", @"transfer":@"missing", @"primaries":@"other"};
    return YES;
}
static OSStatus describe(CFAllocatorRef a, CVImageBufferRef image, CMVideoFormatDescriptionRef *f) {
    CHECK(image == picture && checked && active && now < end);
    return trial == FormatError ? -22 : CMVideoFormatDescriptionCreateForImageBuffer(a,image,f);
}
static OSStatus wrap(CFAllocatorRef a, CVImageBufferRef image, CMVideoFormatDescriptionRef f,
                     const CMSampleTimingInfo *t, CMSampleBufferRef *out) {
    CHECK(image == picture && checked && active && now < end && !packed++);
    CHECK(!t->presentationTimeStamp.value && t->presentationTimeStamp.timescale == 30000 &&
          CMTIME_IS_INVALID(t->decodeTimeStamp) && t->duration.value == 1000 && t->duration.timescale == 30000);
    CVPixelBufferRef other = trial == IdentityError ? newPicture() : NULL;
    OSStatus rc = CMSampleBufferCreateReadyWithImageBuffer(a,other ? other : image,f,t,out);
    if (other) CFRelease(other);
    CHECK(!rc && *out);
    if (trial == TimeoutWrap) now = end;
    if (trial == ThrowWrap) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    return trial == WrapError ? -23 : rc;
}

#define VTDecompressionSessionCreate create
#define VTDecompressionSessionDecodeFrameWithOutputHandler decode
#define VTSessionCopyProperty property
#define VTDecompressionSessionInvalidate invalidate
#define kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder CFSTR("hw")
#define CMVideoFormatDescriptionCreateForImageBuffer describe
#define CMSampleBufferCreateReadyWithImageBuffer wrap
#import "HD97VT.m"

static CMSampleBufferRef makeSample(void) {
    static uint8_t data[12095] = {0,0,0x2f,0x3b,0x28,1};
    size_t length = sizeof data;
    CMBlockBufferRef b = NULL;
    CMFormatDescriptionRef f = NULL;
    CMSampleBufferRef s = NULL;
    CMSampleTimingInfo t = {CMTimeMake(1000,30000),kCMTimeZero,kCMTimeZero};
    CHECK(!CMVideoFormatDescriptionCreate(NULL,kCMVideoCodecType_HEVC,1920,1080,NULL,&f));
    CHECK(!CMBlockBufferCreateWithMemoryBlock(NULL,data,length,kCFAllocatorNull,NULL,0,length,0,&b));
    CHECK(!CMSampleBufferCreateReady(NULL,b,f,1,1,&t,1,&length,&s));
    CFRelease(b);
    CFRelease(f);
    return s;
}

static void run(enum Test which, NSString *expect) {
    trial = which;
    created = invalidated = submitted = queried = checked = packed = released = produced = 0;
    now = trial == NoTime ? end : 100;
    picture = NULL;
    active = trial != CancelFirst;
    heat = trial == Hot ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateFair;
    NSDictionary *facts = nil;
    CMSampleBufferRef result = HD97CopyVTImage(trial == NullInput ? NULL : input,
         trial == BadBudget ? UINT64_MAX : end, ^BOOL{ return active; }, &facts);
    CHECK(facts && ![facts isKindOfClass:NSMutableDictionary.class]);
    CHECK([facts[@"status"] isEqual:expect] && !!result == [expect isEqual:@"ok"]);
    CHECK(CMSampleBufferIsValid(input) && !CMSampleBufferGetSampleAttachmentsArray(input,false));
    CHECK(created == invalidated + (trial == NoSession));
    CHECK((!submitted) == (!facts[@"submit"]) || trial == ThrowDecode);
    CHECK(queried == !!facts[@"hardware_status"]);
    if (result) {
        CHECK(checked && packed && [facts[@"matched"] boolValue] && facts[@"timing"] &&
              CFGetTypeID((__bridge CFTypeRef)facts[@"timing"]) == CFBooleanGetTypeID() && [facts[@"timing"] boolValue]);
        CHECK([facts[@"callbacks"] intValue] == 1 && [facts[@"images"] intValue] == 1);
        CHECK([facts[@"checked"] intValue] == 3110400 && [facts[@"crc"] unsignedIntValue] == 0x848353e4u);
        CHECK([facts[@"transfer"] isEqual:@"missing"] && [facts[@"pixel_status"] isEqual:@"ok"]);
        CHECK(CMSampleBufferGetImageBuffer(result) == picture && !released);
        CFRelease(result);
    }
    if (trial == ThrowDecode) CHECK(!facts[@"submit"] && [facts[@"images"] intValue] == 1);
    if (trial == FailedSubmit) CHECK([facts[@"submit"] intValue] == -19 && !facts[@"callback"]);
    if (trial == Dropped) CHECK([facts[@"submit_flags"] intValue] == kVTDecodeInfo_FrameDropped);
    if (trial == Interrupted) CHECK([facts[@"callback_flags"] intValue] == kVTDecodeInfo_FrameInterrupted);
    if (trial == DecoderError) CHECK([facts[@"callback"] intValue] == -12911 && ![facts[@"images"] intValue]);
    if (trial == Duplicate) CHECK([facts[@"callbacks"] intValue] == 2 && [facts[@"images"] intValue] == 2);
    if (trial == DelayedOnly || trial == ExtraLate) CHECK([facts[@"late"] intValue] == 1);
    if ([expect isEqual:@"timing"]) CHECK(checked && !packed && facts[@"timing"] &&
              CFGetTypeID((__bridge CFTypeRef)facts[@"timing"]) == CFBooleanGetTypeID() && ![facts[@"timing"] boolValue]);
    if (trial == PixelMismatch) {
        CHECK(![facts[@"matched"] boolValue] && !packed && [facts[@"pixel_status"] isEqual:@"pixels"]);
        CHECK([facts[@"checked"] intValue] == 3110400 && [facts[@"crc"] unsignedIntValue] != 0x848353e4u);
    }
    if (trial == Unknown) CHECK([facts[@"hardware_status"] intValue] == -21 && ![facts[@"error"] intValue]);
    NSString *hw = !queried || trial == WrongType || trial == Unknown || trial == NoProperty ? @"unknown" :
                   trial == Software ? @"software" : @"hardware";
    CHECK([facts[@"hardware"] isEqual:hw]);
    NSDictionary *snapshot = [NSDictionary dictionaryWithDictionary:facts];
    if (saved) { saved(-31,0,NULL,kCMTimeInvalid,kCMTimeInvalid); saved = nil; }
    CHECK([snapshot isEqual:facts] && produced == released);
}

int main(void) { @autoreleasepool {
    input = makeSample();
    NSDictionary *facts = nil;
    CHECK(!HD97CopyVTImage(input,end,^BOOL{ return YES; },&facts) && [facts[@"status"] isEqual:@"thread"]);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT,0), ^{
        NSArray *expected = @[@"ok",@"ok",@"ok",@"ok",@"ok",@"ok",
            @"input",@"cancelled",@"thermal",@"deadline",@"clock",@"session",@"session",
            @"cancelled",@"submit",@"no_callback",@"late",@"duplicate",@"late",@"no_image",
            @"callback",@"dropped",@"dropped",@"async",@"interrupted",@"flags",@"timing",@"timing",
            @"timing",@"timing",@"cancelled",@"thermal",@"deadline",@"clock",@"deadline",
            @"pixels",@"cancelled",@"format",@"wrap",@"identity",@"deadline",
            @"exception",@"exception",@"exception"];
        CHECK(expected.count == ThrowWrap + 1);
        for (unsigned i = 0; i < expected.count; ++i) @autoreleasepool { run(i,expected[i]); }
        dispatch_semaphore_signal(done);
    });
    CHECK(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,5*NSEC_PER_SEC)));
    CFRelease(input);
    printf("main-thread rejection and %d worker cases passed\n", ThrowWrap + 1);
    return 0;
}}
'''


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS SDK")
class DeliveryVT97(unittest.TestCase):
    def test_callback_lifetime_and_single_picture(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "vt97"
            # Only the synthetic functions above implement the VT interface.
            # Exercise real CoreMedia sample ownership and real rejection of bad pixel data.
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
                            "-fblocks", "-Wall", "-Wextra", "-Werror", "-O2", "-I", TOOL,
                            "-x", "objective-c", "-", "-framework", "Foundation", "-framework", "CoreMedia",
                            "-framework", "CoreFoundation", "-framework", "CoreVideo", "-lz", "-o", binary],
                           env=env, input=HARNESS, text=True, check=True, timeout=60)
            subprocess.run([binary], env=env, check=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
