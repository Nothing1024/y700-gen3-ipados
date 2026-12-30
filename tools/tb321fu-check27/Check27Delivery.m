// SPDX-License-Identifier: BSD-2-Clause-Patent
// One manual foreground comparison. No automatic second route or substitute picture.
#import <UIKit/UIKit.h>
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
#import "VideoHub117.h"
#endif
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#import "HD97.h"
#include <stdbool.h>
#if defined(CHECK27_PROCESS_CPU186)
#include "DeliveryCost186.h"
#endif

#if defined(TB_AV_IDR101) || defined(TB_AV_MAIN720145)
#error "The delivery view cannot use a timed IDR worker"
#endif

// HD97_POLICY_BEGIN
enum { D97StableNS = 250000000, D97ObserveNS = 1500000000 };
typedef struct {
    uint64_t tap, deadline, last, submitted, stable, generation;
    uint64_t readyObserved, copyAccepted;
    bool sampled, sawRendering, sawReady, requested, returned;
} D97Policy;
typedef enum { D97Wait, D97Read, D97End, D97Late, D97Changed } D97Decision;

static bool D97Start(D97Policy *p, uint64_t tap) {
    const uint64_t limit = UINT64_C(6000000000);
    if (!tap || tap > UINT64_MAX - limit || p->tap) return false;
    *p = (D97Policy){.tap=tap, .last=tap, .deadline=tap+limit};
    return true;
}

static bool D97Room(uint64_t now, uint64_t deadline) {
    return now && now < deadline && deadline-now > D97ObserveNS;
}

static bool D97Submitted(D97Policy *p, uint64_t at) {
    if (p->submitted || at < p->last || !D97Room(at,p->deadline)) return false;
    p->submitted = at;
    return true;
}

static D97Decision D97Step(D97Policy *p, uint64_t now, bool rendering, bool ready, uint64_t generation) {
    if (!now || now < p->last || now >= p->deadline) return D97Late;
    p->last = now;
    if (!p->submitted) return D97Wait;
    if (now < p->submitted) return D97Late;
    // The poll that closes the window must still reject changes after a
    // read request, but may not add evidence to the half-open interval.
    const bool inWindow = now-p->submitted < D97ObserveNS;
    if (inWindow) {
        p->sampled = true;
        p->sawRendering |= rendering;
        p->sawReady |= ready;
    }
    if (!ready || !rendering || p->generation != generation) {
        if (p->requested) return D97Changed;
        p->stable = 0;
    }
    if (!inWindow) return D97End;
    if (!ready || !rendering || p->requested) return D97Wait;
    p->generation = generation;
    // This is the first poll with both signals, never a presentation timestamp.
    if (!p->readyObserved) p->readyObserved = now;
    if (!p->stable) p->stable = now;
    if (now-p->stable < D97StableNS) return D97Wait;
    p->requested = true;
    return D97Read;
}
// HD97_POLICY_END

static BOOL D97Cool(void) {
    NSProcessInfoThermalState t = NSProcessInfo.processInfo.thermalState;
    return t == NSProcessInfoThermalStateNominal || t == NSProcessInfoThermalStateFair;
}

static BOOL D97Paused(CMTimebaseRef base) {
    if (!base || CMTimebaseGetEffectiveRate(base) != 0.) return NO;
    CMTime t = CMTimebaseGetTime(base);
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.value && !t.epoch &&
           !(t.flags & kCMTimeFlags_HasBeenRounded);
}

// A unique cancellation token. No UIKit object, observer or out-pointer is
// captured by an input/decoder gate. Only the serial worker owns the sample.
@interface D97Ticket : NSObject {
    NSString *_reason;
    uint64_t _last, _changes;
    CMSampleBufferRef _sample;
    BOOL _begun, _sent, _read;
}
@property(nonatomic) HD97Route route;
@property(nonatomic) uint64_t deadline;
@property(nonatomic,strong) AVSampleBufferVideoRenderer *renderer;
- (BOOL)seal:(NSString *)reason;
- (BOOL)seal:(NSString *)reason check:(BOOL)check generation:(uint64_t)generation;
- (NSString *)reason;
- (uint64_t)now;
- (uint64_t)generation;
- (void)changed;
- (NSDictionary *)prepare;
- (NSDictionary *)send;
- (NSDictionary *)read:(uint64_t)generation until:(uint64_t)end;
- (void)clear;
@end

static NSString *D97Limit = @"已到 6 秒截止，迟到结果不采信";

// NSError codes are domain-specific. Keep at most one underlying error,
// without forwarding descriptions, arbitrary domain names or other metadata.
static NSString *D97Code(NSError *e) {
    NSString *domain = [e.domain isEqual:NSOSStatusErrorDomain] ? @"OSStatus" :
                       [e.domain isEqual:AVFoundationErrorDomain] ? @"AVFoundation" : @"其他域";
    return [NSString stringWithFormat:@"%@ %ld",domain,(long)e.code];
}

static NSString *D97Failure(NSString *label, NSError *error) {
    if (![error isKindOfClass:NSError.class]) return label;
    NSError *under = error.userInfo[NSUnderlyingErrorKey];
    return [under isKindOfClass:NSError.class] ?
        [NSString stringWithFormat:@"%@（%@，下层 %@）",label,D97Code(error),D97Code(under)] :
        [NSString stringWithFormat:@"%@（%@）",label,D97Code(error)];
}

static NSString *D97LayerIssue(AVSampleBufferVideoRenderer *renderer) {
    if (!renderer) return @"渲染器不可用";
    if (renderer.requiresFlushToResumeDecoding) return @"渲染器要求清空，已停止";
    NSError *e = renderer.error;
    if (e || renderer.status == AVQueuedSampleBufferRenderingStatusFailed)
        return D97Failure(@"渲染失败",e);
    if (!D97Paused(renderer.timebase)) return @"渲染时钟未暂停在首帧";
    return nil;
}

