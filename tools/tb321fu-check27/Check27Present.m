// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Check27Present.h"
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include <math.h>
#include <stdatomic.h>

enum { StripeWidth = 256, StripeHeight = 64, MaxSamples = 384 };
static const double DrawSeconds = 1.5, TotalSeconds = 2.;

static BOOL coolEnough(void) {
    NSProcessInfoThermalState t = NSProcessInfo.processInfo.thermalState;
    return t == NSProcessInfoThermalStateNominal || t == NSProcessInfoThermalStateFair;
}

// The serial worker can finish after the UI has detached. It holds no views
// or completion block. Source texels and layer parameters are immutable in use.
@interface Check27Stripe : NSObject {
@public
    atomic_bool cancelled;
    double cutoff;
    id<MTLDevice> device;
    id<MTLTexture> source;
    id<MTLCommandQueue> commands;
}
@end
@implementation Check27Stripe @end

static BOOL allowed(Check27Stripe *s) {
    return !atomic_load(&s->cancelled) && CACurrentMediaTime() < s->cutoff && coolEnough();
}

static NSString *prepare(Check27Stripe *s) {
    if (!allowed(s)) return @"准备中止";
    s->device = MTLCreateSystemDefaultDevice();
    if (!s->device) return @"Metal 不可用";
    if (!allowed(s)) return @"准备中止";
    s->commands = [s->device newCommandQueueWithMaxCommandBufferCount:2];
    if (!s->commands) return @"命令队列不可用";
    if (!allowed(s)) return @"准备中止";
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
        width:StripeWidth * 2 height:StripeHeight mipmapped:NO];
    d.storageMode = MTLStorageModeShared;
    s->source = [s->device newTextureWithDescriptor:d];
    if (!s->source) return @"源纹理不可用";
    if (!allowed(s)) return @"准备中止";
    uint32_t *pixels = malloc(StripeWidth * 2 * StripeHeight * sizeof(*pixels));
    if (!pixels) return @"内存不足";
    for (unsigned x = 0; x < StripeWidth * 2; ++x) {
        // Exactly two periods. Cropping one period keeps mean brightness constant.
        unsigned v = 28 + (unsigned)lround(10 * cos(2 * M_PI * (x % StripeWidth) / StripeWidth));
        uint32_t pixel = 0xff000000u | (v << 16) | ((v + 6) << 8) | (v + 12);
        for (unsigned y = 0; y < StripeHeight; ++y) pixels[y * StripeWidth * 2 + x] = pixel;
    }
    [s->source replaceRegion:MTLRegionMake2D(0, 0, StripeWidth * 2, StripeHeight) mipmapLevel:0
                   withBytes:pixels bytesPerRow:StripeWidth * 2 * sizeof(*pixels)];
    free(pixels);
    return nil;
}

