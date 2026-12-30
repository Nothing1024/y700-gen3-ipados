# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run Check27Present against a virtual display, queue, clock and GPU. No screen or device."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
MODEL = r"""
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <assert.h>
#undef assert
#define assert(...) do { if (!(__VA_ARGS__)) { fprintf(stderr,"assertion %d %s\n",__LINE__,#__VA_ARGS__); exit(2); } } while (0)
#include <stdatomic.h>
#define CGRectContainsRect NSContainsRect
#define CGRectEqualToRect NSEqualRects
#define CGRectGetMidX NSMidX
#define CGRectGetMidY NSMidY
#define NSProcessInfoThermalStateDidChangeNotification @"heat"
#define UIApplicationWillResignActiveNotification @"resign"
#define UIApplicationDidEnterBackgroundNotification @"background"
#define UIApplicationDidReceiveMemoryWarningNotification @"memory"
#define UISceneWillDeactivateNotification @"deactivate"
#define UISceneDidEnterBackgroundNotification @"sleep"
#define UISceneDidDisconnectNotification @"disconnect"
#define UIWindowDidResignKeyNotification @"lost"
#define UIWindowDidBecomeHiddenNotification @"hide"
enum { UISceneActivationStateForegroundActive, MTLPixelFormatBGRA8Unorm, MTLStorageModeShared,
       MTLCommandBufferStatusCompleted };
enum { Good, NoDevice, NoQueue, NoSource, NoLink, NoDrawable, BadTexture, NoBlit, Hold, Auto, Cross };
static int mode;
static _Atomic double clockNow;
static double CACurrentMediaTime(void) { return clockNow; }
static dispatch_block_t task, timer;
static dispatch_queue_t queue;
static dispatch_semaphore_t gated, releaseGate;
static NSMutableArray *inbox;
static dispatch_time_t limit(void) { return dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC); }
static void pump(void) {
    while (inbox.count) {
        dispatch_block_t reply = inbox.firstObject;
        [inbox removeObjectAtIndex:0];
        reply();
    }
}
static void perform(dispatch_block_t during) {
    assert(task && NSThread.isMainThread);
    dispatch_group_t group = dispatch_group_create();
    dispatch_block_t work = task;
    task = nil;
    dispatch_group_async(group, queue, work);
    if (during) {
        assert(!dispatch_semaphore_wait(gated, limit()));
        during();
        dispatch_semaphore_signal(releaseGate);
    }
    assert(!dispatch_group_wait(group, limit()));
    pump();
}
static void post(dispatch_queue_t q, dispatch_block_t block) {
    if (q == dispatch_get_main_queue()) [inbox addObject:[block copy]];
    else { assert(!task && NSThread.isMainThread); queue=q; task=[block copy]; }
}
#define dispatch_async(q, ...) post(q, __VA_ARGS__)
#define dispatch_after(t,q,...) (timer=[__VA_ARGS__ copy])

@protocol MTLDrawable, MTLCommandBuffer;
typedef void (^MTLDrawablePresentedHandler)(id<MTLDrawable>);
typedef void (^MTLCommandBufferHandler)(id<MTLCommandBuffer>);
typedef struct { NSUInteger x, y, z; } XYZ;
#define MTLOriginMake(a,b,c) ((XYZ){a,b,c})
#define MTLSizeMake(a,b,c) ((XYZ){a,b,c})
#define MTLRegionMake2D CGRectMake
@protocol MTLTexture
@property BOOL framebufferOnly;
@property NSUInteger width, height, pixelFormat;
- (void)replaceRegion:(CGRect)r mipmapLevel:(NSUInteger)m withBytes:(const void *)p bytesPerRow:(NSUInteger)row;
@end
@protocol MTLDrawable
@property double presentedTime;
- (void)addPresentedHandler:(MTLDrawablePresentedHandler)h;
@end
@protocol CAMetalDrawable <MTLDrawable>
@property(strong) id<MTLTexture> texture;
@end
@protocol MTLBlitCommandEncoder
- (void)copyFromTexture:(id<MTLTexture>)src sourceSlice:(int)s sourceLevel:(int)l sourceOrigin:(XYZ)o
             sourceSize:(XYZ)n toTexture:(id<MTLTexture>)dst destinationSlice:(int)d
       destinationLevel:(int)dl destinationOrigin:(XYZ)p;
- (void)endEncoding;
@end
@protocol MTLCommandBuffer
@property int status;
@property(strong) NSError *error;
- (id<MTLBlitCommandEncoder>)blitCommandEncoder;
- (void)addCompletedHandler:(MTLCommandBufferHandler)h;
- (void)presentDrawable:(id<MTLDrawable>)d;
- (void)commit;
@end
@protocol MTLCommandQueue
- (id<MTLCommandBuffer>)commandBuffer;
@end
@protocol MTLDevice
- (id<MTLCommandQueue>)newCommandQueueWithMaxCommandBufferCount:(NSUInteger)n;
- (id<MTLTexture>)newTextureWithDescriptor:(id)d;
@end

@interface Mock : NSObject <MTLTexture, CAMetalDrawable, MTLBlitCommandEncoder, MTLCommandBuffer, MTLCommandQueue, MTLDevice>
@property BOOL hidden, clipsToBounds, isKeyWindow, cancelled, allowsNextDrawableTimeout;
@property NSUInteger storageMode;
@property int activationState;
@property CGFloat alpha;
@property CGRect frame, bounds;
@property CGSize drawableSize;
@property(strong) id<MTLDevice> device;
@property(strong) Mock *screen, *window, *windowScene, *superview, *layer;
@property double timestamp, targetTimestamp;
@property(copy) MTLDrawablePresentedHandler shown;
@property(copy) MTLCommandBufferHandler done;
@property int thermalState;
@property(strong) NSData *contents;
@end
typedef Mock UIView, UIWindow, UIWindowScene, UIScreen, CAMetalLayer, CADisplayLink, MTLTextureDescriptor;
#define NSProcessInfo Mock
static Mock *power, *visibleLayer, *display, *sent[390];
static unsigned commits, requests, uploads, shifts;
static double afterPresent, afterRead, afterStamp;
static NSUInteger lastX;
@implementation Mock
@synthesize framebufferOnly, width, height, pixelFormat, presentedTime, texture, status, error;
@synthesize timestamp = _timestamp;
- (double)timestamp {
    if (afterStamp) clockNow = afterStamp;
    return _timestamp;
}
- (void)setTimestamp:(double)t { _timestamp = t; }
- (double)presentedTime {
    if (afterRead) clockNow = afterRead;
    return presentedTime;
}
- (void)setPresentedTime:(double)t { presentedTime = t; }
+ (Mock *)processInfo { return power; }
+ (Mock *)layer { return [Mock new]; }
- (void)addSublayer:(Mock *)child {
    assert(NSThread.isMainThread && !visibleLayer);
    visibleLayer = child;
}
- (void)removeFromSuperlayer {
    assert(NSThread.isMainThread && visibleLayer == self);
    visibleLayer = nil;
}
- (CGRect)convertRect:(CGRect)b toView:(id)v { assert(v); return b; }
- (Mock *)displayLinkWithTarget:(id)obj selector:(SEL)sel {
    assert(obj && sel && NSThread.isMainThread);
    display = mode == NoLink ? nil : [Mock new];
    return display;
}
- (void)addToRunLoop:(NSRunLoop *)loop forMode:(id)name {
    assert(loop==NSRunLoop.mainRunLoop && [name isEqual:NSRunLoopCommonModes]);
}
- (void)invalidate { assert(!_cancelled); _cancelled = YES; }
+ (Mock *)texture2DDescriptorWithPixelFormat:(int)fmt width:(NSUInteger)w height:(NSUInteger)h mipmapped:(BOOL)m {
    assert(fmt == MTLPixelFormatBGRA8Unorm && w==512 && h==64 && !m);
    Mock *d = [Mock new]; d.width=w; d.height=h; return d;
}
- (id<MTLCommandQueue>)newCommandQueueWithMaxCommandBufferCount:(NSUInteger)n {
    assert(!NSThread.isMainThread && n == 2);
    return mode == NoQueue ? nil : [Mock new];
}
- (id<MTLTexture>)newTextureWithDescriptor:(id)d {
    assert(!NSThread.isMainThread && [d storageMode]==MTLStorageModeShared);
    return mode == NoSource ? nil : d;
}
- (void)replaceRegion:(CGRect)r mipmapLevel:(NSUInteger)m withBytes:(const void *)ptr bytesPerRow:(NSUInteger)row {
    assert(!NSThread.isMainThread && !m && row==2048 && r.size.width==512 && r.size.height==64);
    const uint32_t *p = ptr;
    for (unsigned i=0; i<512*64; ++i) {
        assert(p[i] == p[i%256] && (p[i]>>24)==255);
        for (unsigned shift=0; shift<24; shift+=8) assert(((p[i]>>shift)&255)<=50);
    }
    assert(p[0]!=p[128]);
    self.contents = [NSData dataWithBytes:p length:row*64];
    ++uploads;
}
- (id<CAMetalDrawable>)nextDrawable {
    assert(!NSThread.isMainThread && _allowsNextDrawableTimeout && !framebufferOnly);
    assert(_drawableSize.width == 256 && _drawableSize.height == 64);
    ++requests;
    if (mode == Hold) {
        dispatch_semaphore_signal(gated);
        assert(!dispatch_semaphore_wait(releaseGate, limit()));
    }
    if (mode == NoDrawable) return nil;
    Mock *drawable=[Mock new], *image=[Mock new];
    image.width=256; image.height=64; image.pixelFormat=pixelFormat;
    image.framebufferOnly = mode == BadTexture; drawable.texture=image;
    return drawable;
}
- (id<MTLCommandBuffer>)commandBuffer { return [Mock new]; }
- (id<MTLBlitCommandEncoder>)blitCommandEncoder { return mode==NoBlit ? nil : self; }
- (void)copyFromTexture:(id<MTLTexture>)src sourceSlice:(int)s sourceLevel:(int)l sourceOrigin:(XYZ)o
             sourceSize:(XYZ)n toTexture:(id<MTLTexture>)dst destinationSlice:(int)d
       destinationLevel:(int)dl destinationOrigin:(XYZ)p {
    assert(src.width==512 && src.height==64 && dst.width==256 && dst.height==64 && !dst.framebufferOnly);
    assert(o.x<=256 && !o.y && !o.z && n.x==256 && n.y==64 && n.z==1);
    assert(!(s||l||d||dl||p.x||p.y||p.z) && !NSThread.isMainThread);
    const uint32_t *values = [(Mock *)src contents].bytes;
    unsigned sum = 0;
    for (unsigned j=0; j<256; ++j) sum += (values[o.x+j]&255);
    assert(sum == 256*40);
    if (o.x != lastX) ++shifts;
    lastX = o.x;
}
- (void)endEncoding {}
- (void)addPresentedHandler:(MTLDrawablePresentedHandler)h { _shown = [h copy]; }
- (void)addCompletedHandler:(MTLCommandBufferHandler)h { _done = [h copy]; }
- (void)presentDrawable:(id<MTLDrawable>)d {
    assert(_done && [(Mock *)d shown]);
    _shown = [(Mock *)d shown];
    if (mode==Cross) clockNow = 101.51;
    if (afterPresent) clockNow = afterPresent;
}
- (void)commit {
    assert(_done && _shown && !NSThread.isMainThread && commits < 390);
    sent[commits++] = self;
    status = MTLCommandBufferStatusCompleted;
    if (mode == Auto) { presentedTime=clockNow; _shown(self); _done(self); }
}
@end
static id<MTLDevice> MTLCreateSystemDefaultDevice(void) {
    assert(!NSThread.isMainThread);
    return mode==NoDevice ? nil : [Mock new];
}
#import "Check27Present.m"
"""

