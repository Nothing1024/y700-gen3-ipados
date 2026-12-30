// SPDX-License-Identifier: BSD-2-Clause-Patent
// Manual foreground delivery of the two fixed, verified 420v streams.
#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#import "Samples135.h"
#include <stdbool.h>
#include <math.h>

// POLICY135_BEGIN
enum { Count135 = 30 };
static const double period135 = 1./30.;
typedef struct {
    unsigned offered, sent, confirmed, late, gaps, pauses;
    unsigned pulses, sendingTicks, copyTicks, missing, backpressure, retries;
    double pulseStart, pulseLast, pulseMax;
    double target, allowance, lastGrant, first, last, longest, media;
    bool running, rendering, ready;
} Flow135;
typedef enum { Bad135, Hold135, Grant135, Expired135, Final135 } Action135;

static bool valid135(double start, double last, double now) {
    return isfinite(start) && start > 0 && last >= start && now >= last && now < start+HDSeconds;
}
static bool accept135(Flow135 *f, unsigned n) {
    if (n >= Count135 || n != f->offered || n != f->sent || n != f->confirmed) return false;
    ++f->offered;
    return true;
}
static int tick135(Flow135 *f, double stamp, double target) {
    double slot = target-stamp;
    if (!isfinite(slot) || !isfinite(target) || stamp <= 0 || slot <= 0 || target < f->target) return -1;
    if (target == f->target) return 0;
    f->target = target;
    f->allowance = fmin(period135/2.-1e-6, slot/2.+1e-6);
    return 1;
}
// Distinct display targets, timed at entry on the main thread. A callback
// does not imply a scanout, a new image, or even that we can enqueue.
static bool pulse135(Flow135 *f, double now, bool busy, bool sending) {
    if (!isfinite(now) || now <= 0 || now < f->pulseLast) return false;
    if (!f->running) return true;
    if (f->pulses) f->pulseMax = fmax(f->pulseMax,now-f->pulseLast);
    else f->pulseStart = now;
    f->pulseLast = now;
    ++f->pulses;
    if (busy) {
        if (sending) ++f->sendingTicks;
        else ++f->copyTicks;
    }
    return true;
}
static bool expired135(const Flow135 *f) {
    return f->sent && f->sent < Count135 && f->media >= (f->sent+1)/30.;
}
static int window135(double media) {
    if (media >= .10 && media < .45) return 0;
    if (media >= .55 && media < .93) return 1;
    return -1;
}
static bool advance135(Flow135 *f, double media) {
    if (!isfinite(media) || media < f->media || (!f->running && media != 0)) return false;
    f->media = media;
    return true;
}
// Keep one frame of lead. Never send two pictures for one display target,
// jump over a late picture or catch up by bursting after an interruption.
static Action135 plan135(Flow135 *f, double now, bool room) {
    const unsigned n = f->sent;
    if (n > Count135 || f->offered < n || f->offered > n+1 ||
        f->confirmed > n || (n < Count135 && f->confirmed != n)) return Bad135;
    if (n == Count135) {
        if (f->confirmed == Count135-1 && f->media >= 1 &&
            now-f->last >= period135 && f->target >= f->lastGrant+period135)
            return Final135;
        return Hold135;
    }
    if (expired135(f)) return Expired135;
    if (f->target <= f->lastGrant ||
        (n && (!f->running || f->media + f->allowance < (n-1)/30.))) return Hold135;
    if (f->offered == n) {
        if (f->running) ++f->missing;
        return Hold135;
    }
    if (!room) { ++f->backpressure; return Hold135; }
    f->lastGrant = f->target;
    return Grant135;
}
static bool delivered135(Flow135 *f, unsigned n, double wall, double media) {
    if (n != f->sent || n >= Count135 || f->offered != n+1 || f->confirmed != n ||
        !isfinite(wall) || wall <= f->last || !advance135(f, media)) return false;
    if (!n) f->first = wall;
    else {
        double gap = wall-f->last;
        if (round(gap * 1e9) >= 50000000.) ++f->gaps;
        f->longest = fmax(f->longest,gap);
        if (media >= n/30.) ++f->late;
    }
    f->last = wall;
    ++f->sent; // A late return is still a return, never a worker acknowledgement.
    if (media >= (n+1)/30.) return false;
    if (f->sent < Count135) f->confirmed = f->sent;
    return true;
}
static int choose135(Flow135 *f) {
    int w = window135(f->media);
    if (w < 0 || !f->running || !f->ready || !f->rendering || (f->pauses & (1u << w))) return -1;
    f->pauses |= 1u << w;
    return w;
}
static bool match135(int frame, unsigned sent, unsigned tags) {
    return frame >= 0 && (unsigned)frame < sent && sent <= Count135 && tags == 7;
}
static bool answer135(unsigned sent, unsigned answer) {
    return sent && sent <= Count135 && answer < 4 && (answer || sent > 1);
}
static bool settled135(double tap, double stop, double end, bool eligible, bool failed) {
    return eligible && !failed && valid135(tap,stop,end);
}
// POLICY135_END

