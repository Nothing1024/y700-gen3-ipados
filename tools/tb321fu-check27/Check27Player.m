// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone, opt-in iPad player. Bundled silent video only, no background mode.
#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#import "PlayerSample128.h"
#include "PlayerClock128.h"
#include <math.h>
#include <time.h>

// Scene reconnection must not create another slot or overlap a cancelled worker.
// Both variables are accessed only on the main queue.
static unsigned attempts128;
static BOOL occupied128;

static BOOL cool128(void) {
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    return state == NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair;
}

static double time128(void) {
    return (double)clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1e9;
}

static BOOL live128(NSProgress *task, double start) {
    double t = time128();
    return task && !task.cancelled && cool128() && isfinite(start) && t >= start && t - start < 6.;
}

static BOOL movieTime128(CMTime t, double *seconds) {
    if (!CMTIME_IS_NUMERIC(t) || t.timescale <= 0 || t.epoch || t.value < 0 || t.value > t.timescale) return NO;
    *seconds = (double)t.value / t.timescale;
    return YES;
}

// These are independent observations. A monotonically advancing player clock and
// a ready layer do not imply delivery of any individual frame.
typedef struct {
    PlayerClock128 clock;
    BOOL issued, ended, failed, pending;
    unsigned answers;
    // The two modes share the same per-clip attempt. Never pause merely to
    // measure continuous playback. All pause state belongs to this task.
    BOOL inspect, settling, copying;
    unsigned holding, resumed, observedPlaying;
    double pauseAt[2], heldMedia[2], resumeAt[2], observedAt[2], settledAt;
    int frame[2];
    uint32_t format[2];
    size_t width[2], height[2];
    double returnedAt[2], copiedMS[2];
    double playAt, endAt, endMedia;
    BOOL itemWasReady;
    double itemAt;
} Receipt128;

static BOOL inside128(unsigned i, double t) {
    return (i == 0 && t >= .10 && t < .45) || (i == 1 && t >= .55 && t < .93);
}

static BOOL changed128(Receipt128 s) {
    for (unsigned i=0; i<2; ++i) {
        if (!inside128(i,s.clock.requestMedia[i]) || !inside128(i,s.returnedAt[i]) ||
            !isfinite(s.copiedMS[i]) || s.copiedMS[i] < 0 || s.copiedMS[i] >= 6000) return NO;
    }
    if (!s.inspect || s.holding || s.copying || s.resumed != 3 || s.observedPlaying != 3) return NO;
    for (unsigned i = 0; i < 2; ++i) {
        if (!(s.pauseAt[i] >= s.playAt && s.resumeAt[i] > s.pauseAt[i] &&
              s.observedAt[i] >= s.resumeAt[i] && s.observedAt[i] <= s.endAt &&
              s.heldMedia[i] == s.returnedAt[i])) return NO;
    }
    if (s.pauseAt[1] < s.observedAt[0]) return NO;
    return s.issued && s.ended && !s.failed && !s.pending && !s.clock.invalid &&
        s.clock.ticks >= 2 && s.endMedia == 1. && s.itemWasReady && s.clock.sawPlaying &&
        s.clock.sawReady && s.clock.requestMask == 3 && s.answers == 3 &&
        s.frame[0] >= 0 && s.frame[0] < s.frame[1] && s.frame[1] < 30 &&
        s.clock.requestMedia[0] < s.clock.requestMedia[1] &&
        s.returnedAt[0] >= s.clock.requestMedia[0] && s.returnedAt[0] < s.clock.requestMedia[1] &&
        s.returnedAt[1] >= s.clock.requestMedia[1] && s.returnedAt[1] <= 1. &&
        s.playAt >= 0 && s.playAt <= s.itemAt && s.itemAt <= s.clock.firstPlaying &&
        s.itemAt <= s.clock.firstReady && s.clock.firstReady <= s.clock.lastTick &&
        s.clock.lastMedia >= s.clock.requestMedia[1] && s.clock.lastMedia <= 1. &&
        s.clock.lastTick >= s.clock.firstPlaying && s.endAt >= s.clock.lastTick && s.endAt < 6.;
}