@implementation D97Ticket
- (BOOL)seal:(NSString *)reason {
    return [self seal:reason check:NO generation:0];
}
- (BOOL)seal:(NSString *)reason check:(BOOL)check generation:(uint64_t)generation {
    @synchronized (self) {
        if (_reason) return NO;
        if (check && generation != _changes) {
            _reason = @"回读后就绪状态变化，未采信";
            return NO;
        }
        _reason = reason;
        return YES;
    }
}
- (NSString *)reason { @synchronized (self) { return _reason; } }
- (void)changed { @synchronized (self) { ++_changes; } }
- (uint64_t)generation { @synchronized (self) { return _changes; } }
- (uint64_t)now {
    BOOL cool = D97Cool();
    @synchronized (self) {
        if (_reason) return 0;
        uint64_t now = HD97NowNS();
        if (!cool) _reason = @"温控中止";
        else if (!now || now < _last || now < _deadline-UINT64_C(6000000000)) _reason = @"计时异常，已中止";
        else if (now >= _deadline) _reason = D97Limit;
        else { _last = now; return now; }
        return 0;
    }
}
- (void)clear {
    if (_sample) { CFRelease(_sample); _sample = NULL; }
    self.renderer = nil;
}
- (NSDictionary *)prepare {
#if defined(CHECK27_DELIVERY_PAIR199)
    if (!HD199Mode()) return @{@"issue":@"请先选择本次解码方式"};
#endif
    if (_begun) return @{@"issue":@"已处理本次输入"};
    _begun = YES;
    HD97Gate gate = ^BOOL { return self.now != 0; };
    NSDictionary *input = nil, *vt = nil;
    CMSampleBufferRef idr = NULL, decoded = NULL;
    @try {
        if (gate()) idr = HD97CopyIDR(_deadline, gate, &input);
        if (idr && [input[@"status"] isEqual:@"ok"] && gate()) {
            if (_route == HD97RouteCompressed) {
                _sample = idr;
                idr = NULL;
            } else if (_route == HD97RouteVT) {
                decoded = HD97CopyVTImage(idr, _deadline, gate, &vt);
#if defined(CHECK27_DELIVERY_PAIR199)
                if ((vt[@"mode"] || decoded || [vt[@"status"] isEqual:@"ok"]) && !HD199Matches(vt[@"mode"]))
                    return @{@"issue":@"解码结果与本次选择不符，未提交"};
#endif
                if (decoded && [vt[@"status"] isEqual:@"ok"] && [vt[@"matched"] boolValue] && gate()) {
                    _sample = decoded;
                    decoded = NULL;
                }
            }
        }
    } @finally {
        if (idr) CFRelease(idr);
        if (decoded) CFRelease(decoded);
    }
    return @{@"input":input ?: @{}, @"vt":vt ?: @{}, @"prepared":@((BOOL)(_sample != NULL))};
}
- (NSDictionary *)send {
    @try {
        if (!self.now || !_sample) return @{@"issue":@"没有可提交的样本"};
        NSString *issue = D97LayerIssue(_renderer);
        if (issue) return @{@"issue":issue};
        if (!_renderer.isReadyForMoreMediaData) return @{@"issue":@"渲染器尚不接收样本"};
        if (!D97Room(self.now,_deadline)) return @{@"issue":@"剩余时间不足以观察，未提交"};
#if defined(CHECK27_DELIVERY_ACCESS168)
        if (_route == HD97RouteVT && !HD168CanSend())
            return @{@"issue":@"解码回调在收尾后到达，未提交"};
#endif
        [_renderer enqueueSampleBuffer:_sample];
        _sent = YES;
        uint64_t sent = self.now;
        return @{@"sent":@(sent)};
    } @finally {
        if (_sample) { CFRelease(_sample); _sample = NULL; }
    }
}
- (NSDictionary *)read:(uint64_t)generation until:(uint64_t)end {
    HD97Gate gate = ^BOOL {
        uint64_t now = self.now;
#if defined(CHECK27_DELIVERY_ACCESS168)
        if (self.route == HD97RouteVT && !HD168CanSend()) return NO;
#endif
        return now && now < end && self.generation == generation;
    };
    AVSampleBufferVideoRenderer *renderer = _renderer;
    if (!_sent || _read || !gate() || D97LayerIssue(renderer) ||
        renderer.status != AVQueuedSampleBufferRenderingStatusRendering || !gate())
        return @{@"issue":@"回读前状态变化，未取图"};
    CVPixelBufferRef image = NULL;
    @try {
        _read = YES;
        image = [renderer copyDisplayedPixelBuffer];
        NSDictionary *facts = nil;
        BOOL match = NO;
        if (image && gate() && !D97LayerIssue(renderer) &&
            renderer.status == AVQueuedSampleBufferRenderingStatusRendering && gate())
            match = HD97Check420(image, MIN(_deadline,end), gate, &facts);
        if (!gate() || D97LayerIssue(renderer) ||
            renderer.status != AVQueuedSampleBufferRenderingStatusRendering || !gate())
            return @{@"issue":@"回读时状态变化或超时，结果已丢弃"};
        return @{@"image":@((BOOL)(image != NULL)), @"pixels":facts ?: @{},
                 @"verified":@((BOOL)(match && [facts[@"status"] isEqual:@"ok"] && [facts[@"matched"] boolValue]))};
    } @finally {
        if (image) CFRelease(image);
    }
}
@end

static NSString *D97StepName(NSString *s) {
    if (!s) return @"未测";
    // Only fixed codes and numeric facts, never an error description or sample attachment.
    NSDictionary *labels = @{
        @"ok":@"通过", @"invalid_call":@"调用条件不符", @"cancelled":@"取消", @"thermal":@"温控停止",
        @"deadline":@"超时", @"exception":@"异常", @"clock":@"时钟异常", @"manifest":@"清单不符",
        @"local_file":@"文件异常", @"sha256":@"文件摘要不符", @"asset":@"创建资产失败",
        @"tracks":@"轨道异常", @"format":@"格式不符", @"reader":@"读取器异常",
        @"start":@"无法开始读取", @"read":@"读取失败", @"marker":@"空标记异常",
        @"grouped":@"多个样本同组", @"sample":@"样本异常", @"timing":@"时序异常",
        @"sync":@"同步或显示标志异常", @"parameters":@"参数集异常", @"packet":@"首包内容不符",
        @"input":@"输入不符", @"thread":@"线程错误", @"session":@"会话失败", @"submit":@"提交失败",
        @"callback":@"回调出错", @"async":@"非同步回调", @"dropped":@"丢弃", @"interrupted":@"中断",
        @"flags":@"回调标志异常", @"no_callback":@"没有回调", @"duplicate":@"回调重复",
        @"late":@"回调迟到", @"no_image":@"未收到图像", @"pixels":@"像素不符",
        @"wrap":@"封装失败", @"identity":@"图像对象不一致", @"missing":@"无图",
        @"type":@"图像类型不符", @"dimensions":@"尺寸不符", @"planes":@"平面异常",
        @"stride":@"行距不符", @"length":@"长度不符", @"lock":@"只读锁定失败",
#if defined(CHECK27_DELIVERY_ACCESS168)
        @"room":@"观察余量不足或仅剩 1.5 秒", @"port":@"回调时序或生命周期异常", @"wait":@"等待解码失败",
#endif
        @"unlock":@"解锁失败", @"worker":@"工作线程不符"
    };
    return labels[s] ?: @"未完成";
}

