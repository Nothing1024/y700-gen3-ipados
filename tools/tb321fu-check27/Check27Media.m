// SPDX-License-Identifier: BSD-2-Clause-Patent
// One root for the lifetime of this process. All state is confined to UIKit's main thread.
#import <UIKit/UIKit.h>

#if CHECK27_MEDIA != 1
#error "Check27Media requires the combined media target"
#endif

extern UIViewController *Check27MediaLayer(void);
extern UIViewController *Check27MediaHD(void);
extern UIViewController *Check27MediaImages(void);

@protocol Check27MediaPage <NSObject>
- (void)inactive;
@end

static __weak UIWindow *mediaWindow;
static BOOL mediaChosen;
static BOOL mediaOpening;

static void mediaInactive(UIViewController *root) {
    if ([root respondsToSelector:@selector(inactive)]) [(id<Check27MediaPage>)root inactive];
}

static UILabel *mediaLabel(NSString *text, UIFontTextStyle style) {
    UILabel *label = [UILabel new];
    label.font = [UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory = YES;
    label.numberOfLines = 0;
    label.text = text;
    return label;
}

@interface MediaMenu : UIViewController
@property(nonatomic,weak) UIWindowScene *owner;
@property(nonatomic) BOOL active;
@end

@implementation MediaMenu {
    NSArray<UIButton *> *_choices;
    UIScrollView *_page;
    UILabel *_notice;
}

- (UIButton *)button:(NSString *)title {
    UIButtonConfiguration *config = UIButtonConfiguration.filledButtonConfiguration;
    config.title = title;
    config.titleLineBreakMode = NSLineBreakByWordWrapping;
    UIButton *button = [UIButton buttonWithConfiguration:config primaryAction:nil];
    button.titleLabel.numberOfLines = 0;
    button.titleLabel.adjustsFontForContentSizeCategory = YES;
    button.accessibilityHint = @"进入检查页，仍需手动开始。切换项目需完全退出后重开。";
    [button.heightAnchor constraintGreaterThanOrEqualToConstant:48].active = YES;
    [button addTarget:self action:@selector(choose:) forControlEvents:UIControlEventTouchUpInside];
    return button;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _page = [UIScrollView new];
    _page.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:_page];
    UILabel *heading = mediaLabel(@"媒体检查", UIFontTextStyleTitle1);
    heading.accessibilityTraits |= UIAccessibilityTraitHeader;
    _notice = mediaLabel(mediaChosen ? @"本次已选过项目。请完全退出应用，重开后再选。" :
                         @"仅用内置素材，全程静音。进入后再手动开始。换项目请完全退出应用后重开。",
                         UIFontTextStyleBody);
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[heading, _notice]];
    body.axis = UILayoutConstraintAxisVertical;
    body.spacing = 14;
    if (!mediaChosen) {
        _choices = @[[self button:@"系统播放器 · 暂停取图"],
                     [self button:@"1080p 软件解码"],
                     [self button:@"静态图片"]];
        NSArray *hints = @[
            @"按提示核对圆环和菱形的位置。播放器就绪或像素通过，都需另行目视确认。",
            @"每段核对 30 帧，全部通过后显示首帧缩略图。此项不测硬解或连续播放。",
            @"核对 WebP 与 HEIC。请看实测缓冲，参考图和放大差异仅供比较。"];
        for (NSUInteger i = 0; i < _choices.count; ++i) {
            [body addArrangedSubview:_choices[i]];
            UILabel *hint = mediaLabel(hints[i], UIFontTextStyleBody);
            hint.textColor = UIColor.secondaryLabelColor;
            [body addArrangedSubview:hint];
            [body setCustomSpacing:24 afterView:hint];
        }
    }
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [_page addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _page.contentLayoutGuide;
    NSLayoutConstraint *fill = [body.widthAnchor constraintEqualToAnchor:content.widthAnchor constant:-40];
    fill.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:24],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [body.centerXAnchor constraintEqualToAnchor:content.centerXAnchor],
        [body.widthAnchor constraintLessThanOrEqualToConstant:680],
        [body.widthAnchor constraintLessThanOrEqualToAnchor:content.widthAnchor constant:-40], fill
    ]];
}

- (BOOL)visibleIn:(UIWindow *)w {
    return w && w == mediaWindow && self.active && self.owner && self.owner == w.windowScene &&
        self.owner.activationState == UISceneActivationStateForegroundActive && w.isKeyWindow &&
        !w.hidden && w.alpha > .99 && w.rootViewController == self && !self.presentedViewController &&
        self.viewIfLoaded.window == w && !self.viewIfLoaded.hidden && _page.window == w &&
        !_page.hidden && !_page.dragging && !_page.decelerating;
}

- (BOOL)cool {
    if (NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious) return YES;
    _notice.text = @"系统热压力较高，已暂停选择。请待设备降温后重新点选。";
    [_page scrollRectToVisible:[_notice convertRect:_notice.bounds toView:_page] animated:NO];
    return NO;
}

- (void)choose:(UIButton *)sender {
    if (!NSThread.isMainThread || mediaChosen || mediaOpening || !sender || !_choices) return;
    UIWindow *w = mediaWindow;
    NSUInteger i = [_choices indexOfObjectIdenticalTo:sender];
    if (i >= 3 || ![self visibleIn:w] || sender.window != w || !sender.enabled || sender.hidden ||
        ![self cool]) return;
    mediaOpening = YES;
    UIViewController *page = i == 0 ? Check27MediaLayer() : i == 1 ? Check27MediaHD() : Check27MediaImages();
    if ([self visibleIn:w] && [self cool]) {
        if ([page respondsToSelector:@selector(inactive)]) {
            mediaChosen = YES;
            w.rootViewController = page;
        } else {
            _notice.text = @"检查页不可用，尚未开始。";
        }
    }
    mediaOpening = NO;
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,weak) UIScene *owner;
@end

@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (self.window || mediaWindow || ![scene isKindOfClass:UIWindowScene.class]) return;
    self.owner = scene;
    UIWindowScene *ws = (UIWindowScene *)scene;
    self.window = [[UIWindow alloc] initWithWindowScene:ws];
    mediaWindow = self.window;
    MediaMenu *menu = [MediaMenu new];
    menu.owner = ws;
    self.window.rootViewController = menu;
    [self.window makeKeyAndVisible];
}

- (void)sceneDidBecomeActive:(UIScene *)scene {
    if (!scene || scene != self.owner) return;
    UIViewController *root = self.window.rootViewController;
    if ([root isKindOfClass:MediaMenu.class]) ((MediaMenu *)root).active = YES;
}

- (void)sceneWillResignActive:(UIScene *)scene {
    if (!scene || scene != self.owner) return;
    UIViewController *root = self.window.rootViewController;
    if ([root isKindOfClass:MediaMenu.class]) ((MediaMenu *)root).active = NO;
    else mediaInactive(root);
}

- (void)sceneDidEnterBackground:(UIScene *)scene { [self sceneWillResignActive:scene]; }
- (void)sceneDidDisconnect:(UIScene *)scene {
    if (!scene || scene != self.owner) return;
    [self sceneWillResignActive:scene];
    if (mediaWindow == self.window) mediaWindow = nil;
    self.window = nil;
    self.owner = nil;
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end

int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([AppDelegate class])); }
}
