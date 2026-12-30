// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "VideoHub117.h"

static UILabel *MenuLabel117(NSString *text, UIFontTextStyle style, UIColor *color) {
    UILabel *label = [UILabel new];
    label.font = [UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory = YES;
    label.numberOfLines = 0;
    label.textColor = color;
    label.text = text;
    label.accessibilityLanguage = @"zh-Hans";
    return label;
}

static UIView *MenuRule117(void) {
    UIView *rule = [UIView new];
    rule.backgroundColor = UIColor.separatorColor;
    [rule.heightAnchor constraintEqualToConstant:0.5].active = YES;
    return rule;
}

@interface TBVideoMenuButton117 : UIButton
@end

@implementation TBVideoMenuButton117
- (void)setHighlighted:(BOOL)highlighted {
    [super setHighlighted:highlighted];
    self.backgroundColor = highlighted ? UIColor.tertiarySystemFillColor : UIColor.clearColor;
}
@end

@interface TBVideoMenuController117 : UIViewController {
    UILabel *_wait119[4];
    UIButton *_entry119[4];
}
- (void)waiting119:(VideoRoute117)route;
@end

void VideoMenuWait119(UIViewController *menu, VideoRoute117 route) {
    if ([menu isKindOfClass:TBVideoMenuController117.class])
        [(TBVideoMenuController117 *)menu waiting119:route];
}

@implementation TBVideoMenuController117

- (void)openSummary { VideoChoose117(self, VideoRouteSummary119); }
- (void)openDelivery { VideoChoose117(self, VideoRouteDelivery117); }
- (void)openReader   { VideoChoose117(self, VideoRouteReader117); }
- (void)openPlay     { VideoChoose117(self, VideoRoutePlay117); }

- (void)waiting119:(VideoRoute117)route {
    if (route < VideoRouteDelivery117 || route > VideoRouteSummary119) return;
    for (NSInteger i = 0; i < 4; ++i) {
        _wait119[i].hidden = (i+1 != route);
        _entry119[i].accessibilityHint = i+1 == route ? _wait119[i].text : nil;
    }
}

- (UIButton *)entry:(NSString *)title detail:(NSString *)detail route:(VideoRoute117)route action:(SEL)action {
    TBVideoMenuButton117 *button = [TBVideoMenuButton117 new];
    [button addTarget:self action:action forControlEvents:UIControlEventPrimaryActionTriggered];
    button.isAccessibilityElement = YES;
    button.accessibilityLanguage = @"zh-Hans";
    button.accessibilityLabel = [NSString stringWithFormat:@"%@。%@", title, detail];
    button.accessibilityUserInputLabels = @[title];

    UILabel *wait = MenuLabel117(@"刚才上一项还在收尾，请稍后再点。", UIFontTextStyleCallout, UIColor.labelColor);
    wait.hidden = YES;
    _wait119[route-1] = wait;
    _entry119[route-1] = button;
    UIStackView *words = [[UIStackView alloc] initWithArrangedSubviews:@[
        MenuLabel117(title, UIFontTextStyleHeadline, UIColor.labelColor),
        MenuLabel117(detail, UIFontTextStyleSubheadline, UIColor.secondaryLabelColor), wait
    ]];
    words.axis = UILayoutConstraintAxisVertical;
    words.spacing = 5;
    UIImageView *arrow = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:@"chevron.forward"]];
    arrow.contentMode = UIViewContentModeScaleAspectFit;
    arrow.tintColor = UIColor.systemBlueColor;
    [arrow.widthAnchor constraintEqualToConstant:14].active = YES;
    UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[words, arrow]];
    row.alignment = UIStackViewAlignmentCenter;
    row.spacing = 16;
    row.userInteractionEnabled = NO;
    row.accessibilityElementsHidden = YES;
    row.translatesAutoresizingMaskIntoConstraints = NO;
    [button addSubview:row];
    [NSLayoutConstraint activateConstraints:@[
        [row.leadingAnchor constraintEqualToAnchor:button.leadingAnchor],
        [row.trailingAnchor constraintEqualToAnchor:button.trailingAnchor],
        [row.topAnchor constraintEqualToAnchor:button.topAnchor constant:18],
        [row.bottomAnchor constraintEqualToAnchor:button.bottomAnchor constant:-18],
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:56]
    ]];
    return button;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UILabel *title = MenuLabel117(@"视频自检", UIFontTextStyleLargeTitle, UIColor.labelColor);
    title.accessibilityTraits |= UIAccessibilityTraitHeader;
    UILabel *intro = MenuLabel117(@"所有样片均为内置无声视频。要保留数值，请先到下方“本次结果”开启记录。首帧两路和软件两片各限一次，无法补记。",
                                  UIFontTextStyleBody, UIColor.secondaryLabelColor);
    UIButton *delivery = [self entry:@"首帧出图检查"
        detail:@"同一段 HEVC 分两路送入视频层。对照系统接收、像素回读和你实际看到的画面。"
        route:VideoRouteDelivery117 action:@selector(openDelivery)];
    UIButton *reader = [self entry:@"系统解码核验"
        detail:@"读取 H.264 或 HEVC。1080p 核对 30 帧，4K 核对 4 帧。"
        route:VideoRouteReader117 action:@selector(openReader)];
    UIButton *play = [self entry:@"1080p 软件解码预览"
        detail:@"预览 30 帧 H.264 或 HEVC，逐帧核验后记录画面是否连贯。"
        route:VideoRoutePlay117 action:@selector(openPlay)];
    UIButton *summary = [self entry:@"本次结果"
        detail:@"默认关闭。开启后可查看本次摘要，关闭记录或进程退出时清空。"
        route:VideoRouteSummary119 action:@selector(openSummary)];
    UILabel *note = MenuLabel117(@"检查时请保持页面完整可见。详细错误请先记下，收尾完成后才能切换。",
                                 UIFontTextStyleFootnote, UIColor.secondaryLabelColor);
    UIView *lastRule = MenuRule117();
    UIStackView *column = [[UIStackView alloc] initWithArrangedSubviews:@[
        title, intro, MenuRule117(), delivery, MenuRule117(), reader, MenuRule117(), play, MenuRule117(), summary, lastRule, note
    ]];
    column.axis = UILayoutConstraintAxisVertical;
    [column setCustomSpacing:8 afterView:title];
    [column setCustomSpacing:24 afterView:intro];
    [column setCustomSpacing:16 afterView:lastRule];
    column.translatesAutoresizingMaskIntoConstraints = NO;

    UIScrollView *scroll = [UIScrollView new];
    scroll.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:scroll];
    [scroll addSubview:column];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    UILayoutGuide *frame = scroll.frameLayoutGuide;
    UILayoutGuide *content = scroll.contentLayoutGuide;
    // Center short menus. Let the content grow vertically before compressing any text.
    NSLayoutConstraint *fit = [content.heightAnchor constraintEqualToAnchor:frame.heightAnchor];
    fit.priority = UILayoutPriorityDefaultLow - 1;
    NSLayoutConstraint *width = [column.widthAnchor constraintEqualToAnchor:frame.widthAnchor constant:-40];
    width.priority = UILayoutPriorityRequired - 1;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:frame.widthAnchor],
        [content.heightAnchor constraintGreaterThanOrEqualToAnchor:frame.heightAnchor], fit,
        [column.centerXAnchor constraintEqualToAnchor:content.centerXAnchor],
        [column.widthAnchor constraintLessThanOrEqualToConstant:660], width,
        [column.centerYAnchor constraintEqualToAnchor:content.centerYAnchor],
        [column.topAnchor constraintGreaterThanOrEqualToAnchor:content.topAnchor constant:24],
        [column.bottomAnchor constraintLessThanOrEqualToAnchor:content.bottomAnchor constant:-24]
    ]];
}
@end