static NSString *D97N(NSNumber *value) { return value ? value.stringValue : @"—"; }
static NSString *D97Yes(NSNumber *value) { return value ? (value.boolValue ? @"是" : @"否") : @"—"; }
static NSString *D97Color(NSString *value) {
    return !value ? @"—" : [value isEqual:@"709"] ? @"709" : [value isEqual:@"missing"] ? @"缺失" : @"其他";
}
static NSString *D97Pixels(NSDictionary *facts, NSString *status) {
    if (!status) return @"像素未核验";
    NSNumber *fmt = facts[@"format"], *crc = facts[@"crc"];
    NSString *name = !fmt ? @"—" : fmt.unsignedIntValue == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
                    ? @"420v" : [NSString stringWithFormat:@"0x%08X",fmt.unsignedIntValue];
    NSString *code = crc ? [NSString stringWithFormat:@"%08X",crc.unsignedIntValue] : @"—";
    return [NSString stringWithFormat:@"%@ · %@ · 已验 %@ B · CRC32 %@\n矩阵 / 原色 / 传输　%@ / %@ / %@",
            D97StepName(status),name,D97N(facts[@"checked"]),code,D97Color(facts[@"matrix"]),
            D97Color(facts[@"primaries"]),D97Color(facts[@"transfer"])];
}
static NSString *D97InputLine(NSDictionary *d) {
    return [NSString stringWithFormat:@"%@　错误 %@\n文件 %@ B · 轨道符合 %@ · 空标记 %@\n样本 %@ · 首包 %@ B · 时序符合 %@",
            D97StepName(d[@"status"]),D97N(d[@"error"]),D97N(d[@"file_bytes"]),D97Yes(d[@"tracks"]),
            D97N(d[@"markers"]),D97N(d[@"samples"]),D97N(d[@"packet_bytes"]),D97Yes(d[@"timing"])];
}
#if defined(CHECK27_DELIVERY_ACCESS168)
static NSString *HD168QueryText(NSDictionary *q) {
    if (!q) return @"—";
    NSString *hw = [q[@"answer"] isEqual:@"hardware"] ? @"硬件" :
                   [q[@"answer"] isEqual:@"software"] ? @"软件" : @"未知";
    return [NSString stringWithFormat:@"%@（%@）",hw,D97N(q[@"status"])];
}
#endif
static NSString *D97VTLine(NSDictionary *d) {
    if (!d[@"status"]) return @"未执行";
    NSString *hw = [d[@"hardware"] isEqual:@"hardware"] ? @"报告硬件" :
                   [d[@"hardware"] isEqual:@"software"] ? @"报告软件" : @"未知";
    NSString *line = [NSString stringWithFormat:@"%@　错误 %@ · 本次会话%@（查询 %@）\n"
            @"提交 %@（标志 %@）· 回调 %@ 次 · 图像 %@ 张 · 迟到 %@\n回调码 %@ · 回调标志 %@ · PTS %@ · 时长 %@\n%@",
            D97StepName(d[@"status"]),D97N(d[@"error"]),hw,D97N(d[@"hardware_status"]),
            D97N(d[@"submit"]),D97N(d[@"submit_flags"]),D97N(d[@"callbacks"]),D97N(d[@"images"]),D97N(d[@"late"]),
            D97N(d[@"callback"]),D97N(d[@"callback_flags"]),D97Yes(d[@"pts"]),D97Yes(d[@"duration"]),
            D97Pixels(d,d[@"pixel_status"])];
#if defined(CHECK27_DELIVERY_SHARED120)
    if ([d[@"status"] isEqual:@"callback"] && [d[@"callback"] intValue] == -12911)
        return [line stringByAppendingFormat:@"\n解码器与应用共用池 %@（查询 %@）",
                d[@"shared"] ? D97Yes(d[@"shared"]) : @"未知",D97N(d[@"shared_status"])];
#endif
#if defined(CHECK27_DELIVERY_ACCESS168)
    NSArray *t = d[@"timings_ns"];
    NSString *delta = @"—";
    if (t.count == 4 && [t[1] unsignedLongLongValue] && [t[2] unsignedLongLongValue]) {
        uint64_t sent = [t[1] unsignedLongLongValue], callback = [t[2] unsignedLongLongValue];
        delta = [NSString stringWithFormat:@"%@%.3f ms", callback < sent ? @"−" : @"+",
                 (callback < sent ? sent - callback : callback - sent) / 1.e6];
    }
    line = [line stringByAppendingFormat:@"\n%@ · 提交包 %@ B · 带内参数 %@ B"
            @"\n新数据块 %@ · 硬件查询（前 / 后） %@ / %@ · 等待返回码 %@"
            @"\n返回后首查已收 %@ · 首回调与提交返回采样差 %@ · 共享表面 %@ · 封装时已知迟到 %@",
            HD168Title,D97N(d[@"wire_bytes"]),D97N(d[@"prefix_bytes"]),D97Yes(d[@"new_block"]),
            HD168QueryText(d[@"before_submit"]),HD168QueryText(d[@"after_submit"]),D97N(d[@"wait"]),
            D97N(d[@"callbacks_at_return"]),delta,D97Yes(d[@"has_surface"]),D97N(d[@"detached_late"])];
    if ([d[@"support_query"] count] == 3)
        line = [line stringByAppendingFormat:@"\n系统报告 HEVC 硬解支持 %@",D97Yes(d[@"support_query"][2])];
#endif
    return line;
}

static NSString *D97SinceTap(uint64_t tap, uint64_t when) {
    if (!tap || !when || when < tap) return @"—";
    return [NSString stringWithFormat:@"%.1f", (when - tap) / 1.e6];
}

static BOOL D97Visible(UIView *v, UIWindow *window) {
    if (!window || v.window != window || CGRectIsEmpty(v.bounds)) return NO;
    for (UIView *parent=v; parent; parent=parent.superview) {
        if (parent.hidden || parent.alpha < .99) return NO;
        if ((parent.clipsToBounds || parent == window) &&
            !CGRectContainsRect(CGRectInset(parent.bounds,-.5,-.5),[v convertRect:v.bounds toView:parent]))
            return NO;
        if (parent == window) return YES;
    }
    return NO;
}

static UILabel *D97Label(NSString *text, UIFontTextStyle style) {
    UILabel *l = [UILabel new];
    l.text = text;
    l.numberOfLines = 0;
    l.font = [UIFont preferredFontForTextStyle:style];
    l.adjustsFontForContentSizeCategory = YES;
    return l;
}
static UIStackView *D97Row(NSArray<UIView *> *items) {
    UIStackView *line = [[UIStackView alloc] initWithArrangedSubviews:items];
    line.spacing = 8;
    line.distribution = UIStackViewDistributionFillEqually;
    return line;
}