static NSString *ms128(BOOL seen, double time) {
    return seen ? [NSString stringWithFormat:@"%.1f ms", time * 1000.] : @"未记录";
}

static NSString *sample128(Receipt128 s, unsigned i) {
    if (!s.inspect) return @"连续目视，未请求取图";
    if (!(s.clock.requestMask & (1u << i))) return @"错过采样窗口";
    if (!(s.resumed & (1u << i))) return @"暂停取图未完成";
    NSString *hold = [NSString stringWithFormat:@"请求暂停至请求恢复 %@，至观察到播放 %@",
        ms128(YES,s.resumeAt[i]-s.pauseAt[i]),
        ms128(s.observedPlaying & (1u << i),s.observedAt[i]-s.pauseAt[i])];
    if (!(s.answers & (1u << i))) return [hold stringByAppendingString:@"，像素未核对"];
    NSString *status;
    switch (s.frame[i]) {
        case PlayerFrame128Missing: status = @"未取到图像"; break;
        case PlayerFrame128Format: status = @"格式或布局无法核对"; break;
        case PlayerFrame128Mismatch: status = @"像素未唯一匹配"; break;
        case PlayerFrame128Cancelled: status = @"已取消或超时"; break;
        case PlayerFrame128Unreadable: status = @"无法读取像素"; break;
        default: status = [NSString stringWithFormat:@"匹配第 %d 张",s.frame[i] + 1]; break;
    }
    if (s.width[i] || s.height[i] || s.format[i]) {
        status = [status stringByAppendingFormat:@" · %zu×%zu · %08x",s.width[i],s.height[i],s.format[i]];
    }
    return [NSString stringWithFormat:@"%.3f→%.3f s · %@ · 取图 %.1f ms\n%@",
             s.clock.requestMedia[i],s.returnedAt[i],status,s.copiedMS[i],hold];
}

static NSString *details128(Receipt128 s, NSString *issue) {
    PlayerClock128 c = s.clock;
    return [NSString stringWithFormat:
        @"%@\n播放请求 %@　就绪 %@　首次播放 %@\n图层就绪 %@　结束通知 %@\n"
         "前段  %@\n后段  %@\n"
         "就绪后轮询 %u 次，最长间隔 %@，至少 50 ms 共 %u 次。观察到进入等待 %u 次。\n"
         "主动暂停计入轮询间隔。回调间隔不代表掉帧数。硬件加速、实际屏幕呈现及音画同步未核实。",
        issue,ms128(s.issued,s.playAt),ms128(s.itemWasReady,s.itemAt),ms128(c.sawPlaying,c.firstPlaying),
        ms128(c.sawReady,c.firstReady),ms128(s.ended,s.endAt),
        sample128(s,0),sample128(s,1),c.ticks,ms128(c.ticks>1,c.longestGap),c.gaps50,c.waits];
}

@interface PlayerController128 : UIViewController <UIScrollViewDelegate>
@property(atomic, strong) NSProgress *active;
- (void)inactive;
@end

@implementation PlayerController128 {
    UIScrollView *_page;
    UISegmentedControl *_choice, *_mode, *_seen;
    UIButton *_button;
    UILabel *_status, *_details;
    UIView *_host;
    dispatch_group_t _jobs;
    dispatch_queue_t _work;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    AVURLAsset *_asset;
    AVPlayerItem *_item;
    AVPlayer *_player;
    AVPlayerLayer *_layer;
    CADisplayLink *_link;
    id _endObserver, _errorObserver;
    double _start;
    Receipt128 _receipt;
    unsigned _slot;
    BOOL _canAnswer;
}

