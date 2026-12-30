// SPDX-License-Identifier: BSD-2-Clause-Patent
// Test-only wrappers for the two fixed synthetic movies. No runtime interposition.
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#include <assert.h>
#include <time.h>
#include <unistd.h>

enum Mode { Good, Missing, Empty, Backend, Null, Wrong, Property, PoolOnly, BadMetadata,
            Submit, Silent, Multiple, Dropped, Skipped, Async, Interrupted, Unknown,
            Second, WithImage, LateCallback, LateStart, LocalTimeout, Stop, Heat, Deadline, LateMetadata };
static enum Mode mode;
static unsigned step, stage, sent, locks, rows;
static double now;
static BOOL inDecode;
static VTDecompressionSessionRef session;
static CFTypeRef property, control;
static VTDecompressionOutputHandler delayed;

// Deterministic deadline crossings, including late replies at each blocking call.
@interface TestProcess : NSObject
@end
@implementation TestProcess
+ (instancetype)processInfo { return [TestProcess new]; }
- (double)systemUptime {
    return mode == Good || mode == Missing ? clock_gettime_nsec_np(CLOCK_MONOTONIC)/1e9 : now;
}
- (NSProcessInfoThermalState)thermalState {
    return mode == Heat && step == stage ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateNominal;
}
@end

static void enter(unsigned index) {
    // The original session is still alive. Never inspect it from inside a callback.
    assert(!inDecode && !control && session);
    if (index == 6) assert(step == 3 || step == 5);
    else assert(index == step+1);
    assert(index == 4 || index == 5 ? !!property : !property);
    step = index;
    if (step == stage) now += mode == LocalTimeout ? .051 : mode == Deadline ? 6.1 : 0;
}
static void releaseRef(CFTypeRef obj) {
    if (obj == control) control = NULL;
    if (obj == property) property = NULL;
    CFRelease(obj);
}
static OSStatus getProperty(VTSessionRef s, CFStringRef key, CFAllocatorRef a, void *out) {
    assert(!inDecode && s == session);
    if (key == kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) {
        assert(step == 0);
        enter(1); // hardware, then shared, pool, attributes, allocation, black
        if (mode == LateStart) now = 4.;
        if (mode == Backend) { *(CFTypeRef *)out = CFRetain(kCFBooleanTrue); return 0; }
        if (mode == PoolOnly) return -431;
        return VTSessionCopyProperty(s,key,a,out);
    }
    const BOOL shared = key == kVTDecompressionPropertyKey_PixelBufferPoolIsShared;
    assert(shared || key == kVTDecompressionPropertyKey_PixelBufferPool);
    enter(shared ? 2 : 3);
    if (mode == LateCallback && shared) {
        // A callback on another thread must be able to take the receipt lock and leave.
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        assert(delayed);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
            delayed(-123,0,NULL,kCMTimeInvalid,kCMTimeInvalid);
            dispatch_semaphore_signal(done);
        });
        assert(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
        delayed = nil;
    }
    if (mode == Property) return shared ? -12900 : -441;
    if (mode == Null) return 0;
    OSStatus rc = 0;
    if (mode == Wrong) *(CFTypeRef *)out = CFRetain(CFSTR("wrong"));
    else if (mode == PoolOnly && shared) *(CFTypeRef *)out = CFRetain(kCFBooleanFalse);
    else rc = VTSessionCopyProperty(s,key,a,out);
    property = *(CFTypeRef *)out;
    return rc;
}
static CFDictionaryRef poolAttrs(CVPixelBufferPoolRef pool) {
    assert(pool == property);
    enter(4);
    return mode == BadMetadata ? NULL : CVPixelBufferPoolGetPixelBufferAttributes(pool);
}
// This replay measures only the original session. Independent controls may
// start only after black and after all the session's returned objects are gone.
static CVReturn noIndependentPool(CFAllocatorRef a, CFDictionaryRef poolAttrs,
                                  CFDictionaryRef attrs, CVPixelBufferPoolRef *out) {
    assert(!a && !poolAttrs && attrs && !*out);
    assert(step == 6 && !inDecode && !property && !control);
    return kCVReturnError;
}
static CVReturn allocate(CFAllocatorRef a, CVPixelBufferPoolRef pool, CVPixelBufferRef *out) {
    assert(pool == property && !*out);
    enter(5);
    CVReturn rc = CVPixelBufferPoolCreatePixelBuffer(a,pool,out);
    assert(!rc && *out);
    control = *out;
    // Preserve the returned object even on artificial errors to exercise cleanup.
    return mode == Backend ? -6662 : rc;
}
static OSStatus testBlack(VTDecompressionSessionRef s, CVPixelBufferRef *out) {
    assert(s == session && !*out);
    enter(6);
    if (mode == Null) return 0;
    if (mode == Wrong) {
        *out = (CVPixelBufferRef)CFRetain(kCFBooleanTrue);
        control = *out;
        return 0;
    }
    OSStatus rc = VTDecompressionSessionCopyBlackPixelBuffer(s,out);
    assert(!rc && *out);
    control = *out;
    return mode == Backend || mode == PoolOnly ? -15595 : rc;
}
static OSType testFormat(CVPixelBufferRef b) {
    if (mode == BadMetadata && b == control) return kCVPixelFormatType_32BGRA;
    return CVPixelBufferGetPixelFormatType(b);
}
static IOSurfaceRef testSurface(CVPixelBufferRef b) {
    assert(b == control);
    if (mode == LateMetadata && step == stage) now += .051;
    return CVPixelBufferGetIOSurface(b);
}
static CVReturn lockBuffer(CVPixelBufferRef b, CVPixelBufferLockFlags flags) {
    assert(!control && b && !step);
    ++locks;
    return CVPixelBufferLockBaseAddress(b,flags);
}