// Accessed only on the main queue. A disconnected scene must not admit a
// second task while the prior queue is still unwinding a synchronous call.
static D97Ticket *activeTicket;
static unsigned usedRoutes;

// Main queue only. One immutable summary per drained route in run order.
// A new scene never inherits a ticket, an image or permission to answer.
static NSString *savedRoutes[2];
static unsigned savedCount;
static BOOL drainingTicket;

static NSString *D97Summary(NSString *status, NSString *answer, NSString *input,
                            NSString *vt, NSString *display, NSString *elapsed) {
    NSString *line = [NSString stringWithFormat:@"%@\n%@\n%@\n%@\n%@\n%@",
                      status,answer,input,vt,display,elapsed];
    return line.length <= 768 ? line : @"本路摘要过长，明细未保留";
}

typedef NS_ENUM(unsigned, D97Work) { D97Prepare, D97Send, D97Copy };
#if defined(CHECK27_PROCESS_CPU186)
_Static_assert(D97Prepare == 0 && D97Send == 1 && D97Copy == 2, "CPU186 work order");
#endif

@interface Check27Delivery : UIViewController <UIScrollViewDelegate>
- (void)inactive;
@end

static __weak Check27Delivery *keyPage;

#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
@interface Check27Delivery () <VideoPage117>
@end
#endif

@implementation Check27Delivery {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    UIButton *_back117;
    uint64_t _token119;
    NSDictionary *_prepared119;
    BOOL _copyImage119;
#endif
    UILabel *_status, *_input, *_vt, *_display, *_answer, *_elapsed, *_previous;
#if defined(CHECK27_PROCESS_CPU186)
    UILabel *_costLabel186;
    CPU186Run _cost186;
#endif
    UIButton *_direct, *_decoded, *_stop;
    NSArray<UIButton *> *_choices;
    UIScrollView *_scroll;
    UIView *_host;
    AVSampleBufferDisplayLayer *_layer;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    CGRect _area, _viewport;
    CGPoint _origin;
    dispatch_queue_t _queue;
    D97Ticket *_job;
    D97Policy _policy;
    NSArray *_observers;
    BOOL _mounted, _working, _canAnswer, _readOK, _sending, _enqueued;
    NSString *_route, *_readNote, *_finishedStatus;
    unsigned _savedIndex;
}

- (UIButton *)button:(NSString *)title action:(SEL)action {
    UIButtonConfiguration *cfg = [UIButtonConfiguration tintedButtonConfiguration];
    cfg.title = title;
    cfg.cornerStyle = UIButtonConfigurationCornerStyleMedium;
    UIButton *b = [UIButton buttonWithConfiguration:cfg primaryAction:nil];
    [b.heightAnchor constraintGreaterThanOrEqualToConstant:46].active = YES;
    [b addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    return b;
}
- (void)controls {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117.enabled = !VideoDeliveryBusy117();
#endif
    if (!_job && !_finishedStatus && usedRoutes) {
        // Scene recreation, possibly before the prior queue has drained.
        _status.text = activeTicket ? (drainingTicket ? @"上一路清理中，请稍候" : @"上一路尚未结束") :
            usedRoutes == 3 ? @"两路均已用过。完全退出后可重新检查。" :
            usedRoutes == 2 ? @"B 已用，可手动检查 A" : @"A 已用，可手动检查 B";
        _answer.text = savedCount ? @"页尾保留已结束的记录，目视不能补答。" : @"清理后可在页尾查看记录。";
        _input.text = _vt.text = _display.text = _elapsed.text = @"本页尚未发起新检查";
        _previous.text = savedCount == 2 ?
            [NSString stringWithFormat:@"本次进程记录\n%@\n\n%@",savedRoutes[0],savedRoutes[1]] :
            savedCount == 1 ? [@"本次进程记录\n" stringByAppendingString:savedRoutes[0]] : @"";
        _previous.hidden = !_previous.text.length;
    }
    _direct.enabled = !activeTicket && !(usedRoutes & 1);
    _decoded.enabled = !activeTicket && !(usedRoutes & 2);
    _stop.enabled = _job != nil;
    for (UIButton *b in _choices) b.enabled = !activeTicket && _canAnswer;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _queue = dispatch_queue_create("check27.delivery.single", DISPATCH_QUEUE_SERIAL);
    _scroll = [UIScrollView new];
    _scroll.translatesAutoresizingMaskIntoConstraints = NO;
    _scroll.delegate = self;
    [self.view addSubview:_scroll];
    _direct = [self button:@"A 直接送层" action:@selector(begin:)];
    _decoded = [self button:@"B 先解码" action:@selector(begin:)];
    _stop = [self button:@"停止" action:@selector(stopTap:)];
    _stop.tintColor = UIColor.systemRedColor;
    _host = [UIView new];
    _host.backgroundColor = UIColor.secondarySystemBackgroundColor;
    _host.clipsToBounds = YES;
    UIView *frame = [UIView new];
    _host.translatesAutoresizingMaskIntoConstraints = NO;
    [frame addSubview:_host];
    _status = D97Label(@"建议先 B 后 A。每路限一次，观察约 1.5 秒。",UIFontTextStyleHeadline);
    _input = D97Label(@"未执行",UIFontTextStyleBody);
    _vt = D97Label(@"仅 B 路检查本次解码会话",UIFontTextStyleBody);
    _display = D97Label(@"未提交",UIFontTextStyleBody);
    _answer = D97Label(@"结束后请记录这一路的目视结果",UIFontTextStyleHeadline);
    _choices = @[[self button:@"看见目标" action:@selector(answer:)],
                 [self button:@"色偏或裁切" action:@selector(answer:)],
                 [self button:@"未见目标" action:@selector(answer:)],
                 [self button:@"未确认" action:@selector(answer:)]];
    _elapsed = D97Label(@"等待操作",UIFontTextStyleBody);
    _previous = D97Label(@"",UIFontTextStyleFootnote);
    _previous.hidden = YES;
    _previous.textColor = UIColor.secondaryLabelColor;
#if defined(CHECK27_DELIVERY_PAIR199)
    UILabel *title = D97Label([@"首帧交付 · " stringByAppendingString:HD168Title ?: @"未选择"],UIFontTextStyleTitle1);
#elif defined(CHECK27_DELIVERY_ACCESS168)
    UILabel *title = D97Label(@"首帧交付 · " HD168Title,UIFontTextStyleTitle1);
#else
    UILabel *title = D97Label(@"首帧交付检查",UIFontTextStyleTitle1);
#endif
#if defined(CHECK27_DELIVERY_MAIN720147)
    UILabel *hint = D97Label(@"720p HEVC Main · 固定无声首帧。A 直接交给视频层，B 核准解码回调的图像后再提交。"
        @"左侧青色竖条贯穿上下。旁边四块左上红棕、右上蓝、左下青绿、右下浅黄。",UIFontTextStyleSubheadline);
#else
    UILabel *hint = D97Label(@"1080p HEVC · 固定无声首帧。A 直接交给视频层，B 核准解码回调的图像后再提交。"
        @"请看左上圆环、右上菱形、左下斜纹和底部灰阶色块。",UIFontTextStyleSubheadline);
#endif
    UILabel *scope = D97Label(@"检查期间保持窗口可见，不要滚动或调整大小。两路完成后可在页尾对照。完全退出后可重新检查。"
        @"每路最多取图一次，整次限 6 秒。完全退出后不保留记录。\n"
        @"时间从按钮响应开始。约每 50 毫秒轮询。入队、就绪各自记录，未必同时出现。\n"
        @"硬件标志只描述 B 的解码会话。入队、就绪和回读像素都不能证明屏幕已显示、色彩正确或连续播放。"
#if defined(CHECK27_DELIVERY_MAIN720147)
        @"横线表示缺测。目标 CRC32 为 877301AD。",UIFontTextStyleFootnote);
#else
        @"横线表示缺测。目标 CRC32 为 848353E4。",UIFontTextStyleFootnote);
#endif
    hint.textColor = scope.textColor = UIColor.secondaryLabelColor;
    UIStackView *column = [[UIStackView alloc] initWithArrangedSubviews:@[
        title,hint,D97Row(@[_direct,_decoded,_stop]),frame,_status,_answer,
        D97Row(@[_choices[0],_choices[1]]),D97Row(@[_choices[2],_choices[3]]),
        D97Label(@"01　固定文件与首包",UIFontTextStyleHeadline),_input,
        D97Label(@"02　应用解码回调",UIFontTextStyleHeadline),_vt,
        D97Label(@"03　视频层与回读",UIFontTextStyleHeadline),_display,_elapsed,scope,_previous]];
    column.axis = UILayoutConstraintAxisVertical;
#if defined(CHECK27_PROCESS_CPU186)
    _costLabel186 = D97Label(@"",UIFontTextStyleFootnote);
    _costLabel186.hidden = YES;
    [column addArrangedSubview:_costLabel186];
#endif
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117 = VideoBack117(self);
    [column addArrangedSubview:_back117];
#endif
    column.spacing = 12;
    column.translatesAutoresizingMaskIntoConstraints = NO;
    [_scroll addSubview:column];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    UILayoutGuide *content = _scroll.contentLayoutGuide;
    NSLayoutConstraint *ideal = [_host.widthAnchor constraintEqualToConstant:520];
    ideal.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [_scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [column.topAnchor constraintEqualToAnchor:content.topAnchor constant:16],
        [column.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-24],
        [column.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:18],
        [column.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-18],
        [column.widthAnchor constraintEqualToAnchor:_scroll.frameLayoutGuide.widthAnchor constant:-36],
        [_host.topAnchor constraintEqualToAnchor:frame.topAnchor],
        [_host.bottomAnchor constraintEqualToAnchor:frame.bottomAnchor],
        [_host.centerXAnchor constraintEqualToAnchor:frame.centerXAnchor],
        [_host.widthAnchor constraintLessThanOrEqualToAnchor:frame.widthAnchor],
        [_host.heightAnchor constraintEqualToAnchor:_host.widthAnchor multiplier:9./16.],
        [_host.heightAnchor constraintLessThanOrEqualToAnchor:safe.heightAnchor multiplier:.46],ideal]];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification,UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:name object:nil];
    [center addObserver:self selector:@selector(gained:) name:UIWindowDidBecomeKeyNotification object:nil];
    [self controls];
}


