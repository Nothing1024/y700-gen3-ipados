// SPDX-License-Identifier: BSD-2-Clause-Patent
// One explicit choice, one read. No player and no image outside the selected fixture.
#import <UIKit/UIKit.h>
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
#import "VideoHub117.h"
#endif
#import <CoreGraphics/CoreGraphics.h>
#import "SystemHD82.h"
#include "HDMedia82.h"
#include <time.h>
#include <zlib.h>

_Static_assert(HDMedia82ClipCount == 4, "Expected four local system reader choices");
enum { StillWidth = 160, StillHeight = 90, StillBytes = StillWidth * StillHeight };
static const uint32_t firstLumaCRC[4] = {1771322052u,2786054229u,2344266497u,2463468966u};
static NSProgress *activeRead; // Main only. Spans window disconnect until the worker has returned.

static uint64_t clockNS(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }
static BOOL within(uint64_t tap, uint64_t deadline) {
    uint64_t t = clockNS();
    return t >= tap && t < deadline;
}
static BOOL cool(void) {
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    return state == NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair;
}
static NSString *clipName(const HDMedia82Clip *m) {
    return [NSString stringWithFormat:@"%@ · %u × %u · %u 帧", m->codec == 264 ? @"H.264" : @"HEVC",
            m->width, m->height, m->count];
}
static NSString *timing(NSNumber *micros) {
    return micros.unsignedLongLongValue ? [NSString stringWithFormat:@"%.2f ms",micros.doubleValue/1000.] : @"未计时";
}
static BOOL natural(id value, uint64_t bound) {
    if (![value isKindOfClass:NSNumber.class]) return NO;
    uint64_t n = [value unsignedLongLongValue];
    return n <= bound && [value isEqualToNumber:@(n)];
}