- (UILabel *)label:(UIFontTextStyle)style {
    UILabel *l = [UILabel new];
    l.font = [UIFont preferredFontForTextStyle:style];
    l.adjustsFontForContentSizeCategory = YES;
    l.numberOfLines = 0;
    return l;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _work = dispatch_queue_create("check27.player.samples", DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _page = [UIScrollView new];
    _page.delegate = self;
    _page.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:_page];
    UILabel *title = [self label:UIFontTextStyleTitle2];
    title.text = @"系统播放检查";
    UILabel *note = [self label:UIFontTextStyleSubheadline];
    note.textColor = UIColor.secondaryLabelColor;
    note.text = @"本地无声短片　1080p · 30 张 · 1 秒\n每段限一次。连续目视不取图，暂停取图最多主动停两次。";
    _choice = [[UISegmentedControl alloc] initWithItems:@[@"H.264",@"HEVC"]];
    _choice.selectedSegmentIndex = 0;
    [_choice addTarget:self action:@selector(choose) forControlEvents:UIControlEventValueChanged];
    _mode = [[UISegmentedControl alloc] initWithItems:@[@"连续目视",@"暂停取图"]];
    _mode.selectedSegmentIndex = 0;
    [_mode addTarget:self action:@selector(choose) forControlEvents:UIControlEventValueChanged];
    _host = [UIView new];
    _host.backgroundColor = UIColor.blackColor;
    _host.clipsToBounds = YES;
    _host.layer.cornerRadius = 10;
    _host.accessibilityLabel = @"无声视频画面";
    _button = [UIButton buttonWithType:UIButtonTypeSystem];
    _button.configuration = UIButtonConfiguration.filledButtonConfiguration;
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _status = [self label:UIFontTextStyleHeadline];
    UILabel *ask = [self label:UIFontTextStyleBody];
    ask.text = @"实际看到了什么？";
    _seen = [[UISegmentedControl alloc] initWithItems:@[@"连续变化",@"有停顿",@"静图",@"无图",@"不确定"]];
    [_seen addTarget:self action:@selector(answer) forControlEvents:UIControlEventValueChanged];
    _details = [self label:UIFontTextStyleFootnote];
    _details.textColor = UIColor.secondaryLabelColor;
    UIStackView *column = [[UIStackView alloc] initWithArrangedSubviews:
        @[title,note,_choice,_mode,_host,_button,_status,ask,_seen,_details]];
    column.axis = UILayoutConstraintAxisVertical;
    column.spacing = 12;
    column.translatesAutoresizingMaskIntoConstraints = NO;
    [_page addSubview:column];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    UILayoutGuide *frame = _page.frameLayoutGuide, *content = _page.contentLayoutGuide;
    NSLayoutConstraint *stretch = [column.widthAnchor constraintEqualToAnchor:frame.widthAnchor constant:-32];
    stretch.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [content.widthAnchor constraintEqualToAnchor:frame.widthAnchor],
        [column.topAnchor constraintEqualToAnchor:content.topAnchor constant:18],
        [column.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-24],
        [column.centerXAnchor constraintEqualToAnchor:frame.centerXAnchor],
        [column.widthAnchor constraintLessThanOrEqualToAnchor:frame.widthAnchor constant:-32],
        [column.widthAnchor constraintLessThanOrEqualToConstant:620],stretch,
        [_host.heightAnchor constraintEqualToAnchor:_host.widthAnchor multiplier:9./16.],
        [_button.heightAnchor constraintGreaterThanOrEqualToConstant:46]
    ]];
    NSNotificationCenter *nc = NSNotificationCenter.defaultCenter;
    [nc addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
    [nc addObserver:self selector:@selector(windowLost:) name:UIWindowDidResignKeyNotification object:nil];
    [nc addObserver:self selector:@selector(windowLost:) name:UIWindowDidBecomeHiddenNotification object:nil];
    [self choose];
}

- (void)buttonTitle:(NSString *)title {
    UIButtonConfiguration *c = _button.configuration;
    c.title = title;
    _button.configuration = c;
}

- (void)choose {
    if (self.active) return;
    _canAnswer = NO;
    _seen.enabled = NO;
    _seen.selectedSegmentIndex = UISegmentedControlNoSegment;
    BOOL inspect = _mode.selectedSegmentIndex == 1;
    [_seen setTitle:inspect ? @"图案变化" : @"连续变化" forSegmentAtIndex:0];
    [_seen setTitle:inspect ? @"额外停顿" : @"有停顿" forSegmentAtIndex:1];
    NSInteger index = _choice.selectedSegmentIndex;
    BOOL used = index < 0 || index > 1 || (attempts128 & (1u << index));
    _button.enabled = !used;
    [self buttonTitle:used ? @"此片段本次已测" : @"开始静音播放"];
    _status.text = used ? @"此片段已尝试。请选另一段。" : @"从点按起最长 6 秒，可随时停止。";
    _details.text = inspect ? @"会主动暂停，目视只记录暂停以外的表现。切换前请先记录。" :
                               @"不中途暂停或取图。切换前请先记录。";
}

