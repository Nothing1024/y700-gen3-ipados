// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import "Checks.h"
#import "Check27Drag.h"
#import "Check27Power.h"
#import "Check27Text.h"
#if TARGET_OS_IOS
#import "Check27Present.h"
#define TB_CHECK_RESUME_IMPLEMENTATION
#import "Check27Resume.h"
#endif
#define TB_CHECK_PATH_IMPLEMENTATION
#import "CheckPath27.h"
#ifndef CHECK27_PREVIEW
#define CHECK27_PREVIEW 0
#endif
#ifdef CHECK27_PATH183
#if CHECK27_PATH183 != 1 || !TARGET_OS_IOS || CHECK27_PREVIEW
#error "The manual path watch requires the ordinary Check27 iOS app"
#endif
#import "CheckPath183.h"
#endif
#ifndef CHECK27_PREVIEW_AHEAD
#define CHECK27_PREVIEW_AHEAD 0
#endif
#if CHECK27_PREVIEW_AHEAD && (CHECK27_PREVIEW_AHEAD != 1 || !CHECK27_PREVIEW || !CHECK27_PREVIEW_LOCAL || \
    !CHECK27_PREVIEW_FULL_RES || !TB_AV_LOCAL || CHECK27_PREVIEW_METAL)
#error "One-frame lookahead is only supported for the local full-size CPU preview"
#endif
#if CHECK27_PREVIEW
#import "Preview.h"
#import "PreviewMetrics.h"
#import "PreviewVT.h"
#if CHECK27_PREVIEW_AHEAD
#import "PreviewAhead107.h"
_Static_assert((unsigned)PreviewFrames == P107Clip && PreviewFrames * PreviewClips == P107Total,
               "Expected two 30-frame clips");
@interface PreviewRound107 : NSObject {
@public
    PreviewFlow107 flow;
}
@end
@implementation PreviewRound107 @end
#endif
#if CHECK27_PREVIEW_RENDERER
#import "Check27Renderer.h"
#endif
#if TARGET_OS_IOS
// Construct a detached still on the serial worker. Only UIKit needs the main queue.
static id vtStillImage(NSData *rgba) {
    if (rgba.length != VTStillBytes) return nil;
    CGDataProviderRef data = CGDataProviderCreateWithCFData((__bridge CFDataRef)rgba);
    if (!data) return nil;
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image = space ? CGImageCreate(VTStillWidth, VTStillHeight, 8, 32, 4 * VTStillWidth, space,
        kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big, data, NULL, false,
        kCGRenderingIntentDefault) : NULL;
    if (space) CGColorSpaceRelease(space);
    CGDataProviderRelease(data);
    return CFBridgingRelease(image);
}
#endif
#if CHECK27_PREVIEW_LOCAL
#import "TbFrameLocal27.h"
#endif
#include <math.h>
#endif

static BOOL cool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}

// Count only direct touch transitions delivered to this window. No coordinates or event history.
@interface TouchWindow : UIWindow
@property(nonatomic, weak) UILabel *summary;
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
@property(nonatomic, weak) Check27ResumeRun *resumeRun;
#endif
- (void)setTouchForeground:(BOOL)active;
- (void)syncGeometry:(BOOL)count;
@end

#if TARGET_OS_IOS
#import "Check27Touch.h"
#endif

static double touchEntryTime(void) {
#if TARGET_OS_IOS
    // UITouch.timestamp and UIEvent.timestamp both document this same awake clock.
    return NSProcessInfo.processInfo.systemUptime;
#else
    return CACurrentMediaTime();
#endif
}

// One observation per window event containing a direct phase change.
// Window arrival includes upstream delivery. Move gaps can include a pause.
typedef struct {
    double sum, peak;
    unsigned count;
} TouchSpan;
typedef struct {
    TouchSpan age, gap;
    double last;
    unsigned skipped;
    BOOL moving;
} TouchTimes;

static void addSpan(TouchSpan *s, double ms) {
    s->sum += ms;
    if (ms > s->peak) s->peak = ms;
    ++s->count;
}

static void recordTouchTime(TouchTimes *s, double stamp, double entry, double since, BOOL moveOnly) {
    const double age = (entry - stamp) * 1000.;
    const double gap = (stamp - s->last) * 1000.;
    if (!(since > 0 && stamp >= since && stamp > s->last && stamp <= entry && age <= 1000. &&
          __builtin_isfinite(age) && __builtin_isfinite(gap))) {
        ++s->skipped;
        s->moving = NO;
        return;
    }
    addSpan(&s->age, age);
    if (moveOnly && s->moving) addSpan(&s->gap, gap);
    s->last = stamp;
    s->moving = moveOnly;
}

static NSString *spanText(TouchSpan s) {
    if (!s.count) return @"—";
    return [NSString stringWithFormat:@"%u 次  均 %.1f  峰 %.1f ms", s.count, s.sum / s.count, s.peak];
}

@implementation TouchWindow {
    TouchTimes _times;
#if TARGET_OS_IOS
    Check27Touch _delivery;
#endif
    double _activeSince;
    unsigned _began, _moved, _ended, _cancelled, _peak;
    unsigned _live, _turns, _resizes;
    UIInterfaceOrientation _orientation;
    CGSize _size;
    BOOL _foreground, _resizing, _tracking;
}
- (void)refreshTouchSummary {
    NSString *direction = @"方向未知";
    switch (_orientation) {
        case UIInterfaceOrientationPortrait: direction = @"竖屏"; break;
        case UIInterfaceOrientationPortraitUpsideDown: direction = @"倒竖屏"; break;
        case UIInterfaceOrientationLandscapeLeft: direction = @"左横屏"; break;
        case UIInterfaceOrientationLandscapeRight: direction = @"右横屏"; break;
        default: break;
    }
    NSString *live = _tracking ? [NSString stringWithFormat:@"%u", _live] : @"—";
    NSString *delivery = @"";
#if TARGET_OS_IOS
    const Check27TouchAges a = _delivery.ages;
    delivery = [NSString stringWithFormat:
        @"\n累计触点到窗 %u 次    ≥8/16/33 ms  %u/%u/%u    略 %u"
         "\n触点数不符 %u 批    中断时在按 %u 指",
        a.count, a.at8, a.at16, a.at33, a.skipped, _delivery.mismatches, _delivery.interrupted];
#endif
    self.summary.text = [NSString stringWithFormat:
        @"在按 %@ 指    峰值 %u 指    取消 %u\n按下 %u    移动 %u    抬起 %u\n界面%@    转向 %u    尺寸变化 %u"
         "\n本次事件到窗口  %@    跳过 %u\n相邻移动间隔  %@%@",
        live, _peak, _cancelled, _began, _moved, _ended, direction, _turns, _resizes,
        spanText(_times.age), _times.skipped, spanText(_times.gap), delivery];
}
- (void)setSummary:(UILabel *)summary {
    _summary = summary;
    [self refreshTouchSummary];
}
- (void)syncGeometry:(BOOL)count {
    UIWindowSceneGeometry *g = self.windowScene.effectiveGeometry;
    CGSize size = g ? g.coordinateSpace.bounds.size : CGSizeZero;
    BOOL turn = _orientation != g.interfaceOrientation;
    BOOL resize = !CGSizeEqualToSize(_size, size);
    if (count && !turn && !resize && _resizing == g.isInteractivelyResizing) return;
    if (count && _foreground && self.isKeyWindow) {
        if (turn && _orientation != UIInterfaceOrientationUnknown &&
            g.interfaceOrientation != UIInterfaceOrientationUnknown) ++_turns;
        if (resize && _size.width > 0 && _size.height > 0 && size.width > 0 && size.height > 0) ++_resizes;
    }
    _orientation = g.interfaceOrientation;
    _size = size;
    _resizing = g.isInteractivelyResizing;
    // An interrupted gesture may never deliver a terminal phase. Wait for a fresh begin.
#if TARGET_OS_IOS
    Check27TouchInterrupt(&_delivery, _tracking ? _live : 0);
#endif
    _tracking = NO;
    _live = 0;
    _times = (TouchTimes){0};
    _activeSince = _foreground && self.isKeyWindow && !_resizing ? touchEntryTime() : 0;
    [self refreshTouchSummary];
}
- (void)setTouchForeground:(BOOL)active {
    _foreground = active;
    [self syncGeometry:NO];
}
- (void)becomeKeyWindow {
    [super becomeKeyWindow];
    [self syncGeometry:NO];
}
- (void)resignKeyWindow {
    [super resignKeyWindow];
    [self syncGeometry:NO];
}
- (void)sendEvent:(UIEvent *)event {
    if (event.type == UIEventTypeTouches) {
        const double entry = touchEntryTime();
        const double eventTime = event.timestamp;
        const BOOL active = _foreground && self.isKeyWindow && !_resizing;
#if TARGET_OS_IOS
        Check27TouchBatch batch = {0};
#endif
        unsigned live = 0;
        BOOL begin = NO, moved = NO, refresh = NO;
        for (UITouch *touch in [event touchesForWindow:self]) {
            if (touch.type != UITouchTypeDirect) continue;
            const NSInteger phase = touch.phase;
#if TARGET_OS_IOS
            if (active) {
                if (phase == UITouchPhaseBegan || phase == UITouchPhaseMoved || phase == UITouchPhaseEnded)
                    Check27TouchAdd(&batch, touch.timestamp, entry, _activeSince, _delivery.lastEvent,
                                    phase == UITouchPhaseBegan);
                if (phase == UITouchPhaseEnded || phase == UITouchPhaseCancelled) ++batch.stopped;
            }
#endif
            switch (phase) {
                case UITouchPhaseBegan: ++_began; ++live; begin = refresh = YES; break;
                case UITouchPhaseMoved: ++_moved; ++live; moved = YES; break;
                case UITouchPhaseStationary: ++live; break;
                case UITouchPhaseEnded: ++_ended; refresh = YES; break;
                case UITouchPhaseCancelled: ++_cancelled; refresh = YES; break;
                default: break;
            }
        }
        // A malformed batch cannot replace the active finger count. Preserve
        // same-timestamp cancellations and late, ordered releases.
        const BOOL stale = !__builtin_isfinite(eventTime) || !__builtin_isfinite(entry) ||
                           eventTime > entry || eventTime < _activeSince || eventTime < _times.last;
#if TARGET_OS_IOS
        const BOOL usable = active && Check27TouchCommit(&_delivery, batch, _live, live,
                                                         eventTime, entry, _activeSince);
#else
        const BOOL usable = !stale;
#endif
        if (begin && active) {
            // A queued begin cannot restart a completed or interrupted gesture.
            if (!_live && !usable) {
                ++_times.skipped;
            } else {
                if (!_live) _times = (TouchTimes){0};
                _tracking = YES;
            }
        }
        if (_tracking && (_live || (begin && usable))) {
            if (refresh || moved) {
                recordTouchTime(&_times, eventTime, entry, _activeSince,
                                moved && !refresh && live == _live);
                if (!live && !stale) _times.last = 0;
            } else if (live) {
                _times.moving = NO;
            }
            if (!stale && (live || refresh) && _live != live) {
                _live = live;
                // Count the accepted snapshot even if its timestamp is ineligible for latency.
                if (active && _live > _peak) _peak = _live;
                refresh = YES;
            }
        }
        if (refresh) [self refreshTouchSummary];
    }
    [super sendEvent:event];
}
@end

