# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the standalone pool flag and compare original receipts with two default builds."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

# Only SDK types and constants. All media calls below are compile-time doubles.
# The actual VT worker, its callback and the page's text formatter run unchanged.
HARNESS = r'''
#import "HD97.h"
#import <VideoToolbox/VideoToolbox.h>
#include <pthread.h>

enum Trial {
    Good, SessionFail, SubmitFail, ErrorImage, NoReply, NoImage, OtherCode, Duplicate,
    BadPTS, BadDuration, Async, Dropped, Flag, Software, WrongHW, UnknownHW, FailedHW,
    CancelEntry, HotSubmit, TimeoutSubmit, CancelHW, HotHW, TimeoutHW, ClockHW, LateHW,
    // From here down the additional query is expected, only when enabled.
    SharedYes, SharedNo, SharedEmpty, SharedNumber, SharedError, SharedThrow,
    CancelShared, HotShared, TimeoutShared, ClockShared, LateShared, LateClose, ThrowClose, Count
};
static enum Trial trial;
#define VERIFY(e) do { if (!(e)) { fprintf(stderr,"case %d line %d: %s\n",trial,__LINE__,#e); exit(2); } } while (0)

static const uint64_t limit = 1000000;
static uint64_t now;
static BOOL active;
static NSProcessInfoThermalState heat;
static VTDecompressionOutputHandler saved;
static unsigned created, submitted, hardware, observed, closed, disposed, checked, wrapped;
static unsigned outstanding, retained, formats;
static CFTypeRef owned[2];
// Opaque tokens. No API is allowed to dereference them.
static unsigned tokens[6];
#define INPUT ((CMSampleBufferRef)&tokens[0])
#define SESSION ((VTDecompressionSessionRef)&tokens[1])
#define PICTURE ((CVImageBufferRef)&tokens[2])
#define FORMAT ((CMVideoFormatDescriptionRef)&tokens[3])
#define OUTPUT ((CMSampleBufferRef)&tokens[4])
#define DESC ((CMVideoFormatDescriptionRef)&tokens[5])
static const CMTime zero = {0,30000,kCMTimeFlags_Valid,0};
static const CMTime duration = {1000,30000,kCMTimeFlags_Valid,0};

@interface Temperature120 : NSObject
+ (instancetype)processInfo;
- (NSProcessInfoThermalState)thermalState;
@end
@implementation Temperature120
+ (instancetype)processInfo { return [Temperature120 new]; }
- (NSProcessInfoThermalState)thermalState { return heat; }
@end

static void stopDuring(enum Trial cancel) {
    if (trial == cancel) active = NO;
    if (trial == cancel+1) heat = NSProcessInfoThermalStateSerious;
    if (trial == cancel+2) now = limit;
    if (trial == cancel+3) --now;
}

static OSStatus create(CFAllocatorRef a, CMVideoFormatDescriptionRef desc, CFDictionaryRef spec,
                       CFDictionaryRef attrs, const VTDecompressionOutputCallbackRecord *cb,
                       VTDecompressionSessionRef *s) {
    VERIFY(!a && desc==DESC && !spec && !cb && !created++ && active && now<limit);
    VERIFY(CFDictionaryGetCount(attrs)==1);
    CFNumberRef pixel = CFDictionaryGetValue(attrs,CFSTR("pixel"));
    int v = 0;
    VERIFY(pixel && CFNumberGetValue(pixel,kCFNumberIntType,&v) && v==kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    *s = SESSION;
    return trial == SessionFail ? -17 : 0;
}

static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef idr, VTDecodeFrameFlags flags,
                       VTDecodeInfoFlags *info, VTDecompressionOutputHandler cb) {
    VERIFY(s==SESSION && idr==INPUT && !flags && info && cb && created && !submitted++ && !closed);
    saved = [cb copy];
    if (trial == NoReply) return 0;
    if (trial == Async) *info = kVTDecodeInfo_Asynchronous;
    VTDecodeInfoFlags bits = trial==Dropped ? kVTDecodeInfo_FrameDropped :
                             trial==Flag ? kVTDecodeInfo_ImageBufferModifiable : 0;
    OSStatus rc = trial==Good || trial==NoImage ? 0 : trial==OtherCode ? -12910 : -12911;
    cb(rc,bits,trial==Good || trial==ErrorImage ? PICTURE : NULL,
       trial==BadPTS ? duration : zero,trial==BadDuration ? zero : duration);
    if (trial == Duplicate) cb(rc,0,NULL,zero,duration);
    if (trial == HotSubmit) heat = NSProcessInfoThermalStateCritical;
    if (trial == TimeoutSubmit) now = limit;
    return trial == SubmitFail ? -18 : 0;
}

static OSStatus query120(VTSessionRef s, CFStringRef key, CFAllocatorRef a, CFTypeRef *out) {
    VERIFY(s==SESSION && !a && out && !*out && submitted && !closed && active && now<limit);
    VERIFY(heat == NSProcessInfoThermalStateFair && outstanding<2);
    BOOL hw = CFEqual(key,CFSTR("hw"));
    if (hw) {
        VERIFY(!hardware++ && !observed);
        if (trial == UnknownHW) return 0;
        stopDuring(CancelHW);
        if (trial == LateHW) saved(0,0,NULL,zero,duration);
    } else {
        VERIFY(CFEqual(key,CFSTR("shared")) && hardware==1 && !observed++ && trial>=SharedYes);
        if (trial == SharedEmpty) return 0;
        stopDuring(CancelShared);
        if (trial == LateShared) saved(0,0,NULL,zero,duration);
    }
    BOOL number = hw ? trial==WrongHW : trial==SharedNumber;
    CFTypeRef value = number ? (__bridge CFTypeRef)@1 :
        (hw ? trial==Software : trial==SharedNo) ? kCFBooleanFalse : kCFBooleanTrue;
    owned[outstanding++] = *out = CFRetain(value);
    if (!hw && trial==SharedThrow) @throw [NSException exceptionWithName:@"query" reason:nil userInfo:nil];
    return (hw ? trial==FailedHW : trial==SharedError) ? -12900 : 0;
}

static void closeSession(VTDecompressionSessionRef s) {
    VERIFY(s==SESSION && created && !closed++ && !outstanding);
    // Deliver exactly one late callback in all variants, during the read if available.
    if (trial==LateClose || (trial==LateShared && !observed)) saved(0,0,NULL,zero,duration);
    if (trial==ThrowClose) @throw [NSException exceptionWithName:@"close" reason:nil userInfo:nil];
}

static CFTypeRef keep(CFTypeRef p) {
    VERIFY(p==PICTURE && !retained++);
    return p;
}
static void drop(CFTypeRef p) {
    if (p==SESSION) { VERIFY(closed && !disposed++); return; }
    if (p==PICTURE) { VERIFY(retained==1); --retained; return; }
    if (p==FORMAT) { VERIFY(formats==1); --formats; return; }
    VERIFY(p && outstanding && owned[--outstanding]==p);
    CFRelease(p);
}

BOOL HD97Check420(CVPixelBufferRef image,uint64_t end,HD97Gate gate,NSDictionary **facts) {
    VERIFY(image==PICTURE && end==limit && gate() && trial==Good && !checked++ && closed);
    *facts = @{@"matched":@YES, @"status":@"ok"};
    return YES;
}
static OSStatus describe(CFAllocatorRef a, CVImageBufferRef image, CMVideoFormatDescriptionRef *desc) {
    VERIFY(!a && image==PICTURE && checked && !formats++);
    *desc=FORMAT;
    return 0;
}
static OSStatus wrap(CFAllocatorRef a,CVImageBufferRef image,CMVideoFormatDescriptionRef desc,
                     const CMSampleTimingInfo *time,CMSampleBufferRef *out) {
    VERIFY(!a && image==PICTURE && desc==FORMAT && time->duration.value==1000 && !wrapped++);
    *out=OUTPUT;
    return 0;
}

#define HD97NowNS() now120()
static uint64_t now120(void) { return now; }
#define NSProcessInfo Temperature120
#define CMSampleBufferIsValid(s) ((s)==INPUT || (s)==OUTPUT)
#define CMSampleBufferDataIsReady(s) CMSampleBufferIsValid(s)
#define CMSampleBufferGetNumSamples(s) 1
#define CMSampleBufferGetDataBuffer(s) ((s)==INPUT)
#define CMSampleBufferGetTotalSampleSize(s) 12095
#define CMSampleBufferGetImageBuffer(s) ((s)==INPUT ? NULL : PICTURE)
#define CMSampleBufferGetPresentationTimeStamp(s) zero
#define CMSampleBufferGetDecodeTimeStamp(s) ((s)==INPUT ? zero : (CMTime){0})
#define CMSampleBufferGetDuration(s) duration120()
static CMTime duration120(void) { return duration; }
#define CMSampleBufferGetFormatDescription(s) DESC
#define CMFormatDescriptionGetMediaType(f) kCMMediaType_Video
#define CMFormatDescriptionGetMediaSubType(f) kCMVideoCodecType_HEVC
#define CMVideoFormatDescriptionGetDimensions(f) ((CMVideoDimensions){1920,1080})
#define kCMTimeInvalid ((CMTime){0})
#define kCVPixelBufferPixelFormatTypeKey CFSTR("pixel")
#define kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder CFSTR("hw")
#define kVTDecompressionPropertyKey_PixelBufferPoolIsShared CFSTR("shared")
#define VTDecompressionSessionCreate create
#define VTDecompressionSessionDecodeFrameWithOutputHandler decode
#define VTSessionCopyProperty query120
#define VTDecompressionSessionInvalidate closeSession
#define CMVideoFormatDescriptionCreateForImageBuffer describe
#define CMSampleBufferCreateReadyWithImageBuffer wrap
#define CFRetain keep
#define CFRelease drop
#import "HD97VT.m"
#undef CFRetain
#undef CFRelease
#undef NSProcessInfo

// PAGE_FORMATTERS

static NSString *originalStatus(void) {
    switch (trial) {
        case Good: return @"ok";
        case SessionFail: return @"session";
        case SubmitFail: return @"submit";
        case NoReply: return @"no_callback";
        case NoImage: return @"no_image";
        case CancelEntry: return @"cancelled";
        case HotSubmit: return @"thermal";
        case TimeoutSubmit: return @"deadline";
        case ThrowClose: return @"exception";
        default: return @"callback";
    }
}

static void replay(void) {
    now=100;
    active=trial!=CancelEntry;
    heat=NSProcessInfoThermalStateFair;
    created=submitted=hardware=observed=closed=disposed=checked=wrapped=0;
    NSDictionary *facts=nil;
    CMSampleBufferRef result=HD97CopyVTImage(INPUT,limit,^BOOL{ return active; },&facts);
    VERIFY(facts && ![facts isKindOfClass:NSMutableDictionary.class]);
    VERIFY(created==(trial!=CancelEntry) && submitted==(created && trial!=SessionFail));
    VERIFY(hardware==(submitted && trial!=HotSubmit && trial!=TimeoutSubmit));
    VERIFY(closed==created && disposed==created && !outstanding && !retained && !formats);
    VERIFY(checked==(trial==Good) && wrapped==checked && result==(trial==Good ? OUTPUT : NULL));
    VERIFY([facts[@"status"] isEqual:originalStatus()]);
    if (submitted) {
        VERIFY([facts[@"submit"] isEqual:@(trial==SubmitFail ? -18 : 0)]);
        VERIFY([facts[@"callbacks"] isEqual:@(trial==Duplicate ? 2 : trial!=NoReply)]);
        VERIFY([facts[@"images"] isEqual:@(trial==Good || trial==ErrorImage)]);
        int callback = trial==Good || trial==NoImage ? 0 : trial==OtherCode ? -12910 : -12911;
        if (trial==NoReply) VERIFY(!facts[@"callback"]);
        else VERIFY([facts[@"callback"] isEqual:@(callback)]);
        int error = trial==SubmitFail ? -18 : trial==NoReply ? 0 : callback;
        VERIFY([facts[@"error"] isEqual:@(error)]);
    }
    if (hardware) {
        NSString *hw = trial==Software ? @"software" :
            trial==WrongHW || trial==UnknownHW || trial==FailedHW ? @"unknown" : @"hardware";
        VERIFY([facts[@"hardware"] isEqual:hw]);
        VERIFY([facts[@"hardware_status"] isEqual:@(trial==FailedHW ? -12900 : 0)]);
    }
    BOOL enabled=NO;
#if defined(CHECK27_DELIVERY_SHARED120)
    enabled=YES;
#endif
    VERIFY(observed==(enabled && trial>=SharedYes));
    BOOL report=observed && trial<=SharedError;
    BOOL boolean=observed && (trial==SharedYes || trial==SharedNo);
    NSNumber *code=facts[@"shared_status"], *shared=facts[@"shared"];
    VERIFY(!!code==report && !!shared==boolean);
    if (code) VERIFY(CFGetTypeID((__bridge CFTypeRef)code)==CFNumberGetTypeID() &&
                     code.intValue==(trial==SharedError ? -12900 : 0));
    if (shared) VERIFY(CFGetTypeID((__bridge CFTypeRef)shared)==CFBooleanGetTypeID() &&
                       shared.boolValue==(trial==SharedYes));
    if (observed) VERIFY(!facts[@"matched"] && !facts[@"pixel_status"]);
    if (trial==LateHW || trial==LateShared || trial==LateClose) VERIFY([facts[@"late"] isEqual:@1]);
    NSString *line=D97VTLine(facts);
    BOOL show=enabled && [facts[@"status"] isEqual:@"callback"] && [facts[@"callback"] intValue]==-12911;
    VERIFY([line containsString:@"解码器与应用共用池"]==show);
    if (show) {
        NSString *answer=boolean ? (trial==SharedYes ? @"是" : @"否") : @"未知";
        NSString *expected=[NSString stringWithFormat:@"共用池 %@（查询 %@）",answer,code ?: @"—"];
        VERIFY([line containsString:expected]);
    }
    if (saved) {
        NSDictionary *snapshot=[NSDictionary dictionaryWithDictionary:facts];
        saved(-12911,0,NULL,zero,duration);
        VERIFY([facts isEqual:snapshot] && !outstanding && !retained);
    }
    // Compare every old field, including JSON primitive types, across compiled variants.
    NSMutableDictionary *old=[facts mutableCopy];
    [old removeObjectForKey:@"shared_status"];
    [old removeObjectForKey:@"shared"];
    NSData *data=[NSJSONSerialization dataWithJSONObject:old options:NSJSONWritingSortedKeys error:nil];
    VERIFY(data.length && fwrite(data.bytes,1,data.length,stdout)==data.length);
    putchar('\n');
    saved=nil;
}

static void *worker(void *arg) {
    (void)arg;
    for (trial=0; trial<Count; ++trial) @autoreleasepool { replay(); }
    return NULL;
}
int main(void) {
    pthread_t thread;
    VERIFY(!pthread_create(&thread,NULL,worker,NULL));
    VERIFY(!pthread_join(thread,NULL));
    return 0;
}
'''


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS SDK")
class DeliveryPool120(unittest.TestCase):
    def test_optional_query_and_default_receipts(self):
        page = (APP / "Check27Delivery.m").read_text()
        labels = page[page.index("static NSString *D97StepName"):page.index("static NSString *D97InputLine")]
        vt = page[page.index("static NSString *D97VTLine"):page.index("static NSString *D97SinceTap")]
        source = HARNESS.replace("// PAGE_FORMATTERS", labels + vt)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test120"
            env = dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=str(Path(tmp) / "cache"))
            env.pop("SDKROOT", None)
            outputs = []
            for flags in ([], ["-DCHECK27_VIDEO_HUB=1"], ["-DCHECK27_DELIVERY_SHARED120=1"]):
                cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
                       "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-O1", *flags,
                       "-I", APP, "-x", "objective-c", "-", "-framework", "Foundation",
                       "-framework", "CoreFoundation", "-o", exe]
                subprocess.run(cmd, input=source, text=True, cwd=tmp, check=True, env=env, timeout=45)
                outputs.append(subprocess.check_output([exe], cwd=tmp, env=env, timeout=10))
            self.assertEqual(len(outputs[0].splitlines()), 38)
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], outputs[2])


if __name__ == "__main__":
    unittest.main()
