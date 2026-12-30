// SPDX-License-Identifier: BSD-2-Clause-Patent
// Local manual direct taps, or one continuous stroke in the opt-in drag build.
#import <UIKit/UIKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include <math.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#import "Check27GestureStats.h"
#if CHECK27_DRAG_TIMING
#import "Check27DragTiming.h"
#endif

enum { PadW = 256, PadH = 64, Variants = 4 };
static const double G81DurationSeconds = 6.;
static BOOL sessionHeld; // Main thread only. Also blocks a reconnect after unconfirmed work.

static BOOL cool(void) {
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    return state == NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair;
}

// Keep only scalar clocks for the duration of UIKit's synchronous delivery.
// Forward exactly once. A nested dispatch must not inherit the outer clocks.
@interface GestureWindow : UIWindow
@property(nonatomic) BOOL measuring;
#if CHECK27_DRAG_TIMING
@property(nonatomic,copy) void (^multiple)(void);
#endif
@property(nonatomic,readonly) double entered, uptime;
@end
@implementation GestureWindow
- (void)sendEvent:(UIEvent *)event {
    double old = _entered, previous = _uptime;
    if (_measuring && event.type == UIEventTypeTouches) {
        _entered = CACurrentMediaTime();
        _uptime = NSProcessInfo.processInfo.systemUptime;
    } else {
        _entered = _uptime = 0;
    }
    @try {
#if CHECK27_DRAG_TIMING
        // A second contact can land outside the pad. Do not retain either.
        if (_measuring && event.type == UIEventTypeTouches && [event touchesForWindow:self].count > 1 &&
            _multiple) _multiple();
#endif
        [super sendEvent:event];
    }
    @finally { _entered = old; _uptime = previous; }
}
@end

@interface GesturePad : UIView
#if CHECK27_DRAG_TIMING
@property(nonatomic,copy) void (^contact)(GestureWindow *, UITouchPhase, double);
#else
@property(nonatomic,copy) void (^began)(GestureWindow *, double);
#endif
@end
@implementation GesturePad
#if !CHECK27_DRAG_TIMING
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    GestureWindow *w = (GestureWindow *)self.window;
    UITouch *touch = touches.anyObject;
    if (![w isKindOfClass:GestureWindow.class] || !w.measuring || !w.entered ||
        event.type != UIEventTypeTouches || touches.count != 1 || touch.window != w || touch.view != self ||
        touch.phase != UITouchPhaseBegan || touch.type != UITouchTypeDirect) return;
    NSSet<UITouch *> *local = [event touchesForWindow:w];
    if (local.count == 1 && local.anyObject == touch && self.began) self.began(w, touch.timestamp);
}
#else
- (void)check:(NSSet<UITouch *> *)touches event:(UIEvent *)event phase:(UITouchPhase)phase {
    GestureWindow *w = (GestureWindow *)self.window;
    if (![w isKindOfClass:GestureWindow.class] || !w.measuring || !self.contact) return;
    UITouch *touch = touches.anyObject;
    NSSet<UITouch *> *local = [event touchesForWindow:w];
    if (!w.entered || event.type != UIEventTypeTouches || touches.count != 1 || touch.window != w ||
        touch.view != self || touch.phase != phase || touch.type != UITouchTypeDirect ||
        local.count != 1 || local.anyObject != touch || phase == UITouchPhaseCancelled) {
        self.contact(w, UITouchPhaseCancelled, 0);
        return;
    }
    // Use the current delivered sample only, never a prediction or a history.
    self.contact(w, phase, touch.timestamp);
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self check:touches event:event phase:UITouchPhaseBegan];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self check:touches event:event phase:UITouchPhaseMoved];
}
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self check:touches event:event phase:UITouchPhaseEnded];
}
- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self check:touches event:event phase:UITouchPhaseCancelled];
}
#endif
@end

// The serial worker owns the source and command queue. No UIKit calls here.
@interface GestureWork : NSObject {
@public
    atomic_bool cancelled;
    double start;
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    id<MTLTexture> source;
}
@end
@implementation GestureWork @end

static BOOL allowedAt(GestureWork *s, double now) {
    return isfinite(now) && now >= s->start && now < s->start + G81DurationSeconds &&
        cool() && !atomic_load(&s->cancelled);
}