static UILabel *label(NSString *text, UIFontTextStyle style) {
    UILabel *l = [UILabel new];
    l.font = [UIFont preferredFontForTextStyle:style];
    l.adjustsFontForContentSizeCategory = YES;
    l.numberOfLines = 0;
    l.text = text;
    return l;
}

static NSString *pathSummary(TBPathResult27 result) {
    NSString *route;
    switch (result.state) {
        case TBPathSatisfied27: route = @"有可用路径"; break;
        case TBPathUnsatisfied27: route = @"暂无可用路径"; break;
        case TBPathOnDemand27: route = @"按需连接，未发起连接"; break;
        case TBPathInactive27: return @"窗口未激活，路径未测。";
        case TBPathTimeout27: return @"两秒内未收到路径信息。";
        default: return @"系统路径信息缺测。";
    }
    return [NSString stringWithFormat:@"上次检查的默认路径（不自动刷新）\n%@    使用 Wi-Fi %@\nIPv4 %@    IPv6 %@    DNS 配置 %@",
            route, result.usesWiFi ? @"是" : @"否", result.ipv4 ? @"支持" : @"不支持",
            result.ipv6 ? @"支持" : @"不支持", result.dns ? @"有" : @"无"];
}

@interface Controller : UIViewController <UIScrollViewDelegate>
@property(atomic) BOOL running;
#ifdef CHECK27_PATH183
// Thermal notifications may arrive off the main thread.
@property(atomic, strong) TBPathWatch183 *watch183;
#endif
@property(atomic, strong) NSProgress *imageRun;
@property(atomic, strong) NSProgress *textRun;
#if CHECK27_PREVIEW
@property(atomic) BOOL previewing;
@property(atomic, strong) NSProgress *vtRun;
#if CHECK27_PREVIEW_LOCAL
@property(atomic, strong) NSProgress *localRun;
#endif
#endif
- (void)inactive;
@end

@implementation Controller {
    UILabel *_touch, *_timing, *_status;
    UIButton *_run;
    UILabel *_power, *_route;
    BOOL _powerPendingOrShown;
    UIButton *_observe;
    TBCheckPath27 *_path;
#ifdef CHECK27_PATH183
    UILabel *_watchText183;
    UIButton *_watchButton183;
#endif
    NSArray<NSString *> *_names;
    NSMutableArray<UILabel *> *_rows;
    CADisplayLink *_link;
    Frames _frames;
    Check27Drag _drag;
    __weak UIScreen *_dragScreen;
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    Check27ResumeRun *_resume;
    UIButton *_resumeButton;
    UILabel *_resumeStatus;
    NSString *_lastResumeReport;
#endif
#if TARGET_OS_IOS
    Check27Present *_present;
    UIButton *_presentButton;
    UIView *_presentHost;
    UILabel *_presentStatus;
    __weak UIScrollView *_presentScroll;
#endif
    dispatch_queue_t _work;
    dispatch_group_t _jobs;
    BOOL _observersInstalled;
    UIButton *_textButton;
    UILabel *_textSample, *_textStatus;
    __weak UIWindow *_textWindow;
    __weak UIWindowScene *_textScene;
    BOOL _textRestoreRun;
#if CHECK27_PREVIEW
    BOOL _textRestorePlay, _textRestoreVT;
    UIButton *_vtButton;
    UILabel *_vtStatus, *_vtRows[2];
#if CHECK27_PREVIEW_RENDERER
    Check27Renderer *_renderer;
    UIView *_rendererHost;
    UIButton *_rendererButton;
    UISegmentedControl *_rendererChoice;
    UILabel *_rendererHint, *_rendererRows[3];
    unsigned _rendererTried;
#endif
#if TARGET_OS_IOS
    UIImageView *_vtStill;
#endif
    __weak UIWindow *_vtWindow;
    __weak UIWindowScene *_vtScene;
    BOOL _vtTried, _vtRestoreRun, _vtRestorePlay;
    double _vtDeadline;
    unsigned _vtPassed;
    UIButton *_play;
    UIImageView *_screen;
    UILabel *_progress;
    __weak UIScrollView *_previewScroll;
    NSLayoutConstraint *_previewFit;
    BOOL _previewUserScrolled;
    BOOL _restoreRun, _played;
    unsigned _accepted;
    CADisplayLink *_previewLink;
    dispatch_semaphore_t _previewAck;
#if CHECK27_PREVIEW_AHEAD
    PreviewRound107 *_round107;
#endif
    id _pendingImage;
    PreviewSample _pendingSample;
    PreviewMetrics _previewMetrics;
#if CHECK27_PREVIEW_LOOP
    PreviewSeries _series;
#endif
    double _previewDeadline, _nextTarget;
    __weak UIWindow *_previewWindow;
    __weak UIWindowScene *_previewScene;
#endif
}

- (void)viewDidLoad {
    [super viewDidLoad];
    // A cancelled framework call can still occupy the worker.
    _work = dispatch_queue_create("check27.work", DISPATCH_QUEUE_SERIAL);
    _jobs = dispatch_group_create();
    self.view.backgroundColor = UIColor.systemGroupedBackgroundColor;
    _touch = label(@"等待手指触控", UIFontTextStyleFootnote);
    _timing = label(@"上下滑动以记录显示回调间隔", UIFontTextStyleSubheadline);
    _status = label(@"图像检查每次打开限一轮，结果只在本页显示。", UIFontTextStyleFootnote);
    UIButtonConfiguration *config = UIButtonConfiguration.filledButtonConfiguration;
    config.title = @"检查图像、视频和 GPU";
    config.buttonSize = UIButtonConfigurationSizeLarge;
    _run = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_run addTarget:self action:@selector(check) forControlEvents:UIControlEventTouchUpInside];
    UIScrollView *scroll = [UIScrollView new];
    scroll.delegate = self;
    UIStackView *outer = [[UIStackView alloc] initWithArrangedSubviews:@[_touch, _timing, scroll]];
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label(@"TB321FU  ·  前台检测", UIFontTextStyleTitle1), _run, _status]];
    // The stripe labels are passive. Allow their containing views to receive multiple fingers.
    scroll.multipleTouchEnabled = YES;
    body.multipleTouchEnabled = YES;
    for (UIStackView *stack in @[outer, body]) {
        stack.translatesAutoresizingMaskIntoConstraints = NO;
        stack.axis = UILayoutConstraintAxisVertical;
        stack.spacing = 12;
    }
    [self.view addSubview:outer];
    [scroll addSubview:body];
    if (!_observersInstalled) {
        // NSProcessInfo requires a read before the first thermal registration below.
        (void)NSProcessInfo.processInfo.thermalState;
        NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
        [center addObserver:self selector:@selector(windowLost:) name:UIWindowDidResignKeyNotification object:nil];
        [center addObserver:self selector:@selector(windowLost:) name:UIWindowDidBecomeHiddenNotification object:nil];
        [center addObserver:self selector:@selector(imageThermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
    }
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [outer.topAnchor constraintEqualToAnchor:safe.topAnchor constant:12],
        [outer.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [outer.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor constant:20],
        [outer.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor constant:-20],
        [body.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor],
        [body.leadingAnchor constraintEqualToAnchor:content.leadingAnchor],
        [body.trailingAnchor constraintEqualToAnchor:content.trailingAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-16]
    ]];
    UIButtonConfiguration *info = UIButtonConfiguration.tintedButtonConfiguration;
    info.title = @"查看电量与网络路径";
    _observe = [UIButton buttonWithConfiguration:info primaryAction:nil];
    [_observe addTarget:self action:@selector(observeOnce) forControlEvents:UIControlEventTouchUpInside];
    _power = label(@"每次点按读取一次电池、节能和热状态。", UIFontTextStyleFootnote);
    _route = label(@"等待检查系统路径。", UIFontTextStyleFootnote);
    [body addArrangedSubview:_observe];
    [body addArrangedSubview:_power];
    [body addArrangedSubview:_route];
    [body addArrangedSubview:label(@"切换网络或 Wi-Fi 重连后请再次点按。仅读取路径状态，不发起联网请求。未测互联网可达性。", UIFontTextStyleCaption1)];
#ifdef CHECK27_PATH183
    _watchButton183 = [UIButton buttonWithType:UIButtonTypeSystem];
    [_watchButton183 setTitle:@"观察默认与 Wi-Fi 路径（最多 12 秒）" forState:UIControlStateNormal];
    [_watchButton183 addTarget:self action:@selector(togglePath183) forControlEvents:UIControlEventTouchUpInside];
    _watchText183 = label(@"等待点按。", UIFontTextStyleFootnote);
    [body addArrangedSubview:_watchButton183];
    [body addArrangedSubview:_watchText183];
    [body addArrangedSubview:label(@"每路等待首个回调 2 秒。只显示本次系统路径及变化，未测 Wi-Fi 接入、实际重连或互联网可达性。", UIFontTextStyleCaption1)];
#endif
#if CHECK27_PREVIEW
    _previewScroll = scroll;
    [self addPreviewTo:body];
    [self addVTTo:body];
#if CHECK27_PREVIEW_RENDERER
    [self addRendererTo:body];
#endif
#endif
    _names = @[@"直接分配 16 KiB", @"BGRA · 默认", @"BGRA · 请求共享",
               @"420v · 默认", @"420v · 请求共享", @"H.264 · 首帧", @"HEVC · 首帧",
               @"Metal · 复制 32 KiB", @"BGRA · 仅 Metal 兼容", @"BGRA · Metal 兼容并请求共享"];
    _rows = [NSMutableArray array];
    for (NSString *name in _names) {
        if (_rows.count == BaseCheckCount) {
            [body addArrangedSubview:label(@"BGRA 分配对照", UIFontTextStyleTitle2)];
            [body addArrangedSubview:label(@"返回 0 表示创建调用成功。缓冲、IOSurface 和布局用 1 表示符合，0 表示缺少或不符。仅第二项要求有 IOSurface。",
                                           UIFontTextStyleFootnote)];
        }
        UILabel *row = label([name stringByAppendingString:@"    未测"], UIFontTextStyleBody);
        [_rows addObject:row];
        [body addArrangedSubview:row];
    }
    [self addTextTo:body];
    _observersInstalled = YES;
#if TARGET_OS_IOS
    [self addPresentTo:body scroll:scroll];
#endif
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [self addResumeTo:body];
#endif
    [body addArrangedSubview:label(@"滚动区", UIFontTextStyleTitle2)];
    [body addArrangedSubview:label(@"在色条上滑动，全部松手后看「在按」是否回到 0。转向、调整窗口或失焦后显示 —，请重新按下。", UIFontTextStyleBody)];
    NSArray<UIColor *> *colors = @[UIColor.systemBlueColor, UIColor.systemTealColor, UIColor.systemIndigoColor];
    for (unsigned i = 0; i < 30; ++i) {
        UILabel *stripe = label([NSString stringWithFormat:@"    %02u", i+1], UIFontTextStyleHeadline);
        stripe.backgroundColor = [colors[i % 3] colorWithAlphaComponent:0.14];
        [stripe.heightAnchor constraintGreaterThanOrEqualToConstant:60].active = YES;
        [body addArrangedSubview:stripe];
    }
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    ((TouchWindow *)self.view.window).summary = _touch;
}