static NSString *draw(Check27Stripe *s, CAMetalLayer *layer, NSUInteger x,
                      double queued, double *beforeCommit,
                      MTLDrawablePresentedHandler shown, MTLCommandBufferHandler completed) {
    if (!allowed(s)) return @"提交中止";
    id<CAMetalDrawable> drawable = [layer nextDrawable];
    if (!allowed(s)) return @"提交中止";
    id<MTLTexture> texture = drawable.texture;
    if (!texture || texture.framebufferOnly || texture.width != StripeWidth ||
        texture.height != StripeHeight || texture.pixelFormat != MTLPixelFormatBGRA8Unorm)
        return @"目标纹理不可用";
    id<MTLCommandBuffer> cmd = [s->commands commandBuffer];
    if (!allowed(s)) return @"提交中止";
    id<MTLBlitCommandEncoder> blit = [cmd blitCommandEncoder];
    if (!blit) return @"复制命令不可用";
    [blit copyFromTexture:s->source sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(x,0,0)
               sourceSize:MTLSizeMake(StripeWidth,StripeHeight,1) toTexture:texture
         destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
    [blit endEncoding];
    if (!allowed(s)) return @"提交中止";
    [drawable addPresentedHandler:shown];
    [cmd addCompletedHandler:completed];
    [cmd presentDrawable:drawable];
    if (!allowed(s)) return @"提交中止";
    // Use the last worker-side gate, including time spent waiting for the drawable.
    *beforeCommit = CACurrentMediaTime();
    if (!isfinite(*beforeCommit) || *beforeCommit < queued) return @"计时异常";
    if (*beforeCommit >= s->cutoff || atomic_load(&s->cancelled)) return @"提交中止";
    [cmd commit];
    return nil;
}

typedef struct {
    double beforeCommit, shown;
    BOOL hasTime, gpuDone, failed;
} Sample;

@implementation Check27Present {
    __weak UIView *_host;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    __weak UIScreen *_screen;
    CGRect _bounds, _rect;
    CAMetalLayer *_layer;
    CADisplayLink *_link;
    dispatch_queue_t _worker;
    Check27Stripe *_stripe;
    void (^_finish)(NSString *);
    double _start, _shortest, _longest, _lastTick;
    unsigned _ticks, _invalid, _busy, _count, _active, _replies;
    BOOL _used, _encoding;
    Sample _samples[MaxSamples];
}

- (NSString *)summary:(NSString *)reason {
    unsigned gpu = 0, failed = 0, shown = 0, zero = 0, invalid = 0, pairs = 0;
    double previous = 0, total = 0, longest = 0;
    BOOL adjacent = NO;
    // Handlers may run out of order, even before commit returns. Only committed
    // slots count. Never span a missing response, GPU error or timestamp anomaly.
    for (unsigned i = 0; i < _count; ++i) {
        Sample f = _samples[i];
        gpu += f.gpuDone && !f.failed;
        failed += f.failed;
        BOOL good = f.hasTime && isfinite(f.shown) && f.shown >= f.beforeCommit && f.shown > previous;
        if (good) {
            ++shown;
            if (adjacent && f.gpuDone && !f.failed) {
                double ms = (f.shown - previous) * 1000.;
                total += ms;
                if (ms > longest) longest = ms;
                ++pairs;
            }
            previous = f.shown;
        } else if (f.hasTime) {
            if (f.shown == 0) ++zero;
            else ++invalid;
        }
        adjacent = good && f.gpuDone && !f.failed;
    }
    NSMutableString *out = [NSMutableString stringWithFormat:@"%@ · 仅计本色带\n显示回调 %u · 忙跳过 %u",
                            reason, _ticks, _busy];
    if (_shortest && round(_shortest * 10000.) == round(_longest * 10000.))
        [out appendFormat:@" · 目标周期 %.1f ms", _shortest*1000.];
    else if (_shortest) [out appendFormat:@" · 目标周期 %.1f–%.1f ms", _shortest*1000., _longest*1000.];
    else [out appendString:@" · 目标周期缺测"];
    if (_invalid) [out appendFormat:@" · 无效 %u", _invalid];
    [out appendFormat:@"\n提交 %u · GPU 完成 %u · 错误 %u · 未回报 %u", _count, gpu, failed, _count-gpu-failed];
    if (_encoding) [out appendString:@" · 另有 1 次未确认"];
    [out appendFormat:@"\n系统报告呈现 %u · 零值 %u · 异常 %u · 未回报 %u",
        shown, zero, invalid, _count-shown-zero-invalid];
    if (pairs) [out appendFormat:@"\n相邻呈现 %u 段 · 平均 %.2f ms · 最长 %.2f ms", pairs, total/pairs, longest];
    else [out appendString:@"\n相邻呈现间隔缺测"];
    return out;
}

- (void)stop:(NSString *)reason {
    if (!_finish) return;
    void (^finish)(NSString *) = _finish;
    _finish = nil;
    atomic_store(&_stripe->cancelled, true);
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [_link invalidate];
    _link = nil;
    [_layer removeFromSuperlayer];
    _layer = nil;
    _stripe = nil;
    finish([self summary:reason]);
}

- (void)interrupted:(NSNotification *)note {
    BOOL thermal = [note.name isEqual:NSProcessInfoThermalStateDidChangeNotification];
    if (thermal && coolEnough()) return;
    NSString *reason = thermal ? @"温控中止" :
        [note.name isEqual:UIApplicationDidReceiveMemoryWarningNotification] ? @"内存压力中止" : @"离开前台";
    if (NSThread.isMainThread) [self stop:reason];
    else dispatch_async(dispatch_get_main_queue(), ^{ [self stop:reason]; });
}

- (BOOL)visible {
    UIView *v = _host;
    UIWindow *w = _window;
    UIWindowScene *scene = _scene;
    if (!v || !w || !scene || !w.isKeyWindow || w != v.window || w.windowScene != scene ||
        scene.screen != _screen || scene.activationState != UISceneActivationStateForegroundActive ||
        !CGRectEqualToRect(v.bounds, _bounds) || _rect.size.width < 128) return NO;
    for (UIView *a = v; a; a = a.superview) {
        if (a.hidden || a.alpha <= .01) return NO;
        if ((a.clipsToBounds || a == w) && !CGRectContainsRect(a.bounds, [v convertRect:_rect toView:a]))
            return NO;
        if (a == w) return YES;
    }
    return NO;
}

- (BOOL)current {
    if (!_finish) return NO;
    double now = CACurrentMediaTime();
    if (!isfinite(now) || now < _start) [self stop:@"计时异常"];
    else if (!coolEnough()) [self stop:@"温控中止"];
    else if (![self visible]) [self stop:@"色带不可见或窗口变化"];
    else if (!(now < _start + TotalSeconds)) [self stop:@"达到时限"];
    return _finish != nil;
}

- (void)drain {
    if (_finish && !_encoding && !_active && _replies == _count && CACurrentMediaTime() >= _stripe->cutoff)
        [self stop:_count ? @"采样结束" : @"无提交"];
}

- (void)reply:(unsigned)i gpu:(BOOL)gpu value:(double)value {
    if (![self current] || i >= _count + _encoding) return;
    Sample *f = &_samples[i];
    if (gpu) {
        if (f->gpuDone) return;
        f->gpuDone = YES;
        f->failed = !value;
        --_active;
        if (f->failed && i < _count) { [self stop:@"GPU 命令错误"]; return; }
    } else {
        if (f->hasTime) return;
        f->hasTime = YES;
        f->shown = value;
        ++_replies;
    }
    [self drain];
}

- (void)tick:(CADisplayLink *)link {
    if (!link || _link != link) return;
    double entry = CACurrentMediaTime();
    if (![self current]) return;
    if (!isfinite(entry) || entry < _start) { [self stop:@"计时异常"]; return; }
    if (entry >= _stripe->cutoff) { [self drain]; return; }
    ++_ticks;
    double stamp = link.timestamp, target = link.targetTimestamp, slot = target - stamp;
    // The first callback can refer to a display cycle that began before this run.
    if (!isfinite(slot) || slot <= 0 || slot > DrawSeconds || stamp <= _lastTick ||
        stamp < _start || stamp > entry) { ++_invalid; return; }
    _lastTick = stamp;
    if (!_shortest || slot < _shortest) _shortest = slot;
    if (slot > _longest) _longest = slot;
    if (_encoding || _active >= 2) { ++_busy; return; }
    if (_count == MaxSamples) { [self stop:@"达到采样上限"]; return; }

    unsigned i = _count;
    double queued = CACurrentMediaTime();
    if (!isfinite(queued) || queued < entry) { [self stop:@"计时异常"]; return; }
    if (queued >= _stripe->cutoff) { [self drain]; return; }
    NSUInteger x = (NSUInteger)(StripeWidth * fmin(1., fmax(0., (target - _start)/DrawSeconds)));
    Check27Stripe *s = _stripe;
    CAMetalLayer *layer = _layer;
    __weak Check27Present *owner = self;
    _encoding = YES;
    ++_active;
    dispatch_async(_worker, ^{
        @autoreleasepool {
            double beforeCommit = NAN;
            NSString *error = draw(s, layer, x, queued, &beforeCommit, ^(id<MTLDrawable> d) {
                double received = CACurrentMediaTime();
                double t = d.presentedTime;
                if (!isfinite(received) || t > received) t = NAN;
                dispatch_async(dispatch_get_main_queue(), ^{ [owner reply:i gpu:NO value:t]; });
            }, ^(id<MTLCommandBuffer> c) {
                BOOL ok = c.status == MTLCommandBufferStatusCompleted && !c.error;
                dispatch_async(dispatch_get_main_queue(), ^{ [owner reply:i gpu:YES value:ok]; });
            });
            dispatch_async(dispatch_get_main_queue(), ^{
                Check27Present *p = owner;
                if (![p current]) return;
                p->_encoding = NO;
                if (error) { [p stop:error]; return; }
                // Handlers may have replied already. Publish the gate with its slot.
                p->_samples[i].beforeCommit = beforeCommit;
                ++p->_count;
                if (p->_samples[i].failed) [p stop:@"GPU 命令错误"];
                else [p drain];
            });
        }
    });
}

- (void)attach {
    if (![self current]) return;
    if (CACurrentMediaTime() >= _stripe->cutoff) { [self stop:@"准备超时"]; return; }
    _layer = [CAMetalLayer layer];
    _layer.device = _stripe->device;
    _layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _layer.framebufferOnly = NO;
    _layer.allowsNextDrawableTimeout = YES;
    _layer.frame = _rect;
    _layer.drawableSize = CGSizeMake(StripeWidth, StripeHeight);
    [_host.layer addSublayer:_layer];
    _link = [_scene displayLinkWithTarget:self selector:@selector(tick:)];
    if (!_link) { [self stop:@"显示回调不可用"]; return; }
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
}

- (void)startInView:(UIView *)host completion:(void (^)(NSString *))completion {
    if (_used) { completion(@"此轮已启动过"); return; }
    _used = YES;
    _finish = [completion copy];
    _start = CACurrentMediaTime();
    _stripe = [Check27Stripe new];
    atomic_init(&_stripe->cancelled, false);
    _stripe->cutoff = _start + DrawSeconds;
    _host = host;
    _window = host.window;
    _scene = _window.windowScene;
    _screen = _scene.screen;
    _bounds = host.bounds;
    CGFloat width = MIN(StripeWidth, MIN(_bounds.size.width, _bounds.size.height * 4));
    _rect = CGRectMake(CGRectGetMidX(_bounds) - width/2, CGRectGetMidY(_bounds) - width/8, width, width/4);
    if (![self current]) return; // Reads thermalState before registering.
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSString *name in @[UIApplicationWillResignActiveNotification, UIApplicationDidEnterBackgroundNotification,
                             UIApplicationDidReceiveMemoryWarningNotification, NSProcessInfoThermalStateDidChangeNotification])
        [center addObserver:self selector:@selector(interrupted:) name:name object:nil];
    for (NSString *name in @[UISceneWillDeactivateNotification, UISceneDidEnterBackgroundNotification,
                             UISceneDidDisconnectNotification])
        [center addObserver:self selector:@selector(interrupted:) name:name object:_scene];
    for (NSString *name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(interrupted:) name:name object:_window];

    __weak Check27Present *owner = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, TotalSeconds * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [owner stop:@"达到时限"];
    });
    _worker = dispatch_queue_create("check27.stripe", DISPATCH_QUEUE_SERIAL);
    Check27Stripe *s = _stripe;
    dispatch_async(_worker, ^{
        @autoreleasepool {
            NSString *error = prepare(s);
            dispatch_async(dispatch_get_main_queue(), ^{
                if (error) [owner stop:error];
                else [owner attach];
            });
        }
    });
}
@end