- (BOOL)front {
    UIWindow *w = _window;
    return w && self.viewIfLoaded.window == w && w.isKeyWindow && !w.hidden && w.alpha > .99 &&
        w.windowScene && w.windowScene == _scene && _scene.activationState == UISceneActivationStateForegroundActive &&
        w.rootViewController == self && !self.presentedViewController;
}

- (BOOL)visible {
    if (![self front] || _page.dragging || _page.decelerating || _page.hidden ||
        _host.alpha < .99 || _page.alpha < .99 || _button.alpha < .99 ||
        _host.window != _window || _button.window != _window || _host.hidden || _button.hidden ||
        _host.bounds.size.width < 160 || _host.bounds.size.height < 80) return NO;
    return CGRectContainsRect(_page.bounds, [_page convertRect:_host.bounds fromView:_host]) &&
           CGRectContainsRect(_page.bounds, [_page convertRect:_button.bounds fromView:_button]) &&
           (!_layer || (_layer.superlayer == _host.layer && !_layer.hidden && _layer.opacity >= .99 && _layer.player == _player &&
                       CGRectEqualToRect(_layer.frame,_host.bounds)));
}

- (BOOL)quiet {
    return _player && _item && _asset && _player.currentItem == _item && _item.asset == _asset &&
        _player.muted && _player.volume == 0 && !_player.allowsExternalPlayback &&
        !_player.externalPlaybackActive &&
        _player.audiovisualBackgroundPlaybackPolicy == AVPlayerAudiovisualBackgroundPlaybackPolicyPauses;
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    _window = self.view.window;
    _scene = _window.windowScene;
}

- (void)closeQuestion {
    _canAnswer = NO;
    _seen.enabled = NO;
}

- (void)answer {
    NSInteger answer = _seen.selectedSegmentIndex;
    if (!_canAnswer || self.active || ![self front] || answer < 0 || answer >= 5 ||
        _choice.selectedSegmentIndex != (NSInteger)_slot ||
        _mode.selectedSegmentIndex != (NSInteger)_receipt.inspect) return;
    [self closeQuestion];
    _details.text = [_details.text stringByAppendingFormat:@"\n人工目视　%@",[_seen titleForSegmentAtIndex:answer]];
}

// Only this method retires a run. Discard late notifications and worker returns
// before touching player state. No synchronous worker waits on the UI thread.
- (void)finish:(NSProgress *)task issue:(NSString *)reason {
    if (!task || self.active != task) return;
    if (!reason && (!live128(task,_start) || ![self visible] || ![self quiet] ||
                    !_receipt.ended || _receipt.pending || _receipt.clock.invalid ||
                    _receipt.holding || _receipt.copying))
        reason = @"收尾时条件已改变";
    self.active = nil;
    [task cancel];
    [_link invalidate];
    _link = nil;
    NSNotificationCenter *nc = NSNotificationCenter.defaultCenter;
    if (_endObserver) [nc removeObserver:_endObserver];
    if (_errorObserver) [nc removeObserver:_errorObserver];
    _endObserver = nil;
    _errorObserver = nil;
    [_player pause];
    _layer.player = nil;
    [_layer removeFromSuperlayer];
    [_player replaceCurrentItemWithPlayerItem:nil];
    [_asset cancelLoading];
    _player = nil;
    _item = nil;
    _asset = nil;
    _layer = nil;
    dispatch_group_notify(_jobs,dispatch_get_main_queue(),^{ occupied128 = NO; });
    _jobs = nil;
    _receipt.failed = reason != nil;
    _choice.enabled = YES;
    _mode.enabled = YES;
    _button.enabled = NO;
    [self buttonTitle:@"此片段本次已测"];
    _canAnswer = !reason && _receipt.issued && [self front];
    _seen.enabled = _canAnswer;
    _status.text = reason ? @"本次中止" : !_receipt.inspect ?
        @"连续目视已收到结束通知，请记录所见" : (changed128(_receipt) ?
        @"两次取图均匹配，帧号递增" : @"已收到结束通知，未证实两张递增图像");
    NSString *name = _slot ? @"HEVC" : @"H.264";
    NSString *result = [NSString stringWithFormat:@"%@　%@　%@",name,
        _receipt.inspect ? @"暂停取图" : @"连续目视",reason ?: @"已结束"];
    _details.text = details128(_receipt,result);
}