#ifdef TB_CHECK_RESUME_IMPLEMENTATION
- (void)addResumeTo:(UIStackView *)body {
    UIButtonConfiguration *config = UIButtonConfiguration.tintedButtonConfiguration;
    config.title = @"记录下次返回首拍";
    _resumeButton = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_resumeButton addTarget:self action:@selector(toggleResume) forControlEvents:UIControlEventTouchUpInside];
    _resumeStatus = label(@"手动开启，再离开并返回本窗口。只测一次，等待时可取消。", UIFontTextStyleFootnote);
    [body addArrangedSubview:_resumeButton];
    [body addArrangedSubview:_resumeStatus];
    [body addArrangedSubview:label(@"从场景激活到显示回调入口。未测系统唤醒、触控或真实画面显示。", UIFontTextStyleCaption1)];
}

- (BOOL)resumeIdle {
    if (_link || _path || _present || self.running || self.textRun || !_observe.enabled ||
        _presentScroll.dragging || _presentScroll.decelerating || dispatch_group_wait(_jobs, DISPATCH_TIME_NOW))
        return NO;
#if CHECK27_PREVIEW
    if (self.previewing || self.vtRun) return NO;
#if CHECK27_PREVIEW_RENDERER
    if (_renderer) return NO;
#endif
#if CHECK27_PREVIEW_LOCAL
    if (self.localRun || tb_frame_local_busy()) return NO;
#endif
#endif
    return YES;
}

- (void)toggleResume {
    if (_resume) { [_resume stop:C63Manual]; return; }
    TouchWindow *window = (TouchWindow *)self.viewIfLoaded.window;
    if (!window || window.rootViewController != self || window.resumeRun) return;
    Check27ResumeRun *run = [Check27ResumeRun new];
    __weak Controller *weakSelf = self;
    __weak TouchWindow *original = window;
    __weak Check27ResumeRun *attempt = run;
    BOOL armed = [run armInView:self.viewIfLoaded idle:^BOOL {
        Controller *owner = weakSelf;
        return owner && original.rootViewController == owner && [owner resumeIdle];
    } finish:^(NSString *report) {
        Controller *owner = weakSelf;
        if (!owner || !owner->_resume || owner->_resume != attempt) return;
        if (original.resumeRun == attempt) original.resumeRun = nil;
        owner->_resume = nil;
        UIButtonConfiguration *done = owner->_resumeButton.configuration;
        done.title = @"记录下次返回首拍";
        owner->_resumeButton.configuration = done;
        owner->_lastResumeReport = [report copy];
        owner->_resumeStatus.text = report;
    }];
    if (!armed) {
        NSString *tip = @"未开启。请保持窗口可见，等滚动及其他检查结束且温度正常后再试。";
        _resumeStatus.text = _lastResumeReport ?
            [NSString stringWithFormat:@"%@\n上次观察（未更新）\n%@", tip, _lastResumeReport] : tip;
        return;
    }
    _lastResumeReport = nil;
    _resume = run;
    window.resumeRun = run;
    UIButtonConfiguration *config = _resumeButton.configuration;
    config.title = @"取消首拍观察";
    _resumeButton.configuration = config;
    _resumeStatus.text = @"等待本窗口失活再返回。滚动或启动其他检查会中止本次观察。";
}
#endif

#if TARGET_OS_IOS
- (void)addPresentTo:(UIStackView *)body scroll:(UIScrollView *)scroll {
    _presentScroll = scroll;
    UIButtonConfiguration *config = UIButtonConfiguration.tintedButtonConfiguration;
    config.title = @"检查 Metal 色带呈现";
    _presentButton = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_presentButton addTarget:self action:@selector(togglePresent) forControlEvents:UIControlEventTouchUpInside];
    _presentHost = [UIView new];
    _presentHost.hidden = YES;
    NSLayoutConstraint *height = [_presentHost.heightAnchor constraintEqualToConstant:64];
    height.priority = UILayoutPriorityDefaultHigh;
    height.active = YES;
    _presentStatus = label(@"每次打开限一轮。色带移动 1.5 秒，最多观察 2 秒，再按可停止。", UIFontTextStyleFootnote);
    [body addArrangedSubview:_presentButton];
    [body addArrangedSubview:_presentHost];
    [body addArrangedSubview:_presentStatus];
    [body addArrangedSubview:label(@"仅比较相邻且 GPU 已完成的有效呈现时间。缺测不计作丢帧，结果不能代表整屏刷新率。",
                                   UIFontTextStyleCaption1)];
}

- (void)togglePresent {
    if (_present) { [_present stop:@"已手动停止"]; return; }
    if (!_presentButton.enabled) return;
    UIWindow *w = self.viewIfLoaded.window;
    UIWindowScene *scene = w.windowScene;
    UIScrollView *scroll = _presentScroll;
    if (!w.isKeyWindow || w.hidden || !scene || scene.activationState != UISceneActivationStateForegroundActive ||
        !scroll || scroll.window != w) return;
    BOOL busy = self.running || _path || !_observe.enabled || _link || scroll.dragging || scroll.decelerating;
#if CHECK27_PREVIEW
    busy |= self.previewing || self.vtRun != nil;
#if CHECK27_PREVIEW_LOCAL
    busy |= self.localRun != nil || tb_frame_local_busy();
#endif
#endif
    if (busy) { _presentStatus.text = @"请等滚动或其他检查结束后再试。"; return; }
    if ([self deferBusyJob:_presentStatus]) return;
    if (!cool()) { _presentStatus.text = @"系统温度高，请降温后再试。"; return; }
#if CHECK27_PREVIEW
    [self clearVTStill];
    _screen.image = nil;
    _screen.hidden = YES;
#endif
    _presentHost.hidden = NO;
    [self.view layoutIfNeeded];
    [scroll layoutIfNeeded];
    CGRect host = [scroll convertRect:_presentHost.bounds fromView:_presentHost];
    CGRect button = [scroll convertRect:_presentButton.bounds fromView:_presentButton];
    CGRect area = CGRectUnion(host, button);
    if (CGRectGetWidth(host) < 128 || CGRectGetHeight(host) < 32 ||
        CGRectGetHeight(area) > CGRectGetHeight(scroll.bounds)) {
        _presentHost.hidden = YES;
        _presentStatus.text = @"窗口空间不足，请调大窗口后再试。";
        return;
    }
    // Keep the stop button and the entire stripe visible together.
    [scroll scrollRectToVisible:area animated:NO];
    if (!w.isKeyWindow || w.hidden || w != _presentHost.window || scene != w.windowScene ||
        scene.activationState != UISceneActivationStateForegroundActive || !cool() ||
        !CGRectContainsRect(scroll.bounds, area)) {
        _presentHost.hidden = YES;
        _presentStatus.text = @"检查未启动，请确认窗口可见、温度正常后再试。";
        return;
    }
    BOOL run = _run.enabled, text = _textButton.enabled;
    _run.enabled = _textButton.enabled = _observe.enabled = NO;
#if CHECK27_PREVIEW
    BOOL play = _play.enabled, vt = _vtButton.enabled;
    _play.enabled = _vtButton.enabled = NO;
#endif
    UIButtonConfiguration *config = _presentButton.configuration;
    config.title = @"停止 Metal 色带呈现";
    _presentButton.configuration = config;
    _presentStatus.text = @"观察中，请保持色带可见。";
    _present = [Check27Present new];
    __weak Controller *weakSelf = self;
    __weak Check27Present *attempt = _present;
    [_present startInView:_presentHost completion:^(NSString *report) {
        Controller *owner = weakSelf;
        if (!owner || !owner->_present || owner->_present != attempt) return;
        owner->_present = nil;
        owner->_presentHost.hidden = YES;
        owner->_presentStatus.text = report;
        owner->_presentButton.enabled = NO;
        UIButtonConfiguration *done = owner->_presentButton.configuration;
        done.title = @"色带呈现 · 本轮结束";
        owner->_presentButton.configuration = done;
        owner->_run.enabled = run;
        owner->_textButton.enabled = text;
        owner->_observe.enabled = YES;
#if CHECK27_PREVIEW
        owner->_play.enabled = play;
        owner->_vtButton.enabled = vt;
#endif
    }];
}
#endif

#ifdef CHECK27_PATH183
- (BOOL)pathWindow183:(UIWindow *)window scene:(UIWindowScene *)scene {
    return window && window == self.viewIfLoaded.window && window.isKeyWindow && !window.hidden &&
        scene && scene == window.windowScene && scene.activationState == UISceneActivationStateForegroundActive &&
        UIApplication.sharedApplication.applicationState == UIApplicationStateActive && cool();
}

- (void)finishPath183:(NSString *)text {
    [_watch183 cancel];
    self.watch183 = nil;
    _watchText183.text = text;
    [_watchButton183 setTitle:@"观察默认与 Wi-Fi 路径（最多 12 秒）" forState:UIControlStateNormal];
    _observe.enabled = YES;
}

- (void)togglePath183 {
    if (_watch183) {
        [self finishPath183:@"观察已手动停止。"];
        return;
    }
    UIWindow *window = self.viewIfLoaded.window;
    UIWindowScene *scene = window.windowScene;
    if (![self pathWindow183:window scene:scene] || _resume || ![self resumeIdle]) {
        _watchText183.text = @"请在前台空闲、温度合适时再点按。";
        return;
    }
    _observe.enabled = NO;
    [_watchButton183 setTitle:@"停止观察" forState:UIControlStateNormal];
    self.watch183 = [TBPathWatch183 new];
    __weak TBPathWatch183 *request = _watch183;
    __weak Controller *weakSelf = self;
    __weak UIWindow *originalWindow = window;
    __weak UIWindowScene *originalScene = scene;
    [_watch183 start:^(NSString *text, BOOL done) {
        Controller *owner = weakSelf;
        if (!owner || !owner->_watch183 || owner->_watch183 != request) return;
        if (![owner pathWindow183:originalWindow scene:originalScene]) {
            [owner finishPath183:@"观察已中止。"];
        } else if (done) {
            [owner finishPath183:text];
        } else if (![owner->_watchText183.text isEqualToString:text]) {
            owner->_watchText183.text = text;
        }
    }];
}
#endif

- (void)cancelPath {
#ifdef CHECK27_PATH183
    if (_watch183) [self finishPath183:@"观察已中止。"];
#endif
    if (!_path) return;
    [_path cancel];
    _path = nil;
    _route.text = @"路径检查已中止。";
    _observe.enabled = YES;
}

- (void)expirePower {
#ifdef CHECK27_PATH183
    _watchText183.text = @"请重新点按观察路径。";
#endif
    if (!_powerPendingOrShown) return;
    _powerPendingOrShown = NO;
    _power.text = @"电池与热状态读数已过期，请再次点按查看。";
    // Completed requests no longer have a monitor for cancelPath to clear.
    if (!_path) _route.text = @"请重新点按检查默认路径。";
}

- (void)windowLost:(NSNotification *)note {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume lost:note.object];
#endif
#if CHECK27_PREVIEW_RENDERER
    [_renderer lostWindow:note.object];
#endif
    if (note.object == self.viewIfLoaded.window) {
#if TARGET_OS_IOS
        [_present stop:@"窗口失焦"];
#endif
        [self expirePower];
        [self cancelPath];
        [self endDragSample:@"窗口失焦"];
        [self finish:@"窗口失焦，图像检查已停止。"];
    }
    if (note.object == _textWindow) [self stopText:@"窗口失焦，混排检查已停止。"];
#if CHECK27_PREVIEW
#if TARGET_OS_IOS
    if (note.object == _vtStill.window) [self clearVTStill];
#endif
    if (note.object == _vtWindow) [self stopVT:@"窗口失焦，已停止。"];
    if (note.object == _previewWindow) [self stopPreview:@"窗口失焦，播放中止。"];