UIViewController *VideoMenu117(void) {
    return [TBVideoMenuController117 new];
}

// Eight fixed slots. The scene and every writer use the main thread.
// Starting a repeat supersedes the last result, even if this run is interrupted.
typedef struct {
    uint64_t order, attempts;
    unsigned answer;
    VideoResult119 value;
} VideoRow119;

static VideoRow119 rows119[8];
static uint64_t sequence119;
static BOOL recording119;

int64_t VideoNumber119(NSNumber *n) {
    return [n isKindOfClass:NSNumber.class] ? n.longLongValue : INT64_MIN;
}

uint64_t VideoBegin119(unsigned slot) {
    if (!recording119 || slot >= 8 || sequence119 == UINT64_MAX) return 0;
    uint64_t next = ++sequence119;
    rows119[slot] = (VideoRow119){.order=next, .attempts=rows119[slot].attempts+1};
    return next;
}

void VideoCommit119(uint64_t token, VideoResult119 result) {
    if (!recording119 || !token || token != sequence119 || result.end > VideoFailed119 || !result.count || result.count > 18) return;
    for (unsigned i = 0; i < 8; ++i) {
        VideoRow119 *r = &rows119[i];
        if (r->order == token && !r->value.count) r->value = result;
    }
}

void VideoAnswer119(uint64_t token, unsigned answer) {
    if (!recording119 || !token || token != sequence119 || !answer || answer > 4) return;
    for (unsigned i = 0; i < 8; ++i) {
        VideoRow119 *r = &rows119[i];
        if ((i < 2 || i >= 6) && r->order == token && r->value.count && !r->answer) r->answer = answer;
    }
}