static BOOL allowed(GestureWork *s) {
    return allowedAt(s, CACurrentMediaTime());
}

static NSString *prepare(GestureWork *s) {
    if (!allowed(s)) return @"准备中止";
    s->device = MTLCreateSystemDefaultDevice();
    if (!s->device) return @"Metal 不可用";
    if (!allowed(s)) return @"准备中止";
    s->queue = [s->device newCommandQueueWithMaxCommandBufferCount:1];
    if (!s->queue) return @"无法创建命令队列";
    if (!allowed(s)) return @"准备中止";
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
        width:PadW*Variants height:PadH mipmapped:NO];
    d.storageMode = MTLStorageModeShared;
    s->source = [s->device newTextureWithDescriptor:d];
    if (!s->source) return @"无法创建色块纹理";
    if (!allowed(s)) return @"准备中止";
    // Four immutable tiles. Only the accepted ordinal selects position and color.
    const uint32_t colors[Variants] = {0xff418c91, 0xffaf7741, 0xff677fc0, 0xffa06993};
    const size_t pitch = PadW * Variants;
    uint32_t *pixels = malloc(pitch * PadH * sizeof(*pixels));
    if (!pixels) return @"内存不足";
    for (unsigned y = 0; y < PadH; ++y) {
        for (unsigned i = 0; i < Variants; ++i) {
            unsigned left = 14 + i*64;
            for (unsigned x = 0; x < PadW; ++x)
                pixels[y*pitch+i*PadW+x] = x >= left && x < left+36 && y >= 14 && y < 50 ?
                    colors[i] : 0xff141e28;
        }
    }
    if (!allowed(s)) { free(pixels); return @"准备中止"; }
    [s->source replaceRegion:MTLRegionMake2D(0,0,pitch,PadH) mipmapLevel:0
                   withBytes:pixels bytesPerRow:pitch*sizeof(*pixels)];
    free(pixels);
    return allowed(s) ? nil : @"准备中止";
}