static BOOL cool135(void) {
    NSProcessInfoThermalState heat = NSProcessInfo.processInfo.thermalState;
    return heat == NSProcessInfoThermalStateNominal || heat == NSProcessInfoThermalStateFair;
}

// The retained sample keeps both its pixel object and opaque storage alive.
// No unlocked plane or AVFrame pointer crosses a queue boundary.
@interface Sample135 : NSObject
@property(nonatomic,strong) id held;
@property(nonatomic) const uint8_t *storage;
@property(nonatomic) unsigned index;
- (CVPixelBufferRef)pixel;
@end
@implementation Sample135
- (CVPixelBufferRef)pixel { return CMSampleBufferGetImageBuffer((__bridge CMSampleBufferRef)_held); }
@end

@class SamplesController135;
@interface Job135 : NSObject
// Main queue only. The single scene can reconnect while the old layer drains.
@property(nonatomic,weak) SamplesController135 *replacement;
@property(nonatomic) BOOL hevc;
@property(nonatomic) double tap, deadline;
@property(nonatomic,strong) id clock;
@property(nonatomic,strong) AVSampleBufferVideoRenderer *renderer;
@property(nonatomic,strong) dispatch_group_t group;
@property(nonatomic,strong) dispatch_semaphore_t wake;
@property(atomic) unsigned ack;
@property(atomic) BOOL cleanupError;
- (CMTimebaseRef)base;
- (NSString *)stop:(NSString *)why;
- (NSString *)reason;
- (BOOL)live;
- (void)changed;
- (unsigned)generation;
@end

@implementation Job135 {
    NSString *_reason;
    double _last;
    unsigned _generation;
}
- (CMTimebaseRef)base { return (__bridge CMTimebaseRef)_clock; }
- (void)changed { @synchronized(self) { ++_generation; } }
- (unsigned)generation { @synchronized(self) { return _generation; } }
- (NSString *)reason { @synchronized(self) { return _reason; } }
- (NSString *)stop:(NSString *)why {
    @synchronized(self) {
        if (!_reason) {
            _reason = why;
            dispatch_semaphore_signal(_wake);
        }
        return _reason;
    }
}
- (BOOL)live {
    BOOL cool = cool135();
    @synchronized(self) {
        if (_reason) return NO;
        double now = CACurrentMediaTime();
        if (!cool) [self stop:@"温控中止"];
        else if (!valid135(_tap, _last ?: _tap, now)) [self stop:@"超过 6 秒或时钟异常"];
        else { _last = now; return YES; }
        return NO;
    }
}
@end

static NSString *issue135(AVSampleBufferVideoRenderer *renderer) {
    if (!renderer) return @"渲染器不可用";
    if (renderer.requiresFlushToResumeDecoding) return @"渲染器要求清空，已停止";
    NSError *error = renderer.error;
    if (error || renderer.status == AVQueuedSampleBufferRenderingStatusFailed)
        return error ? [NSString stringWithFormat:@"视频层错误 %ld",(long)error.code] : @"视频层失败";
    return nil;
}

static double clock135(Job135 *job, double rate) {
    CMTimebaseRef base = job.base, renderer = job.renderer.timebase;
    if (!base || !renderer || CMTimebaseGetEffectiveRate(base) != rate ||
        CMTimebaseGetEffectiveRate(renderer) != rate) return NAN;
    CMTime t = CMTimebaseGetTime(base);
    if (rate == 0) {
        CMTime paused = CMTimebaseGetTime(renderer);
        if (!CMTIME_IS_NUMERIC(paused) || paused.epoch || paused.timescale <= 0 ||
            !CMTIME_IS_NUMERIC(t) || CMTimeCompare(t,paused) != 0) return NAN;
    }
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch ? CMTimeGetSeconds(t) : NAN;
}

typedef struct {
    double media, pause;
    int frame;
    BOOL same;
    unsigned tags;
    BOOL checked;
} Copy135;

static NSString *result135(Copy135 c) {
    if (!c.checked) return @"未完成，未采信";
    switch (c.frame) {
        case -1: return @"返回空图";
        case -2: return @"格式或平面范围未核准";
        case -4: return @"取消或状态变化";
        case -5: return @"像素读锁或解锁失败";
        default: break;
    }
    NSString *index = c.frame == -3 ? @"像素不匹配" :
        [NSString stringWithFormat:@"匹配第 %d 张 · 样本时间 %.1f ms", c.frame+1,c.frame*1000./30.];
    return [NSString stringWithFormat:@"%@ · %@ · 709 矩阵%@ 原色%@ 传递%@",
        index, c.same ? @"原图对象" : @"其他对象", c.tags & 1 ? @"✓" : @"未核",
        c.tags & 2 ? @"✓" : @"未核", c.tags & 4 ? @"✓" : @"未核"];
}

// Application state and the two small text records live only on the main queue.
static Job135 *active135;
static NSString *history135[2], *reports135[2], *answers135[2];
static NSArray<NSString *> *options135(void) { return @[@"有变化", @"静图", @"无图", @"不确定"]; }