- (BOOL)foreground {
    UIWindow *window = self.viewIfLoaded.window;
    return window && window.isKeyWindow && window.rootViewController == self &&
           window.windowScene && window.windowScene.activationState == UISceneActivationStateForegroundActive &&
           !self.presentedViewController && D97Visible(self.view,window);
}
- (BOOL)inPlace {
    UIWindow *window = _window;
    return [self foreground] && window == self.view.window && window.windowScene == _scene &&
           !_scroll.dragging && !_scroll.decelerating && CGPointEqualToPoint(_origin,_scroll.contentOffset) &&
           CGRectEqualToRect(_area,[_host convertRect:_host.bounds toView:window]) &&
           CGRectEqualToRect(_viewport,window.bounds) && D97Visible(_host,window) &&
           D97Visible(_direct,window) && D97Visible(_decoded,window) && D97Visible(_stop,window);
}
- (BOOL)visible {
    return [self inPlace] && _layer && !_layer.hidden && _layer.opacity == 1 &&
           _layer.superlayer == _host.layer && CGRectEqualToRect(_layer.frame,_host.bounds) &&
           _layer.sampleBufferRenderer == _job.renderer && D97Paused(_layer.controlTimebase);
}
- (NSString *)recordWithAnswer:(NSString *)answer {
    return D97Summary(_finishedStatus, answer, _input.text, _vt.text, _display.text, _elapsed.text);
}
- (void)finish:(NSString *)reason observe:(BOOL)observe {
    D97Ticket *job = _job;
    if (!job) return;
    if (observe && (![self visible] || D97LayerIssue(job.renderer) ||
                    (_policy.requested && (!_layer.isReadyForDisplay ||
                      job.renderer.status != AVQueuedSampleBufferRenderingStatusRendering)) || !job.now)) {
        observe = NO;
        reason = @"观察窗口、渲染状态或时限已变化";
    }
#if defined(CHECK27_DELIVERY_ACCESS168)
    if (observe && job.route == HD97RouteVT && !HD168CanSend()) {
        observe = NO;
        reason = @"收尾后还有解码回调，本轮回读未采信";
    }
#endif
    BOOL first = [job seal:reason check:observe && _policy.requested generation:_policy.generation];
    _job = nil;
    for (id token in _observers) [NSNotificationCenter.defaultCenter removeObserver:token];
    _observers = nil;
    [_layer removeFromSuperlayer];
    _layer = nil;
    _canAnswer = observe && first && _policy.submitted;
    _finishedStatus = [NSString stringWithFormat:@"%@ · %@",_route,job.reason];
    _status.text = [_finishedStatus stringByAppendingString:@" · 清理中"];
    _answer.text = _canAnswer ? @"刚才实际看见了什么？未选即换路将记作未确认。" : @"目视未确认";
    NSString *queue = _enqueued ? @"已调用入层" : _sending ? @"入层未确认" : @"未入层";
    NSString *copy = !_policy.requested ? @"未申请回读" :
        !_canAnswer ? @"回读结果未采信" : _policy.returned ? _readNote : @"回读未在观察窗内返回";
    _display.text = [NSString stringWithFormat:@"%@ · 窗内曾报告入队 %@ · 窗内曾就绪 %@\n%@",
                     queue,_policy.sampled ? D97Yes(@(_policy.sawRendering)) : @"—",
                     _policy.sampled ? D97Yes(@(_policy.sawReady)) : @"—",copy];
    _elapsed.text = [NSString stringWithFormat:@"按钮响应后经过的毫秒数\n提交返回 %@　首次同时满足 %@　收到回读结果 %@",
                     D97SinceTap(_policy.tap,_policy.submitted),
                     D97SinceTap(_policy.tap,_policy.readyObserved),
                     _canAnswer ? D97SinceTap(_policy.tap,_policy.copyAccepted) : @"—"];
    _previous.hidden = !_previous.text.length;
    _readNote = nil;
    _working = NO;
    _mounted = NO;
    _savedIndex = savedCount;
    NSString *summary = [self recordWithAnswer:@"目视未确认"];
    drainingTicket = YES;
    [self controls];
    // Behind the last synchronous operation, release any sample not sent.
    // The process-wide lease is held until this block has actually exited.
    __weak Check27Delivery *weak = self;
    dispatch_group_t drained = dispatch_group_create();
#if defined(CHECK27_PROCESS_CPU186)
    const CPU186Run frozen186 = CPU186Close(_cost186, _canAnswer && _policy.returned);
    const BOOL decoded186 = job.route == HD97RouteVT;
    __block NSString *text186 = nil;
#endif
    dispatch_group_async(drained,_queue,^{ @autoreleasepool {
        [job clear];
#if defined(CHECK27_PROCESS_CPU186)
        @try { text186 = CPU186Text(frozen186, decoded186); }
        @catch (__unused NSException *exception) { text186 = @"CPU 诊断 · 本路缺测"; }
#endif
    } });
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    // The observation has ended. Use only the original accepted timestamps and flags.
    uint64_t token119 = _token119;
    VideoResult119 out119 = {0};
    if (token119) {
        NSDictionary *input = _prepared119[@"input"], *vt = _prepared119[@"vt"];
        BOOL prepareFailed = _prepared119 && ![_prepared119[@"prepared"] boolValue];
        int64_t hw = !vt[@"status"] ? INT64_MIN : [vt[@"hardware"] isEqual:@"hardware"] ? 2 :
                     [vt[@"hardware"] isEqual:@"software"] ? 1 : 0;
        int64_t read = !_policy.requested ? 0 : !_canAnswer || !_policy.returned ? 1 :
                       !_copyImage119 ? 2 : _readOK ? 4 : 3;
        VideoEnd119 end = !_canAnswer ? (prepareFailed ? VideoFailed119 : VideoInterrupted119) :
                          read == 4 ? VideoChecked119 : read == 3 ? VideoFailed119 : VideoPartial119;
        out119 = (VideoResult119){end, 18, {
            VideoNumber119(input[@"error"]), VideoNumber119(input[@"markers"]),
            VideoNumber119(_prepared119[@"prepared"]), VideoNumber119(vt[@"error"]),
            VideoNumber119(vt[@"submit"]), VideoNumber119(vt[@"callback"]),
            VideoNumber119(vt[@"callbacks"]), VideoNumber119(vt[@"images"]), hw,
            VideoNumber119(vt[@"hardware_status"]), VideoNumber119(vt[@"matched"]),
            _enqueued ? 1 : _sending ? 2 : 0,
            _policy.sampled ? (int64_t)_policy.sawRendering : INT64_MIN,
            _policy.sampled ? (int64_t)_policy.sawReady : INT64_MIN, read,
            _policy.submitted ? (int64_t)((_policy.submitted-_policy.tap)/1000) : INT64_MIN,
            _policy.readyObserved ? (int64_t)((_policy.readyObserved-_policy.tap)/1000) : INT64_MIN,
            _canAnswer && _policy.returned ? (int64_t)((_policy.copyAccepted-_policy.tap)/1000) : INT64_MIN
        }};
        _prepared119 = nil;
    }
#endif
    dispatch_group_notify(drained,dispatch_get_main_queue(),^{
        if (activeTicket != job) return;
        if (savedCount < 2) savedRoutes[savedCount++] = summary;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
        VideoCommit119(token119, out119);
#endif
        drainingTicket = NO;
        activeTicket = nil;
        Check27Delivery *page = weak;
        if (page) page->_status.text = page->_finishedStatus;
#if defined(CHECK27_PROCESS_CPU186)
        if (page) {
            page->_costLabel186.text = text186;
            page->_costLabel186.hidden = NO;
        }
#endif
        [page controls];
        if (keyPage != page) [keyPage controls];
    });
}