static NSString *submit(GestureWork *s, CAMetalLayer *layer, unsigned token,
                        void (^presented)(double, double, double), MTLCommandBufferHandler completed) {
    if (!allowed(s)) return @"提交中止";
    id<CAMetalDrawable> drawable = [layer nextDrawable];
    if (!allowed(s)) return @"获取绘制目标后中止";
    id<MTLTexture> dest = drawable.texture;
    if (!dest || dest.framebufferOnly || dest.width != PadW || dest.height != PadH ||
        dest.pixelFormat != MTLPixelFormatBGRA8Unorm) return @"绘制目标缺失或格式不符";
    id<MTLCommandBuffer> cmd = [s->queue commandBuffer];
    if (!allowed(s)) return @"提交中止";
    id<MTLBlitCommandEncoder> blit = [cmd blitCommandEncoder];
    if (!blit) return @"复制命令不可用";
    unsigned offset = (token-1) % Variants * PadW;
    [blit copyFromTexture:s->source sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(offset,0,0)
               sourceSize:MTLSizeMake(PadW,PadH,1) toTexture:dest
         destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
    [blit endEncoding];
    // Reuse the time of the post-encoding guard. Capture it by value for this drawable.
    const double encoded = CACurrentMediaTime();
    if (!allowedAt(s, encoded)) return @"编码后中止";
    [drawable addPresentedHandler:^(id<MTLDrawable> frame) {
        double handled = CACurrentMediaTime();
        double t = frame.presentedTime;
        presented(t, encoded, handled);
    }];
    [cmd addCompletedHandler:completed];
    [cmd presentDrawable:drawable];
    if (!allowed(s)) return @"提交前中止";
    [cmd commit];
    return nil;
}

static UILabel *label(NSString *text, UIFontTextStyle style) {
    UILabel *result = [UILabel new];
    result.text = text;
    result.font = [UIFont preferredFontForTextStyle:style];
    result.adjustsFontForContentSizeCategory = YES;
    result.numberOfLines = 0;
    return result;
}

@interface GestureController : UIViewController
@property(atomic,strong) GestureWork *round;
- (void)inactive;
@end

@implementation GestureController {
    GesturePad *_pad;
    UIButton *_button;
    UILabel *_report;
    UIScrollView *_output;
    CAMetalLayer *_layer;
    dispatch_queue_t _worker;
    __weak GestureWindow *_window;
    __weak UIWindowScene *_scene;
    __weak UIScreen *_screen;
    CGRect _bounds, _frame;
    Check27GestureStats _stats;
    BOOL _preparing;
    unsigned _token, _seen;
#if CHECK27_DRAG_TIMING
    G184Stroke _stroke;
#else
    unsigned _beginnings;
#endif
    unsigned _commits, _gpu, _handlers;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _worker = dispatch_queue_create("check27.gesture.manual", DISPATCH_QUEUE_SERIAL);
    _button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    [_button setTitle:@"开始 6 秒检查" forState:UIControlStateNormal];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _pad = [GesturePad new];
    _pad.backgroundColor = [UIColor colorWithRed:20./255 green:30./255 blue:40./255 alpha:1];
    _pad.userInteractionEnabled = NO;
    _pad.multipleTouchEnabled = YES;
    _pad.isAccessibilityElement = YES;
    _pad.accessibilityLabel = @"触摸区";
    __weak GestureController *owner = self;
#if CHECK27_DRAG_TIMING
    _pad.contact = ^(GestureWindow *w, UITouchPhase phase, double stamp) {
        [owner contact:w phase:phase timestamp:stamp];
    };
#else
    _pad.began = ^(GestureWindow *w, double stamp) { [owner tapped:w timestamp:stamp]; };
#endif
    _output = [UIScrollView new];
    for (UIView *v in @[_button, _pad, _output]) {
        v.translatesAutoresizingMaskIntoConstraints = NO;
        [self.view addSubview:v];
    }
#if CHECK27_DRAG_TIMING
    _report = label(@"点开始，等提示后在深色区域用一根手指来回滑动约 3 秒，松手查看统计。", UIFontTextStyleBody);
    UILabel *scope = label(@"只计一次单指滑动。色块按派发次数换位，不记录位置。一次只画一张。"
                           @"等待时只留最新有效移动，排队满 50 ms 作废。只计应用合并，不含系统合并。"
                           @"输入连续子集要求两次所选移动之间的窗口移动间隔和末次等候均不超过 12.5 ms，且无输入异常或排队超期。"
                           @"呈现回调含调度等待，时间为零可能未显示。间隔含手指停顿和应用等待。"
                           @"各段不能相加，不能证明实际掉帧、屏幕发光时间或触控物理延迟。", UIFontTextStyleFootnote);
#else
    _report = label(@"点开始，等提示后用一根手指间隔点上方深色区域。每次受理最多提交一次色块变化。", UIFontTextStyleBody);
    UILabel *scope = label(@"只计本窗口触摸区的单指按下，不记录位置。每轮最多 12 张，前一张收尾后再点。"
                           @"呈现回调含调度等待，呈现时间为零可能未显示或被跳过。"
                           @"两段计时不能相加，不能证明屏幕实际显示或手指到屏幕发光的延迟。", UIFontTextStyleFootnote);
#endif
    scope.textColor = UIColor.secondaryLabelColor;
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label(CHECK27_DRAG_TIMING ? @"滑动与色块" : @"触摸与色块", UIFontTextStyleTitle2), _report, scope]];
    body.axis = UILayoutConstraintAxisVertical;
    body.spacing = 12;
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [_output addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _output.contentLayoutGuide;
    NSLayoutConstraint *width = [_pad.widthAnchor constraintEqualToConstant:344];
    width.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_button.topAnchor constraintEqualToAnchor:safe.topAnchor constant:12],
        [_button.centerXAnchor constraintEqualToAnchor:safe.centerXAnchor],
        [_button.widthAnchor constraintEqualToAnchor:_pad.widthAnchor],
        [_button.heightAnchor constraintEqualToConstant:50],
        [_pad.centerXAnchor constraintEqualToAnchor:safe.centerXAnchor],
        [_pad.topAnchor constraintEqualToAnchor:_button.bottomAnchor constant:16],
        [_pad.widthAnchor constraintLessThanOrEqualToAnchor:safe.widthAnchor constant:-32], width,
        [_pad.heightAnchor constraintEqualToAnchor:_pad.widthAnchor multiplier:1./4],
        [_output.topAnchor constraintEqualToAnchor:_pad.bottomAnchor constant:12],
        [_output.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_output.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_output.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_output.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:8],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-16],
        [body.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:20],
        [body.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-20]
    ]];
    if (sessionHeld) {
        _button.enabled = NO;
        _report.text = @"前一次工作未确认收尾，请完全退出应用再重开。";
    }
    (void)cool();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:name object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (BOOL)visible {
    GestureWindow *w = _window;
    return w && _scene && _screen && w == self.viewIfLoaded.window && w.windowScene == _scene &&
        _scene.screen == _screen && _scene.activationState == UISceneActivationStateForegroundActive &&
        w.isKeyWindow && !w.hidden && w.alpha > .99 && w.rootViewController == self && !self.presentedViewController &&
        !self.viewIfLoaded.hidden && self.viewIfLoaded.alpha > .99 && _button.window == w && !_button.hidden &&
        _pad.window == w && !_pad.hidden && _pad.alpha > .99 && CGRectEqualToRect(self.view.bounds, _bounds) &&
        CGRectEqualToRect(_pad.frame, _frame) && _frame.size.width >= 128 && _frame.size.height >= 32 &&
        CGRectContainsRect(self.view.safeAreaLayoutGuide.layoutFrame,_frame) &&
        CGRectContainsRect(self.view.safeAreaLayoutGuide.layoutFrame,_button.frame) &&
        (!_layer || (_layer.superlayer == _pad.layer && !_layer.hidden &&
                     CGRectEqualToRect(_layer.frame,_pad.bounds)));
}