// Fixed numeric CSV. Empty fields distinguish missing evidence from measured zeros.
static NSString *Values119(void) {
    NSMutableString *text = [NSMutableString string];
    for (unsigned i = 0; i < 8; ++i) {
        const VideoRow119 *r = &rows119[i];
        if (!r->order) continue;
        [text appendFormat:@"119,%u,%llu,%llu,%u,%u", i+1, (unsigned long long)r->order,
            (unsigned long long)r->attempts, (unsigned)r->value.end, r->answer];
        for (unsigned j = 0; j < 18; ++j) {
            [text appendString:@","];
            if (j < r->value.count && r->value.field[j] != INT64_MIN)
                [text appendFormat:@"%lld", (long long)r->value.field[j]];
        }
        [text appendString:@"\n"];
    }
    return text;
}

@interface VideoSummaryPage119 : UIViewController <VideoPage117>
@end

@implementation VideoSummaryPage119 {
    UIButton *_toggle;
    UILabel *_state;
    UITextView *_values;
}

- (void)refresh {
    _values.text = Values119();
    _values.hidden = !_values.text.length;
    _state.text = !recording119 ? @"默认关闭。开启后仅保留后续检查的数值，不补记旧结果。" :
        !_values.text.length ? @"已开启。请返回菜单，手动选择检查。" :
        @"每项只保留最近一次尝试，包括中止。长按下方数值可选择和复制。空栏表示缺测。";
    if (_values.text.length) {
        NSArray *names = @[@"A 直接送层", @"B 先解码", @"1080p H.264", @"1080p HEVC",
                           @"4K H.264", @"4K HEVC", @"软件 H.264", @"软件 HEVC"];
        NSArray *ends = @[@"中断或未采信", @"技术核验通过", @"证据不完整", @"未通过"];
        NSMutableString *lines = [_state.text mutableCopy];
        for (unsigned i = 0; i < 8; ++i) {
            const VideoRow119 *r = &rows119[i];
            if (!r->order) continue;
            [lines appendFormat:@"\n%u · %@ · %@", i+1, names[i], ends[r->value.end]];
            if (i < 2 || i >= 6) {
                NSArray *choices = i < 2 ? @[@"未记录", @"看见目标", @"色偏或裁切", @"未见目标", @"未确认"] :
                    r->value.field[1] == 1 ? @[@"未记录", @"全段连续", @"只见静图", @"未见画面", @"无法确认"] :
                                             @[@"未记录", @"全段连续", @"片段变化", @"卡顿或无图", @"无法确认"];
                [lines appendFormat:@" · 目视%@", choices[r->answer]];
            }
        }
        _state.text = lines;
    }
    [_toggle setTitle:recording119 ? @"停止记录并清空摘要" : @"开启本次数值摘要"
              forState:UIControlStateNormal];
}