// This also checks the per-frame table in the UI's own translation unit.
// A full image count alone never grants permission to display the still.
static NSString *summarize(NSDictionary *row, unsigned index, NSString **detail, NSData **gray) {
    *detail = @"";
    *gray = nil;
    if (![row isKindOfClass:NSDictionary.class] || index >= HDMedia82ClipCount) return @"未取得有效结果";
    const HDMedia82Clip *m = &HDMedia82Clips[index];
    NSString *stage = row[@"stage"];
    if (![stage isKindOfClass:NSString.class]) return @"没有结束阶段";
    if ([stage isEqualToString:@"invalid_call"]) return @"调用条件不符";
    if ([stage isEqualToString:@"thermal"]) return @"温控中止，结果已丢弃";
    if ([stage isEqualToString:@"cancelled"]) return @"检查中止，结果已丢弃";
    if ([stage isEqualToString:@"deadline"] || [stage isEqualToString:@"tracks_timeout"])
        return @"读取超时，结果已丢弃";
    for (NSString *key in @[@"slot", @"codec", @"width", @"height", @"frames", @"empty_markers",
                            @"mp4_verified_bytes", @"nv12_bytes", @"pts_match", @"pts_absent", @"dts_match", @"dts_absent",
                            @"duration_match", @"duration_invalid", @"crc_match", @"all"])
        if (!natural(row[key], UINT32_MAX)) return @"核验字段缺失或异常";
    for (NSString *key in @[@"single_video_no_audio", @"completed", @"strict_timing"])
        if (!natural(row[key], 1)) return @"读取状态缺失或异常";
    for (NSString *key in @[@"setup_us", @"start_us", @"first_image_us", @"copy_us", @"verify_us", @"reader_to_eof_us"])
        if (!natural(row[key], 6000000)) return @"时间字段缺失或异常";
    if ([row[@"slot"] unsignedIntValue] != index || [row[@"codec"] unsignedIntValue] != m->codec ||
        [row[@"width"] unsignedIntValue] != m->width || [row[@"height"] unsignedIntValue] != m->height ||
        ![row[@"error"] isKindOfClass:NSNumber.class]) return @"返回的片段或错误字段不符";
    unsigned frames = [row[@"frames"] unsignedIntValue], bytes = [row[@"nv12_bytes"] unsignedIntValue];
    unsigned pts = [row[@"pts_match"] unsignedIntValue], dts = [row[@"dts_match"] unsignedIntValue];
    unsigned noPTS = [row[@"pts_absent"] unsignedIntValue];
    unsigned noDTS = [row[@"dts_absent"] unsignedIntValue], duration = [row[@"duration_match"] unsignedIntValue];
    unsigned noDuration = [row[@"duration_invalid"] unsignedIntValue], all = [row[@"all"] unsignedIntValue];
    unsigned verified = [row[@"mp4_verified_bytes"] unsignedIntValue], markers = [row[@"empty_markers"] unsignedIntValue];
    BOOL tracks = [row[@"single_video_no_audio"] boolValue], eof = [row[@"completed"] boolValue];
    BOOL strict = [row[@"strict_timing"] boolValue];
    long long error = [row[@"error"] longLongValue];
    NSArray *crc = row[@"crc"];
    if (![row[@"error"] isEqualToNumber:@(error)] || frames > m->count || bytes != frames*m->nv12Bytes || markers > m->count+8 ||
        (verified && verified != m->bytes) || (tracks && !verified) || ((frames || eof) && !tracks) ||
        pts > frames || noPTS > frames-pts || dts > frames || noDTS > frames-dts ||
        duration > frames || noDuration > frames-duration ||
        ![crc isKindOfClass:NSArray.class] || crc.count != frames) return @"读取计数不一致";
    unsigned matched = 0, firstBad = 0;
    for (unsigned i = 0; i < frames; ++i) {
        if (!natural(crc[i], UINT32_MAX)) return @"逐帧校验值异常";
        if ([crc[i] unsignedIntValue] == m->crc[i]) ++matched;
        else if (!firstBad) firstBad = i+1;
    }
    if (matched != [row[@"crc_match"] unsignedIntValue]) return @"逐帧计数不一致";
    NSString *checksum = !frames ? @"未取得" : frames < m->count ?
        [NSString stringWithFormat:@"前 %u 帧 %08X",frames,all] :
        [NSString stringWithFormat:@"%08X · 参考 %08X",all,m->all];
    NSString *bad = firstBad ? [NSString stringWithFormat:@"\n首个差异在第 %u 帧 · %08X / 参考 %08X",firstBad,
        [crc[firstBad-1] unsignedIntValue],m->crc[firstBad-1]] : @"";
    NSString *timeText = !frames ? @"未取得可读图像，时间戳和逐帧 CRC 都缺测。" :
        [NSString stringWithFormat:@"以 %u 张可读图像为分母\nPTS 匹配 %u · 缺测 %u · 不符 %u\n"
         "DTS 匹配 %u · 缺测 %u · 不符 %u\n时长匹配 %u · 缺测 %u · 不符 %u\n严格时间%@",
         frames,pts,noPTS,frames-pts-noPTS,dts,noDTS,frames-dts-noDTS,duration,noDuration,frames-duration-noDuration,
         strict && pts == m->count && dts == m->count && duration == m->count ? @"齐全" : @"未齐或不符"];
    *detail = [NSString stringWithFormat:
        @"文件核对 %u / %u 字节\n单视频且无音轨、格式符合  %@\n读到结尾  %@ · 空标记 %u\n"
         "可读 NV12 图像 %u / %u 帧 · %u 字节\n逐帧 CRC32 匹配 %u / %u%@\n累计 CRC32 %@\n\n"
         "%@\n\n准备 %@ · 启动 %@\n从启动到首张 %@ · 到读取终点 %@\n取样累计 %@ · 检查累计 %@\n"
         "时间范围有重叠，不能相加。%@",
        verified, m->bytes, tracks ? @"是" : @"未确认", eof ? @"是" : @"未确认", markers,
        frames,m->count,bytes,matched,frames,bad,checksum,timeText,
        timing(row[@"setup_us"]),timing(row[@"start_us"]),timing(row[@"first_image_us"]),
        timing(row[@"reader_to_eof_us"]),timing(row[@"copy_us"]),timing(row[@"verify_us"]),
        error ? [NSString stringWithFormat:@"\n错误码 %lld",error] : @""];
    BOOL ok = [stage isEqualToString:@"ok"], partial = [stage isEqualToString:@"decoded_pts"];
    if (!ok && !partial) {
        NSDictionary *why = @{
            @"manifest":@"样片定义", @"local_file":@"本地文件", @"sha256":@"文件摘要", @"asset":@"创建资源",
            @"reference_policy":@"外部引用限制", @"load_tracks":@"加载轨道", @"track_count":@"轨道数量",
            @"format":@"视频格式", @"init":@"创建读取器", @"output":@"配置输出", @"start":@"启动读取",
            @"sample":@"样本", @"marker":@"空标记", @"nv12":@"NV12 图像或布局", @"read":@"取样结束",
            @"count":@"帧数", @"pts":@"PTS", @"dts":@"DTS", @"duration":@"时长", @"crc":@"像素校验",
            @"call_limit":@"调用次数上限", @"exception":@"系统调用异常", @"incomplete":@"未完成",
            @"thumbnail":@"首图分配或校验"
        };
        return [NSString stringWithFormat:@"未通过 · %@",why[stage] ?: @"未知结束阶段"];
    }
    unsigned start = [row[@"start_us"] unsignedIntValue], first = [row[@"first_image_us"] unsignedIntValue];
    unsigned end = [row[@"reader_to_eof_us"] unsignedIntValue];
    if (error || verified != m->bytes || !tracks || !eof || frames != m->count || matched != frames ||
        all != m->all || pts != frames || dts + noDTS != frames || duration + noDuration != frames ||
        first < start || first > end || [row[@"setup_us"] unsignedIntValue] + end > 6000000 ||
        start + [row[@"copy_us"] unsignedIntValue] + [row[@"verify_us"] unsignedIntValue] > end ||
        strict != ok || partial != (noDTS || noDuration)) return @"结束标记与证据不符，未采信";
    NSData *data = row[@"luma160"];
    if (![data isKindOfClass:NSData.class] || data.length != StillBytes)
        return @"整段图像与 PTS 符合，首图缺测";
    if (crc32(0,data.bytes,StillBytes) != firstLumaCRC[index])
        return @"首图校验不符，不展示";
    *gray = [data copy];
    return ok ? @"逐帧像素与完整时间核验通过" : @"逐帧像素与 PTS 符合，DTS 或时长缺测";
}