- (void)finish:(NSString *)reason lost:(BOOL)lost {
    GestureWork *s = self.round;
    if (!s) return;
    atomic_store(&s->cancelled, true);
    self.round = nil;
    _window.measuring = NO;
#if CHECK27_DRAG_TIMING
    _window.multiple = nil;
    G184End(&_stroke, CACurrentMediaTime());
#endif
    _pad.userInteractionEnabled = NO;
    [_layer removeFromSuperlayer];
    _layer = nil;
    G81Finish(&_stats, lost, CACurrentMediaTime());
    // G81Finish closes the statistics even when a worker or GPU has yet to reply.
    sessionHeld = _preparing || _token != 0;
    _button.enabled = !sessionHeld;
    [_button setTitle:sessionHeld ? @"已有工作未确认" : @"重新检查 6 秒" forState:UIControlStateNormal];
#if CHECK27_DRAG_TIMING
    _report.text = [NSString stringWithFormat:@"%@\n窗口移动 %u · 渲染提交 %u\nGPU 完成 %u · 呈现回调 %u\n%@%@",
        reason, _stroke.moves, _commits, _gpu, _handlers, G184Report(&_stroke, &_stats),
        sessionHeld ? @"\n有工作未确认收尾。请完全退出再重开。" : @""];
#else
    _report.text = [NSString stringWithFormat:@"%@\n窗口单指候选 %u · 渲染提交 %u\nGPU 完成 %u · 呈现回调 %u\n%@%@",
        reason, _beginnings, _commits, _gpu, _handlers, G81Report(&_stats),
        sessionHeld ? @"\n有工作未确认收尾。请完全退出再重开。" : @""];
#endif
    [_output setContentOffset:CGPointZero animated:NO];
}

- (BOOL)current:(GestureWork *)s {
    if (!s || self.round != s) return NO;
    if (![self visible]) [self finish:@"窗口或触摸区已变化" lost:YES];
    else if (atomic_load(&s->cancelled) || !cool()) [self finish:@"温控中止" lost:NO];
    else if (!allowed(s)) [self finish:@"计时结束或时钟异常" lost:NO];
    return self.round == s;
}

