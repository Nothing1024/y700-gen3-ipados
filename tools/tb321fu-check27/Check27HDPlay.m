// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional foreground-only HD software preview. One manual pass per clip.
#import <UIKit/UIKit.h>
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
#import "VideoHub117.h"
#endif
#import <QuartzCore/QuartzCore.h>
#import "PreviewHD.h"
#include <math.h>

#if !CHECK27_HD_PLAY || !CHECK27_PREVIEW_HD
#error "Select the standalone Check27 HD playback target"
#endif

enum { HDCount108 = 30 };
static const double interval108 = 1. / 30.;

static BOOL cool108(void) {
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    return state == NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair;
}

// Except for the two atomic fields, the worker only reads immutable inputs.
// A signal wakes the worker but is never by itself a positive acknowledgement.
@interface HDJob108 : NSObject
@property(nonatomic) BOOL hevc;
@property(nonatomic) double start, deadline;
@property(nonatomic,strong) dispatch_semaphore_t wake;
@property(atomic) BOOL cancelled;
@property(atomic) unsigned acknowledged;
@end
@implementation HDJob108
@end

// Main queue only. A disconnected scene cannot open a second decoder or
// reset the per-process one-shot limit. Keep only two short text results.
static HDJob108 *active108;
static NSString *history108[2];
static NSString *report108[2];
static NSString *observed108[2];  // nil until an explicit choice. Never derived from arrival or assignment.

// A manual observation can describe a partial pass, independently of drain/CRC.
// The last assignment is still partial until its full display interval is acknowledged.
static BOOL allowAnswer108(unsigned received, unsigned assigned, unsigned confirmed, NSInteger answer) {
    return assigned > 0 && assigned <= received && received <= HDCount108 && confirmed <= assigned &&
        answer >= 0 && answer < 4 && (answer != 0 || confirmed == HDCount108);
}

static NSArray<NSString *> *answers108(unsigned assigned) {
    if (assigned == 1) return @[@"全段连续", @"只见静图", @"未见画面", @"无法确认"];
    return @[@"全段连续", @"片段变化", @"卡顿或无图", @"无法确认"];
}

static BOOL within108(HDJob108 *job, double now) {
    return isfinite(now) && now >= job.start && now < job.deadline;
}

static BOOL shape108(CGImageRef image) {
    return image && CGImageGetWidth(image) == 1920 && CGImageGetHeight(image) == 1080 &&
        CGImageGetBitsPerComponent(image) == 8 && CGImageGetBitsPerPixel(image) == 32 &&
        CGImageGetBytesPerRow(image) == 7680 &&
        CGImageGetAlphaInfo(image) == kCGImageAlphaPremultipliedLast &&
        (CGImageGetBitmapInfo(image) & kCGBitmapByteOrderMask) == kCGBitmapByteOrder32Big;
}