static UILabel *label135(NSString *text, UIFontTextStyle style) {
    UILabel *label = [UILabel new];
    label.text = text;
    label.font = [UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory = YES;
    label.numberOfLines = 0;
    return label;
}

@interface SamplesController135 : UIViewController<UIScrollViewDelegate>
@property(atomic,strong) Job135 *run;
- (void)inactive;
@end
@implementation SamplesController135 {
    dispatch_queue_t _decoder, _render;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    CGRect _area;
    UIScrollView *_page;
    UIView *_screen;
    UILabel *_status, *_details, *_history, *_question;
    UISegmentedControl *_choice, *_answer;
    UIButton *_button;
    AVSampleBufferDisplayLayer *_layer;
    CADisplayLink *_link;
    NSTimer *_timer;
    NSArray *_observers;
    Sample135 *_pending, *_latest, *_previous;
    Flow135 _flow;
    Copy135 _copy[2];
    BOOL _mounted, _busy, _sending, _complete;
    unsigned _answerClip;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _decoder = dispatch_queue_create("check27.samples.decoder", DISPATCH_QUEUE_SERIAL);
    _render = dispatch_queue_create("check27.samples.renderer", DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _page = [UIScrollView new];
    _page.translatesAutoresizingMaskIntoConstraints = NO;
    _page.delegate = self;
    [self.view addSubview:_page];
    _choice = [[UISegmentedControl alloc] initWithItems:@[@"H.264", @"HEVC"]];
    _choice.selectedSegmentIndex = history135[0] && !history135[1] ? 1 : 0;
    [_choice addTarget:self action:@selector(selected) forControlEvents:UIControlEventValueChanged];
    _button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _screen = [UIView new];
    _screen.backgroundColor = UIColor.secondarySystemBackgroundColor;
    _screen.isAccessibilityElement = YES;
    _screen.accessibilityLabel = @"静音视频层";
    _status = label135(@"",UIFontTextStyleHeadline);
    _details = label135(@"",UIFontTextStyleBody);
    _history = label135(@"",UIFontTextStyleFootnote);
    _question = label135(@"刚才看到图案变化了吗？",UIFontTextStyleHeadline);
    _answer = [[UISegmentedControl alloc] initWithItems:options135()];
    [_answer addTarget:self action:@selector(answer:) forControlEvents:UIControlEventValueChanged];
    UILabel *intro = label135(@"静音 · 每段 1 秒，各限一次。为取图将短暂停顿两次。含排队最多 6 秒。",UIFontTextStyleSubheadline);
    UILabel *help = label135(@"请看图案是否变化。入层和取图不能证明实际显示、连续播放或硬件解码。",UIFontTextStyleFootnote);
    for (UILabel *label in @[intro,help,_history]) label.textColor = UIColor.secondaryLabelColor;
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label135(@"1080p 软件解码送视频层",UIFontTextStyleTitle2),intro,_choice,
        _button,_screen,_status,_question,_answer,_details,help,_history]];
    body.translatesAutoresizingMaskIntoConstraints = NO;
    body.axis = UILayoutConstraintAxisVertical;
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
        [body.widthAnchor constraintLessThanOrEqualToAnchor:content.widthAnchor constant:-32],fill,
        [_button.heightAnchor constraintGreaterThanOrEqualToConstant:48],
        [_choice.heightAnchor constraintGreaterThanOrEqualToConstant:44],
        [_answer.heightAnchor constraintGreaterThanOrEqualToConstant:44],
        [_screen.heightAnchor constraintLessThanOrEqualToAnchor:_page.frameLayoutGuide.heightAnchor multiplier:.48],fit]];
    [self selected];
    (void)cool135();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName n in @[UIWindowDidResignKeyNotification,UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:n object:nil];
}