// Each callback is independent. Either Metal handler can precede commit's return.
- (void)result:(GestureWork *)s token:(unsigned)token kind:(unsigned)kind error:(NSString *)error
     presented:(double)presented encoded:(double)encoded handled:(double)handled {
    if (![self current:s]) return;
    double now = CACurrentMediaTime();
    if (kind == G81Sent) G81Submit(&_stats,token,!error,now);
    else if (kind == G81GPU) G81Completed(&_stats,token,!error,now);
    else G81Presented(&_stats,token,presented,encoded,handled,now);
    // Count a callback only if this exact signal passed the main-thread
    // deadline. A zero presentedTime is still a callback, not a valid pair.
    if (token && token <= G81Limit && _token == token && !(_seen & kind) && (_stats.samples[token-1].signals & kind)) {
        if (kind == G81Sent && !error) ++_commits;
        if (kind == G81GPU && !error) ++_gpu;
        if (kind == G81Shown) ++_handlers;
        _seen |= kind;
        if ((kind == G81Sent && error) || _seen == G81All) _token = 0;
    }
    // A stale duplicate, even a failed one, cannot stop a newer submission.
    if (_stats.stopped)
        [self finish:error ?: @"本轮已结束" lost:NO];
#if CHECK27_DRAG_TIMING
    else if (!_token)
        [self drain:s];
#endif
}

#if CHECK27_DRAG_TIMING
- (void)contact:(GestureWindow *)w phase:(UITouchPhase)phase timestamp:(double)stamp {
    GestureWork *s = self.round;
    if (w != _window || !_layer || ![self current:s]) return;
    if (phase == UITouchPhaseBegan) {
        if (!G184Begin(&_stroke, &_stats, w.entered, w.uptime, stamp))
            [self finish:@"起点无效或重复按下" lost:NO];
        return;
    }
    if (!_stroke.begun || phase == UITouchPhaseCancelled) {
        [self finish:@"触摸中断或非单指输入" lost:NO];
        return;
    }
    if (phase == UITouchPhaseEnded) {
        w.measuring = NO;
        G184End(&_stroke, CACurrentMediaTime());
    } else if (phase == UITouchPhaseMoved) {
        G184Move(&_stroke, &_stats, w.entered, w.uptime, stamp);
        if (_stats.stopped) { [self finish:@"采样已结束" lost:NO]; return; }
    }
    [self drain:s];
}
#endif

// Both modes issue one request through the same serial submission path.
#if CHECK27_DRAG_TIMING
- (void)drain:(GestureWork *)s
#else
- (void)tapped:(GestureWindow *)w timestamp:(double)stamp
#endif
{
#if CHECK27_DRAG_TIMING
    if (_token || ![self current:s]) return;
    if (_stroke.ended) { [self finish:@"已松手" lost:NO]; return; }
    unsigned token = G184Next(&_stroke, &_stats, CACurrentMediaTime());
#else
    GestureWork *s = self.round;
    if (w != _window || !_layer || ![self current:s]) return;
    G81Count(&_beginnings);
    unsigned token = G81Tap(&_stats, w.entered, w.uptime, stamp);
#endif
    if (_stats.stopped) { [self finish:@"采样已结束" lost:NO]; return; }
    if (!token) return;
    if (_token) { [self finish:@"上一张仍未收尾" lost:NO]; return; }
    _token = token;
    _seen = 0;
    CAMetalLayer *layer = _layer;
    __weak GestureController *owner = self;
    __weak GestureWork *weakWork = s;
    dispatch_async(_worker, ^{
        @autoreleasepool {
            NSString *error = submit(s, layer, token, ^(double t, double encoded, double handled) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    [owner result:weakWork token:token kind:G81Shown error:nil
                         presented:t encoded:encoded handled:handled];
                });
            }, ^(id<MTLCommandBuffer> cmd) {
                BOOL ok = cmd.status == MTLCommandBufferStatusCompleted && !cmd.error;
                dispatch_async(dispatch_get_main_queue(), ^{
                    [owner result:weakWork token:token kind:G81GPU error:ok ? nil : @"GPU 命令失败"
                         presented:0 encoded:0 handled:0];
                });
            });
            dispatch_async(dispatch_get_main_queue(), ^{
                [owner result:weakWork token:token kind:G81Sent error:error presented:0 encoded:0 handled:0];
            });
        }
    });
}