#endif
}

- (void)observeOnce {
    UIWindow *window = self.viewIfLoaded.window;
    UIWindowScene *scene = window.windowScene;
    if (!_observe.enabled || _path || _link || self.running || !window.isKeyWindow || window.hidden ||
        !scene || scene.activationState != UISceneActivationStateForegroundActive) return;
#if CHECK27_PREVIEW
    if (self.previewing || self.vtRun) return;
#endif
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Busy];
#endif
    _observe.enabled = NO;
    // A getter can synchronously lose and regain focus before it returns.
    _powerPendingOrShown = YES;
    NSString *sample = Check27PowerSnapshot(window);
    if (!_powerPendingOrShown || !sample || !window.isKeyWindow || window.hidden || window != self.viewIfLoaded.window ||
        scene != window.windowScene ||
        scene.activationState != UISceneActivationStateForegroundActive) {
        [self expirePower];
        _observe.enabled = YES;
        return;
    }
    _power.text = [@"上次点按时的系统读数（不自动刷新）\n" stringByAppendingString:sample];
    _path = [[TBCheckPath27 alloc] initWithScene:scene];
    if (!_path) {
        _route.text = @"系统路径信息缺测。";
        _observe.enabled = YES;
        return;
    }
    _route.text = @"正在读取系统路径…";
    __weak Controller *weakSelf = self;
    __weak TBCheckPath27 *request = _path;
    __weak UIWindow *originalWindow = window;
    __weak UIWindowScene *originalScene = scene;
    [_path start:^(TBPathResult27 result) {
        Controller *owner = weakSelf;
        if (!owner || !owner->_path || owner->_path != request) return;
        UIWindow *current = owner.viewIfLoaded.window;
        if (!current || current != originalWindow || current.hidden || !current.isKeyWindow ||
            !current.windowScene || current.windowScene != originalScene ||
            current.windowScene.activationState != UISceneActivationStateForegroundActive) {
            [owner expirePower];
            [owner cancelPath];
            return;
        }
        if (result.state == TBPathInactive27) [owner expirePower];
        owner->_path = nil;
        owner->_route.text = pathSummary(result);
        owner->_observe.enabled = YES;
    }];
}

- (void)finish:(NSString *)text {
    if (!self.running) return;
    self.running = NO;
    self.imageRun = nil;
    _observe.enabled = YES;
    _textButton.enabled = YES;
    _status.text = text;
#if CHECK27_PREVIEW
    _play.enabled = !_played;
    _vtButton.enabled = !_vtTried;
#endif
}

- (void)imageThermal:(NSNotification *)note {
    (void)note;
#ifdef CHECK27_PATH183
    TBPathWatch183 *watch = self.watch183;
    if (watch && !cool()) dispatch_async(dispatch_get_main_queue(), ^{
        if (self->_watch183 == watch) [self finishPath183:@"温控中止。"];
    });
#endif
    NSProgress *task = self.imageRun;
    if (!task || task.cancelled || cool()) return;
    // A notification can arrive during a framework call and cool before it returns.
    [task cancel];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.imageRun == task) [self finish:@"温控中止。"];
    });
}

- (void)check {
#if CHECK27_PREVIEW
    if (self.vtRun) return;
#endif
    UIWindow *window = self.viewIfLoaded.window;
    UIWindowScene *scene = window.windowScene;
    if (!_run.enabled || self.running || _link || (!_observe.enabled && !_path) ||
        !window.isKeyWindow || window.hidden || !scene ||
        scene.activationState != UISceneActivationStateForegroundActive) return;
    if ([self deferBusyJob:_status]) return;
    if (!cool()) {
        _status.text = @"系统温度高，请降温后再试。";
        return;
    }
    [self cancelPath];
    _observe.enabled = NO;
    _run.enabled = NO;
    _textButton.enabled = NO;
#if CHECK27_PREVIEW
    _play.enabled = NO;
    _vtButton.enabled = NO;
#endif
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
    self.imageRun = task;
    self.running = YES;
    _status.text = @"检查中，请保持应用在前台。";
    double until = CACurrentMediaTime() + CheckSeconds;
    // Only the main queue inspects UIKit. A completed worker may still have
    // rows pending when the window is hidden, detached or moved to a new scene.
    __weak UIWindow *originalWindow = window;
    __weak UIWindowScene *originalScene = scene;
    CheckAllowed current = ^BOOL {
        if (!self.running || self.imageRun != task) return NO;
        UIWindow *w = self.viewIfLoaded.window;
        if (!w.isKeyWindow || w.hidden || w != originalWindow || !w.windowScene ||
            w.windowScene != originalScene ||
            w.windowScene.activationState != UISceneActivationStateForegroundActive)
            [self finish:@"窗口已切换，图像检查已停止。"];
        else if (CACurrentMediaTime() >= until) [self finish:@"已超时，未完成项保留为未测。"];
        else if (!cool() || task.cancelled) [self finish:@"温控中止。"];
        else return YES;
        return NO;
    };
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, CheckSeconds * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (self.imageRun == task) [self finish:@"已超时，未完成项保留为未测。"];
    });
    dispatch_group_async(_jobs, _work, ^{
        @autoreleasepool {
            __block unsigned passed = 0, controls = 0, tested = 0;
            RunChecks(^BOOL{
                return self.running && self.imageRun == task && CACurrentMediaTime() < until &&
                       cool() && !task.cancelled;
            },
                      ^(unsigned i, NSString *detail, BOOL ok) {
                ++tested;
                if (ok && i < BaseCheckCount) ++passed;
                else if (ok) ++controls;
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (!current()) return;
                    UILabel *row = self->_rows[i];
                    row.text = [NSString stringWithFormat:@"%@   %@ · %@", self->_names[i],
                                ok ? @"通过" : @"失败", detail];
                    row.textColor = ok ? UIColor.labelColor : UIColor.systemRedColor;
                });
            });
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!current()) return;
                if (tested < CheckCount) [self finish:@"温控中止。"];
                else [self finish:[NSString stringWithFormat:@"常规检测通过 %u / %u，BGRA 对照通过 %u / %u。",
                                   passed, BaseCheckCount, controls, MetalControlCount]];
            });
        }
    });
}

- (BOOL)deferBusyJob:(UILabel *)status {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Busy];
#endif
    // Nonblocking poll. Do not spend a one-shot action behind a cancelled call.
    if (!self.textRun && !dispatch_group_wait(_jobs, DISPATCH_TIME_NOW)) return NO;
    status.text = @"上次调用尚未结束，本项未启动，请稍后再试。";
    return YES;
}

- (void)addTextTo:(UIStackView *)body {
    UIButtonConfiguration *config = UIButtonConfiguration.tintedButtonConfiguration;
    config.title = @"检查中文与表情混排";
    _textButton = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_textButton addTarget:self action:@selector(toggleText) forControlEvents:UIControlEventTouchUpInside];
    _textSample = label(@"", UIFontTextStyleBody);
    _textStatus = label(@"对固定样例进行窄排、同宽复测和宽排。点击后最多等待 6 秒，再按可停止。",
                        UIFontTextStyleFootnote);
    [body addArrangedSubview:_textButton];
    [body addArrangedSubview:_textSample];
    [body addArrangedSubview:_textStatus];
    if (!_observersInstalled) [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(textThermal:)
        name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (void)textTitle:(NSString *)title {
    UIButtonConfiguration *config = _textButton.configuration;
    config.title = title;
    _textButton.configuration = config;
}

- (void)stopText:(NSString *)reason {
    NSProgress *task = self.textRun;
    if (!task || !_textButton.enabled) return;
    [task cancel];
    _textWindow = nil;
    _textScene = nil;
    _textStatus.text = reason;
    _textButton.enabled = NO;
    [self textTitle:@"等待上次调用结束"];
    _observe.enabled = YES;
    _run.enabled = _textRestoreRun;
#if CHECK27_PREVIEW
    _play.enabled = _textRestorePlay;
    _vtButton.enabled = _textRestoreVT;
#endif
}

- (void)textThermal:(NSNotification *)note {
    (void)note;
    NSProgress *task = self.textRun;
    if (!task || task.cancelled || cool()) return;
    [task cancel];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.textRun == task) [self stopText:@"温控中止混排检查。"];
    });
}

- (BOOL)textCurrent:(NSProgress *)task until:(double)until {
    if (self.textRun != task || !_textButton.enabled) return NO;
    UIWindow *w = self.viewIfLoaded.window;
    if (!w || w != _textWindow || !w.isKeyWindow || w.hidden || !w.windowScene || w.windowScene != _textScene ||
        w.windowScene.activationState != UISceneActivationStateForegroundActive) {
        [self stopText:@"窗口已切换，混排检查已停止。"];
    } else if (CACurrentMediaTime() >= until) {
        [self stopText:@"混排检查超时。"];
    } else if (task.cancelled || !cool()) {
        [self stopText:@"温控中止混排检查。"];
    } else return YES;
    return NO;
}

- (void)toggleText {
    if (self.textRun) { [self stopText:@"已手动停止混排检查。"]; return; }
    UIWindow *w = self.viewIfLoaded.window;
    if (!_textButton.enabled || self.running || _link || (!_observe.enabled && !_path) ||
        !w.isKeyWindow || w.hidden || !w.windowScene ||
        w.windowScene.activationState != UISceneActivationStateForegroundActive) return;
#if CHECK27_PREVIEW
    if (self.vtRun || self.previewing) return;
#endif
    if (!cool()) { _textStatus.text = @"系统温度高，请降温后再试。"; return; }
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Busy];
#endif
    double until = CACurrentMediaTime() + 6.;
    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, 6 * NSEC_PER_SEC);
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
    [self cancelPath];
    _textRestoreRun = _run.enabled;
#if CHECK27_PREVIEW
    _textRestorePlay = _play.enabled;
    _textRestoreVT = _vtButton.enabled;
    _play.enabled = _vtButton.enabled = NO;
#endif
    _textWindow = w;
    _textScene = w.windowScene;
    self.textRun = task;
    _run.enabled = _observe.enabled = NO;
    [self textTitle:@"停止混排检查"];
    _textStatus.text = @"正在排队，等待时间计入 6 秒限时。";
    __weak Controller *weakSelf = self;
    dispatch_after(deadline, dispatch_get_main_queue(), ^{
        Controller *owner = weakSelf;
        if (owner.textRun == task) [owner stopText:@"混排检查超时。"];
    });
    dispatch_group_async(_jobs, _work, ^{
        @autoreleasepool {
            CheckAllowed allowed = ^BOOL { return !task.cancelled && CACurrentMediaTime() < until && cool(); };
            dispatch_async(dispatch_get_main_queue(), ^{
                Controller *owner = weakSelf;
                if ([owner textCurrent:task until:until]) owner->_textStatus.text = @"正在检查固定样例…";
            });
            BOOL passed = NO;
            NSString *report = allowed() ? Check27TextTest(allowed, &passed) : nil;
            dispatch_async(dispatch_get_main_queue(), ^{
                Controller *owner = weakSelf;
                if (owner.textRun != task) return;
                if ([owner textCurrent:task until:until]) {
                    // Display the exact sample only after the first layout check.
                    if (report.length) owner->_textSample.text = Check27TextSample();
                    [owner stopText:report.length ? report : @"混排检查已停止，未取得结果。"];
                    owner->_textStatus.textColor = passed && report.length ? UIColor.labelColor : UIColor.secondaryLabelColor;
                }
                // Keep the slot until the call returns even after cancellation.
                owner.textRun = nil;
                [owner textTitle:@"检查中文与表情混排"];
                owner->_textButton.enabled = YES;
            });
        }
    });
}