static UIImage *picture(NSData *gray) {
    if (gray.length != StillBytes) return nil;
    CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)gray);
    CGColorSpaceRef space = CGColorSpaceCreateDeviceGray();
    CGImageRef image = provider && space ? CGImageCreate(StillWidth,StillHeight,8,8,StillWidth,space,
        (CGBitmapInfo)kCGImageAlphaNone,provider,NULL,false,kCGRenderingIntentDefault) : NULL;
    UIImage *result = image ? [UIImage imageWithCGImage:image] : nil;
    if (image) CGImageRelease(image);
    if (space) CGColorSpaceRelease(space);
    if (provider) CGDataProviderRelease(provider);
    return result;
}

static UILabel *label(NSString *text, UIFontTextStyle style) {
    UILabel *v = [UILabel new];
    v.text = text;
    v.font = [UIFont preferredFontForTextStyle:style];
    v.adjustsFontForContentSizeCategory = YES;
    v.numberOfLines = 0;
    return v;
}

@interface SystemHDController : UIViewController
// Keep just the last token after completion. A queued thermal cancellation
// must still clear that result, and must never clear a later selection.
@property(atomic,strong) NSProgress *job;
- (void)inactive;
@end
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
@interface SystemHDController () <VideoPage117>
@end
#endif

@implementation SystemHDController {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    UIButton *_back117;
#endif
    UISegmentedControl *_resolution, *_codec;
    UIButton *_button;
    UIScrollView *_scroll;
    UILabel *_status, *_details, *_caption;
    UIImageView *_still;
    dispatch_queue_t _worker;
    BOOL _busy;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    CGRect _bounds;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _worker = dispatch_queue_create("check27.system.hd", DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _resolution = [[UISegmentedControl alloc] initWithItems:@[@"1080p · 30 帧", @"2160p · 4 帧"]];
    _codec = [[UISegmentedControl alloc] initWithItems:@[@"H.264", @"HEVC"]];
    for (UISegmentedControl *v in @[_resolution,_codec]) {
        v.selectedSegmentIndex = 0;
        [v addTarget:self action:@selector(selected) forControlEvents:UIControlEventValueChanged];
        [v.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    }
    _button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    [_button.heightAnchor constraintGreaterThanOrEqualToConstant:48].active = YES;
    UIStackView *controls = [[UIStackView alloc] initWithArrangedSubviews:@[_resolution,_codec,_button]];
    controls.axis = UILayoutConstraintAxisVertical;
    controls.spacing = 8;
    controls.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:controls];

    _status = label(@"",UIFontTextStyleHeadline);
    _caption = label(@"",UIFontTextStyleFootnote);
    _details = label(@"",UIFontTextStyleBody);
    _still = [UIImageView new];
    _still.contentMode = UIViewContentModeScaleAspectFit;
    _still.backgroundColor = UIColor.secondarySystemBackgroundColor;
    _still.isAccessibilityElement = YES;
    _still.accessibilityLabel = @"首张亮度缩略图";
    NSLayoutConstraint *height = [_still.heightAnchor constraintEqualToConstant:135];
    height.priority = UILayoutPriorityDefaultHigh;
    height.active = YES;
    UILabel *scope = label(@"只读一段内置无声 MP4，含准备最多 6 秒。只在整段图像、PTS 和读取状态符合后显示灰度首图。"
                           @"此处不播放视频，也无法判断是否硬件加速或屏幕实际呈现。",UIFontTextStyleFootnote);
    scope.textColor = _caption.textColor = UIColor.secondaryLabelColor;
    _scroll = [UIScrollView new];
    _scroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:_scroll];
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label(@"系统解码核验",UIFontTextStyleTitle2),_status,_still,_caption,_details,scope]];
    body.axis = UILayoutConstraintAxisVertical;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117 = VideoBack117(self);
    [body addArrangedSubview:_back117];