- (void)ready:(GestureWork *)s error:(NSString *)error {
    if (self.round != s) return;
    _preparing = NO;
    if (![self current:s]) return;
    if (error) { [self finish:error lost:NO]; return; }
    _layer = [CAMetalLayer layer];
    if (!_layer) { [self finish:@"无法创建图层" lost:NO]; return; }
    _layer.device = s->device;
    _layer.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _layer.framebufferOnly = NO;
    _layer.allowsNextDrawableTimeout = YES;
    _layer.frame = _pad.bounds;
    _layer.drawableSize = CGSizeMake(PadW,PadH);
    [_pad.layer addSublayer:_layer];
    if (![self current:s]) return;
    _window.measuring = YES;
    _pad.userInteractionEnabled = YES;
#if CHECK27_DRAG_TIMING
    __weak GestureController *owner = self;
    _window.multiple = ^{ [owner finish:@"检测到多点，停止单指检查" lost:NO]; };
    _report.text = @"请用一根手指在深色区域来回滑动约 3 秒后松手，观察色块是否换位。";
#else
    _report.text = @"现在用一根手指点上方深色区域。每次间隔约半秒，观察色块的位置和颜色。";
#endif
}

- (void)toggle {
    if (self.round) { [self finish:@"已手动停止" lost:NO]; return; }
    if (sessionHeld) return;
    if (![self.viewIfLoaded.window isKindOfClass:GestureWindow.class]) return;
    _window = (GestureWindow *)self.viewIfLoaded.window;
    _scene = _window.windowScene;
    _screen = _scene.screen;
    _bounds = self.view.bounds;
    _frame = _pad.frame;
    if (![self visible] || !cool()) { _report.text = @"请确认完整可见、处于前台且温度合适。"; return; }
    GestureWork *s = [GestureWork new];
    if (!s) { _report.text = @"资源不足"; return; }
    atomic_init(&s->cancelled, false);
    s->start = CACurrentMediaTime();
    _stats = (Check27GestureStats){0};
    if (!G81Start(&_stats, s->start, NSProcessInfo.processInfo.systemUptime)) {
        _report.text = @"计时不可用";
        return;
    }
    sessionHeld = YES;
    self.round = s;
    _preparing = YES;
    _token = _seen = 0;
#if CHECK27_DRAG_TIMING
    _commits = _gpu = _handlers = 0;
    _stroke = (G184Stroke){0};
#else
    _beginnings = _commits = _gpu = _handlers = 0;
#endif
    [_button setTitle:@"停止并查看统计" forState:UIControlStateNormal];
    _report.text = @"正在准备色块…";
    [_output setContentOffset:CGPointZero animated:NO];
    __weak GestureController *owner = self;
    __weak GestureWork *weakWork = s;
    double left = s->start + G81DurationSeconds - CACurrentMediaTime();
    if (!isfinite(left) || left <= 0 || left > G81DurationSeconds) {
        _preparing = NO;
        [self finish:@"计时异常" lost:NO];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(left*NSEC_PER_SEC)),dispatch_get_main_queue(),^{
        GestureWork *active = weakWork;
        if (active && owner.round == active) [owner finish:@"6 秒已到" lost:NO];
    });
    dispatch_async(_worker, ^{
        @autoreleasepool {
            NSString *error = prepare(s);
            dispatch_async(dispatch_get_main_queue(), ^{ [owner ready:s error:error]; });
        }
    });
}

- (void)inactive { [self finish:@"离开前台" lost:YES]; }
- (void)lost:(NSNotification *)note { if (note.object == _window) [self inactive]; }
- (void)thermal:(NSNotification *)note {
    GestureWork *s = self.round;
    if (!s || cool()) return;
    atomic_store(&s->cancelled, true);
    if (NSThread.isMainThread) [self finish:@"温控中止" lost:NO];
    else dispatch_async(dispatch_get_main_queue(), ^{
        if (self.round == s) [self finish:@"温控中止" lost:NO];
    });
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (self.round && ![self visible]) [self finish:@"布局已变化" lost:YES];
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self finish:@"内存压力中止" lost:NO]; [super didReceiveMemoryWarning]; }
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[GestureWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [GestureController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(GestureController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(GestureController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(GestureController *)self.window.rootViewController inactive]; self.window = nil; }
@end
@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate @end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