- (BOOL)allowed:(NSProgress *)task {
    if (!task || self.active != task) return NO;
    NSString *issue = nil;
    if (![self visible]) issue = @"窗口、画面或按钮不再完整可见";
    else if ((_receipt.issued || _player) && (![self quiet] || !_layer))
        issue = @"静音、本地播放或图层条件改变";
    else if (!cool128()) issue = @"温控停止";
    else if (!live128(task,_start)) issue = @"已取消或超过时限";
    if (issue) [self finish:task issue:issue];
    return !issue && self.active == task;
}

- (void)inactive {
    [self closeQuestion];
    [self finish:self.active issue:@"窗口、场景或应用失去前台"];
}

- (void)windowLost:(NSNotification *)n {
    if (n.object == _window) [self inactive];
}

- (void)thermal:(NSNotification *)n {
    NSProgress *task = self.active;
    if (!task || cool128()) return;
    [task cancel];
    dispatch_async(dispatch_get_main_queue(),^{ [self finish:task issue:@"温控停止"]; });
}

- (void)didReceiveMemoryWarning {
    [super didReceiveMemoryWarning];
    [self finish:self.active issue:@"内存警告"];
}

- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [self inactive];
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
}

- (void)viewWillDisappear:(BOOL)animated {
    [self inactive];
    [super viewWillDisappear:animated];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (self.active && ![self visible]) [self inactive];
}

- (void)scrollViewWillBeginDragging:(UIScrollView *)scrollView {
    [self finish:self.active issue:@"滚动时中止"];
}

- (void)failed:(NSProgress *)task error:(NSError *)error {
    [self finish:task issue:error ? [NSString stringWithFormat:@"播放器错误 %ld",(long)error.code]
                                : @"播放器错误，未提供错误码"];
}

- (BOOL)healthy:(NSProgress *)task {
    if (![self allowed:task]) return NO;
    if (_player.status == AVPlayerStatusFailed || _item.status == AVPlayerItemStatusFailed) {
        [self failed:task error:_item.error ?: _player.error];
        return NO;
    }
    return YES;
}

- (void)finishIfReady:(NSProgress *)task {
    if (![self healthy:task] || !_receipt.ended || _receipt.pending) return;
    [self finish:task issue:nil];
}

- (void)ended:(NSProgress *)task item:(AVPlayerItem *)item {
    if (item != _item || ![self healthy:task] || _receipt.ended) return;
    if (_receipt.holding || _receipt.copying) {
        [self finish:task issue:@"暂停取图期间收到结束通知"];
        return;
    }
    _receipt.endAt = time128() - _start;
    _receipt.ended = YES;
    double t = 0;
    if (!_receipt.issued || !movieTime128(item.currentTime,&t) || t != 1. ||
        t < _receipt.clock.lastMedia || _receipt.endAt < _receipt.clock.lastTick ||
        _receipt.endAt < _receipt.playAt || _receipt.endAt >= 6.) {
        [self finish:task issue:@"收到结束通知，结束时钟不完整"];
        return;
    }
    _receipt.endMedia = t;
    [_link invalidate];
    _link = nil;
    [_player pause];
    [self finishIfReady:task];
}

- (void)answerTask:(NSProgress *)task index:(unsigned)i frame:(int)frame {
    if (![self healthy:task] || !_receipt.pending) return;
    if (i > 1 || (_receipt.answers & (1u << i)) || !(_receipt.clock.requestMask & (1u << i)) ||
        frame < PlayerFrame128Unreadable || frame >= 30 || frame == PlayerFrame128Cancelled) {
        [self finish:task issue:@"取图核对中止"];
        return;
    }
    _receipt.frame[i] = frame;
    _receipt.answers |= 1u << i;
    _receipt.pending = NO;
    [self finishIfReady:task];
}