- (BOOL)ownsWindow {
    UIWindow *w = _window;
    UIWindowScene *s = _scene;
    return w && s && self.viewIfLoaded.window == w && w.windowScene == s && w.isKeyWindow &&
        !w.hidden && w.alpha >= .99 && !self.presentedViewController && w.rootViewController == self &&
        s.activationState == UISceneActivationStateForegroundActive;
}
- (BOOL)inView:(UIView *)item {
    if (item.window != _window || CGRectIsEmpty(item.bounds) ||
        !CGRectContainsRect(_page.bounds, [_page convertRect:item.bounds fromView:item])) return NO;
    for (UIView *v = item; v && v != _window; v = v.superview)
        if (v.hidden || v.alpha < .99) return NO;
    return YES;
}
- (BOOL)visible {
    return [self ownsWindow] && !_page.dragging && !_page.decelerating &&
        [self inView:_screen] && [self inView:_button] &&
        CGRectEqualToRect(_area,[_window convertRect:_screen.bounds fromView:_screen]);
}
- (void)controls {
    NSUInteger index = _choice.selectedSegmentIndex;
    BOOL used = index >= 2 || history135[index];
    BOOL waiting = !self.run && active135;
    _choice.enabled = !self.run;
    _button.enabled = self.run ? _link != nil : !used && !waiting;
    [_button setTitle:waiting ? @"上个窗口正在收尾" :
        self.run ? (_link ? @"停止" : @"正在收尾") : (used ? @"本段已使用" : @"开始静音送层")
             forState:UIControlStateNormal];
    BOOL ask = index < 2 && _answerClip == index+1 && !self.run && !answers135[index] && [self ownsWindow];
    _question.hidden = _answer.hidden = !ask;
    _answer.enabled = ask;
    _answer.selectedSegmentIndex = UISegmentedControlNoSegment;
    if (ask) [_answer setEnabled:answer135(_flow.sent,0) forSegmentAtIndex:0];
    _history.text = [NSString stringWithFormat:@"本次启动\nH.264　%@　目视%@\nHEVC　%@　目视%@",
        history135[0] ?: @"未运行", answers135[0] ?: @"未确认",
        history135[1] ?: @"未运行", answers135[1] ?: @"未确认"];
}
- (void)answer:(UISegmentedControl *)sender {
    NSUInteger clip = _choice.selectedSegmentIndex, answer = sender.selectedSegmentIndex;
    if (sender == _answer) sender.selectedSegmentIndex = UISegmentedControlNoSegment;
    if (sender != _answer || !sender.enabled || sender.hidden || self.run || active135 ||
        clip >= 2 || _answerClip != clip+1 || answers135[clip] || ![self ownsWindow] ||
        ![self inView:sender] || _page.dragging || _page.decelerating || answer >= 4 ||
        !answer135(_flow.sent,(unsigned)answer)) return;
    _answerClip = 0;
    answers135[clip] = options135()[answer];
    [self controls];
}
- (void)selected {
    if (self.run) return;
    _answerClip = 0;
    NSUInteger clip = _choice.selectedSegmentIndex;
    if (clip >= 2) return;
    if (active135) active135.replacement = self;
    _status.text = history135[clip] ?: (active135 ? @"上个窗口正在收尾" : @"请选择一段手动开始");
    _details.text = reports135[clip] ?: @"";
    [self controls];
}

- (NSString *)report:(Job135 *)job {
    NSMutableString *text = [NSMutableString stringWithFormat:@"已核样本 %u/30 · 入层返回 %u · 确认 %u\n曾报告入队 %@ · 视频层曾就绪 %@",
        _flow.offered,_flow.sent,_flow.confirmed,_flow.rendering?@"是":@"未见",_flow.ready?@"是":@"未见"];
    if (_flow.sent) [text appendFormat:@"\n点按至首次返回 %.1f ms",(_flow.first-job.tap)*1000.];
    if (_flow.sent > 1) [text appendFormat:@"\n返回最慢间隔 %.1f ms · ≥50 ms 共 %u 次 · 到达时间戳后返回 %u 次（含主动停顿）",
        _flow.longest*1000.,_flow.gaps,_flow.late];
    if (_flow.pulses > 1) [text appendFormat:@"\n启速后回调间隔 %u 个 · 平均 %.1f ms · 最长 %.1f ms",
        _flow.pulses-1,(_flow.pulseLast-_flow.pulseStart)*1000./(_flow.pulses-1),_flow.pulseMax*1000.];
    else [text appendString:@"\n启速后回调间隔不足"];
    [text appendFormat:@"\n忙时回调　送层 %u · 取图 %u\n可送时等待　缺样本 %u · 层暂不接收 %u · 入层前失去余量 %u",
        _flow.sendingTicks,_flow.copyTicks,_flow.missing,_flow.backpressure,_flow.retries];
    if (_sending) [text appendString:@"\n另有一次提交未确认，未计入。"];
    for (int i=0; i<2; ++i) {
        Copy135 c = _copy[i];
        [text appendFormat:@"\n取图 %d　",i+1];
        if (!(_flow.pauses & (1u<<i))) [text appendString:@"未申请"];
        else if (!c.pause) [text appendString:@"暂停或回读未完成，未采信"];
        else [text appendFormat:@"媒体 %.1f ms · 暂停 %.1f ms\n%@",c.media*1000.,c.pause*1000.,result135(c)];
    }
    return text;
}