#endif
    body.spacing = 10;
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [_scroll addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _scroll.contentLayoutGuide;
    NSLayoutConstraint *wide = [controls.widthAnchor constraintEqualToAnchor:safe.widthAnchor constant:-36];
    wide.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [controls.topAnchor constraintEqualToAnchor:safe.topAnchor constant:12],
        [controls.centerXAnchor constraintEqualToAnchor:safe.centerXAnchor],
        [controls.widthAnchor constraintLessThanOrEqualToConstant:600],
        [controls.widthAnchor constraintLessThanOrEqualToAnchor:safe.widthAnchor constant:-36],wide,
        [_scroll.topAnchor constraintEqualToAnchor:controls.bottomAnchor constant:12],
        [_scroll.leadingAnchor constraintEqualToAnchor:controls.leadingAnchor],
        [_scroll.trailingAnchor constraintEqualToAnchor:controls.trailingAnchor],
        [_scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [content.widthAnchor constraintEqualToAnchor:_scroll.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:4],
        [body.leadingAnchor constraintEqualToAnchor:content.leadingAnchor],
        [body.trailingAnchor constraintEqualToAnchor:content.trailingAnchor],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-16]
    ]];
    [self selected];
    [self controls];
    (void)cool();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:name object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (unsigned)slot {
    NSUInteger size = _resolution.selectedSegmentIndex, codec = _codec.selectedSegmentIndex;
    return size < 2 && codec < 2 ? (unsigned)(size*2+codec) : HDMedia82ClipCount;
}
- (BOOL)visible {
    UIWindow *w = _window;
    return w && _scene && _scene == w.windowScene && _scene.activationState == UISceneActivationStateForegroundActive &&
        self.viewIfLoaded.window == w && w.isKeyWindow && !w.hidden && w.alpha > .99 &&
        w.rootViewController == self && !self.presentedViewController && !self.viewIfLoaded.hidden &&
        CGRectEqualToRect(self.view.bounds,_bounds) && !_button.hidden && _button.window == w &&
        !CGRectIsEmpty(_button.bounds) && CGRectContainsRect(self.view.safeAreaLayoutGuide.layoutFrame,
            [_button convertRect:_button.bounds toView:self.view]);
}
- (void)controls {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    _back117.enabled = !VideoReaderBusy117();
#endif
    BOOL draining = _busy && self.job.cancelled;
    _resolution.enabled = _codec.enabled = !_busy;
    _button.enabled = !draining;
    [_button setTitle:!_busy ? @"开始检查" : draining ? @"正在收尾" : @"停止检查" forState:UIControlStateNormal];
}
- (void)clear {
    _still.image = nil;
    _still.hidden = YES;
    _still.accessibilityValue = @"暂无图像";
    _caption.text = @"";
    _details.text = @"";
    [_scroll setContentOffset:CGPointZero animated:NO];
}
- (void)selected {
    if (_busy) { [self stop:@"选择变化，检查已停止"]; return; }
    self.job = nil;
    [self clear];
    unsigned slot = [self slot];
    _status.text = slot < HDMedia82ClipCount ? clipName(&HDMedia82Clips[slot]) : @"请选择一个样片";
}
- (void)stop:(NSString *)reason {
    if (_busy) [self.job cancel];
    [self clear];
    _status.text = reason;
    [self controls];
}
- (BOOL)accept:(NSProgress *)job slot:(unsigned)index tap:(uint64_t)tap until:(uint64_t)deadline {
    if (!_busy || self.job != job || job.cancelled) return NO;
    if (index != [self slot] || ![self visible] || !cool() || !within(tap,deadline)) {
        [self stop:@"超时、过热或窗口变化，结果已丢弃"];
        return NO;
    }
    return YES;
}

