// SPDX-License-Identifier: BSD-2-Clause-Patent
#if CHECK27_PREVIEW_RENDERER
#import "Check27Renderer.h"
#import "PreviewVT.h"
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#include <zlib.h>

enum { W = 1280, H = 720, NV12 = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange };

static BOOL cool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}

// No views on the worker. A notification arriving inside a framework call can
// cancel the run even if the condition has cleared by the next main queue tick.
@interface Check27RenderJob : NSObject
@property(nonatomic, strong) AVSampleBufferVideoRenderer *renderer;
@property(nonatomic) double until;
@property(atomic, copy) NSString *failure;
@end
@implementation Check27RenderJob
- (BOOL)reject:(NSString *)reason {
    @synchronized (self) {
        if (self.failure) return NO;
        self.failure = reason;
        return YES;
    }
}
- (BOOL)allowed {
    if (!cool()) [self reject:@"温控中止"];
    return !self.failure && CACurrentMediaTime() < self.until;
}
@end

// Fill a private control or fingerprint a returned image. No padding or other
// surfaces are read, and no returned image or its attachments are modified.
static NSString *pixels(CVPixelBufferRef image, BOOL fill, uint32_t *digest, Check27RenderJob *job) {
    if (CFGetTypeID(image) != CVPixelBufferGetTypeID()) return @"类型异常";
    OSType format = CVPixelBufferGetPixelFormatType(image);
    if (format != NV12) return [NSString stringWithFormat:@"格式 %08x，未核验", format];
    if (CVPixelBufferGetWidth(image) != W || CVPixelBufferGetHeight(image) != H ||
        !CVPixelBufferIsPlanar(image) || CVPixelBufferGetPlaneCount(image) != 2) return @"尺寸或平面异常";
    CVPixelBufferLockFlags flags = fill ? 0 : kCVPixelBufferLock_ReadOnly;
    if (![job allowed]) return @"已中止";
    CVReturn rc = CVPixelBufferLockBaseAddress(image, flags);
    if (rc) return [NSString stringWithFormat:@"锁定失败 %d", rc];
    NSString *issue = nil;
    uLong crc = 0;
    for (unsigned p = 0; p < 2 && !issue; ++p) {
        uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(image, p);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(image, p);
        if (!base || stride < W || stride > 16384 || CVPixelBufferGetWidthOfPlane(image, p) != (W >> p) ||
            CVPixelBufferGetHeightOfPlane(image, p) != (H >> p)) { issue = @"平面布局异常"; break; }
        for (unsigned row = 0; row < (H >> p); ++row) {
            if (!(row % 32) && ![job allowed]) { issue = @"已中止"; break; }
            uint8_t *line = base + row * stride;
            if (fill) {
                if (p) memset(line, 128, W);
                else {
                    memset(line, row < H/2 ? 48 : 192, W/2);
                    memset(line + W/2, row < H/2 ? 192 : 48, W/2);
                }
            }
            crc = crc32(crc, line, W);
        }
    }
    rc = CVPixelBufferUnlockBaseAddress(image, flags);
    if (rc) return [NSString stringWithFormat:@"解锁失败 %d", rc];
    if (!issue) *digest = (uint32_t)crc;
    return issue;
}