- (void)viewWillDisappear:(BOOL)animated {
    [super viewWillDisappear:animated];
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Disconnected];
#endif
#if CHECK27_PREVIEW_RENDERER
    [_renderer stop:@"离开页面"];
#endif
#if TARGET_OS_IOS
    [_present stop:@"离开页面"];
#endif
    [self expirePower];
    [self cancelPath];
    [self endDragSample:@"离开页面"];
    [self finish:@"离开页面，图像检查已停止。"];
    [self stopText:@"离开页面，混排检查已停止。"];
#if CHECK27_PREVIEW
#if TARGET_OS_IOS
    [self clearVTStill];
#endif
    [self stopVT:@"离开页面，检查中止。"];
    [self stopPreview:@"离开页面，播放中止。"];
#endif
}

- (void)dealloc {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Disconnected];
#endif
#if CHECK27_PREVIEW_RENDERER
    [_renderer stop:@"离开页面"];
#endif
#if TARGET_OS_IOS
    [_present stop:@"离开页面"];
#endif
    [_textRun cancel];
#if CHECK27_PREVIEW
    [_vtRun cancel];
#endif
}

#if CHECK27_PREVIEW
#if TARGET_OS_IOS
- (void)clearVTStill {
    _vtStill.image = nil;
    _vtStill.hidden = YES;
}
#endif

#if CHECK27_PREVIEW_RENDERER
- (void)addRendererTo:(UIStackView *)body {
    NSArray *names = @[@"灰阶对照", @"H.264", @"HEVC"];
    _rendererChoice = [[UISegmentedControl alloc] initWithItems:names];
    _rendererChoice.selectedSegmentIndex = UISegmentedControlNoSegment;
    UIButtonConfiguration *config = UIButtonConfiguration.tintedButtonConfiguration;
    config.title = @"检查显示层首帧";
    _rendererButton = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_rendererButton addTarget:self action:@selector(toggleRenderer) forControlEvents:UIControlEventTouchUpInside];
    _rendererHost = [UIView new];
    _rendererHost.hidden = YES;
    NSLayoutConstraint *height = [_rendererHost.heightAnchor constraintEqualToConstant:144];
    height.priority = UILayoutPriorityDefaultHigh;
    height.active = YES;
    _rendererHint = label(@"先选一项，每项每次打开限一轮。观察约 1.5 秒，再按可停止。", UIFontTextStyleFootnote);
    [body addArrangedSubview:label(@"显示层 · 静音单帧", UIFontTextStyleTitle2)];
    [body addArrangedSubview:_rendererChoice];
    [body addArrangedSubview:_rendererButton];
    [body addArrangedSubview:_rendererHost];
    [body addArrangedSubview:_rendererHint];
    for (unsigned i=0; i<3; ++i) {
        _rendererRows[i] = label([names[i] stringByAppendingString:@" · 未测"], UIFontTextStyleFootnote);
        [body addArrangedSubview:_rendererRows[i]];
    }
}

- (void)toggleRenderer {
    if (_renderer) { [_renderer stop:@"手动停止"]; return; }
    NSInteger selected = _rendererChoice.selectedSegmentIndex;
    if (!_rendererButton.enabled || selected < 0 || selected > 2 || (_rendererTried & (1u << selected))) return;
    UIWindow *window = self.viewIfLoaded.window;
    UIWindowScene *scene = window.windowScene;
    UIScrollView *scroll = _previewScroll;
    BOOL busy = _present || self.running || self.textRun || self.previewing || self.vtRun ||
                _path || !_observe.enabled || _link || scroll.dragging || scroll.decelerating;
#if CHECK27_PREVIEW_LOCAL
    busy |= self.localRun != nil || tb_frame_local_busy();
#endif
    if (busy) { _rendererHint.text = @"请等滚动或其他检查结束后再试。"; return; }
    if ([self deferBusyJob:_rendererHint]) return;
    if (!window.isKeyWindow || window.hidden || !scene || scroll.window != window ||
        scene.activationState != UISceneActivationStateForegroundActive || !cool()) {
        _rendererHint.text = @"请先确认窗口可见且温度正常。";
        return;
    }
    double deadline = CACurrentMediaTime() + 6.;
    [self clearVTStill];
    _screen.image = nil;
    _screen.hidden = YES;
    _rendererHint.text = @"请保持前台，目视核对画面。灰阶对照的左上和右下应较暗。";
    _rendererHost.hidden = NO;
    [self.view layoutIfNeeded];
    [scroll layoutIfNeeded];
    CGRect host = [scroll convertRect:_rendererHost.bounds fromView:_rendererHost];
    CGRect button = [scroll convertRect:_rendererButton.bounds fromView:_rendererButton];
    CGRect area = CGRectUnion(host, button);
    [scroll scrollRectToVisible:area animated:NO];
    if (host.size.width < 160 || host.size.height < 80 || !CGRectContainsRect(scroll.bounds, area) ||
        !window.isKeyWindow || window.hidden || _rendererHost.window != window || window.windowScene != scene ||
        scene.activationState != UISceneActivationStateForegroundActive || !cool()) {
        _rendererHost.hidden = YES;
        _rendererHint.text = @"画面和停止按钮需同时可见，请检查窗口及温度后重试。";
        return;
    }
    unsigned index = (unsigned)selected;
    _rendererTried |= 1u << index;
    BOOL run = _run.enabled, text = _textButton.enabled, present = _presentButton.enabled;
    BOOL play = _play.enabled, vt = _vtButton.enabled;
    _run.enabled = _textButton.enabled = _observe.enabled = _presentButton.enabled = NO;
    _play.enabled = _vtButton.enabled = _rendererChoice.enabled = NO;
    UIButtonConfiguration *config = _rendererButton.configuration;
    config.title = @"停止显示层检查";
    _rendererButton.configuration = config;
    _renderer = [Check27Renderer new];
    __weak Controller *weakSelf = self;
    __weak Check27Renderer *attempt = _renderer;
    [_renderer start:index inView:_rendererHost stopButton:_rendererButton worker:_work jobs:_jobs
            deadline:deadline finish:^(NSString *report) {
        Controller *owner = weakSelf;
        if (!owner || !owner->_renderer || owner->_renderer != attempt) return;
        owner->_renderer = nil;
        owner->_rendererHost.hidden = YES;
        owner->_rendererRows[index].text = report;
        owner->_rendererChoice.selectedSegmentIndex = UISegmentedControlNoSegment;
        [owner->_rendererChoice setEnabled:NO forSegmentAtIndex:index];
        BOOL more = owner->_rendererTried != 7;
        owner->_rendererButton.enabled = owner->_rendererChoice.enabled = more;
        UIButtonConfiguration *done = owner->_rendererButton.configuration;
        done.title = more ? @"检查显示层首帧" : @"显示层 · 本轮结束";
        owner->_rendererButton.configuration = done;
        owner->_rendererHint.text = more ? @"可手动选择下一项。每项限一次。" : @"本轮结束。结果仅保留在本页。";
        owner->_run.enabled = run;
        owner->_play.enabled = play;
        owner->_textButton.enabled = text;
        owner->_presentButton.enabled = present;
        owner->_vtButton.enabled = vt;
        owner->_observe.enabled = YES;
    }];
}
#endif