- (void)toggle {
    if (_busy) { [self stop:@"已手动停止"]; return; }
    uint64_t tap = clockNS();
    if (activeRead) { [self stop:@"上次检查仍在收尾，请稍后重试"]; return; }
    uint64_t deadline = tap + 6ull*NSEC_PER_SEC;
    unsigned slot = [self slot];
    _window = self.viewIfLoaded.window;
    _scene = _window.windowScene;
    _bounds = self.view.bounds;
    if (!tap || deadline <= tap || slot >= HDMedia82ClipCount || ![self visible] || !cool()) {
        [self stop:@"请在窗口完整可见、温度正常时手动检查"];
        return;
    }
    NSProgress *job = [NSProgress discreteProgressWithTotalUnitCount:1];
    if (!job) { [self stop:@"无法准备检查"]; return; }
    activeRead = self.job = job;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    uint64_t token119 = VideoBegin119(2 + slot);
    __block VideoResult119 out119 = {0};
#endif
    _busy = YES;
    [self clear];
    [self controls];
    _status.text = [clipName(&HDMedia82Clips[slot]) stringByAppendingString:@"\n核验中 · 全程静音"];
    uint64_t now = clockNS();
    if (now < tap || now >= deadline) {
        [self stop:@"启动超时或计时异常"];
        activeRead = nil;
        _busy = NO;
        [self controls];
        return;
    }
    __weak SystemHDController *owner = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(deadline-now)),dispatch_get_main_queue(),^{
        SystemHDController *page = owner;
        if (page && page->_busy && page.job == job && !job.cancelled) [page stop:@"超过 6 秒，结果已丢弃"];
    });
    __block NSString *status = nil;
    __block NSString *text = nil;
    __block NSData *gray = nil;
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_async(group,_worker,^{
        @autoreleasepool {
            BOOL (^eligible)(void) = ^BOOL{ return !job.cancelled && cool() && within(tap,deadline); };
            if (!eligible()) return;
            NSDictionary *row = HDRead82Until(slot,deadline,eligible);
            if (!eligible()) return;
            NSString *detail = nil;
            NSData *pixels = nil;
            status = summarize(row,slot,&detail,&pixels);
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
            // Only after the existing second check of counts, per-frame CRC and timing.
            if (token119 && detail.length) {
                VideoEnd119 end = !pixels ? VideoFailed119 :
                    [row[@"stage"] isEqual:@"ok"] ? VideoChecked119 : VideoPartial119;
                out119 = (VideoResult119){end, 18, {
                    VideoNumber119(row[@"error"]), VideoNumber119(row[@"completed"]),
                    VideoNumber119(row[@"frames"]), VideoNumber119(row[@"empty_markers"]),
                    VideoNumber119(row[@"crc_match"]), [row[@"frames"] unsignedIntValue] ? VideoNumber119(row[@"all"]) : INT64_MIN,
                    VideoNumber119(row[@"pts_match"]), VideoNumber119(row[@"pts_absent"]),
                    VideoNumber119(row[@"dts_match"]), VideoNumber119(row[@"dts_absent"]),
                    VideoNumber119(row[@"duration_match"]), VideoNumber119(row[@"duration_invalid"]),
                    [row[@"setup_us"] longLongValue] ?: INT64_MIN, [row[@"first_image_us"] longLongValue] ?: INT64_MIN,
                    [row[@"reader_to_eof_us"] longLongValue] ?: INT64_MIN, VideoNumber119(row[@"mp4_verified_bytes"]),
                    VideoNumber119(row[@"single_video_no_audio"]), INT64_MIN
                }};
            }
#endif
            if (eligible()) { text = [detail copy]; gray = [pixels copy]; }
            else {
                status = nil;
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
                // A later recovery on the main thread cannot validate a discarded read.
                out119 = (VideoResult119){0};
#endif
            }
        }
    });
    // A cancellation clears the screen immediately but never opens another
    // reader before the old worker and its autorelease pool have exited.
    dispatch_group_notify(group,dispatch_get_main_queue(),^{
        if (activeRead != job) return;
        activeRead = nil;
        SystemHDController *page = owner;
        if (!page || !page->_busy || page.job != job) return;
        if ([page accept:job slot:slot tap:tap until:deadline]) {
            UIImage *still = gray ? picture(gray) : nil;
            if ([page accept:job slot:slot tap:tap until:deadline]) {
                page->_status.text = status ?: @"已中止，未采信结果";
                page->_details.text = text ?: @"";
                page->_still.image = still;
                page->_still.hidden = !still;
                page->_still.accessibilityValue = still ? @"所选短片的真实首帧亮度" : @"暂无图像";
                page->_caption.text = still ? @"首帧亮度 · 160 × 90 · 灰度" :
                    gray ? @"缩略图创建失败，已留空" : @"本次没有可展示的首图";
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
                if ([page accept:job slot:slot tap:tap until:deadline] && token119 && status.length && text.length && out119.count) {
                    if (gray) out119.field[17] = still != nil;
                    VideoCommit119(token119, out119);
                }
#else
                [page accept:job slot:slot tap:tap until:deadline];
#endif
            }
        }
        page->_busy = NO;
        [page controls];
    });
}