// A running AVPlayerLayer cannot return a displayed pixel buffer. Only the
// explicit diagnostic mode requests a pause, once per media-time window.
- (void)pauseForImage:(unsigned)i task:(NSProgress *)task {
    if (![self healthy:task] || _receipt.ended || _receipt.pending || i >= 2 ||
        !_receipt.inspect || _receipt.holding || _receipt.copying) return;
    const double at = time128() - _start;
    if (!(at >= _receipt.clock.lastTick && at < 6.) || !_layer.readyForDisplay ||
        _player.timeControlStatus != AVPlayerTimeControlStatusPlaying || _player.rate != 1) {
        [self finish:task issue:@"暂停前播放状态或时钟改变"];
        return;
    }
    _receipt.pending = YES;
    _receipt.holding = i+1;
    _receipt.settling = NO;
    _receipt.pauseAt[i] = at;
    [_player pause];
    [self healthy:task];
}

- (BOOL)pausedForImage:(unsigned)i task:(NSProgress *)task {
    if (![self healthy:task]) return NO;
    double at;
    if (_receipt.holding != i+1 || !_receipt.inspect || _receipt.ended ||
        !_receipt.pending || !_receipt.settling || !_layer.readyForDisplay ||
        _item.status != AVPlayerItemStatusReadyToPlay || _player.status != AVPlayerStatusReadyToPlay ||
        _player.rate != 0 || _player.timeControlStatus != AVPlayerTimeControlStatusPaused ||
        !movieTime128(_item.currentTime,&at) || at != _receipt.heldMedia[i] || !inside128(i,at)) {
        [self finish:task issue:@"取图时暂停、图层或媒体时钟改变"];
        return NO;
    }
    return [self allowed:task];
}

- (void)sample:(unsigned)i task:(NSProgress *)task {
    if (i >= 2 || _receipt.copying || ![self pausedForImage:i task:task]) return;
    double before = time128();
    if (!(before-_start >= _receipt.clock.lastTick && before-_start < 6.)) {
        [self finish:task issue:@"取图前时钟无效"];
        return;
    }
    _receipt.copying = YES;
    CVPixelBufferRef pixel = [_layer copyDisplayedPixelBuffer];
    double after = time128();
    BOOL delegated = NO;
    @try {
        if (![self pausedForImage:i task:task]) return;
        if (!(after >= before && after - _start < 6.)) {
            [self finish:task issue:@"取图时钟无效"];
            return;
        }
        _receipt.returnedAt[i] = _receipt.heldMedia[i];
        _receipt.copiedMS[i] = (after-before) * 1000.;
        // A copied image has its own retain. Resume before checking its rows.
        if (![self pausedForImage:i task:task]) return;
        [_player play];
        if (![self healthy:task]) return;
        double requested = time128() - _start;
        if (!(requested >= after-_start && requested < 6.)) {
            [self finish:task issue:@"请求恢复时钟无效"];
            return;
        }
        _receipt.copying = NO;
        _receipt.holding = 0;
        _receipt.resumeAt[i] = requested;
        _receipt.resumed |= 1u << i;
        if (!pixel) {
            [self answerTask:task index:i frame:PlayerFrame128Missing];
            return;
        }
        if (![self healthy:task]) return;
        _receipt.format[i] = CVPixelBufferGetPixelFormatType(pixel);
        _receipt.width[i] = CVPixelBufferGetWidth(pixel);
        _receipt.height[i] = CVPixelBufferGetHeight(pixel);
        unsigned slot = _slot;
        double start = _start;
        __weak PlayerController128 *weak = self;
        dispatch_group_async(_jobs,_work,^{
            @autoreleasepool {
                int frame;
                @try {
                    frame = playerFrame128(slot,pixel,^{ return live128(task,start); });
                } @finally {
                    CVPixelBufferRelease(pixel);
                }
                dispatch_async(dispatch_get_main_queue(),^{
                    [weak answerTask:task index:i frame:frame];
                });
            }
        });
        delegated = YES;
    } @finally {
        if (pixel && !delegated) CVPixelBufferRelease(pixel);
    }
}

