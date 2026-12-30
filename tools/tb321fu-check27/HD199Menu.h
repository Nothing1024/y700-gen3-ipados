// SPDX-License-Identifier: BSD-2-Clause-Patent
// Imported only by the standalone Pair199 app after the delivery controller.
#pragma once
#if !defined(CHECK27_DELIVERY_PAIR199)
#error "The manual selection screen belongs to Pair199"
#endif

@interface HD199Menu : UIViewController
@end

@implementation HD199Menu {
    NSArray<UIButton *> *_options;
    UILabel *_notice;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UILabel *title = D97Label(@"首帧对照", UIFontTextStyleLargeTitle);
    title.accessibilityTraits = UIAccessibilityTraitHeader;
    UILabel *intro = D97Label(@"固定 720p HEVC Main 无声样片。选择本次 B 路的解码方式。"
        @"选定后还需手动开始，A 路始终直接提交压缩帧。", UIFontTextStyleBody);
    UILabel *order = D97Label(@"相邻两项只改一个设置。3 在 1 上增加等待，7 再允许异步，"
        @"15 再请求共享表面。请求不代表已取得图像。", UIFontTextStyleSubheadline);
    _notice = D97Label(@"每次启动只能选一次。请先测 B 并记下结果，再按需测 A。"
        @"换档前完全退出应用，切到后台不会重选。退出后不保存记录。", UIFontTextStyleFootnote);
    _notice.textColor = UIColor.secondaryLabelColor;
    UIStackView *column = [[UIStackView alloc] initWithArrangedSubviews:@[title, intro, order]];
    column.axis = UILayoutConstraintAxisVertical;
    column.spacing = 16;
    NSMutableArray<UIButton *> *options = [NSMutableArray array];
    for (NSNumber *value in [self orderedProfiles]) {
        UIButtonConfiguration *cfg = [UIButtonConfiguration tintedButtonConfiguration];
        cfg.title = HD199Label(value.unsignedIntValue);
        cfg.cornerStyle = UIButtonConfigurationCornerStyleMedium;
        cfg.titleLineBreakMode = NSLineBreakByWordWrapping;
        UIButton *button = [UIButton buttonWithConfiguration:cfg primaryAction:nil];
        button.tag = value.integerValue;
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:50].active = YES;
        [button addTarget:self action:@selector(choose:) forControlEvents:UIControlEventTouchUpInside];
        [options addObject:button];
        [column addArrangedSubview:button];
    }
    _options = [options copy];
    [column addArrangedSubview:_notice];
    UIScrollView *scroll = [UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    column.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:scroll];
    [scroll addSubview:column];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [column.topAnchor constraintEqualToAnchor:content.topAnchor constant:24],
        [column.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:20],
        [column.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-20],
        [column.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor constant:-40],
        [column.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-24]]];
}
- (void)choose:(UIButton *)sender {
    UIWindow *window = self.viewIfLoaded.window;
    if (!window || !window.isKeyWindow || window.rootViewController != self || !window.windowScene ||
        window.windowScene.activationState != UISceneActivationStateForegroundActive ||
        self.presentedViewController || !sender.enabled ||
        sender.window != window || !D97Visible(sender, window) || sender.tag < 1 || sender.tag > 15) return;
    NSArray<NSNumber *> *profiles = [self orderedProfiles];
    NSUInteger index = [_options indexOfObjectIdenticalTo:sender];
    if (index >= profiles.count || profiles[index].integerValue != sender.tag) return;
    if (!D97Cool()) {
        _notice.text = @"请在设备降温后再选择。";
        return;
    }
    if (!HD199Choose(profiles[index].unsignedIntValue)) {
        _notice.text = @"本进程已有选择或选项无效。请完全退出后重新打开。";
        return;
    }
    for (UIButton *button in _options) button.enabled = NO;
    window.rootViewController = [Check27Delivery new];
}
- (NSArray<NSNumber *> *)orderedProfiles {
    return @[@1, @3, @7, @15];
}
@end