- (void)inactive {
#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
    [self stop:@"离开前台，已清除本页图像与详情"];
#else
    [self stop:@"离开前台，已清除图像和结果"];
#endif
}
- (void)lost:(NSNotification *)note {
    if (note.object == _window || note.object == self.viewIfLoaded.window) [self inactive];
}
- (void)thermal:(NSNotification *)note {
    if (cool()) return;
    NSProgress *job = self.job;
    [job cancel];
    if (NSThread.isMainThread) [self stop:@"温控中止，已清除结果"];
    else dispatch_async(dispatch_get_main_queue(), ^{
        if (self.job == job) [self stop:@"温控中止，已清除结果"];
    });
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_busy && !self.job.cancelled && ![self visible]) [self stop:@"窗口已变化，检查中止"];
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self stop:@"内存压力中止"]; [super didReceiveMemoryWarning]; }
@end

#if defined(CHECK27_VIDEO_HUB) && CHECK27_VIDEO_HUB
UIViewController<VideoPage117> *VideoReader117(void) { return [SystemHDController new]; }
BOOL VideoReaderBusy117(void) { return activeRead != nil; }
#else
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [SystemHDController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(SystemHDController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(SystemHDController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(SystemHDController *)self.window.rootViewController inactive]; self.window = nil; }
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate @end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
#endif