static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef sample, VTDecodeFrameFlags flags,
                       VTDecodeInfoFlags *info, VTDecompressionOutputHandler block) {
    assert(!flags && !step && !inDecode && (!sent || s == session));
    session = s;
    ++sent;
    if (mode == Submit) return -410;
    inDecode = YES;
    OSStatus rc = VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,flags,info,
        ^(OSStatus status, VTDecodeInfoFlags f, CVImageBufferRef picture, CMTime t, CMTime d) {
            assert(!status && picture);
            if (mode == Good || (mode == Second && sent == 1)) { block(status,f,picture,t,d); return; }
            if (mode == Silent) return;
            if (mode == LateCallback) delayed = [block copy];
            if (mode == Skipped) f |= kVTDecodeInfo_SkippedLeadingFrameDropped;
            if (mode == Async) f |= kVTDecodeInfo_Asynchronous;
            if (mode == Interrupted) f |= kVTDecodeInfo_FrameInterrupted;
            if (mode == Unknown) f |= (1u<<29);
            if (mode == Backend) f |= kVTDecodeInfo_ImageBufferModifiable;
            block(mode == Empty ? 0 : -12911, f, mode == WithImage ? picture : NULL, t,d);
            if (mode == Multiple) block(0,0,NULL,t,d);
        });
    assert(!rc);
    if (mode == Dropped) *info |= kVTDecodeInfo_FrameDropped;
    inDecode = NO;
    return rc;
}

#define NSProcessInfo TestProcess
#define VTSessionCopyProperty getProperty
#define VTDecompressionSessionDecodeFrameWithOutputHandler decode
#define VTDecompressionSessionCopyBlackPixelBuffer testBlack
#define CVPixelBufferPoolCreate noIndependentPool
#define CVPixelBufferPoolGetPixelBufferAttributes poolAttrs
#define CVPixelBufferPoolCreatePixelBuffer allocate
#define CVPixelBufferGetPixelFormatType testFormat
#define CVPixelBufferGetIOSurface testSurface
#define CVPixelBufferLockBaseAddress lockBuffer
#define CFRelease releaseRef
#import "PreviewVT.m"

static void run(enum Mode test, unsigned at, unsigned expected, NSString *needle) {
    @autoreleasepool {
        mode = test; stage = at; now = 1.;
        step = sent = locks = rows = 0;
        const BOOL stopped = mode == Stop || mode == Heat || mode == Deadline;
        PreviewVTStatus status = RunPreviewVT(^BOOL { return mode != Stop || step != stage; },
            ^(unsigned index, NSString *detail, BOOL ok) {
                assert(index == rows++ && !property && !control && !delayed && session);
                assert(ok == (mode == Good) && step == expected);
                assert(locks == (ok ? 30 : mode == Second ? 1 : 0));
                assert(sent == (ok ? 30 : mode == Second ? 2 : 1));
                assert([detail containsString:ok ? @"核验 30/30" : mode == Second ? @"核验 1/30" : @"核验 0/30"]);
                BOOL attempted = expected > 1 && !stopped;
                assert([detail containsString:@"同会话分配"] == (attempted || mode == LateStart));
                if (attempted) {
                    assert([detail containsString:@"提交 1，回调 1，有图 0"]);
                    assert([detail containsString:mode == Empty ? @"回调无图" : @"回调错误 -12911"]);
                }
                if (needle) assert([detail containsString:needle]);
                if (mode == Backend) assert([detail containsString:@"报告硬解"]);
                if (mode == BadMetadata) assert([detail containsString:@"IOSurface 属性键 未知"]);
                if (mode == PoolOnly) assert([detail containsString:@"硬解未知 -431"]);
                if (mode == Missing || mode == Backend || mode == Good) puts(detail.UTF8String);
                if (!stopped) { step = sent = locks = 0; session = NULL; }
            });
        assert(status == (stopped ? PreviewVTStopped : mode == Good ? PreviewVTOK : PreviewVTFailed));
        assert(rows == (stopped ? 1 : 2));
        printf("scenario %u stage %u OK\n",mode,at);
    }
}

int main(void) {
    alarm(25);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        run(Good,0,1,nil);
        run(Missing,0,6,@"黑帧 720p 420v");
        run(Empty,0,6,@"输出池 720p 420v");
        run(Backend,0,6,@"输出池 失败 -6662，黑帧 失败 -15595");
        run(Null,0,6,@"共池 未知，输出池 未提供，黑帧 返回 0 但为空");
        run(Wrong,0,6,@"共池 未知，输出池 类型异常，黑帧 类型异常");
        run(Property,0,6,@"共池 未知 -12900，输出池 查询失败 -441，黑帧 720p 420v");
        run(PoolOnly,0,6,@"共池 否，输出池 720p 420v");
        run(BadMetadata,0,6,@"输出池 尺寸或格式不符，黑帧 尺寸或格式不符");
        for (unsigned i=Submit; i<=WithImage; ++i) run(i,0,1,nil);
        run(LateCallback,0,6,@"输出池 720p 420v");
        run(LateStart,0,1,@"余量不足");
        run(LateMetadata,5,5,@"输出池 分配超时，黑帧 未测");
        run(LateMetadata,6,6,@"黑帧 超时");
        for (unsigned i=1; i<=6; ++i) {
            if (i>1) run(LocalTimeout,i,i,@"超时");
            run(Stop,i,i,@"已停止");
            run(Heat,i,i,@"已停止");
            run(Deadline,i,i,@"已停止");
        }
        exit(0);
    });
    dispatch_main();
}