- (void)finish:(NSString *)reason detail:(NSString *)detail {
    Job135 *job = self.run;
    if (!job || !_link) return;
    NSString *outcome = [job stop:reason];
    BOOL provisional = _complete && [outcome isEqualToString:reason];
    double stop = CACurrentMediaTime();
    [_link invalidate]; _link = nil;
    [_timer invalidate]; _timer = nil;
    for (id token in _observers) [NSNotificationCenter.defaultCenter removeObserver:token];
    _observers = nil;
    [_layer removeFromSuperlayer]; _layer = nil;
    _pending = _previous = _latest = nil;
    _answerClip = _flow.sent && [self visible] ? (unsigned)job.hevc+1 : 0;
    history135[job.hevc] = provisional ? @"等待收尾" : outcome;
    NSString *summary = [self report:job];
    reports135[job.hevc] = detail.length ? [summary stringByAppendingFormat:@"\n%@",detail] : summary;
    _status.text = [history135[job.hevc] stringByAppendingString:@" · 清理中"];
    _details.text = reports135[job.hevc];
    [self controls];

    // Finish behind any synchronous enqueue/copy. Never wait on the main queue.
    dispatch_group_t group = job.group;
    if (job.renderer) {
        dispatch_group_enter(group);
        dispatch_group_async(group,_render,^{
            __block BOOL done = NO;
            void (^leave)(void) = ^{
                @synchronized(job) {
                    if (!done) { done = YES; dispatch_group_leave(group); }
                }
            };
            @try {
                [job.renderer flushWithRemovalOfDisplayedImage:YES completionHandler:leave];
            } @catch (__unused NSException *exception) {
                job.cleanupError = YES;
                leave();
            }
        });
    }
    __weak SamplesController135 *weak = self;
    dispatch_group_notify(group,dispatch_get_main_queue(),^{
        if (active135 != job) return;
        SamplesController135 *owner = weak;
        BOOL eligible = owner.run == job && owner->_complete && [owner visible] && cool135();
        BOOL timely = settled135(job.tap,stop,CACurrentMediaTime(),eligible,job.cleanupError);
        if (provisional && !timely)
            history135[job.hevc] = job.cleanupError ? @"视频层清理异常" :
                (eligible ? @"收尾超时或时钟异常，未采信" : @"收尾时状态变化，未采信");
        else history135[job.hevc] = job.cleanupError ?
            [outcome stringByAppendingString:@" · 清理异常"] : outcome;
        active135 = nil;
        if (owner.run == job) {
            if ((provisional && !timely) || job.cleanupError) owner->_answerClip = 0;
            owner.run = nil;
            owner->_status.text = history135[job.hevc];
            [owner controls];
        }
        SamplesController135 *replacement = job.replacement;
        if (replacement && replacement != owner && !replacement.run && !active135)
            [replacement selected];
    });
}

- (BOOL)accept:(Job135 *)job {
    if (!job || self.run != job || !_link || active135 != job) return NO;
    NSString *failure = nil;
    if (!job.live) failure = job.reason;
    else if (![self visible] || _choice.selectedSegmentIndex != (NSInteger)job.hevc ||
        !_layer || _layer.superlayer != _screen.layer || _layer.hidden || _layer.opacity != 1 ||
        !CGRectEqualToRect(_layer.frame,_screen.bounds) || _layer.sampleBufferRenderer != job.renderer ||
        _layer.controlTimebase != job.base) failure = @"窗口或视频层已变化";
    else failure = issue135(job.renderer);
    if (failure) [self finish:failure detail:nil];
    return !failure;
}

- (void)watch:(Job135 *)job {
    __weak SamplesController135 *weak = self;
    void (^halt)(NSString *) = ^(NSString *message) {
        [job stop:message];
        dispatch_async(dispatch_get_main_queue(),^{
            if (weak.run == job) [weak finish:message detail:nil];
        });
    };
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    _observers = @[
        [center addObserverForName:AVSampleBufferVideoRendererDidFailToDecodeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *note) {
            NSError *e = note.userInfo[AVSampleBufferVideoRendererDidFailToDecodeNotificationErrorKey];
            halt([e isKindOfClass:NSError.class] ? [NSString stringWithFormat:@"视频层失败 %ld",(long)e.code] : @"视频层失败");
        }],
        [center addObserverForName:AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *note) {
            NSNumber *n = note.userInfo[AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotificationRequiresFlushKey];
            if (![n isKindOfClass:NSNumber.class] || n.boolValue) halt(@"渲染器要求清空，已停止");
        }],
        [center addObserverForName:AVSampleBufferDisplayLayerReadyForDisplayDidChangeNotification
                            object:_layer queue:nil usingBlock:^(__unused NSNotification *note) { [job changed]; }],
        [center addObserverForName:NSProcessInfoThermalStateDidChangeNotification
                            object:nil queue:nil usingBlock:^(__unused NSNotification *note) {
            if (!cool135()) halt(@"温控中止");
        }]
    ];
}