- (void)addVTTo:(UIStackView *)body {
    UIButtonConfiguration *config = UIButtonConfiguration.tintedButtonConfiguration;
#if CHECK27_PREVIEW_REORDER
    config.title = @"检查系统解码 · 无 B 帧";
#else
    config.title = @"检查系统解码 · 720p";
#endif
    _vtButton = [UIButton buttonWithConfiguration:config primaryAction:nil];
    [_vtButton addTarget:self action:@selector(toggleVT) forControlEvents:UIControlEventTouchUpInside];
#if CHECK27_PREVIEW_REORDER
    _vtStatus = label(@"VideoToolbox 检查两段无 B 帧静音运动样片，各 30 帧。两段通过后尝试显示一张 HEVC 静帧。每次打开限一次，最长 6 秒。",
#else
    _vtStatus = label(@"VideoToolbox 检查两段静音样片，各 30 帧。两段通过后尝试显示一张 HEVC 静帧。每次打开限一次，最长 6 秒。",
#endif
                      UIFontTextStyleFootnote);
    _vtRows[0] = label(@"H.264 · 未测", UIFontTextStyleFootnote);
    _vtRows[1] = label(@"HEVC · 未测", UIFontTextStyleFootnote);
    [body addArrangedSubview:_vtButton];
    [body addArrangedSubview:_vtStatus];
#if TARGET_OS_IOS
    _vtStill = [UIImageView new];
    _vtStill.hidden = YES;
    _vtStill.contentMode = UIViewContentModeScaleAspectFit;
    _vtStill.isAccessibilityElement = YES;
    _vtStill.accessibilityLabel = @"系统解码核验通过的 HEVC 末帧缩略图";
    [_vtStill.heightAnchor constraintLessThanOrEqualToConstant:180].active = YES;
    NSLayoutConstraint *shape = [_vtStill.heightAnchor constraintEqualToAnchor:_vtStill.widthAnchor multiplier:9./16.];
    shape.priority = UILayoutPriorityDefaultHigh - 2;
    shape.active = YES;
    [body addArrangedSubview:_vtStill];
#endif
    [body addArrangedSubview:_vtRows[0]];
    [body addArrangedSubview:_vtRows[1]];
    if (!_observersInstalled) [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(vtThermal:)
        name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (void)stopVT:(NSString *)reason {
    NSProgress *task = self.vtRun;
    if (!task) return;
    self.vtRun = nil;
    [task cancel];
    _vtWindow = nil;
    _vtScene = nil;
    _vtButton.enabled = NO;
    UIButtonConfiguration *config = _vtButton.configuration;
#if CHECK27_PREVIEW_REORDER
    config.title = @"系统解码 · 无 B 帧 · 本轮结束";
#else
    config.title = @"系统解码 · 本轮结束";
#endif
    _vtButton.configuration = config;
    _vtStatus.text = [NSString stringWithFormat:@"%@ 已返回 %lld / 2，核验通过 %u / 2。",
                      reason, task.completedUnitCount, _vtPassed];
    _run.enabled = _vtRestoreRun;
    _play.enabled = _vtRestorePlay;
    _observe.enabled = YES;
    _textButton.enabled = YES;
}

- (void)vtThermal:(NSNotification *)note {
    (void)note;
    NSProgress *task = self.vtRun;
    if (cool()) return;
    [task cancel];  // Thermal notifications may arrive outside the main queue.
    dispatch_async(dispatch_get_main_queue(), ^{
#if TARGET_OS_IOS
        [self clearVTStill];
#endif
        if (task && self.vtRun == task) [self stopVT:@"温控中止。"];
    });
}

- (BOOL)vtCurrent:(NSProgress *)task {
    if (self.vtRun != task) return NO;
    UIWindow *w = self.viewIfLoaded.window;
    if (!w || w != _vtWindow || !w.isKeyWindow || w.hidden || !w.windowScene || w.windowScene != _vtScene ||
        w.windowScene.activationState != UISceneActivationStateForegroundActive) {
        [self stopVT:@"窗口已切换，检查中止。"];
    } else if (CACurrentMediaTime() >= _vtDeadline) {
        [self stopVT:@"系统解码超时。"];
    } else if (task.cancelled || !cool()) {
        [self stopVT:@"温控中止。"];
    } else return YES;
    return NO;
}

- (void)toggleVT {
    if (self.vtRun) { [self stopVT:@"已手动停止。"]; return; }
    UIWindow *w = self.viewIfLoaded.window;
    if (_vtTried || !_vtButton.enabled || self.running || self.previewing || _link || (!_observe.enabled && !_path) ||
        !w.isKeyWindow || w.hidden || !w.windowScene ||
        w.windowScene.activationState != UISceneActivationStateForegroundActive) return;
    if ([self deferBusyJob:_vtStatus]) return;
    if (!cool()) { _vtStatus.text = @"系统温度高，请降温后再试。"; return; }
    double until = CACurrentMediaTime() + 6.;
    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, 6 * NSEC_PER_SEC);
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:2];
    [self cancelPath];
#if TARGET_OS_IOS
    // A completed CPU preview may still own its last frame.
    _screen.image = nil;
    _screen.hidden = YES;
#endif
    _vtTried = YES;
    _vtRestoreRun = _run.enabled;
    _vtRestorePlay = _play.enabled;
    _vtWindow = w;
    _vtScene = w.windowScene;
    _vtDeadline = until;
    self.vtRun = task;
    _run.enabled = _play.enabled = _observe.enabled = NO;
    _textButton.enabled = NO;
    UIButtonConfiguration *config = _vtButton.configuration;
    config.title = @"停止系统解码检查";
    _vtButton.configuration = config;
    _vtStatus.text = @"检查中，请保持前台。硬解状态以系统报告为准。";
    __weak Controller *weakSelf = self;
    dispatch_after(deadline, dispatch_get_main_queue(), ^{
        Controller *owner = weakSelf;
        if (owner.vtRun == task) [owner stopVT:@"系统解码超时。"];
    });
    dispatch_group_async(_jobs, _work, ^{
        @autoreleasepool {
            // Never read scene or window properties on the worker. A cancelled job
            // that was queued behind a slow framework call must not start decoding.
            CheckAllowed allowed = ^BOOL { return !task.cancelled && CACurrentMediaTime() < until && cool(); };
            PreviewVTStatus status = PreviewVTStopped;
            CheckResult update = ^(unsigned i, NSString *text, BOOL ok) {
                if (!allowed()) return;
                dispatch_async(dispatch_get_main_queue(), ^{
                    Controller *owner = weakSelf;
                    if (![owner vtCurrent:task]) return;
                    if (i >= 2 || i != task.completedUnitCount || !text.length) {
                        [owner stopVT:@"分段结果异常。"];
                        return;
                    }
                    task.completedUnitCount = i+1;
                    owner->_vtPassed += ok;
                    owner->_vtRows[i].text = text;
                    owner->_vtRows[i].textColor = ok ? UIColor.labelColor : UIColor.systemRedColor;
                });
            };
#if TARGET_OS_IOS
            __block id image = nil;
            __block NSString *caption = nil;
            if (allowed()) status = RunPreviewVTStill(allowed, update, ^(NSData *rgba, NSString *text) {
                if (allowed() && text.length) {
                    image = vtStillImage(rgba);
                    caption = text;
                }
            });
#else
            if (allowed()) status = RunPreviewVT(allowed, update);
#endif
            dispatch_async(dispatch_get_main_queue(), ^{
                Controller *owner = weakSelf;
                if (![owner vtCurrent:task]) return;
                BOOL pass = status == PreviewVTOK && task.completedUnitCount == 2 && owner->_vtPassed == 2;
                NSString *reason = status == PreviewVTStopped ? @"检查已中止。" :
                                   pass ? @"系统解码核验完成。" : @"系统解码未通过。";
#if TARGET_OS_IOS
                if (pass) {
                    UIImage *picture = image ? [[UIImage alloc] initWithCGImage:(__bridge CGImageRef)image] : nil;
                    if (![owner vtCurrent:task]) return;
                    if (picture && !owner.previewing && owner->_screen.hidden && !owner->_screen.image) {
                        owner->_vtStill.image = picture;
                        owner->_vtStill.hidden = NO;
                        reason = [reason stringByAppendingFormat:@"\n%@。缩略图已交给视图，屏幕呈现未核实。", caption];
                    } else reason = [reason stringByAppendingString:@"未提交静帧。"];
                }
#endif
                [owner stopVT:reason];
            });
        }
    });
}

- (void)addPreviewTo:(UIStackView *)body {
    UIButtonConfiguration *button = UIButtonConfiguration.tintedButtonConfiguration;
#if CHECK27_PREVIEW_LOCAL
    button.title = [self localTitle];
    if (!_observersInstalled) [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(localThermal:)
                                              name:NSProcessInfoThermalStateDidChangeNotification object:nil];
#else
    button.title = CHECK27_PREVIEW_METAL ? @"静音样片 · CPU 软解 + GPU 换色" : @"播放两段静音样片 · CPU 软解";
#endif
    _play = [UIButton buttonWithConfiguration:button primaryAction:nil];
    [_play addTarget:self action:@selector(togglePreview) forControlEvents:UIControlEventTouchUpInside];
#if CHECK27_PREVIEW_LOOP
    _progress = label(@"连续复测 5 轮。每轮重新读取两段静音 B 帧样片，依次核验并显示 60 帧。点击可停止，离开前台后不会自动重启。",
                      UIFontTextStyleFootnote);
#elif CHECK27_PREVIEW_REORDER
    _progress = label(@"静音 B 帧运动图案，H.264 与 HEVC 各 30 帧。先核对两片的时间戳，再按显示顺序校验 1280 × 720 图像。",
                      UIFontTextStyleFootnote);
#elif CHECK27_PREVIEW_MOTION
    _progress = label(@"内置静音运动图案，H.264 与 HEVC 各 30 帧。先核验两片，再按 1280 × 720 解码。每次点按播放一轮。",
                      UIFontTextStyleFootnote);
#elif CHECK27_PREVIEW_LOCAL
    _progress = label(@"内置静音 MP4，H.264 与 HEVC 各 30 帧。先读取并核验两片，再按 1280 × 720 解码。每次点按播放一轮。",
                      UIFontTextStyleFootnote);
#elif CHECK27_PREVIEW_FULL_RES
    _progress = label(@"H.264 与 HEVC 各 30 帧，生成 1280 × 720 原尺寸图像，按窗口缩放显示。每次打开仅可播放一次。",
                      UIFontTextStyleFootnote);
#else
    _progress = label(@"H.264 与 HEVC 各 30 帧，720p 解码，缩小显示。每次打开仅可播放一次。",
                      UIFontTextStyleFootnote);
#endif
    _screen = [UIImageView new];
    _screen.hidden = YES;
    _screen.contentMode = UIViewContentModeScaleAspectFit;
    _screen.isAccessibilityElement = YES;
    _screen.accessibilityLabel = @"静音样片画面";
    [_screen.heightAnchor constraintLessThanOrEqualToConstant:260].active = YES;
    // Preserve the Stop control and the progress text in a compact window.
    [_screen setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisVertical];
    NSLayoutConstraint *shape = [_screen.heightAnchor constraintEqualToAnchor:_screen.widthAnchor multiplier:9./16.];
    shape.priority = UILayoutPriorityDefaultHigh - 2;
    shape.active = YES;
    UIStackView *player = [[UIStackView alloc] initWithArrangedSubviews:@[_play, _progress, _screen]];
    player.axis = UILayoutConstraintAxisVertical;
    player.spacing = body.spacing;
    [body addArrangedSubview:player];
    _previewFit = [player.heightAnchor constraintLessThanOrEqualToAnchor:_previewScroll.frameLayoutGuide.heightAnchor];
    _previewFit.priority = UILayoutPriorityDefaultHigh - 1;
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    UIScrollView *scroll = _previewScroll;
    if (!self.previewing || !_accepted || _screen.hidden || _previewUserScrolled || !scroll ||
        scroll.tracking || scroll.dragging || scroll.decelerating || ![self previewCurrent]) return;
    // The button can be visible while every movie frame is below the viewport.
    // Recheck after resizing, without animating or taking over a user's scroll.
    [scroll layoutIfNeeded]; // The nested stack may still have its pre-expansion size.
    UIView *player = _screen.superview;
    CGRect rect = [scroll convertRect:player.bounds fromView:player];
    if (!CGRectIsEmpty(rect) && CGRectGetHeight(rect) <= CGRectGetHeight(scroll.bounds) &&
        !CGRectContainsRect(scroll.bounds, rect))
        [scroll scrollRectToVisible:rect animated:NO];
}

#if CHECK27_PREVIEW_LOCAL
- (NSString *)localTitle {
#if CHECK27_PREVIEW_LOOP
    return CHECK27_PREVIEW_METAL ? @"连续 5 轮 · B 帧样片 · CPU 软解 + GPU 换色" : @"连续 5 轮 · B 帧样片 · CPU 软解";
#elif CHECK27_PREVIEW_REORDER
    return CHECK27_PREVIEW_METAL ? @"播放 B 帧样片 · CPU 软解 + GPU 换色" : @"播放 B 帧样片 · CPU 软解";
#elif CHECK27_PREVIEW_MOTION
    return CHECK27_PREVIEW_METAL ? @"播放运动样片 · CPU 软解 + GPU 换色" : @"播放运动样片 · CPU 软解";
#else
    return CHECK27_PREVIEW_METAL ? @"播放内置 MP4 · CPU 软解 + GPU 换色" : @"播放内置 MP4 · CPU 软解";
#endif
}

- (void)localThermal:(NSNotification *)note {
    (void)note;
    NSProgress *task = self.localRun;
    if (!task || task.cancelled || cool()) return;
    [task cancel];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.localRun == task) [self stopPreview:@"温控中止。"];
    });
}
#endif

// An active scene may still have changed its key window during a transition.
- (BOOL)previewCurrent {
    UIWindow *w = self.viewIfLoaded.window;
    if (!w || w != _previewWindow || !w.isKeyWindow || w.hidden || !w.windowScene || w.windowScene != _previewScene ||
        w.windowScene.activationState != UISceneActivationStateForegroundActive) {
        [self stopPreview:@"窗口已切换，播放中止。"];
    } else if (CACurrentMediaTime() >= _previewDeadline) {
        [self stopPreview:@"播放超时。"];
#if CHECK27_PREVIEW_LOCAL
    } else if (self.localRun.cancelled) {
        [self stopPreview:@"温控中止。"];
#endif
    } else if (!cool()) {
        [self stopPreview:@"温控中止。"];
    } else return YES;
    return NO;
}

- (void)stopPreview:(NSString *)reason {
    [self stopPreview:reason completed:NO];
}