- (void)cancel:(NSString *)reason { [self finish:reason observe:NO]; }
- (BOOL)current:(D97Ticket *)job {
    if (!job || _job != job || activeTicket != job) return NO;
    if (!job.now || ![self visible]) {
        [self cancel:@"窗口、可见性或暂停时钟已变化"];
        return NO;
    }
    return YES;
}

- (void)watch:(D97Ticket *)job {
    __weak Check27Delivery *weak = self;
    void (^abortJob)(NSString *) = ^(NSString *why) {
        if (![job seal:why]) return;
        dispatch_async(dispatch_get_main_queue(),^{
            Check27Delivery *page = weak;
            if (page && page->_job == job) [page cancel:why];
        });
    };
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    _observers = @[
        [center addObserverForName:AVSampleBufferVideoRendererDidFailToDecodeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *n) {
            NSError *e = n.userInfo[AVSampleBufferVideoRendererDidFailToDecodeNotificationErrorKey];
            abortJob(D97Failure(@"视频层解码失败",e));
        }],
        [center addObserverForName:AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotification
                            object:job.renderer queue:nil usingBlock:^(NSNotification *n) {
            NSNumber *v = n.userInfo[AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotificationRequiresFlushKey];
            if (![v isKindOfClass:NSNumber.class] || v.boolValue) abortJob(@"渲染器要求清空，已停止");
        }],
        [center addObserverForName:AVSampleBufferDisplayLayerReadyForDisplayDidChangeNotification
                            object:_layer queue:nil usingBlock:^(__unused NSNotification *n) { [job changed]; }],
        [center addObserverForName:NSProcessInfoThermalStateDidChangeNotification
                            object:nil queue:nil usingBlock:^(__unused NSNotification *n) {
            if (!D97Cool()) abortJob(@"温控中止");
        }]
    ];
}

- (void)receive:(NSDictionary *)facts work:(D97Work)work job:(D97Ticket *)job
#if defined(CHECK27_PROCESS_CPU186)
           cost:(CPU186Window)cost186