- (void)tick:(CADisplayLink *)link {
    NSProgress *task = self.active;
    if (link != _link || _receipt.copying || ![self healthy:task] || _receipt.ended || !_receipt.issued) return;
    if (_item.status != AVPlayerItemStatusReadyToPlay || _player.status != AVPlayerStatusReadyToPlay) {
        if (_receipt.itemWasReady) [self finish:task issue:@"播放器失去就绪状态"];
        return;
    }
    double media;
    if (!movieTime128(_item.currentTime,&media) ||
        ((_receipt.clock.requestMask & 1u) && media < _receipt.returnedAt[0]) ||
        ((_receipt.clock.requestMask & 2u) && media < _receipt.returnedAt[1])) {
        [self finish:task issue:@"媒体时钟无效或倒退"];
        return;
    }
    AVPlayerTimeControlStatus status = _player.timeControlStatus;
    BOOL ready = _layer.readyForDisplay;
    double since = time128() - _start;
    if (!_receipt.itemWasReady) {
        _receipt.itemWasReady = YES;
        _receipt.itemAt = since;
    }
    int number = playerTick128(&_receipt.clock,since,media,ready,
        status == AVPlayerTimeControlStatusPlaying,
        status == AVPlayerTimeControlStatusWaitingToPlayAtSpecifiedRate,_receipt.pending || !_receipt.inspect);
    if (number < 0 || since < _receipt.playAt) {
        [self finish:task issue:@"观察时钟无效或超时"];
        return;
    }
    if (_receipt.holding) {
        unsigned i = _receipt.holding - 1;
        if (i >= 2 || since < _receipt.pauseAt[i] || !inside128(i,media) || !ready) {
            [self finish:task issue:@"暂停越窗或图层失效"];
            return;
        }
        if (_player.rate != 0 || status != AVPlayerTimeControlStatusPaused) {
            if (_receipt.settling) [self finish:task issue:@"暂停状态丢失"];
            return;
        }
        if (!_receipt.settling) {
            _receipt.settling = YES;
            _receipt.settledAt = since;
            _receipt.heldMedia[i] = media;
            return;
        }
        // Two distinct display ticks with the same media time. No busy wait.
        if (since > _receipt.settledAt) [self sample:i task:task];
        return;
    }
    for (unsigned i=0; i<2; ++i) {
        const unsigned bit = 1u << i;
        if ((_receipt.resumed & bit) && !(_receipt.observedPlaying & bit)) {
            if (since < _receipt.resumeAt[i]) {
                [self finish:task issue:@"恢复后时钟倒退"];
                return;
            }
            if (status == AVPlayerTimeControlStatusPlaying && _player.rate == 1) {
                _receipt.observedAt[i] = since;
                _receipt.observedPlaying |= bit;
            }
        }
    }
    if (number) [self pauseForImage:(unsigned)number - 1 task:task];
}