- (void)stopPreview:(NSString *)reason completed:(BOOL)completed {
    if (!self.previewing) return;
    self.previewing = NO;
#if CHECK27_PREVIEW_AHEAD
    if (_round107) p107Stop(&_round107->flow);
    _round107 = nil;
#endif
    _previewFit.active = NO;
    _previewWindow = nil;
    _previewScene = nil;
#if CHECK27_PREVIEW_LOCAL
    [self.localRun cancel];
#else
    _observe.enabled = YES;
    _textButton.enabled = YES;
    _vtButton.enabled = !_vtTried;
#endif
    [_previewLink invalidate];
    _previewLink = nil;
    _pendingImage = nil;
    dispatch_semaphore_signal(_previewAck);
    _previewAck = nil;
    _play.enabled = NO;
    UIButtonConfiguration *config = _play.configuration;
#if CHECK27_PREVIEW_LOCAL
    config.title = @"等待本轮播放结束";
#else
    config.title = CHECK27_PREVIEW_METAL ? @"CPU 软解 + GPU 换色 · 本轮结束" : @"静音样片 · 本轮结束";
    _run.enabled = _restoreRun;
#endif
    _play.configuration = config;
#if CHECK27_PREVIEW_LOOP
    _progress.text = seriesReport(_series, _previewMetrics, reason);
#else
    _progress.text = previewReport(_previewMetrics, _accepted, reason);
#endif
    // The last sink can return before the decoder reports drain errors.
    if (CHECK27_PREVIEW_LOCAL || !completed) {
        _screen.image = nil;
        _screen.hidden = YES;
    }
}

#if CHECK27_PREVIEW_AHEAD
- (BOOL)confirmPreview107 {
    if (![self previewCurrent]) return NO;
    if (_round107 && p107Ack(&_round107->flow, _accepted)) return YES;
    [self stopPreview:@"图像交接确认不符，已中止。"];
    return NO;
}
#endif
- (void)previewTick:(CADisplayLink *)link {
    if (!self.previewing || link != _previewLink) return;
    const double entry = CACurrentMediaTime();
    if (![self previewCurrent]) return;
    const double target = link.targetTimestamp, displayStamp = link.timestamp, period = 1./30.;
    // Pick the nearest delivered display slot, including rates such as 75 or 80 Hz.
    // Cap below half a movie frame so a duplicate target can never advance twice.
    const double slot = target - displayStamp, epsilon = 1e-6;
    const double tolerance = isfinite(slot) && slot > 0 && slot <= 2*period
        ? fmin(period/2. - epsilon, slot/2. + epsilon) : period/8.;
#if CHECK27_PREVIEW_LOCAL
    // Local cleanup hides the image. Let the last frame occupy its slot
    // before releasing the worker. Cancellation and the deadline still win.
    if (_accepted == PreviewFrames * PreviewClips) {
        if (_nextTarget && isfinite(target) && target + tolerance >= _nextTarget) {
#if CHECK27_PREVIEW_AHEAD
            if (![self confirmPreview107]) return;
#endif
            _nextTarget = 0;
            dispatch_semaphore_signal(_previewAck);
        }
        return;
    }
#endif
    const BOOL due = isfinite(target) && target > 0 && target + tolerance >= _nextTarget;
    previewArrival(&_previewMetrics.ticks, _accepted, displayStamp, target, entry, due, _pendingImage != nil);
    if (!_pendingImage || !due) return;
#if CHECK27_PREVIEW_AHEAD
    if (!_round107 || atomic_load(&_round107->flow.phase) != 2 * _accepted + 1) {
        [self stopPreview:@"待显示图像的序号不符，已中止。"];
        return;
    }
#endif
    UIImage *picture = [[UIImage alloc] initWithCGImage:(__bridge CGImageRef)_pendingImage];
    // Wrapping can cross the deadline or race cancellation. Keep stale jobs
    // out of the image view, the delivery count and the worker's confirmation.
    if (link != _previewLink || ![self previewCurrent]) return;
    if (!picture) { [self stopPreview:@"无法创建预览图像。"]; return; }
    // Keep a stable phase through small timestamp jitter. After a late tick,
    // re-anchor once rather than presenting several frames in a burst.
    if (!_nextTarget || target > _nextTarget + tolerance) _nextTarget = target;
    _nextTarget += period;
    _screen.image = picture;
    _screen.hidden = NO;
    if (!_accepted) {
        _previewFit.active = YES;
        [self.viewIfLoaded setNeedsLayout];
    }
    _pendingImage = nil;
    unsigned clip = _accepted / PreviewFrames, frame = _accepted % PreviewFrames;
    ++_accepted;
#if CHECK27_PREVIEW_LOOP
    seriesAccepted(&_series, &_previewMetrics, _accepted, clock_gettime_nsec_np(CLOCK_UPTIME_RAW), _pendingSample);
#else
    previewAccepted(&_previewMetrics, _accepted, clock_gettime_nsec_np(CLOCK_UPTIME_RAW), _pendingSample);
#endif
#if CHECK27_PREVIEW_AHEAD
    if (_accepted < PreviewFrames * PreviewClips && ![self confirmPreview107]) return;
#endif
    if (!CHECK27_PREVIEW_LOCAL || _accepted < PreviewFrames * PreviewClips)
        dispatch_semaphore_signal(_previewAck);
    if (frame == 0 || (frame + 1) % 5 == 0)
#if CHECK27_PREVIEW_LOOP
        _progress.text = [NSString stringWithFormat:@"第 %u / %u 轮　%@　%u / %u 帧已校验",
                         _series.completed + 1, PreviewRounds, clip ? @"HEVC" : @"H.264", frame + 1, PreviewFrames];
#else
        _progress.text = [NSString stringWithFormat:@"%@　%u / %u 帧已校验",
                         clip ? @"HEVC" : @"H.264", frame + 1, PreviewFrames];
#endif
}

- (void)togglePreview {
    if (self.vtRun) return;
    if (self.previewing) { [self stopPreview:@"已停止。"]; return; }
    UIWindow *w = self.viewIfLoaded.window;
    if (!_play.enabled || !w.isKeyWindow || w.hidden || (!_observe.enabled && !_path)) return;
#if CHECK27_PREVIEW_LOCAL
    if (self.localRun) return;
#endif
    UIWindowScene *scene = w.windowScene;
    if (_played || self.running || _link || !scene ||
        scene.activationState != UISceneActivationStateForegroundActive) return;
    if ([self deferBusyJob:_progress]) return;
    if (!cool()) { _progress.text = @"温度较高，未开始播放。"; return; }
#if CHECK27_PREVIEW_LOCAL
    if (tb_frame_local_busy()) {
        NSString *hint = @"上一轮 MP4 读取仍在收尾，本次未启动。请稍后重试。";
        if (![_progress.text hasSuffix:hint])
            _progress.text = [NSString stringWithFormat:@"%@\n%@", _progress.text, hint];
        return;
    }
    double until = CACurrentMediaTime() + PreviewSeconds;
#endif
    CADisplayLink *link = [scene displayLinkWithTarget:self selector:@selector(previewTick:)];
    if (!link) { _progress.text = @"无法创建显示回调。"; return; }
#if TARGET_OS_IOS
    [self clearVTStill];
#endif
    link.preferredFrameRateRange = CAFrameRateRangeMake(30, 30, 30);
    _previewLink = link;
    _previewAck = dispatch_semaphore_create(0);
    _previewWindow = w;
    _previewScene = scene;
    _previewUserScrolled = NO;
#if CHECK27_PREVIEW_LOCAL
    _previewDeadline = until;
    self.localRun = [NSProgress discreteProgressWithTotalUnitCount:PreviewRounds];
#if CHECK27_PREVIEW_LOOP
    _series = (PreviewSeries){.deadline = until + (PreviewRounds-1)*PreviewSeconds,
                              .previousStart = _series.startBytes};
#endif
    _accepted = 0;
    _nextTarget = 0;
#endif
    _played = YES;
    _restoreRun = _run.enabled;
    [self cancelPath];
    _observe.enabled = NO;
    _vtButton.enabled = NO;
    _textButton.enabled = NO;
    _run.enabled = NO;
    self.previewing = YES;
    UIButtonConfiguration *config = _play.configuration;
    config.title = @"停止播放";
    _play.configuration = config;
#if CHECK27_PREVIEW_LOCAL
    _progress.text = @"正在读取并核验两段内置静音 MP4，随后由 CPU 软解。";
#else
    _progress.text = CHECK27_PREVIEW_METAL ? @"正在准备 Metal 换色与逐帧校验。" : @"正在校验静音样片。";
    _previewDeadline = CACurrentMediaTime() + PreviewSeconds;
#endif
    _previewMetrics = (PreviewMetrics){.start = clock_gettime_nsec_np(CLOCK_UPTIME_RAW)};
    [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    [self runPreviewRound];
}

- (void)runPreviewRound {
    double until = _previewDeadline;
    dispatch_semaphore_t ack = _previewAck;
#if CHECK27_PREVIEW_AHEAD
    // Round-local ownership survives an asynchronous stop. Never reuse a receipt.
    PreviewRound107 *round107 = [PreviewRound107 new];
    if (round107) p107Init(&round107->flow);
    _round107 = round107;
#endif
#if CHECK27_PREVIEW_LOCAL
    NSProgress *task = self.localRun;
#if CHECK27_PREVIEW_LOOP
    unsigned round = _series.completed;
    CheckAllowed allowed = ^BOOL{ return !task.cancelled && task.completedUnitCount == round &&
                                        cool() && CACurrentMediaTime() < until; };
#else
    CheckAllowed allowed = ^BOOL{ return !task.cancelled && cool() && CACurrentMediaTime() < until; };
#endif
#else
    CheckAllowed allowed = ^BOOL{ return self.previewing && cool() && CACurrentMediaTime() < until; };
#endif
    __weak Controller *weakSelf = self;
    int64_t wait = PreviewSeconds * NSEC_PER_SEC;
#if CHECK27_PREVIEW_LOOP
    wait = (int64_t)(fmax(0., until - CACurrentMediaTime()) * NSEC_PER_SEC);
#endif
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, wait), dispatch_get_main_queue(), ^{
        Controller *owner = weakSelf;
        if (owner && owner->_previewAck == ack) [owner stopPreview:@"播放超时。"];
    });
    dispatch_group_async(_jobs, _work, ^{
        @autoreleasepool {
#if CHECK27_PREVIEW_LOOP
            if (!round && allowed()) {
                uint64_t before = previewSample(0, 0).footprint;
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (self->_previewAck == ack) self->_series.startBytes = before;
                });
            }
#endif
            uint64_t cpuStart = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
            PreviewSink deliver = ^BOOL(unsigned clip, unsigned frame, CGImageRef image) {
                @autoreleasepool {
                    if (!allowed()) return NO;
                    if (!image || clip >= PreviewClips || frame >= PreviewFrames) {
                        dispatch_async(dispatch_get_main_queue(), ^{
                            if (self->_previewAck == ack && [self previewCurrent])
                                [self stopPreview:@"预览图像或帧序号无效。"];
                        });
                        return NO;
                    }
                    PreviewSample sample = previewSample(cpuStart, frame);
                    if (!allowed()) return NO;
#if CHECK27_PREVIEW_AHEAD
                    // Synchronous publisher retains the image only for the current UI slot.
                    P107Action publish = ^bool{
#endif
                    // Retain across the async handoff, including timeout and cancellation.
                    id owner = CFBridgingRelease(CGImageRetain(image));
                    dispatch_async(dispatch_get_main_queue(), ^{
                        if (self->_previewAck != ack || !self.previewing) return;
#if CHECK27_PREVIEW_AHEAD
                        if (self->_round107 != round107) return;
                        if (atomic_load(&round107->flow.phase) != 2 * (clip * PreviewFrames + frame) + 1) {
                            [self stopPreview:@"图像交接已失效。"];
                            return;
                        }
#endif
                        if (![self previewCurrent]) return;
                        if (self->_pendingImage || clip*PreviewFrames + frame != self->_accepted) {
                            [self stopPreview:@"帧顺序错误。"];
                            return;
                        }
                        self->_pendingSample = sample;
                        self->_pendingImage = owner;
                    });
#if CHECK27_PREVIEW_AHEAD
                    return true;
                    };
                    // Only the main queue examines UIKit. The worker observes this
                    // round's atomic cancellation and task identity on both sides of wait.
                    P107Action live = ^bool{
                        return self.localRun == task && allowed() &&
                               atomic_load(&round107->flow.phase) != UINT_MAX;
                    };
                    return p107Push(&round107->flow, clip, frame, true, live, publish, ^bool{
#endif
                    // Only the worker waits. One slot, released on handoff or cancellation.
                    double left = until - CACurrentMediaTime();
                    if (left <= 0) return NO;
                    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, (int64_t)(left*NSEC_PER_SEC));
                    return !dispatch_semaphore_wait(ack, deadline) && allowed();
#if CHECK27_PREVIEW_AHEAD
                    });
#endif
                }
            };
            PreviewStatus status;