- (void)submit:(Job135 *)job {
    if (![self accept:job] || _busy) return;
    if (!advance135(&_flow,clock135(job,_flow.running ? 1 : 0))) {
        [self finish:@"媒体时钟回退或速率异常" detail:nil]; return;
    }
    Action135 action = plan135(&_flow,CACurrentMediaTime(),job.renderer.isReadyForMoreMediaData);
    if (action == Hold135) return;
    if (action == Final135) {
        if ([self accept:job]) {
            _flow.confirmed = job.ack = Count135;
            dispatch_semaphore_signal(job.wake);
        }
        return;
    }
    Sample135 *item = _pending;
    if (action != Grant135 || !item || item.index != _flow.sent) {
        [self finish:action==Expired135?@"已错过本帧时段，停止送层":@"待送帧次序异常" detail:nil]; return;
    }
    _sending = _busy = YES;
    __weak SamplesController135 *weak = self;
    dispatch_group_async(job.group,_render,^{
        @autoreleasepool {
            double wall = 0, media = 0;
            @try {
                AVSampleBufferVideoRenderer *renderer = job.renderer;
                double rate = item.index ? 1 : 0;
                if (job.live && renderer.isReadyForMoreMediaData) {
                    NSString *issue = issue135(renderer);
                    double before = clock135(job,rate);
                    if (issue) [job stop:issue];
                    else if (!isfinite(before) || before < 0 || before >= (item.index+1)/30.)
                        [job stop:@"入层前已迟到或时钟异常"];
                    else if (job.live) {
                        [renderer enqueueSampleBuffer:(__bridge CMSampleBufferRef)item.held];
                        wall = CACurrentMediaTime();
                        media = clock135(job,rate);
                        if (!isfinite(wall) || wall < job.tap || wall >= job.deadline ||
                            !isfinite(media) || media < before) [job stop:@"入层返回时钟异常或已过期"];
                    }
                }
            } @catch (__unused NSException *e) { [job stop:@"入层调用异常"]; }
            dispatch_async(dispatch_get_main_queue(),^{
                SamplesController135 *owner = weak;
                if (![owner accept:job]) return;
                owner->_sending = owner->_busy = NO;
                if (!wall) {
                    ++owner->_flow.retries; // Capacity changed before enqueue. Keep the one pending sample.
                    return;
                }
                if (owner->_pending != item || !delivered135(&owner->_flow,item.index,wall,media)) {
                    [owner finish:@"入层返回过晚或帧序异常" detail:nil]; return;
                }
                owner->_previous = owner->_latest;
                owner->_latest = item;
                owner->_pending = nil;
                if (owner->_flow.sent < Count135) {
                    job.ack = owner->_flow.confirmed;
                    dispatch_semaphore_signal(job.wake);
                }
                if (owner->_flow.sent == 1 || owner->_flow.sent%5 == 0)
                    owner->_details.text = [owner report:job];
            });
        }
    });
}

// copyDisplayedPixelBuffer is defined only at rate zero. Freeze the real
// control timebase without seeking. Include the pause in every wall deadline.
- (void)read:(int)w job:(Job135 *)job generation:(unsigned)generation {
    if (![self accept:job] || _busy || !_latest) return;
    if (CMTimebaseSetRate(job.base,0)) { [self finish:@"无法暂停媒体时钟" detail:nil]; return; }
    double start = CACurrentMediaTime(), media = clock135(job,0);
    if (!advance135(&_flow,media)) { [self finish:@"暂停时钟异常" detail:nil]; return; }
    if (expired135(&_flow)) { [self finish:@"暂停时已错过本帧时段" detail:nil]; return; }
    if (window135(media) != w || job.generation != generation ||
        !_layer.isReadyForDisplay || job.renderer.status != AVQueuedSampleBufferRenderingStatusRendering) {
        [self finish:@"暂停时已越窗或视频层状态变化" detail:nil]; return;
    }
    _busy = YES;
    Sample135 *latest = _latest, *previous = _previous;
    __weak SamplesController135 *weak = self;
    dispatch_group_async(job.group,_render,^{
        @autoreleasepool {
            Copy135 c = {.media = media, .frame = -4};
            CVPixelBufferRef buffer = NULL;
            CheckAllowed gate = ^BOOL{ return job.live && job.generation == generation; };
            @try {
                AVSampleBufferVideoRenderer *r = job.renderer;
                if (gate() && !issue135(r) && clock135(job,0) == media &&
                    r.status == AVQueuedSampleBufferRenderingStatusRendering && gate()) {
                    buffer = [r copyDisplayedPixelBuffer];
                    if (gate() && clock135(job,0) == media) {
                        c.frame = readback135(job.hevc,buffer,latest.pixel,latest.storage,
                                             previous.pixel,previous.storage,gate,&c.same,&c.tags);
                        c.checked = gate() && !issue135(r) && clock135(job,0) == media &&
                            r.status == AVQueuedSampleBufferRenderingStatusRendering;
                    }
                }
            } @catch (__unused NSException *e) {
                [job stop:@"系统取图或核验异常"];
            } @finally {
                if (buffer) CVPixelBufferRelease(buffer);
            }
            dispatch_async(dispatch_get_main_queue(),^{
                SamplesController135 *owner = weak;
                if (![owner accept:job]) return;
                if (c.checked && c.frame == -4) {
                    [owner finish:@"取图已取消，未采信" detail:nil]; return;
                }
                if (!valid135(job.tap,start,CACurrentMediaTime()) ||
                    !c.checked || c.frame < -5 || c.frame >= (int)owner->_flow.sent ||
                    c.tags > 7 || !owner->_layer.isReadyForDisplay || job.generation != generation ||
                    job.renderer.status != AVQueuedSampleBufferRenderingStatusRendering ||
                    clock135(job,0) != media) {
                    [owner finish:@"取图无效或窗口状态变化，未采信" detail:nil]; return;
                }
                if (CMTimebaseSetRate(job.base,1)) {
                    [owner finish:@"无法恢复媒体时钟" detail:nil]; return;
                }
                double stop = CACurrentMediaTime();
                if (![owner accept:job]) return;
                if (!valid135(job.tap,start,stop) || stop <= start || job.generation != generation ||
                    !advance135(&owner->_flow,clock135(job,1))) {
                    [owner finish:@"取图收尾时刻异常，未采信" detail:nil]; return;
                }
                if (expired135(&owner->_flow)) {
                    [owner finish:@"恢复时已错过本帧时段，取图未采信" detail:nil]; return;
                }
                owner->_copy[w] = c;
                owner->_copy[w].pause = stop-start;
                owner->_busy = NO;
                // A copy used this tick, but no picture has yet been sent on it.
                [owner submit:job];
            });
        }
    });
}