- (void)startAsset:(AVURLAsset *)asset task:(NSProgress *)task stage:(NSString *)stage {
    if (![self allowed:task]) { [asset cancelLoading]; return; }
    if (!asset) {
        [self finish:task issue:[NSString stringWithFormat:@"片段检查未完成（%@）",stage]];
        return;
    }
    AVPlayer *player = [AVPlayer new];
    player.muted = YES;
    player.volume = 0;
    player.allowsExternalPlayback = NO;
    player.audiovisualBackgroundPlaybackPolicy = AVPlayerAudiovisualBackgroundPlaybackPolicyPauses;
    player.preventsDisplaySleepDuringVideoPlayback = NO;
    if (![self allowed:task]) { [asset cancelLoading]; return; }
    AVPlayerItem *item = [AVPlayerItem playerItemWithAsset:asset];
    if (!item || !player.muted || player.volume != 0 || player.allowsExternalPlayback ||
        player.externalPlaybackActive || player.rate != 0 ||
        player.audiovisualBackgroundPlaybackPolicy != AVPlayerAudiovisualBackgroundPlaybackPolicyPauses) {
        [asset cancelLoading];
        [self finish:task issue:@"无法建立静音本地播放"];
        return;
    }
    if (![self allowed:task]) { [asset cancelLoading]; return; }
    _asset = asset;
    _item = item;
    _player = player;
    [player replaceCurrentItemWithPlayerItem:item];
    if (self.active != task) return;
    _layer = [AVPlayerLayer playerLayerWithPlayer:player];
    _layer.videoGravity = AVLayerVideoGravityResizeAspect;
    _layer.frame = _host.bounds;
    [_host.layer addSublayer:_layer];
    if (![self healthy:task]) return;
    __weak PlayerController128 *weak = self;
    NSNotificationCenter *nc = NSNotificationCenter.defaultCenter;
    _endObserver = [nc addObserverForName:AVPlayerItemDidPlayToEndTimeNotification object:item
        queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
            [weak ended:task item:note.object];
        }];
    _errorObserver = [nc addObserverForName:AVPlayerItemFailedToPlayToEndTimeNotification object:item
        queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
            PlayerController128 *owner = weak;
            if (owner && owner.active == task && note.object == owner->_item) {
                NSError *error = note.userInfo[AVPlayerItemFailedToPlayToEndTimeErrorKey];
                [owner failed:task error:error ?: owner->_item.error];
            }
        }];
    _link = [CADisplayLink displayLinkWithTarget:self selector:@selector(tick:)];
    if (!_link || !_endObserver || !_errorObserver) {
        [self finish:task issue:@"无法观察系统播放"];
        return;
    }
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    _status.text = @"正在静音播放";
    if (![self healthy:task]) return;
    _receipt.playAt = time128() - _start;
    if (_receipt.playAt < 0 || _receipt.playAt >= 6. || task.cancelled) {
        [self finish:task issue:@"开始播放前已超时或取消"];
        return;
    }
    _receipt.issued = YES;
    [player play];
    [self healthy:task];
}

- (void)toggle {
    double start = time128();
    NSProgress *old = self.active;
    if (old) { [self finish:old issue:@"手动停止"]; return; }
    NSInteger selection = _choice.selectedSegmentIndex;
    NSInteger mode = _mode.selectedSegmentIndex;
    if (mode < 0 || mode > 1 || selection < 0 || selection > 1 || (attempts128 & (1u << selection))) return;
    if (occupied128) { _status.text = @"上一段仍在收尾，稍后可重新点按。"; return; }
    if (!cool128()) { _status.text = @"温控暂不允许播放。"; return; }
    if (![self visible]) { _status.text = @"请先让画面和开始按钮完整可见。"; return; }
    unsigned slot = (unsigned)selection;
    NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
    _jobs = dispatch_group_create();
    if (!task || !_jobs || !_work) { _status.text = @"准备未完成"; return; }
    occupied128 = YES;
    attempts128 |= 1u << slot;
    _start = start;
    _slot = slot;
    _receipt = (Receipt128){.inspect = mode == 1};
    self.active = task;
    [self closeQuestion];
    _choice.enabled = NO;
    _mode.enabled = NO;
    _status.text = @"核对本地视频和无声轨条件";
    _details.text = @"正在准备";
    [self buttonTitle:@"停止"];
    double remaining = 6. - (time128() - start);
    if (remaining <= 0 || remaining > 6.) {
        [self finish:task issue:@"准备超时"];
        return;
    }
    // This bounded retain also guarantees retirement if the scene disconnects.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(remaining * NSEC_PER_SEC)),
        dispatch_get_main_queue(),^{ [self finish:task issue:@"到达 6 秒时限"]; });
    if (![self allowed:task]) return;
    __weak PlayerController128 *weak = self;
    dispatch_group_async(_jobs,_work,^{
        @autoreleasepool {
            NSString *stage;
            AVURLAsset *asset = playerAsset128(slot,^{ return live128(task,start); },&stage);
            dispatch_async(dispatch_get_main_queue(),^{
                [weak startAsset:asset task:task stage:stage];
            });
        }
    });
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [PlayerController128 new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(PlayerController128 *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(PlayerController128 *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(PlayerController128 *)self.window.rootViewController inactive]; self.window = nil; }
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