CASES = r"""
static Mock *host, *window;
static Check27Present *session;
static NSString *report;
static unsigned finished;
static void begin(int which) {
    assert(!task && !visibleLayer && (!display || display.cancelled));
    timer=nil; report=nil; display=nil; finished=0; mode=which; clockNow=100;
    power=[Mock new];
    window=[Mock new]; window.windowScene=[Mock new]; window.windowScene.screen=[Mock new];
    host=[Mock new]; host.window=window; host.superview=window; host.layer=[Mock new];
    window.isKeyWindow=YES; window.alpha=host.alpha=1;
    host.bounds=window.bounds=CGRectMake(0,0,320,64);
    for (unsigned i=0;i<commits;++i) sent[i]=nil;
    commits=requests=uploads=shifts=0;
    afterPresent=afterRead=afterStamp=0;
    session=[Check27Present new];
}
static void start(void) {
    [session startInView:host completion:^(NSString *s){
        assert(NSThread.isMainThread && !visibleLayer && ++finished == 1);
        report = [s copy];
    }];
    if (task) perform(nil);
}
static void tick(double t, double slot) {
    assert(display && !display.cancelled);
    display.timestamp = clockNow = t;
    display.targetTimestamp = t + slot;
    [session tick:display];
}
static void frame(double t) { tick(t, .01); perform(nil); }
static void show(int i, double t) { sent[i].presentedTime=t; sent[i].shown(sent[i]); }
static void gpu(int i) { sent[i].done(sent[i]); }
#define CHECK(s) do { if (![report containsString:@s]) fprintf(stderr, "Expected %s in %s\n",s,report.UTF8String); \
assert([report containsString:@s]); } while(0)
static void fixed(void) {
    for (unsigned hz=60; hz<=165; hz+=(hz==60 ? 60 : 45)) {
        begin(Auto); start();
        for (unsigned i=0;i<hz;++i) { tick(100.+(double)i/hz, 1./hz); perform(nil); }
        tick(101.5, .01);
        assert(commits==hz && requests==hz && uploads==1 && shifts>hz/2);
        CHECK("采样结束"); CHECK("零值 0 · 异常 0 · 未回报 0");
        assert([report containsString:[NSString stringWithFormat:@"相邻呈现 %u 段",hz-1]]);
        if (hz==60) CHECK("平均 16.67 ms");
        if (hz==120) CHECK("平均 8.33 ms");
        if (hz==165) CHECK("平均 6.06 ms");
        printf("%s\n",report.UTF8String);
    }
}
static void beforeStart(void) {
    begin(Auto); start();
    // Entry is in bounds, but neither timestamp belongs to this run.
    clockNow=100.002;
    display.timestamp=99.900; display.targetTimestamp=99.950;
    [session tick:display]; assert(!task && !commits);
    display.timestamp=99.999; display.targetTimestamp=100.005;
    [session tick:display]; assert(!task && !commits);
    frame(100.010); frame(100.020); tick(101.5,.01);
    CHECK("显示回调 4 · 忙跳过 0 · 目标周期 10.0 ms · 无效 2");
    CHECK("提交 2 · GPU 完成 2"); CHECK("相邻呈现 1 段 · 平均 10.00 ms");
}
static void order(void) {
    begin(Good); start();
    tick(100.01, NAN); tick(100.02, .01); tick(100.03, .02);
    assert(task && !commits); perform(nil);
    frame(100.04);
    tick(100.05, .01); assert(!task && commits==2); // GPU queue full.
    show(1,100.05); show(1,100.051); gpu(1); gpu(1);
    show(0,100.04); gpu(0); pump();
    for (unsigned i=2;i<9;++i) {
        frame(100.06 + i*.02);
        gpu(i); pump();
    }
    // Missing 3, 6 repeats, 8 is in the future. Only 0-1 and 4-5 form pairs.
    show(2,0); show(5,100.18); show(4,100.16); show(6,100.18);
    show(7,100.21); show(8,301); pump();
    tick(101.5,.01); assert(!report);
    clockNow=102; timer();
    CHECK("达到时限"); CHECK("忙跳过 2"); CHECK("无效 1"); CHECK("目标周期 10.0–20.0");
    CHECK("提交 9 · GPU 完成 9 · 错误 0 · 未回报 0");
    CHECK("系统报告呈现 5 · 零值 1 · 异常 2 · 未回报 1");
    CHECK("相邻呈现 2 段 · 平均 15.00 ms · 最长 20.00 ms");
    NSString *frozen = report;
    show(3,100.13); pump(); timer(); assert(report==frozen && finished==1);
    printf("%s\n",report.UTF8String);
}
static void presentationBounds(void) {
    begin(Good); start();
    frame(100.01); clockNow=100.012; show(0,100.012); gpu(0); pump();
    // A delayed worker must reject a time between queueing and encoding.
    tick(100.02,.01); clockNow=100.029; perform(nil);
    clockNow=100.031; show(1,100.023); gpu(1); pump();
    // Even a delay during presentDrawable precedes the final commit gate.
    afterPresent=100.047; frame(100.04); afterPresent=0;
    clockNow=100.049; show(2,100.043); gpu(2); pump();
    // A slow property read must not move the handler-entry upper bound.
    frame(100.05); clockNow=100.051; afterRead=100.055;
    show(3,100.053); afterRead=0; gpu(3); pump();
    frame(100.06); clockNow=100.067; show(4,100.060); gpu(4); pump();
    frame(100.07); clockNow=100.075; show(5,100.075); gpu(5); pump();
    tick(101.5,.01);
    CHECK("提交 6 · GPU 完成 6 · 错误 0 · 未回报 0");
    CHECK("系统报告呈现 3 · 零值 0 · 异常 3 · 未回报 0");
    CHECK("相邻呈现 1 段 · 平均 15.00 ms · 最长 15.00 ms");
    // A future display timestamp cannot become valid while its getter runs.
    begin(Good); start();
    clockNow=100.010; display.timestamp=100.011; display.targetTimestamp=100.021;
    afterStamp=100.012; [session tick:display]; afterStamp=0;
    assert(!task && !commits); tick(101.5,.01);
    CHECK("无提交"); CHECK("目标周期缺测 · 无效 1");
    begin(Good); start(); afterStamp=101.51; tick(101.49,.01);
    CHECK("无提交"); assert(!task && !commits && !visibleLayer);
    // A clock regression while encoding must not produce a submitted slot.
    begin(Good); start(); afterPresent=100.005; frame(100.01);
    CHECK("计时异常"); assert(!commits && !visibleLayer);
}
static void aborts(void) {
    for (int i=NoDevice;i<=NoBlit;++i) {
        begin(i); start();
        if (!report) frame(100.01);
        assert(report && !commits && !visibleLayer);
        CHECK("相邻呈现间隔缺测");
    }
    begin(Cross); start(); frame(100.01);
    CHECK("提交中止"); assert(!commits && !visibleLayer);
    begin(Good); start(); frame(100.01);
    sent[0].status = 999; gpu(0); pump();
    CHECK("GPU 命令错误"); CHECK("GPU 完成 0 · 错误 1");
    begin(Good); start(); frame(100.01); frame(100.02); clockNow=100.1;
    show(0,100.02); show(1,100.03); gpu(1); pump(); clockNow=102.; gpu(0); pump();
    CHECK("达到时限"); CHECK("GPU 完成 1 · 错误 0 · 未回报 1");
    CHECK("系统报告呈现 2"); CHECK("相邻呈现间隔缺测");
    begin(Good); host.hidden=YES; start(); assert(!task && !uploads); CHECK("不可见");
    begin(Good); power.thermalState=NSProcessInfoThermalStateSerious; start(); CHECK("温控中止");
    begin(Good); start(); host.bounds=CGRectMake(0,0,160,64); tick(100.01,.01); CHECK("窗口变化");
    begin(Good); start(); window.windowScene.screen=[Mock new]; tick(100.01,.01); CHECK("窗口变化");
    begin(Good); start(); window.alpha=0; tick(100.01,.01); CHECK("不可见");
    begin(Good); start(); tick(100.01,.01); clockNow=101.5; perform(nil); assert(!requests);
    CHECK("提交中止");
}
static void limits(void) {
    begin(Auto); start();
    for (int n=0;n<384;++n) {
        tick(100.+n*.003,.003); perform(nil);
    }
    tick(101.2,.003);
    assert(commits==384 && !task && !visibleLayer);
    CHECK("达到采样上限"); CHECK("相邻呈现 383 段");
    begin(Good); start();
    tick(100.1, .01); perform(nil);
    tick(100.1, .01); tick(100.11, .0);
    frame(100.2); clockNow=100.25;
    show(0,100.01); show(1,NAN); gpu(0); gpu(1); pump();
    tick(101.5,.01); CHECK("无效 2"); CHECK("异常 2"); CHECK("间隔缺测");
    begin(Good); start(); frame(100.01); frame(100.02);
    clockNow=100.1; show(0,0); show(1,0); gpu(1); gpu(0); pump();
    tick(101.5,.01); CHECK("呈现 0 · 零值 2"); CHECK("间隔缺测");
    begin(Good); start(); tick(99.99,.01); CHECK("计时异常");
    begin(Good); start(); frame(100.01); frame(100.02);
    clockNow=101.6; gpu(1); show(1,100.05); gpu(0); show(0,100.04); pump();
    CHECK("采样结束"); CHECK("相邻呈现 1 段");
}
static void notify(NSString *name, id object) {
    [NSNotificationCenter.defaultCenter postNotificationName:name object:object];
}
static void interruptions(void) {
    for (NSString *n in @[@"resign",@"background",@"memory",@"heat",@"deactivate",@"sleep",@"disconnect",@"lost",@"hide"]) {
        begin(Hold); start(); tick(100.01,.01);
        perform(^{
            notify(@"lost",[Mock new]); notify(@"heat",nil); assert(!report && visibleLayer);
            if ([n isEqual:@"heat"]) power.thermalState = NSProcessInfoThermalStateCritical;
            notify(n,[n isEqual:@"lost"]||[n isEqual:@"hide"] ? window : window.windowScene);
            assert(display.cancelled && !visibleLayer && finished==1);
        });
        assert(report && !commits); timer(); [session stop:@"stop"]; assert(finished==1);
    }
    begin(Good); start(); frame(100.01);
    Mock *old = sent[0];
    dispatch_block_t late = timer;
    [session stop:@"手动停止"]; CHECK("手动停止");
    __weak Check27Present *weak = session;
    session=nil;
    assert(!weak);
    begin(Auto); start(); old.shown(old); old.done(old); late(); pump();
    assert(!report && visibleLayer);
    frame(100.1); tick(101.5,.01); CHECK("提交 1 · GPU 完成 1");
    [session startInView:host completion:^(NSString *s){ assert([s containsString:@"已启动过"]); }];
    assert(!task && finished==1);
}
int main(void) {
    @autoreleasepool {
        inbox=[NSMutableArray array];
        gated=dispatch_semaphore_create(0); releaseGate=dispatch_semaphore_create(0);
        fixed(); beforeStart(); order(); presentationBounds(); aborts(); limits(); interruptions();
        assert(!task && !visibleLayer && !inbox.count);
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires Mac SDK")
class PresentReplay(unittest.TestCase):
    def test_presentation(self):
        with tempfile.TemporaryDirectory() as temp:
            tmp = Path(temp)
            for name in ("Metal", "QuartzCore", "UIKit"):
                (tmp/name).mkdir()
                (tmp/name/(name+".h")).write_text("// mocked in replay\n")
            binary = tmp/"test"
            env = dict(os.environ, TMPDIR=temp, HOME=temp)
            env.pop("SDKROOT", None)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O2", "-fblocks", "-fobjc-arc",
                            "-fno-modules", "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
                            "-I", tmp, "-I", HERE, "-x", "objective-c", "-", "-o", binary],
                           input=MODEL+CASES, env=env, text=True, timeout=45, check=True)
            libs = subprocess.check_output(["xcrun","otool","-L",binary],env=env,text=True,timeout=10)
            refs = subprocess.check_output(["xcrun","nm","-u",binary],env=env,text=True,timeout=10)
            self.assertIn("Foundation.framework", libs)
            self.assertNotRegex(libs, r"(Metal|QuartzCore|AppKit|UIKit|Network|AVFoundation|AudioToolbox)\.framework")
            self.assertNotRegex(refs, r"_nw_|_MTLCreate|_CACurrentMediaTime|_OBJC_CLASS_\$_(UI|NSProcessInfo)")
            subprocess.run([binary], env=env, timeout=15, check=True)


if __name__ == "__main__":
    unittest.main()