- (void)tick:(CADisplayLink *)link {
    double entered = CACurrentMediaTime();
    Job135 *job = self.run;
    if (!job || _link != link || ![self accept:job] || !_mounted) return;
    int step = tick135(&_flow,link.timestamp,link.targetTimestamp);
    if (step < 0) { [self finish:@"显示回调时钟异常" detail:nil]; return; }
    if (!step) return;
    if (!_busy && !_flow.running && _flow.sent == 1 && _pending) {
        if (CMTimebaseSetRate(job.base,1)) { [self finish:@"无法启动媒体时钟" detail:nil]; return; }
        _flow.running = true;
    }
    if (!pulse135(&_flow,entered,_busy,_sending)) {
        [self finish:@"回调计时异常" detail:nil]; return;
    }
    if (_busy) return;
    if (!advance135(&_flow,clock135(job,_flow.running ? 1 : 0))) {
        [self finish:@"媒体时间或速率异常" detail:nil]; return;
    }
    if (expired135(&_flow)) { [self finish:@"已错过本帧时段，停止送层" detail:nil]; return; }
    unsigned generation = job.generation;
    BOOL rendering = job.renderer.status == AVQueuedSampleBufferRenderingStatusRendering;
    BOOL ready = _layer.isReadyForDisplay;
    _flow.rendering |= rendering;
    _flow.ready |= ready;
    int window = rendering && ready ? choose135(&_flow) : -1;
    if (window >= 0) [self read:window job:job generation:generation];
    else [self submit:job];
}

- (void)startWorker:(Job135 *)job {
    __weak SamplesController135 *weak = self;
    dispatch_group_async(job.group,_decoder,^{
        @autoreleasepool {
            CheckAllowed allowed = ^BOOL{ return job.live; };
            PreviewHDProgress progress = ^(NSString *note) {
                if (!note.length || !job.live) return;
                NSString *snapshot = [note copy];
                dispatch_async(dispatch_get_main_queue(),^{
                    SamplesController135 *owner = weak;
                    if ([owner accept:job]) owner->_status.text = snapshot;
                });
            };
            SampleSink135 sink = ^BOOL(unsigned n, CMSampleBufferRef sample, const uint8_t *base) {
                @autoreleasepool {
                    if (!job.live) return NO;
                    if (n >= Count135 || n != job.ack || !sample || !base ||
                        !CMSampleBufferIsValid(sample) || !CMSampleBufferDataIsReady(sample) ||
                        !CMSampleBufferGetImageBuffer(sample)) {
                        [job stop:@"待交接样本或帧序异常"]; return NO;
                    }
                    Sample135 *item = [Sample135 new];
                    item.held = CFBridgingRelease(CFRetain(sample));
                    item.storage = base;
                    item.index = n;
                    dispatch_async(dispatch_get_main_queue(),^{
                        SamplesController135 *owner = weak;
                        if (!owner) { [job stop:@"原窗口已关闭"]; return; }
                        if (![owner accept:job]) return;
                        if (!item || owner->_pending || !accept135(&owner->_flow,n)) {
                            [owner finish:@"重复样本或交接次序异常" detail:nil]; return;
                        }
                        owner->_pending = item;
                    });
                    double left = job.deadline-CACurrentMediaTime();
                    if (!isfinite(left) || left <= 0 || left > HDSeconds ||
                        dispatch_semaphore_wait(job.wake,dispatch_time(DISPATCH_TIME_NOW,
                                                    (int64_t)(left*NSEC_PER_SEC)))) {
                        [job stop:@"交接等待超时"]; return NO;
                    }
                    if (!job.live) return NO;
                    if (job.ack != n+1) { [job stop:@"交接未获确认"]; return NO; }
                    return YES;
                }
            };
            NSString *detail = nil;
            PreviewHDStatus status = PreviewHDStopped;
            @try {
                if (job.live) status = RunSamples135(job.hevc,job.deadline,allowed,progress,sink,&detail);
            } @catch (__unused NSException *e) { [job stop:@"解码或交接异常"]; }
            NSString *summary = [detail copy];
            dispatch_async(dispatch_get_main_queue(),^{
                SamplesController135 *owner = weak;
                if (![owner accept:job]) return;
                Flow135 f = owner->_flow;
                NSString *why;
                if (status != PreviewHDOK)
                    why = status == PreviewHDStopped ? @"软件解码已中止" : @"解码、校验或排空失败";
                else if (!summary.length || owner->_pending || owner->_busy || f.offered != Count135 ||
                         f.sent != Count135 || f.confirmed != Count135 || job.ack != Count135 || f.media < 1)
                    why = @"交接证据不足";
                else {
                    owner->_complete = YES;
                    Copy135 a = owner->_copy[0], b = owner->_copy[1];
                    if (!a.checked || !b.checked || a.frame < 0 || b.frame < 0)
                        why = @"入层调用完成 · 两次取图未全部核准";
                    else if (a.frame >= b.frame) why = @"入层调用完成 · 两次取图帧号未递增";
                    else if (!match135(a.frame,f.sent,a.tags) || !match135(b.frame,f.sent,b.tags))
                        why = @"入层调用完成 · 回读色彩标记未齐";
                    else why = @"入层调用完成 · 两次取图匹配且帧号递增";
                }
                if ([owner accept:job]) [owner finish:why detail:summary];
            });
        }
    });
}