#endif
{
    if (![self current:job]) return;
    _working = NO;
    _sending = NO;
    if (facts[@"issue"]) { [self cancel:facts[@"issue"]]; return; }
    if (work == D97Prepare) {
        NSDictionary *input = facts[@"input"], *vt = facts[@"vt"];
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
        // Existing scalar, immutable input/VT facts only. Never retain a sample or image.
        if (_token119) _prepared119 = facts;
#endif
        _input.text = D97InputLine(input);
        if (job.route == HD97RouteVT) _vt.text = D97VTLine(vt);
#if defined(CHECK27_PROCESS_CPU186)
        if (facts[@"prepared"]) CPU186Put(&_cost186, work, cost186,
            [facts[@"prepared"] boolValue] ? CPU186Prepared : CPU186NoSample);
#endif
        if (![facts[@"prepared"] boolValue]) {
            [self cancel:[input[@"status"] isEqual:@"ok"] ? @"未取得核准的回调图像" : @"首包未通过核对"];
            return;
        }
        if (_layer.isReadyForDisplay) { [self cancel:@"新层在入层前已就绪，未提交"]; return; }
        [self dispatchWork:D97Send job:job];
    } else if (work == D97Send) {
        uint64_t stamp = [facts[@"sent"] unsignedLongLongValue];
        _enqueued = stamp != 0;
        uint64_t now = job.now;
        if (!D97Submitted(&_policy,stamp) || now < stamp || now-stamp >= D97ObserveNS) {
            [self cancel:@"入层返回过晚，观察窗不足"];
            return;
        }
        _status.text = [NSString stringWithFormat:@"%@ · 请观察图案",_route];
#if defined(CHECK27_PROCESS_CPU186)
        CPU186Put(&_cost186, work, cost186, CPU186Submitted);
#endif
    } else {
        uint64_t now = job.now;
        if (!_policy.requested || _policy.returned || now < _policy.submitted ||
            now-_policy.submitted >= D97ObserveNS || job.generation != _policy.generation ||
            !_layer.isReadyForDisplay || D97LayerIssue(job.renderer) ||
            job.renderer.status != AVQueuedSampleBufferRenderingStatusRendering || ![self current:job]) {
            [self cancel:@"回读结果过期或图层变化，未采信"];
            return;
        }
        _policy.returned = true;
        _policy.copyAccepted = now;
        _readOK = [facts[@"verified"] boolValue];
#if defined(CHECK27_PROCESS_CPU186)
        if (facts[@"image"] && facts[@"verified"]) CPU186Put(&_cost186, work, cost186,
            ![facts[@"image"] boolValue] ? CPU186Empty : _readOK ? CPU186Verified : CPU186Unverified);
#endif
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
        if (_token119) _copyImage119 = [facts[@"image"] boolValue];
#endif
        _readNote = [facts[@"image"] boolValue] ?
            [@"回读有图 · " stringByAppendingString:D97Pixels(facts[@"pixels"],facts[@"pixels"][@"status"])] :
            @"回读返回空，像素缺测";
    }
}

- (void)dispatchWork:(D97Work)work job:(D97Ticket *)job {
    if (_working || !_mounted || ![self current:job]) return;
    _working = YES;
    _sending = work == D97Send;
    uint64_t generation = _policy.generation, end = _policy.submitted + D97ObserveNS;
    __weak Check27Delivery *weak = self;
    __block NSDictionary *facts = nil;
#if defined(CHECK27_PROCESS_CPU186)
    __block CPU186Window cost186 = {0};
#endif
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_async(group,_queue,^{
        @autoreleasepool {
            @try {
                if (job.now) {
#if defined(CHECK27_PROCESS_CPU186)
                    CPU186Point before186 = CPU186Now();
#endif
                    if (work == D97Prepare) facts = [job prepare];
                    else if (work == D97Send) facts = [job send];
                    else facts = [job read:generation until:end];
#if defined(CHECK27_PROCESS_CPU186)
                    cost186 = CPU186Diff(before186, CPU186Now());
#endif
                }
            } @catch (__unused NSException *e) {
                facts = @{@"issue":@"系统调用异常，已停止"};
            }
        }
    });
    dispatch_group_notify(group,dispatch_get_main_queue(),^{
        [weak receive:facts work:work job:job
#if defined(CHECK27_PROCESS_CPU186)
                 cost:cost186
#endif
        ];
    });
}

- (void)pulse:(D97Ticket *)job {
    if (![self current:job]) return;
    if (_policy.submitted) {
        AVSampleBufferVideoRenderer *r = job.renderer;
        NSString *issue = D97LayerIssue(r);
        if (issue) { [self cancel:issue]; return; }
        BOOL rendering = r.status == AVQueuedSampleBufferRenderingStatusRendering;
        BOOL ready = _layer.isReadyForDisplay;
        D97Decision action = D97Step(&_policy,job.now,rendering,ready,job.generation);
        if (action == D97Late) { [self cancel:D97Limit]; return; }
        if (action == D97Changed) { [self cancel:@"回读期间视频层状态变化"]; return; }
        if (action == D97End) {
            NSString *message = !_policy.requested ? @"未观察到稳定就绪，未回读" :
                !_policy.returned ? @"回读超时，结果未采信" :
                _readOK ? @"视频层回读像素通过" : @"观察结束，回读未核准";
            [self finish:message observe:YES];
            return;
        }
        if (action == D97Read) [self dispatchWork:D97Copy job:job];
    }
    if (job != _job) return;
    uint64_t now = job.now;
    if (!now) { [self cancel:D97Limit]; return; }
    uint64_t end = _policy.submitted ? _policy.submitted+D97ObserveNS : _policy.deadline;
    uint64_t delay = now < end ? MIN(end-now,50*NSEC_PER_MSEC) : 0;
    __weak Check27Delivery *weak = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)delay),dispatch_get_main_queue(),^{
        [weak pulse:job];
    });
}