static CMSampleBufferRef copyControl(Check27RenderJob *job, uint32_t *expected) {
    CVPixelBufferRef image = NULL;
    CMVideoFormatDescriptionRef fmt = NULL;
    CMSampleBufferRef sample = NULL;
    CMSampleTimingInfo timing = {CMTimeMake(1, 30), kCMTimeZero, kCMTimeZero};
    NSDictionary *attrs = @{(__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey: @{}};
    OSStatus rc = CVPixelBufferCreate(NULL, W, H, NV12, (__bridge CFDictionaryRef)attrs, &image);
    if (!rc && image && [job allowed]) {
        NSString *issue = pixels(image, YES, expected, job);
        if (issue) [job reject:[@"对照图 " stringByAppendingString:issue]];
        else if (*expected != 0x7231fb6du) [job reject:@"对照图源像素不符"];
        if ([job allowed]) rc = CMVideoFormatDescriptionCreateForImageBuffer(NULL, image, &fmt);
        if (!rc && fmt && [job allowed])
            rc = CMSampleBufferCreateReadyWithImageBuffer(NULL, image, fmt, &timing, &sample);
    }
    if (fmt) CFRelease(fmt);
    if (image) CFRelease(image);
    if (rc) {
        [job reject:[NSString stringWithFormat:@"对照图创建失败 %d", rc]];
        if (sample) CFRelease(sample);
        return NULL;
    }
    return sample;
}

static BOOL pausedAtZero(AVSampleBufferVideoRenderer *r) {
    CMTimebaseRef tb = r.timebase;
    if (!tb || CMTimebaseGetEffectiveRate(tb) != 0.) return NO;
    CMTime t = CMTimebaseGetTime(tb);
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch && !t.value &&
           !(t.flags & kCMTimeFlags_HasBeenRounded);
}

static BOOL usable(Check27RenderJob *job) {
    if (![job allowed]) return NO;
    AVSampleBufferVideoRenderer *r = job.renderer;
    if (r.requiresFlushToResumeDecoding) [job reject:@"渲染器要求清空"];
    else if (r.status == AVQueuedSampleBufferRenderingStatusFailed || r.error)
        [job reject:[NSString stringWithFormat:@"渲染器失败 %ld", (long)r.error.code]];
    return [job allowed];
}

static Check27Receipt advance(Check27RenderJob *job, unsigned source, Check27Action action, Check27Receipt r) {
    if (!usable(job)) return r;
    AVSampleBufferVideoRenderer *renderer = job.renderer;
    if (action == Check27Enqueue && !r.submitted && renderer.isReadyForMoreMediaData && [job allowed]) {
        CMSampleBufferRef sample = source ? Check27CopyRendererIDR(source == 2, &r.expected) :
                                           copyControl(job, &r.expected);
        if (!sample) [job reject:@"输入样本创建失败"];
        else {
            if (usable(job)) {
                [renderer enqueueSampleBuffer:sample];
                r.submitted = true;
            }
            CFRelease(sample);
        }
    } else if (action == Check27Copy && r.submitted && r.ready && !r.returned &&
               r.reads < Check27CopyLimit && pausedAtZero(renderer) && [job allowed]) {
        r.paused = true;
        ++r.reads;
        CVPixelBufferRef image = [renderer copyDisplayedPixelBuffer];
        if (image) {
            r.returned = true;
            if (usable(job)) {
                if (!pausedAtZero(renderer)) [job reject:@"取图时钟变化"];
                else {
                    NSString *issue = pixels(image, NO, &r.actual, job);
                    if (issue) [job reject:issue];
                    else if (r.actual != r.expected)
                        [job reject:[NSString stringWithFormat:@"CRC32 %08x，预期 %08x", r.actual, r.expected]];
                    else if ([job allowed]) r.matched = true;
                }
            }
            CFRelease(image);
        }
    }
    if (usable(job) && renderer.status == AVQueuedSampleBufferRenderingStatusRendering) r.rendering = true;
    return r;
}

static BOOL inWindow(UIView *view, UIWindow *window) {
    if (!view || !window || view.window != window || CGRectIsEmpty(view.bounds)) return NO;
    for (UIView *v = view; v; v = v.superview) {
        if (v.hidden || v.alpha < .99) return NO;
        if ((v.clipsToBounds || v == window) && !CGRectContainsRect(v.bounds, [v convertRect:view.bounds fromView:view]))
            return NO;
        if (v == window) return YES;
    }
    return NO;
}

@implementation Check27Renderer {
    __weak UIView *_host;
    __weak UIButton *_button;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    AVSampleBufferDisplayLayer *_layer;
    Check27RenderJob *_job;
    dispatch_queue_t _worker;
    dispatch_group_t _jobs;
    void (^_finish)(NSString *);
    NSArray *_observers;
    double _start, _deadline;
    unsigned _source;
    BOOL _busy;
    Check27Receipt _result;
}

- (BOOL)visible {
    UIWindow *win = _window;
    return win.isKeyWindow && !win.hidden && _scene && win.windowScene == _scene &&
        _scene.activationState == UISceneActivationStateForegroundActive &&
        inWindow(_host, win) && inWindow(_button, win) && _layer.superlayer == _host.layer &&
        !_layer.hidden && _layer.opacity == 1 && CGRectEqualToRect(_layer.frame, _host.bounds);
}

- (void)lostWindow:(UIWindow *)window {
    if (window == _window) [self stop:@"窗口失焦"];
}

- (void)stop:(NSString *)reason {
    if (!_finish) return;
    void (^finish)(NSString *) = _finish;
    _finish = nil;
    Check27RenderJob *job = _job;
    [job reject:reason];
    for (id token in _observers) [NSNotificationCenter.defaultCenter removeObserver:token];
    _observers = nil;
    [_layer removeFromSuperlayer];
    _layer = nil;
    _job = nil;
    // Serialize cleanup behind a late call, never wait on the UI thread.
    if (job.renderer) dispatch_group_async(_jobs, _worker, ^{
        [job.renderer flushWithRemovalOfDisplayedImage:YES completionHandler:nil];
    });
    Check27Receipt r = _result;
    NSString *queue = !r.submitted ? (_busy ? @"提交未确认" : @"未提交") :
                                    r.rendering ? @"已入队" : @"已调用入队";
    NSString *image = r.returned ? @"取得图像" : _busy ? @"结果未回报" : @"未取得图像";
    finish([NSString stringWithFormat:@"%@ · %@\n%@，层就绪 %@，已记录零速取图 %u 次，%@\n%@，屏幕可见性需目视确认。",
            @[@"灰阶对照", @"H.264", @"HEVC"][_source], job.failure ?: reason,
            queue, r.ready ? @"已观察" : @"未观察", r.reads, image,
            _source ? @"硬件属性未知" : @"未压缩对照"]);
}

- (void)pulse {
    if (!_finish) return;
    Check27RenderJob *job = _job;
    double now = CACurrentMediaTime();
    BOOL active = [self visible] && cool();
    BOOL ready = active && _result.submitted && _layer.isReadyForDisplay;
    if (ready) _result.ready = true;
    Check27Action action = Check27Next(_result, now, _start, _deadline, active, job.failure != nil, _busy, ready);
    if (action == Check27Abort) { [self stop:active ? @"已超时或中止" : @"窗口或温控条件变化"]; return; }
    if (action == Check27Verified) {
        [self stop:[NSString stringWithFormat:@"720p 420v 像素核验通过 · CRC32 %08x", _result.actual]];
        return;
    }
    if (action == Check27NoReceipt) {
        [self stop:!_result.submitted ? @"未获得提交机会" :
                   !_result.ready ? @"未等到层就绪" : !_result.paused ? @"未确认零速取图时刻" :
                   !_result.returned ? @"取图为空" : @"未能确认最终状态"];
        return;
    }
    __weak Check27Renderer *weakSelf = self;
    if (action == Check27Enqueue || action == Check27Copy) {
        _busy = YES;
        unsigned source = _source;
        Check27Receipt previous = _result;
        dispatch_group_async(_jobs, _worker, ^{
            @autoreleasepool {
                Check27Receipt r = advance(job, source, action, previous);
                dispatch_async(dispatch_get_main_queue(), ^{
                    Check27Renderer *owner = weakSelf;
                    if (!owner || owner->_job != job) return;
                    if (![owner visible] || !cool() || CACurrentMediaTime() >= job.until) {
                        [owner stop:@"结果已过期"];
                        return;
                    }
                    owner->_busy = NO;
                    owner->_result = r;
                    if (job.failure) [owner stop:job.failure];
                });
            }
        });
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 75 * NSEC_PER_MSEC), dispatch_get_main_queue(),
                   ^{ [weakSelf pulse]; });
}