static UILabel *label108(NSString *text, UIFontTextStyle style) {
    UILabel *label = [UILabel new];
    label.text = text;
    label.font = [UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory = YES;
    label.numberOfLines = 0;
    return label;
}

@interface HDPlayController : UIViewController<UIScrollViewDelegate>
@property(atomic,strong) HDJob108 *run;
- (void)inactive;
@end

#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
@interface HDPlayController () <VideoPage117>
@end
#endif

@implementation HDPlayController {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    UIButton *_back117;
    uint64_t _token119;
    VideoEnd119 _end119;
#endif
    dispatch_queue_t _work;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    UIScrollView *_page;
    UISegmentedControl *_choice, *_observation;
    UILabel *_question;
    unsigned _answerClip;  // One-based. Only the uninterrupted, originating scene can answer.
    unsigned _answerConfirmed;  // Frozen when the main queue stops accepting frames.
    UIButton *_button;
    UIImageView *_screen;
    UILabel *_status, *_details, *_history;
    CADisplayLink *_link;
    NSTimer *_timer;
    CGRect _originalScreen;
    id _pending;
    unsigned _received, _assigned, _longGaps;
    double _target, _next, _first, _last, _longest;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _work = dispatch_queue_create("check27.hd.preview", DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _page = [UIScrollView new];
    _page.translatesAutoresizingMaskIntoConstraints = NO;
    _page.delegate = self;
    [self.view addSubview:_page];
    _choice = [[UISegmentedControl alloc] initWithItems:@[@"H.264", @"HEVC"]];
    _choice.selectedSegmentIndex = history108[0] && !history108[1] ? 1 : 0;
    [_choice addTarget:self action:@selector(selected) forControlEvents:UIControlEventValueChanged];
    _button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _screen = [UIImageView new];
    _screen.contentMode = UIViewContentModeScaleAspectFit;
    _screen.backgroundColor = UIColor.secondarySystemBackgroundColor;
    _screen.isAccessibilityElement = YES;
    _screen.accessibilityLabel = @"静音预览区";
    // A full-size image must not resize the control or scroll the stop button away.
    for (int axis = 0; axis <= 1; ++axis) {
        [_screen setContentCompressionResistancePriority:1 forAxis:(UILayoutConstraintAxis)axis];
        [_screen setContentHuggingPriority:1 forAxis:(UILayoutConstraintAxis)axis];
    }
    _status = label108(@"", UIFontTextStyleHeadline);
    _details = label108(@"", UIFontTextStyleBody);
    _history = label108(@"", UIFontTextStyleFootnote);
    _question = label108(@"", UIFontTextStyleHeadline);
    _observation = [[UISegmentedControl alloc] initWithItems:answers108(0)];
    _observation.apportionsSegmentWidthsByContent = YES;
    [_observation addTarget:self action:@selector(observed:) forControlEvents:UIControlEventValueChanged];
    UILabel *intro = label108(@"音频关闭 · 每段限一次，含排队最多 6 秒。", UIFontTextStyleSubheadline);
    UILabel *help = label108(@"逐帧核验后交给界面，目标 30 帧/秒。请目视确认画面是否连续变化。赋图不证明实际显示或硬件解码。", UIFontTextStyleFootnote);
    for (UILabel *label in @[intro, help, _history]) label.textColor = UIColor.secondaryLabelColor;
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label108(@"1080p 软件解码预览", UIFontTextStyleTitle2), intro, _choice,
        _button, _screen, _status, _question, _observation, _details, help, _history]];
    body.translatesAutoresizingMaskIntoConstraints = NO;
    body.axis = UILayoutConstraintAxisVertical;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117 = VideoBack117(self);
    [body addArrangedSubview:_back117];
#endif
    body.spacing = 10;
    [_page addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _page.contentLayoutGuide;
    NSLayoutConstraint *fill = [body.widthAnchor constraintEqualToAnchor:content.widthAnchor constant:-32];
    fill.priority = UILayoutPriorityDefaultHigh;
    NSLayoutConstraint *fit = [_screen.heightAnchor constraintEqualToAnchor:_screen.widthAnchor multiplier:9./16.];
    fit.priority = UILayoutPriorityDefaultLow;
    [NSLayoutConstraint activateConstraints:@[
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:12],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [body.centerXAnchor constraintEqualToAnchor:content.centerXAnchor],
        [body.widthAnchor constraintLessThanOrEqualToConstant:720],
        [body.widthAnchor constraintLessThanOrEqualToAnchor:content.widthAnchor constant:-32], fill,
        [_button.heightAnchor constraintGreaterThanOrEqualToConstant:48],
        [_choice.heightAnchor constraintGreaterThanOrEqualToConstant:44],
        [_screen.heightAnchor constraintLessThanOrEqualToAnchor:_page.frameLayoutGuide.heightAnchor multiplier:.48], fit]];
    [self selected];
    (void)cool108();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName n in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:n object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}