- (void)begin:(UIButton *)button {
    uint64_t tap = HD97NowNS();
#if defined(CHECK27_DELIVERY_PAIR199)
    if (!HD199Mode()) return;
#endif
    if (activeTicket || _job || !button.enabled || (button != _direct && button != _decoded)) return;
    HD97Route route = button == _direct ? HD97RouteCompressed : HD97RouteVT;
    unsigned bit = 1u << route;
    if (usedRoutes & bit) return;
    UIWindow *window = self.view.window;
    _window = window;
    _scene = window.windowScene;
    _viewport = window.bounds;
    _area = [_host convertRect:_host.bounds toView:window];
    _origin = _scroll.contentOffset;
    _policy = (D97Policy){0};
    if (![self inPlace] || !D97Start(&_policy,tap) || !D97Cool()) {
        _status.text = @"暂不能开始，请保持窗口完整可见并等待降温";
        return;
    }
    // Preserve only the previous route's text in this view. Never reuse
    // an image, a readiness flag, or an unconfirmed visual answer.
    if (_finishedStatus) {
        _previous.text = [@"上一路记录\n" stringByAppendingString:D97Summary(
            _finishedStatus, _canAnswer ? @"目视未确认" : _answer.text,
            _input.text, _vt.text, _display.text, _elapsed.text)];
    }
    _previous.hidden = YES;
    _elapsed.text = @"等待本次结果";
#if defined(CHECK27_PROCESS_CPU186)
    _cost186 = (CPU186Run){0};
    _costLabel186.hidden = YES;
    _costLabel186.text = @"";
#endif
    usedRoutes |= bit;
    D97Ticket *job = [D97Ticket new];
    job.route = route;
    job.deadline = _policy.deadline;
    _job = activeTicket = job;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _token119 = VideoBegin119((unsigned)route);
    _prepared119 = nil;
    _copyImage119 = NO;
#endif
    _canAnswer = _readOK = _mounted = _working = _sending = _enqueued = NO;
    _readNote = nil;
    _route = route == HD97RouteCompressed ? @"A 直接送层" : @"B 先解码";
    _status.text = [NSString stringWithFormat:@"%@ · 核对首包中",_route];
    _input.text = @"等待本次核对";
    _vt.text = route == HD97RouteCompressed ? @"A 不建立应用解码会话" : @"等待首包";
    _display.text = @"未提交";
    _answer.text = @"请先观察图案";
    [self controls];
    CMTimebaseRef base = NULL;
    OSStatus rc = CMTimebaseCreateWithSourceClock(NULL,CMClockGetHostTimeClock(),&base);
    if (!rc && base) rc = CMTimebaseSetRate(base,0.);
    if (!rc && base) rc = CMTimebaseSetTime(base,kCMTimeZero);
    if (rc || !D97Paused(base) || !job.now || ![self inPlace]) {
        if (base) CFRelease(base);
        [self cancel:@"暂停时钟或窗口不满足"];
        return;
    }
    __weak Check27Delivery *weak = self;
    [CATransaction begin];
    @try {
        [CATransaction setDisableActions:YES];
        _layer = [AVSampleBufferDisplayLayer layer];
        _layer.frame = _host.bounds;
        _layer.videoGravity = AVLayerVideoGravityResizeAspect;
        _layer.controlTimebase = base;
        job.renderer = _layer.sampleBufferRenderer;
        if (job.renderer) {
            [self watch:job];
            [CATransaction setCompletionBlock:^{
                dispatch_async(dispatch_get_main_queue(),^{
                    Check27Delivery *page = weak;
                    if (!page || page->_mounted || ![page current:job]) return;
                    page->_mounted = YES;
                    [page dispatchWork:D97Prepare job:job];
                });
            }];
            [_host.layer addSublayer:_layer];
        }
    } @catch (__unused NSException *e) {
        [job seal:@"视频层创建异常"];
    } @finally {
        CFRelease(base);
        [CATransaction commit];
    }
    if (!job.renderer) { [self cancel:@"渲染器不可用"]; return; }
    [self pulse:job];
}

- (void)answer:(UIButton *)button {
    if (!_canAnswer || activeTicket || _savedIndex >= 2 || _savedIndex + 1 != savedCount ||
        !button.enabled || ![_choices containsObject:button] ||
        ![self foreground] || self.view.window != _window || _window.windowScene != _scene ||
        !D97Visible(button,_window)) return;
    _canAnswer = NO;
    _answer.text = [NSString stringWithFormat:@"%@ · 目视记录　%@",_route,button.configuration.title];
    savedRoutes[_savedIndex] = [self recordWithAnswer:_answer.text];
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    VideoAnswer119(_token119, (unsigned)[_choices indexOfObjectIdenticalTo:button] + 1);
#endif
    [self controls];
}
- (void)stopTap:(UIButton *)button {
    if (button == _stop) [self cancel:@"已手动停止"];
}
- (void)inactive {
    [self cancel:@"离开前台或窗口失焦，已停止"];
    if (_canAnswer) {
        _canAnswer = NO;
        _answer.text = @"离开窗口，目视未确认";
        [self controls];
    }
}
- (void)lost:(NSNotification *)n {
    if (n.object == _window || n.object == self.viewIfLoaded.window) [self inactive];
}
- (void)gained:(NSNotification *)n {
    if (n.object == self.viewIfLoaded.window) {
        keyPage = self;
        [self controls];
    }
}
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (self.viewIfLoaded.window.isKeyWindow) {
        keyPage = self;
        [self controls];
    }
}
- (void)scrollViewWillBeginDragging:(UIScrollView *)scroll {
    if (scroll == _scroll) [self cancel:@"滚动中止"];
}
- (void)scrollViewDidScroll:(UIScrollView *)scroll {
    if (_job && scroll == _scroll && !CGPointEqualToPoint(_origin,scroll.contentOffset))
        [self cancel:@"视口移动，已停止"];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_job && ![self inPlace]) [self cancel:@"页面尺寸或位置变化，已停止"];
}
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [self cancel:@"窗口尺寸变化，已停止"];
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self cancel:@"内存压力中止"]; [super didReceiveMemoryWarning]; }
@end

#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
UIViewController<VideoPage117> *VideoDelivery117(void) { return [Check27Delivery new]; }
BOOL VideoDeliveryBusy117(void) { return activeTicket != nil; }
#else
#if defined(CHECK27_DELIVERY_PAIR199)
#import "HD199Menu.h"
#endif
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
#if defined(CHECK27_DELIVERY_PAIR199)
    if (!HD199Mode()) self.window.rootViewController = [HD199Menu new];
    else self.window.rootViewController = [Check27Delivery new];
#else
    self.window.rootViewController = [Check27Delivery new];
#endif
    [self.window makeKeyAndVisible];
}
#if defined(CHECK27_DELIVERY_PAIR199)
- (void)stopDelivery {
    UIViewController *root = self.window.rootViewController;
    if ([root isKindOfClass:Check27Delivery.class]) [(Check27Delivery *)root inactive];
}
- (void)sceneWillResignActive:(UIScene *)scene { [self stopDelivery]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [self stopDelivery]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [self stopDelivery]; self.window = nil; }
#else
- (void)sceneWillResignActive:(UIScene *)scene { [(Check27Delivery *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(Check27Delivery *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(Check27Delivery *)self.window.rootViewController inactive]; self.window = nil; }
#endif
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate @end

int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
#endif