- (void)start:(unsigned)source inView:(UIView *)host stopButton:(UIButton *)button
      worker:(dispatch_queue_t)worker jobs:(dispatch_group_t)jobs deadline:(double)deadline
      finish:(void (^)(NSString *))finish {
    if (!NSThread.isMainThread || _finish || _start || !finish) return;
    _start = CACurrentMediaTime();
    if (source > 2 || !worker || !jobs || !isfinite(deadline) || deadline <= _start || !cool() ||
        !inWindow(host,host.window) || !inWindow(button,host.window)) {
        finish(@"窗口、热状态或时间不满足，未启动");
        return;
    }
    _source = source; _host = host; _button = button; _window = host.window; _scene = _window.windowScene;
    _finish = [finish copy]; _worker = worker; _jobs = jobs; _deadline = MIN(deadline,_start+6.);
    _job = [Check27RenderJob new];
    _job.until = MIN(_deadline,_start+1.5);
    CMTimebaseRef clock = NULL;
    OSStatus rc = CMTimebaseCreateWithSourceClock(NULL, CMClockGetHostTimeClock(), &clock);
    if (!rc && clock) rc = CMTimebaseSetRate(clock, 0.);
    if (!rc && clock) rc = CMTimebaseSetTime(clock, kCMTimeZero);
    if (rc || !clock) {
        if (clock) CFRelease(clock);
        [self stop:@"零速时钟创建失败"];
        return;
    }
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    _layer = [AVSampleBufferDisplayLayer layer];
    _layer.frame = host.bounds;
    _layer.controlTimebase = clock;
    CFRelease(clock);
    _job.renderer = _layer.sampleBufferRenderer;
    if (_job.renderer) [host.layer addSublayer:_layer];
    [CATransaction commit];
    if (!_job.renderer) { [self stop:@"渲染器不可用"]; return; }
    Check27RenderJob *job = _job;
    __weak Check27Renderer *weakSelf = self;
    void (^cancel)(NSString *) = ^(NSString *reason) {
        if (![job reject:reason]) return;
        dispatch_async(dispatch_get_main_queue(), ^{
            Check27Renderer *owner = weakSelf;
            if (owner && owner->_job == job) [owner stop:reason];
        });
    };
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    _observers = @[
        [center addObserverForName:AVSampleBufferVideoRendererDidFailToDecodeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *n) {
            NSError *e = n.userInfo[AVSampleBufferVideoRendererDidFailToDecodeNotificationErrorKey];
            cancel(e ? [NSString stringWithFormat:@"解码失败 %ld", (long)e.code] : @"解码失败");
        }],
        [center addObserverForName:AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *n) {
            NSNumber *required = n.userInfo[AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotificationRequiresFlushKey];
            if (![required isKindOfClass:NSNumber.class] || required.boolValue) cancel(@"渲染器要求清空");
        }],
        [center addObserverForName:NSProcessInfoThermalStateDidChangeNotification object:nil queue:nil
                        usingBlock:^(__unused NSNotification *n) {
            if (!cool()) cancel(@"温控中止");
        }]
    ];
    // Allow the host window's pending layer transaction to commit before enqueueing.
    dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf pulse]; });
}
@end
#endif