// The answer control may require scrolling after playback. Test its host,
// not the cleared preview image's position.
- (BOOL)ownsAnswerWindow:(UIWindow *)window {
    UIWindowScene *scene = _scene;
    return window && window == _window && scene && window.windowScene == scene &&
        window.rootViewController == self && !window.hidden && window.alpha >= .99 &&
        !self.presentedViewController;
}
- (void)controls {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117.enabled = !VideoPlayBusy117();
#endif
    NSInteger index = _choice.selectedSegmentIndex;
    BOOL used = (NSUInteger)index >= 2 || history108[index] != nil;
    _choice.enabled = !self.run;
    BOOL playableIndex = (NSUInteger)index < 2;
    if (_answerClip && ![self ownsAnswerWindow:self.viewIfLoaded.window]) _answerClip = 0;
    BOOL mayAnswer = playableIndex && !self.run && _answerClip == (unsigned)index + 1 && !observed108[index];
    _question.hidden = _observation.hidden = !mayAnswer;
    _observation.enabled = mayAnswer;
    _observation.selectedSegmentIndex = UISegmentedControlNoSegment;
    if (mayAnswer) {
        NSArray<NSString *> *labels = answers108(_assigned);
        for (NSUInteger i = 0; i < labels.count; ++i) {
            [_observation setTitle:labels[i] forSegmentAtIndex:i];
            [_observation setEnabled:allowAnswer108(_received, _assigned, _answerConfirmed, (NSInteger)i) forSegmentAtIndex:i];
        }
    }
    _question.text = mayAnswer ? [NSString stringWithFormat:@"%@ 实际看到什么？（确认 %u/30）",
                                  index ? @"HEVC" : @"H.264", _answerConfirmed] : @"";
    _button.enabled = self.run ? _link != nil : !used;
    [_button setTitle:self.run ? (_link ? @"停止预览" : @"正在收尾") : (used ? @"本段已使用" : @"开始静音预览")
             forState:UIControlStateNormal];
    _history.text = [NSString stringWithFormat:@"本次启动\nH.264　%@　目视%@\nHEVC　%@　目视%@",
                     history108[0] ?: @"未运行", observed108[0] ?: @"未确认",
                     history108[1] ?: @"未运行", observed108[1] ?: @"未确认"];
}
- (void)observed:(UISegmentedControl *)sender {
    NSInteger clip = _choice.selectedSegmentIndex, answer = sender.selectedSegmentIndex;
    UIWindow *window = self.viewIfLoaded.window;
    if (sender != _observation || sender.hidden || !sender.enabled || active108 || self.run ||
        (NSUInteger)clip >= 2 || _answerClip != (unsigned)clip + 1 || observed108[clip]) return;
    if (![self ownsAnswerWindow:window] || sender.window != window || !window.isKeyWindow ||
        window.windowScene.activationState != UISceneActivationStateForegroundActive) {
        _answerClip = 0;
        [self controls];
        return;
    }
    if (!allowAnswer108(_received, _assigned, _answerConfirmed, answer)) {
        sender.selectedSegmentIndex = UISegmentedControlNoSegment;
        return;
    }
    _answerClip = 0;
    observed108[clip] = answers108(_assigned)[(NSUInteger)answer];
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    VideoAnswer119(_token119, (unsigned)answer + 1);
#endif
    [self controls];
}
- (void)selected {
    if (self.run) return;
    NSInteger clip = _choice.selectedSegmentIndex;
    if ((NSUInteger)clip >= 2) return;
    _answerClip = 0;
    _status.text = history108[clip] ?: @"请选择一段手动预览";
    _details.text = report108[clip] ?: @"";
    [self controls];
}
- (BOOL)visible {
    UIWindow *w = _window;
    UIWindowScene *scene = _scene;
    if (!w || !scene || self.viewIfLoaded.window != w || w.windowScene != scene ||
        !w.isKeyWindow || w.hidden || w.alpha < .99 || w.rootViewController != self ||
        scene.activationState != UISceneActivationStateForegroundActive ||
        self.presentedViewController || _page.dragging || _page.decelerating) return NO;
    for (UIView *item in @[_screen, _button]) {
        if (item.window != w || CGRectIsEmpty(item.bounds) ||
            !CGRectContainsRect(_page.bounds, [_page convertRect:item.bounds fromView:item])) return NO;
        for (UIView *v = item; v && v != w; v = v.superview)
            if (v.hidden || v.alpha < .99) return NO;
    }
    return CGRectEqualToRect(_originalScreen, [w convertRect:_screen.bounds fromView:_screen]);
}
- (NSString *)counts:(HDJob108 *)job {
    NSMutableString *text = [NSMutableString stringWithFormat:@"接收 %u · 赋图 %u / 30 · 确认 %u",
                             _received, _assigned, job.acknowledged];
    if (_assigned) [text appendFormat:@"\n点按至首次赋图 %.1f ms", (_first - job.start) * 1000.];
    if (_assigned > 1) [text appendFormat:@"\n界面赋图平均 %.1f 帧/秒 · 最长 %.1f ms · ≥ 50 ms 共 %u 次",
                        (_assigned - 1) / (_last - _first), _longest * 1000., _longGaps];
    return text;
}
- (void)finish:(NSString *)reason detail:(NSString *)detail {
    HDJob108 *job = self.run;
    if (!job || !_link) return;
    _answerConfirmed = job.acknowledged;
    job.cancelled = YES;
    [_link invalidate];
    _link = nil;
    [_timer invalidate];
    _timer = nil;
    _screen.image = nil;
    _pending = nil;
    dispatch_semaphore_signal(job.wake);
    history108[job.hevc] = [NSString stringWithFormat:@"%@ · 赋图 %u/30", reason, _assigned];
    _status.text = [NSString stringWithFormat:@"%@ · %@", job.hevc ? @"HEVC" : @"H.264", reason];
    _details.text = detail.length ? [NSString stringWithFormat:@"%@\n%@", [self counts:job], detail] : [self counts:job];
    report108[job.hevc] = [_details.text copy];
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    if (_token119) VideoCommit119(_token119, (VideoResult119){_end119, 6, {
        _received, _assigned, _answerConfirmed,
        _assigned ? (int64_t)((_first-job.start)*1e6) : INT64_MIN,
        _assigned > 1 ? (int64_t)(_longest*1e6) : INT64_MIN,
        _assigned > 1 ? (int64_t)_longGaps : INT64_MIN
    }});
#endif
    _answerClip = _assigned && [self visible] ? (unsigned)job.hevc + 1 : 0;
    [self controls];
}
- (BOOL)accept:(HDJob108 *)job {
    if (!job || self.run != job || !_link || active108 != job) return NO;
    if (!within108(job, CACurrentMediaTime())) [self finish:@"超时或时钟异常" detail:nil];
    else if (job.cancelled || !cool108()) [self finish:@"温控或取消中止" detail:nil];
    else if (_choice.selectedSegmentIndex != (NSInteger)job.hevc || ![self visible])
        [self finish:@"窗口变化，已停止" detail:nil];
    else return YES;
    return NO;
}
- (void)receive:(id)image frame:(unsigned)frame job:(HDJob108 *)job {
    if (![self accept:job]) return;
    if (!image || _pending || frame >= HDCount108 || frame != _received || frame != _assigned ||
        frame != job.acknowledged) {
        [self finish:@"帧顺序或交接异常" detail:nil];
        return;
    }
    _pending = image;
    ++_received;
}
- (void)tick:(CADisplayLink *)link {
    HDJob108 *job = self.run;
    if (link != _link || ![self accept:job]) return;
    double target = link.targetTimestamp, slot = target - link.timestamp;
    if (!isfinite(target) || !isfinite(slot) || slot <= 0 || target <= 0 || target < _target) {
        [self finish:@"显示回调时钟异常" detail:nil];
        return;
    }
    if (target == _target) return;
    _target = target;
    if (_assigned == HDCount108) {
        // No early tolerance for the last hold. Require both a later display
        // target and a full interval of wall time since UIImageView assignment.
        if (job.acknowledged == HDCount108 - 1 && target >= _next &&
            CACurrentMediaTime() - _last >= interval108 && [self accept:job]) {
            job.acknowledged = HDCount108;
            dispatch_semaphore_signal(job.wake);
        }
        return;
    }
    double tolerance = fmin(interval108 / 2. - 1e-6, slot / 2. + 1e-6);
    if (!_pending || target + tolerance < _next) return;
    UIImage *picture = [[UIImage alloc] initWithCGImage:(__bridge CGImageRef)_pending];
    if (!picture) { [self finish:@"无法创建预览图" detail:nil]; return; }
    if (![self accept:job]) return;
    if (!_next || target > _next + tolerance) _next = target;
    _next += interval108;
    _screen.image = picture;
    _pending = nil;
    double assignedAt = CACurrentMediaTime();
    if (![self accept:job]) return;
    if (!within108(job, assignedAt) || (_assigned && assignedAt <= _last)) {
        [self finish:@"赋图计时异常" detail:nil];
        return;
    }
    if (!_assigned) _first = assignedAt;
    else {
        double gap = assignedAt - _last;
        _longest = fmax(_longest, gap);
        if (gap >= .050) ++_longGaps;
    }
    _last = assignedAt;
    if (++_assigned == HDCount108) _next = target + interval108;
    else {
        job.acknowledged = _assigned;
        dispatch_semaphore_signal(job.wake);
    }
    if (_assigned == 1 || _assigned % 5 == 0) _details.text = [self counts:job];
}
- (void)startWorker:(HDJob108 *)job {
    __weak HDPlayController *weakSelf = self;
    dispatch_group_t tasks = dispatch_group_create();
    __block PreviewHDStatus status = PreviewHDStopped;
    __block NSString *result = nil, *sinkFailure = nil;
    __block BOOL onTime = NO;
    dispatch_group_async(tasks, _work, ^{
        @autoreleasepool {
            __block BOOL stopped = NO;
            CheckAllowed allowed = ^BOOL{
                if (!stopped && (job.cancelled || !cool108() || !within108(job, CACurrentMediaTime())))
                    stopped = YES;
                return !stopped;
            };
            PreviewHDProgress progress = ^(NSString *detail) {
                if (!allowed() || !detail.length) return;
                NSString *snapshot = [detail copy];
                dispatch_async(dispatch_get_main_queue(), ^{
                    HDPlayController *owner = weakSelf;
                    if ([owner accept:job]) owner->_status.text = snapshot;
                });
            };
            HDPlaySink108 sink = ^BOOL(unsigned frame, CGImageRef image) {
                @autoreleasepool {
                    if (!allowed()) return NO;
                    if (frame >= HDCount108 || frame != job.acknowledged || !shape108(image)) {
                        stopped = YES;
                        sinkFailure = @"图像布局或帧序无效";
                        return NO;
                    }
                    id held = CFBridgingRelease(CGImageRetain(image));
                    dispatch_async(dispatch_get_main_queue(), ^{
                        HDPlayController *owner = weakSelf;
                        if (owner) [owner receive:held frame:frame job:job];
                        else {
                            job.cancelled = YES;
                            dispatch_semaphore_signal(job.wake);
                        }
                    });
                    if (!allowed()) return NO;
                    double left = job.deadline - CACurrentMediaTime();
                    if (!isfinite(left) || left <= 0 || left > HDSeconds ||
                        dispatch_semaphore_wait(job.wake, dispatch_time(DISPATCH_TIME_NOW,
                                                (int64_t)(left * NSEC_PER_SEC)))) {
                        stopped = YES;
                        sinkFailure = @"交接超时或时钟异常";
                        return NO;
                    }
                    if (!allowed()) return NO;
                    if (job.acknowledged != frame + 1) {
                        stopped = YES;
                        sinkFailure = @"确认帧序不一致";
                        return NO;
                    }
                    return YES;
                }
            };
            NSString *detail = nil;
            if (allowed()) status = RunHDPlay108(job.hevc, job.deadline, allowed, progress, sink, &detail);
            onTime = allowed();
            result = [detail copy];
        }
    });
    // The group has left the serial worker. Its handoff blocks precede this
    // notification on the same main queue, including the last failed attempt.
    dispatch_group_notify(tasks, dispatch_get_main_queue(), ^{
        HDPlayController *owner = weakSelf;
        if (active108 != job) return;
        if ([owner accept:job]) {
            NSString *reason;
            if (sinkFailure) reason = sinkFailure;
            else if (!onTime || status == PreviewHDStopped) reason = @"预览已中止";
            else if (status != PreviewHDOK) reason = @"软件核验未通过";
            else if (!result.length || owner->_pending || owner->_received != HDCount108 ||
                     owner->_assigned != HDCount108 || job.acknowledged != HDCount108)
                reason = @"交接或收尾证据不足";
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
            else reason = nil;
            if ([owner accept:job]) {
                owner->_end119 = !reason ? VideoChecked119 :
                    (!sinkFailure && (!onTime || status == PreviewHDStopped)) ? VideoInterrupted119 : VideoFailed119;
                [owner finish:reason ?: @"校验及界面交接完成" detail:onTime ? result : nil];
            }
#else
            else reason = @"校验及界面交接完成";
            if ([owner accept:job]) [owner finish:reason detail:onTime ? result : nil];
#endif
        }
        active108 = nil;
        if (owner.run == job) {
            owner.run = nil;
            [owner controls];
        }
    });
}
- (void)toggle {
    double start = CACurrentMediaTime(), deadline = start + HDSeconds;
    if (self.run) { [self finish:@"手动停止" detail:nil]; return; }
    if (active108) { _status.text = @"上一窗口正在收尾，请稍后再试"; return; }
    NSInteger index = _choice.selectedSegmentIndex;
    if ((NSUInteger)index >= 2 || history108[index]) { [self controls]; return; }
    _window = self.viewIfLoaded.window;
    _scene = _window.windowScene;
    _originalScreen = [_window convertRect:_screen.bounds fromView:_screen];
    if (!isfinite(start) || start < 0 || !isfinite(deadline) || deadline <= start || !cool108() ||
        ![self visible]) {
        _status.text = @"请在前台完整露出按钮与画面，等待温度合适";
        return;
    }
    CADisplayLink *link = [_scene displayLinkWithTarget:self selector:@selector(tick:)];
    if (!link) { _status.text = @"无法创建显示回调"; return; }
    HDJob108 *job = [HDJob108 new];
    job.start = start;
    job.deadline = deadline;
    job.hevc = index == 1;
    job.wake = dispatch_semaphore_create(0);
    double left = deadline - CACurrentMediaTime();
    if (!job.wake || !isfinite(left) || left <= 0 || left > HDSeconds) {
        [link invalidate];
        _status.text = @"启动条件不满足";
        return;
    }
    _answerClip = 0;
    _received = _assigned = _longGaps = 0;
    _target = _next = _first = _last = _longest = 0;
    _pending = nil;
    active108 = job;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _token119 = VideoBegin119(6 + (unsigned)index);
    _end119 = VideoInterrupted119;
#endif
    history108[index] = @"本段已启动";
    self.run = job;
    _link = link;
    _link.preferredFrameRateRange = CAFrameRateRangeMake(30, 30, 30);
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    __weak HDPlayController *weakSelf = self;
    _timer = [NSTimer timerWithTimeInterval:left repeats:NO block:^(NSTimer *timer) {
        HDPlayController *owner = weakSelf;
        if (owner.run == job && owner->_timer == timer) [owner finish:@"达到 6 秒上限" detail:nil];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    _status.text = @"等待软件解码 · 音频关闭";
    _details.text = [self counts:job];
    [self controls];
    [self startWorker:job];
}

- (void)inactive {
    [self finish:@"离开前台，已停止" detail:nil];
    _answerClip = 0;
    [self controls];
}
- (void)lost:(NSNotification *)note {
    if (note.object == _window) [self inactive];
}
- (void)thermal:(NSNotification *)note {
    HDJob108 *job = self.run;
    if (!job || cool108()) return;
    job.cancelled = YES;
    dispatch_semaphore_signal(job.wake);
    if (NSThread.isMainThread) [self finish:@"温控中止" detail:nil];
    else dispatch_async(dispatch_get_main_queue(), ^{
        if (self.run == job) [self finish:@"温控中止" detail:nil];
    });
}
- (void)scrollViewWillBeginDragging:(UIScrollView *)view {
    [self finish:@"滚动时已停止" detail:nil];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_link && ![self visible]) [self finish:@"布局变化，已停止" detail:nil];
}
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [self finish:@"窗口尺寸变化，已停止" detail:nil];
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
}
- (void)viewWillDisappear:(BOOL)animated {
    [self inactive];
    [super viewWillDisappear:animated];
}
- (void)didReceiveMemoryWarning {
    [self finish:@"内存警告，已停止" detail:nil];
    [super didReceiveMemoryWarning];
}
@end

#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
UIViewController<VideoPage117> *VideoPlay117(void) { return [HDPlayController new]; }
BOOL VideoPlayBusy117(void) { return active108 != nil; }
#else
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [HDPlayController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(HDPlayController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(HDPlayController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene {
    [(HDPlayController *)self.window.rootViewController inactive];
    self.window = nil;
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([AppDelegate class])); }
}
#endif