#if CHECK27_PREVIEW_AHEAD
            if (!round107) status = PreviewImageError;
            else {
#endif
            @autoreleasepool { status = RunPreviewUntil(until, allowed, deliver); }
#if CHECK27_PREVIEW_AHEAD
                if (status == PreviewOK && !p107Complete(&round107->flow)) status = PreviewFrameError;
            }
#endif
#if CHECK27_PREVIEW_LOOP
            uint64_t after = status == PreviewOK && allowed() ? previewSample(0, 0).footprint : 0;
#endif
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self->_previewAck != ack) return;
                if (![self previewCurrent]) return;
                BOOL completed = NO;
                NSString *message = @"解码失败。";
                if (CACurrentMediaTime() >= until) message = @"播放超时。";
                else if (!cool() || status == PreviewStopped) message = @"温控或前台状态中止。";
#if CHECK27_PREVIEW_LOCAL
                else if (status == PreviewLocalError) message = @"内置 MP4 读取、解封装或样本核验失败，未开始解码。";
#endif
                else if (status == PreviewOK && self->_accepted != PreviewFrames * PreviewClips) message = @"交接帧数不足。";
                else if (status == PreviewOK) { message = @"逐帧校验完成。"; completed = YES; }
                else if (status == PreviewFrameError) message = @"帧顺序、尺寸或像素校验失败。";
                else if (status == PreviewImageError) message = @"无法创建预览图像。";
                else if (status == PreviewMetalUnavailable) message = @"Metal 不可用，GPU 换色未测。";
                else if (status == PreviewMetalTimeout) message = @"GPU 换色超时，校验未完成。";
                else if (status == PreviewMetalError) message = @"GPU 命令或读回失败。";
#if CHECK27_PREVIEW_LOOP
                if (completed) {
                    self->_series.endBytes[round] = after;
                    task.completedUnitCount = ++self->_series.completed;
                    if (self->_series.completed < PreviewRounds) return;
                } else message = [NSString stringWithFormat:@"第 %u 轮，%@", round + 1, message];
#endif
                [self stopPreview:message completed:completed];
            });
        }
    });
#if CHECK27_PREVIEW_LOCAL
    // The serial worker enqueues all handoffs and its final status before leaving
    // the group. Reopen controls on the same main queue only after both drain.
    dispatch_group_notify(_jobs, dispatch_get_main_queue(), ^{
        Controller *owner = weakSelf;
        if (owner.localRun != task) return;
#if CHECK27_PREVIEW_LOOP
        // Both queues have drained the old round. Keep its last picture until
        // the next handoff and invalidate its timer by changing the semaphore.
        if (owner.previewing && [owner previewCurrent]) {
            if (owner->_series.completed != round + 1 || owner->_series.completed >= PreviewRounds ||
                tb_frame_local_busy()) {
                [owner stopPreview:@"上轮尚未完整收尾，连续复测中止。"];
            } else {
                owner->_previewDeadline = fmin(owner->_series.deadline, CACurrentMediaTime() + PreviewSeconds);
                owner->_previewAck = dispatch_semaphore_create(0);
                owner->_accepted = 0;
                owner->_nextTarget = 0;
                owner->_progress.text = [NSString stringWithFormat:@"第 %u / %u 轮，重新读取并核验两段 MP4。",
                                         owner->_series.completed + 1, PreviewRounds];
                [owner runPreviewRound];
                return;
            }
        }
#endif
        owner.localRun = nil;
        owner->_played = NO;
        owner->_play.enabled = YES;
        UIButtonConfiguration *button = owner->_play.configuration;
        button.title = [owner localTitle];
        owner->_play.configuration = button;
        owner->_observe.enabled = YES;
        owner->_textButton.enabled = YES;
        owner->_vtButton.enabled = !owner->_vtTried;
        owner->_run.enabled = owner->_restoreRun;
    });
#endif
}
#endif

- (void)didReceiveMemoryWarning {
    [super didReceiveMemoryWarning];
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Memory];
#endif
#if CHECK27_PREVIEW_RENDERER
    [_renderer stop:@"内存压力中止"];
#endif
#if TARGET_OS_IOS
    [_present stop:@"内存压力中止"];
#endif
    [self finish:@"内存压力中止图像检查。"];
    [self stopText:@"内存压力中止混排检查。"];
#if CHECK27_PREVIEW
#if TARGET_OS_IOS
    [self clearVTStill];
#endif
    [self stopVT:@"内存压力中止。"];
    [self stopPreview:@"内存压力中止。"];
    _screen.image = nil;
    _screen.hidden = YES;
#endif
}

- (void)endDragSample:(NSString *)reason {
    if (!_link) return;
    [_link invalidate];
    _link = nil;
#if TARGET_OS_IOS
    _dragScreen = nil;
    _timing.text = checkDragReport(reason, _drag, _frames);
#else
    unsigned n = _frames.intervals;
    _timing.text = !n ? [reason stringByAppendingString:@" · 间隔样本不足"] :
        [NSString stringWithFormat:@"%@ · %u 个间隔    平均 %.1f ms    最长 %.1f ms    超过 20 ms 共 %u 次",
         reason, n, _frames.totalMs / n, _frames.maxMs, _frames.over20];
#endif
}

- (void)tick:(CADisplayLink *)link {
    if (!link || _link != link) {
#if TARGET_OS_IOS
        if (_link) _drag.entryReady = NO;
#endif
        return;
    }
#if TARGET_OS_IOS
    // Sample entry before any thermal check, screen check or metric calculation.
    double entry = CACurrentMediaTime();
    if (!cool()) [self endDragSample:@"温控中止"];
    else if (!_dragScreen || self.viewIfLoaded.window.windowScene.screen != _dragScreen)
        [self endDragSample:@"屏幕切换"];
    else if (isfinite(entry) && entry >= _drag.start + 8.) [self endDragSample:@"达到时限"];
    else checkDragRecord(&_drag, &_frames, link.timestamp, link.targetTimestamp, entry);
#else
    if (!cool()) [self endDragSample:@"温控中止"];
    else addFrame(&_frames, link.timestamp);
#endif
}

- (void)scrollViewWillBeginDragging:(UIScrollView *)scroll {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [_resume stop:C63Busy];
#endif
#if CHECK27_PREVIEW_RENDERER
    [_renderer stop:@"开始滚动"];
#endif
#if TARGET_OS_IOS
    [_present stop:@"开始滚动"];
#endif
    [self cancelPath];
    [self stopText:@"开始滚动，混排检查已停止。"];
    [self endDragSample:@"中断"];
#if CHECK27_PREVIEW
    [self stopVT:@"开始滚动，检查中止。"];
#if CHECK27_PREVIEW_LOCAL
    if (self.localRun) {
        [self stopPreview:@"开始滚动，播放中止。"];
        _timing.text = @"播放退出中，跳过本次滚动统计。";
        return;
    }
#endif
    if (self.previewing) {
        _previewUserScrolled = YES;
        _timing.text = @"播放期间暂停滚动统计。";
        return;
    }
#endif
    if (self.running || !cool()) {
        _timing.text = @"正在检查图像或温度高，跳过本次滚动。";
        return;
    }
    _frames = (Frames){0};
    CADisplayLink *link = [self.view.window.windowScene displayLinkWithTarget:self selector:@selector(tick:)];
    _link = link;
    _timing.text = link ? @"正在记录显示回调，最长 8 秒。" : @"无法创建显示回调。";
    if (!link) return;
#if TARGET_OS_IOS
    _dragScreen = self.view.window.windowScene.screen;
    _drag = (Check27Drag){.maximum = _dragScreen.maximumFramesPerSecond, .start = CACurrentMediaTime()};
#endif
    [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 8 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (self->_link == link) [self endDragSample:@"达到时限"];
    });
}

- (void)scrollViewDidEndDragging:(UIScrollView *)scroll willDecelerate:(BOOL)decelerate {
    if (!decelerate) [self endDragSample:@"拖动结束"];
}
- (void)scrollViewDidEndDecelerating:(UIScrollView *)scroll { [self endDragSample:@"滚动停止"]; }
- (void)inactive {
#if CHECK27_PREVIEW_RENDERER
    [_renderer stop:@"离开前台"];
#endif
#if TARGET_OS_IOS
    [_present stop:@"离开前台"];
#endif
    [self expirePower];
    [self cancelPath];
    [self stopText:@"离开前台，混排检查已停止。"];
#if CHECK27_PREVIEW
#if TARGET_OS_IOS
    [self clearVTStill];
#endif
    [self stopVT:@"离开前台，检查中止。"];
    [self stopPreview:@"离开前台，播放中止。"];
#endif
    [self finish:@"离开前台，检查中止。"];
    [self endDragSample:@"离开前台"];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [((TouchWindow *)self.window).resumeRun stop:C63Disconnected];
#endif
    self.window = [[TouchWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [Controller new];
    [self.window makeKeyAndVisible];
}
- (void)windowScene:(UIWindowScene *)scene didUpdateEffectiveGeometry:(UIWindowSceneGeometry *)previous {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [((TouchWindow *)self.window).resumeRun geometry:scene];
#endif
    if (scene == self.window.windowScene) [(TouchWindow *)self.window syncGeometry:YES];
}
- (void)sceneDidBecomeActive:(UIScene *)scene {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    Check27ResumeRun *run = ((TouchWindow *)self.window).resumeRun;
    double entry = run ? CACurrentMediaTime() : 0.;
#endif
    [(TouchWindow *)self.window setTouchForeground:YES];
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    if (run) [run activated:scene start:entry restored:CACurrentMediaTime()];
#endif
}
- (void)sceneWillResignActive:(UIScene *)scene {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    [((TouchWindow *)self.window).resumeRun observe:C63Resign scene:scene];
#endif
    [(TouchWindow *)self.window setTouchForeground:NO];
    [(Controller *)self.window.rootViewController inactive];
}
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
- (void)sceneDidEnterBackground:(UIScene *)scene {
    [((TouchWindow *)self.window).resumeRun observe:C63EnterBackground scene:scene];
}
- (void)sceneWillEnterForeground:(UIScene *)scene {
    [((TouchWindow *)self.window).resumeRun observe:C63EnterForeground scene:scene];
}
#endif
- (void)sceneDidDisconnect:(UIScene *)scene {
#ifdef TB_CHECK_RESUME_IMPLEMENTATION
    if (!self.window.windowScene || scene == self.window.windowScene)
        [((TouchWindow *)self.window).resumeRun stop:C63Disconnected];
#endif
    [(TouchWindow *)self.window setTouchForeground:NO];
    [(Controller *)self.window.rootViewController inactive];
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass([AppDelegate class]));
    }
}