- (void)toggle {
    UIWindow *w = self.viewIfLoaded.window;
    if (!_toggle.enabled || !w || !w.isKeyWindow || w.hidden || w.alpha < .99 || w.rootViewController != self || self.presentedViewController ||
        !w.windowScene || w.windowScene.activationState != UISceneActivationStateForegroundActive ||
        UIApplication.sharedApplication.applicationState != UIApplicationStateActive ||
        VideoDeliveryBusy117() || VideoReaderBusy117() || VideoPlayBusy117()) return;
    recording119 = !recording119;
    // Do not recycle tickets, unlock the original one-shot checks or erase their in-page histories.
    for (unsigned i = 0; i < 8; ++i) rows119[i] = (VideoRow119){0};
    [self refresh];
}

- (void)inactive {
    _values.text = @"";
    _values.hidden = YES;
    _toggle.enabled = NO;
    _state.text = @"内容已隐藏。请返回菜单后重新查看。";
}

- (void)lost119:(NSNotification *)note {
    if (note.object && note.object == self.viewIfLoaded.window) [self inactive];
}

- (void)viewDidLoad {
    [super viewDidLoad];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost119:) name:name object:nil];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UILabel *title = MenuLabel117(@"本次结果", UIFontTextStyleTitle1, UIColor.labelColor);
    title.accessibilityTraits |= UIAccessibilityTraitHeader;
    _state = MenuLabel117(@"", UIFontTextStyleBody, UIColor.labelColor);
    // No text editor or selection machinery before the first measured run.
    UIView *box = [UIView new];
    for (unsigned i = 0; i < 8; ++i) if (rows119[i].order) {
        _values = [UITextView new];
        _values.editable = NO;
        _values.selectable = YES;
        _values.dataDetectorTypes = UIDataDetectorTypeNone;
        _values.writingToolsBehavior = UIWritingToolsBehaviorNone;
        _values.scrollEnabled = NO;
        _values.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
        _values.adjustsFontForContentSizeCategory = YES;
        _values.accessibilityLabel = @"本次数值摘要";
        box = _values;
        break;
    }
    if (!_values) box.hidden = YES;
    _toggle = [UIButton buttonWithType:UIButtonTypeSystem];
    _toggle.titleLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    _toggle.titleLabel.adjustsFontForContentSizeCategory = YES;
    _toggle.titleLabel.numberOfLines = 0;
    [_toggle.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    [_toggle addTarget:self action:@selector(toggle) forControlEvents:UIControlEventPrimaryActionTriggered];
    UILabel *legend = MenuLabel117(@"每行前六项为版本、项目、次序、次数、技术结果和目视选择。\n"
        @"项目 1、2 用同一张 HEVC 首帧，分别走 A、B 两路。3–4 为系统 1080p，5–6 为系统 4K，7–8 为软件预览，这三组均先列 H.264 后列 HEVC。\n"
        @"技术结果 0 中断或未采信，1 通过，2 部分，3 失败。目视 0 未记录，1–4 为原页选项。"
        @"技术结果不代表目视。清空摘要不会重置检查次数或原页记录。",
        UIFontTextStyleFootnote, UIColor.secondaryLabelColor);
    UIStackView *column = [[UIStackView alloc] initWithArrangedSubviews:@[
        VideoBack117(self), title, _state, box, legend, _toggle]];
    column.axis = UILayoutConstraintAxisVertical;
    column.spacing = 16;
    column.translatesAutoresizingMaskIntoConstraints = NO;
    UIScrollView *scroll = [UIScrollView new];
    scroll.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:scroll];
    [scroll addSubview:column];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *area = scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [area.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor],
        [column.leadingAnchor constraintEqualToAnchor:area.leadingAnchor constant:20],
        [column.trailingAnchor constraintEqualToAnchor:area.trailingAnchor constant:-20],
        [column.topAnchor constraintEqualToAnchor:area.topAnchor constant:16],
        [column.bottomAnchor constraintEqualToAnchor:area.bottomAnchor constant:-16]
    ]];
    [self refresh];
}
@end

UIViewController<VideoPage117> *VideoSummary119(void) {
    return [VideoSummaryPage119 new];
}