- (void)toggle {
    double tap = CACurrentMediaTime();
    if (self.run) { [self finish:@"手动停止" detail:nil]; return; }
    if (active135) { _status.text = @"上个窗口正在收尾"; return; }
    NSUInteger index = _choice.selectedSegmentIndex;
    if (index >= 2 || history135[index] || !_button.enabled) return;
    _window = self.viewIfLoaded.window;
    _scene = _window.windowScene;
    _area = [_window convertRect:_screen.bounds fromView:_screen];
    if (!valid135(tap,tap,tap) || ![self visible] || !cool135()) {
        _status.text = @"请让按钮和画面在前台完整可见，并等待温度合适"; return;
    }
    Job135 *job = [Job135 new];
    job.tap = tap;
    job.deadline = tap+HDSeconds;
    job.hevc = index == 1;
    job.group = dispatch_group_create();
    job.wake = dispatch_semaphore_create(0);
    CADisplayLink *link = [_scene displayLinkWithTarget:self selector:@selector(tick:)];
    double left = job.deadline-CACurrentMediaTime();
    if (!link || !job.group || !job.wake || !isfinite(left) || left <= 0 || left > HDSeconds) {
        [link invalidate]; _status.text = @"无法启动本次检查"; return;
    }
    _mounted = _busy = _sending = _complete = NO;
    _flow = (Flow135){0};
    _copy[0] = _copy[1] = (Copy135){0};
    _answerClip = 0;
    active135 = self.run = job;
    history135[index] = @"本段已启动";
    _link = link;
    _link.preferredFrameRateRange = CAFrameRateRangeMake(30,60,60);
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    __weak SamplesController135 *weak = self;
    _timer = [NSTimer timerWithTimeInterval:left repeats:NO block:^(NSTimer *timer) {
        SamplesController135 *owner = weak;
        if (owner.run == job && owner->_timer == timer) [owner finish:@"已到 6 秒截止" detail:nil];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    _status.text = @"准备视频层";
    _details.text = @"等待已核样本";
    [self controls];
    CMTimebaseRef base = NULL;
    OSStatus rc = CMTimebaseCreateWithSourceClock(NULL,CMClockGetHostTimeClock(),&base);
    if (base) job.clock = CFBridgingRelease(base);
    if (rc || !base || CMTimebaseSetRate(base,0) || CMTimebaseSetTime(base,kCMTimeZero)) {
        [self finish:@"无法设置起始时钟" detail:nil]; return;
    }
    [CATransaction begin];
    @try {
        [CATransaction setDisableActions:YES];
        _layer = [AVSampleBufferDisplayLayer layer];
        _layer.frame = _screen.bounds;
        _layer.videoGravity = AVLayerVideoGravityResizeAspect;
        _layer.controlTimebase = base;
        job.renderer = _layer.sampleBufferRenderer;
        if (job.renderer) {
            [self watch:job];
            [CATransaction setCompletionBlock:^{
                dispatch_async(dispatch_get_main_queue(),^{
                    SamplesController135 *owner = weak;
                    if (![owner accept:job] || owner->_mounted) return;
                    if (clock135(job,0) != 0) {
                        [owner finish:@"初始时钟未暂停在零" detail:nil]; return;
                    }
                    owner->_mounted = YES;
                    [owner startWorker:job];
                });
            }];
            [_screen.layer addSublayer:_layer];
        }
    } @catch (__unused NSException *e) {
        [job stop:@"视频层创建异常"];
    } @finally { [CATransaction commit]; }
    if (!job.renderer || !job.live) [self finish:job.reason ?: @"渲染器不可用" detail:nil];
}

- (void)inactive {
    _complete = NO;
    [self finish:@"离开前台，已停止" detail:nil];
    _answerClip = 0;
    [self controls];
}
- (void)lost:(NSNotification *)note { if (note.object == _window) [self inactive]; }
- (void)scrollViewWillBeginDragging:(UIScrollView *)scroll {
    _complete = NO;
    [self finish:@"滚动时已停止" detail:nil];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_link && ![self visible]) [self finish:@"窗口变化，已停止" detail:nil];
}
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    _complete = NO;
    [self finish:@"窗口尺寸变化，已停止" detail:nil];
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning {
    _complete = NO;
    [self finish:@"内存警告，已停止" detail:nil];
    [super didReceiveMemoryWarning];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [SamplesController135 new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(SamplesController135 *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(SamplesController135 *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene {
    [(SamplesController135 *)self.window.rootViewController inactive];
    self.window = nil;
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
