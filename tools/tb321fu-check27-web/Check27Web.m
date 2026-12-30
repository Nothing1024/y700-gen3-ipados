// SPDX-License-Identifier: BSD-2-Clause-Patent
// Independent manual iPadOS 27 target. No bridge, browser or playback controls.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <QuartzCore/QuartzCore.h>
#import "WebClip113.h"
#include <math.h>

static const double Lifetime113 = 30.;
static BOOL cool113(void) {
    NSProcessInfoThermalState state = NSProcessInfo.processInfo.thermalState;
    return state == NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair;
}

// Only the thermal notification can arrive off the main thread.
@interface Page113 : NSObject
@property(atomic) BOOL hot;
@property(nonatomic) double start;
@property(nonatomic) BOOL hevc;
@end
@implementation Page113
@end

@interface WebController113 : UIViewController <WKUIDelegate, WKNavigationDelegate>
@property(atomic,strong) Page113 *page;
- (void)inactive;
@end

@implementation WebController113 {
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    UIButton *_avc, *_hevc, *_stop;
    UILabel *_status;
    UIView *_canvas;
    UIScrollView *_intro;
    WKWebView *_web;
    WKNavigation *_navigation;
    NSTimer *_timer;
    BOOL _actionSeen, _responseSeen, _loaded;
}

static UIButton *button113(NSString *title, id target, SEL action) {
    UIButton *button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration
                                          primaryAction:nil];
    [button setTitle:title forState:UIControlStateNormal];
    button.titleLabel.adjustsFontSizeToFitWidth = YES;
    button.titleLabel.minimumScaleFactor = .7;
    [button addTarget:target action:action forControlEvents:UIControlEventTouchUpInside];
    return button;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _avc = button113(@"H.264", self, @selector(open:));
    _hevc = button113(@"HEVC", self, @selector(open:));
    _stop = button113(@"停止清空", self, @selector(reset));
    _stop.enabled = NO;
    UIStackView *bar = [[UIStackView alloc] initWithArrangedSubviews:@[_avc, _hevc, _stop]];
    bar.distribution = UIStackViewDistributionFillEqually;
    bar.spacing = 8;
    _status = [UILabel new];
    _status.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    _status.adjustsFontForContentSizeCategory = YES;
    _status.numberOfLines = 2;
    _status.text = @"网页视频核验 · 选择一段内置静音样片";
    _canvas = [UIView new];
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[bar, _status, _canvas]];
    body.axis = UILayoutConstraintAxisVertical;
    body.spacing = 8;
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:body];
    _intro = [UIScrollView new];
    _intro.translatesAutoresizingMaskIntoConstraints = NO;
    [_canvas addSubview:_intro];
    UILabel *help = [UILabel new];
    help.translatesAutoresizingMaskIntoConstraints = NO;
    help.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    help.adjustsFontForContentSizeCategory = YES;
    help.numberOfLines = 0;
    help.text = @"1080p · 一秒 · 无音轨\n\n"
                 "选好编码后，在网页内点「播放一次」。请目视确认画面是否出现、是否连续变化。\n\n"
                 "数据只在本页显示。打开 30 秒后、离开前台或点「停止清空」会关闭页面。可重新手动选择。\n\n"
                 "网页计数不能证明屏幕已经显示、硬件解码或 Safari 的播放效果。";
    [_intro addSubview:help];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _intro.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [body.topAnchor constraintEqualToAnchor:safe.topAnchor constant:8],
        [body.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [body.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor constant:12],
        [body.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor constant:-12],
        [bar.heightAnchor constraintGreaterThanOrEqualToConstant:44],
        [_intro.topAnchor constraintEqualToAnchor:_canvas.topAnchor],
        [_intro.bottomAnchor constraintEqualToAnchor:_canvas.bottomAnchor],
        [_intro.leadingAnchor constraintEqualToAnchor:_canvas.leadingAnchor],
        [_intro.trailingAnchor constraintEqualToAnchor:_canvas.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_intro.frameLayoutGuide.widthAnchor],
        [help.topAnchor constraintEqualToAnchor:content.topAnchor constant:16],
        [help.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-16],
        [help.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:8],
        [help.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-8]]];
    (void)cool113();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:name object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (BOOL)visible {
    UIWindow *window = _window;
    UIWindowScene *scene = _scene;
    return window && scene && window == self.viewIfLoaded.window && window.windowScene == scene &&
        window.isKeyWindow && !window.hidden && window.alpha >= .99 && window.rootViewController == self &&
        scene.activationState == UISceneActivationStateForegroundActive && !self.presentedViewController &&
        !self.viewIfLoaded.hidden && _stop.window == window && !_stop.hidden && _canvas.window == window &&
        CGRectGetWidth(_canvas.bounds) >= 260 && CGRectGetHeight(_canvas.bounds) >= 180;
}

// Detach before WebKit calls that can report further events. Never reuse a page.
- (void)close:(Page113 *)page reason:(NSString *)reason {
    if (!page || self.page != page) return;
    self.page = nil;
    [_timer invalidate];
    _timer = nil;
    WKWebView *web = _web;
    _web = nil;
    _navigation = nil;
    web.userInteractionEnabled = NO;
    web.hidden = YES;
    web.navigationDelegate = nil;
    web.UIDelegate = nil;
    [web stopLoading];
    [web pauseAllMediaPlaybackWithCompletionHandler:nil];
    [web closeAllMediaPresentationsWithCompletionHandler:nil];
    [web removeFromSuperview];
    _intro.hidden = NO;
    _stop.enabled = NO;
    _avc.enabled = _hevc.enabled = YES;
    _status.text = reason;
}

- (BOOL)current:(Page113 *)page {
    if (!page || self.page != page) return NO;
    double age = CACurrentMediaTime() - page.start;
    if (!isfinite(age) || age < 0 || age >= Lifetime113)
        [self close:page reason:@"已到时限或计时异常，页面已清空"];
    else if (page.hot || !cool113()) [self close:page reason:@"温控中止，页面已清空"];
    else if (![self visible]) [self close:page reason:@"窗口变化或空间不足，页面已清空"];
    else return YES;
    return NO;
}

- (void)open:(UIButton *)sender {
    if (self.page || (sender != _avc && sender != _hevc) || !sender.enabled) return;
    double start = CACurrentMediaTime();
    [self.view layoutIfNeeded];
    _window = self.viewIfLoaded.window;
    _scene = _window.windowScene;
    if (!isfinite(start) || start < 0 || ![self visible] || !cool113()) {
        _status.text = @"请在前台放大窗口，确认温度合适后再试";
        return;
    }
    Page113 *page = [Page113 new];
    page.start = start;
    page.hevc = sender == _hevc;
    self.page = page;
    _avc.enabled = _hevc.enabled = NO;
    _stop.enabled = YES;
    _intro.hidden = YES;
    _status.text = @"正在载入内置网页 · 30 秒后清空";
    _actionSeen = _responseSeen = _loaded = NO;
    WKWebViewConfiguration *config = [WKWebViewConfiguration new];
    config.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];
    config.allowsInlineMediaPlayback = YES;
    config.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeAll;
    config.allowsAirPlayForMediaPlayback = NO;
    config.allowsPictureInPictureMediaPlayback = NO;
    config.preferences.elementFullscreenEnabled = NO;
    config.preferences.javaScriptCanOpenWindowsAutomatically = NO;
    config.preferences.textInteractionEnabled = NO;
    WKWebView *web = [[WKWebView alloc] initWithFrame:_canvas.bounds configuration:config];
    if (![self current:page]) return;
    if (!web) { [self close:page reason:@"无法创建网页"]; return; }
    _web = web;
    web.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    web.scrollView.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
    web.allowsLinkPreview = NO;
    web.allowsBackForwardNavigationGestures = NO;
    web.UIDelegate = self;
    web.navigationDelegate = self;
    [_canvas addSubview:web];
    NSString *html = WebClip113(page.hevc);
    if (![self current:page]) return;
    double left = Lifetime113 - (CACurrentMediaTime() - start);
    if (!html.length || !isfinite(left) || left <= 0 || left > Lifetime113) {
        [self close:page reason:@"页面不可用或准备超时"];
        return;
    }
    __weak WebController113 *weakSelf = self;
    _timer = [NSTimer timerWithTimeInterval:left repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        [weakSelf close:page reason:@"页面已停留 30 秒，已清空"];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    WKNavigation *navigation = [web loadHTMLString:html baseURL:[NSURL URLWithString:@"about:blank"]];
    if (![self current:page]) return;
    if (!navigation) { [self close:page reason:@"无法载入内置页面"]; return; }
    _navigation = navigation;
}

// An inline Blob is media, never a navigation. Only the initial main document is allowed.
- (void)deny:(WKWebView *)web {
    if (web && web == _web) [self close:self.page reason:@"页面请求未获允许，已清空"];
}
- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action
        decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    BOOL allow = web == _web && [self current:self.page] && !_actionSeen && !_loaded &&
        action.targetFrame.isMainFrame && action.navigationType == WKNavigationTypeOther &&
        !action.shouldPerformDownload && [action.request.URL.absoluteString isEqualToString:@"about:blank"];
    if (allow) _actionSeen = YES;
    decide(allow ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
    if (!allow) [self deny:web];
}
- (void)webView:(WKWebView *)web decidePolicyForNavigationResponse:(WKNavigationResponse *)response
        decisionHandler:(void (^)(WKNavigationResponsePolicy))decide {
    BOOL allow = web == _web && [self current:self.page] && !_responseSeen && !_loaded &&
        response.isForMainFrame && response.canShowMIMEType &&
        [response.response.MIMEType isEqualToString:@"text/html"] &&
        [response.response.URL.absoluteString isEqualToString:@"about:blank"];
    if (allow) _responseSeen = YES;
    decide(allow ? WKNavigationResponsePolicyAllow : WKNavigationResponsePolicyCancel);
    if (!allow) [self deny:web];
}
- (void)webView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation {
    Page113 *page = self.page;
    if (web != _web || ![self current:page]) return;
    if (_loaded || !navigation || navigation != _navigation ||
        ![web.URL.absoluteString isEqualToString:@"about:blank"]) { [self deny:web]; return; }
    _loaded = YES;
    _status.text = page.hevc ? @"HEVC 网页已载入 · 30 秒限时" : @"H.264 网页已载入 · 30 秒限时";
}
- (void)webView:(WKWebView *)web didReceiveServerRedirectForProvisionalNavigation:(WKNavigation *)navigation {
    [self deny:web];
}
- (void)webView:(WKWebView *)web didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (web == _web) [self close:self.page reason:@"网页载入失败，已清空"];
}
- (void)webView:(WKWebView *)web didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (web == _web) [self close:self.page reason:@"无法打开内置页面，已清空"];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web {
    if (web == _web) [self close:self.page reason:@"网页进程已停止，请手动重选"];
}
- (void)webViewDidClose:(WKWebView *)web { [self deny:web]; }
- (WKWebView *)webView:(WKWebView *)web createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
    forNavigationAction:(WKNavigationAction *)action windowFeatures:(WKWindowFeatures *)features {
    [self deny:web];
    return nil;
}

// The bundled page needs no dialogs, files or permissions. Never inspect the supplied data.
- (void)webView:(WKWebView *)web runJavaScriptAlertPanelWithMessage:(NSString *)message
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(void))reply {
    reply();
    [self deny:web];
}
- (void)webView:(WKWebView *)web runJavaScriptConfirmPanelWithMessage:(NSString *)message
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))reply {
    reply(NO);
    [self deny:web];
}
- (void)webView:(WKWebView *)web runJavaScriptTextInputPanelWithPrompt:(NSString *)prompt
    defaultText:(NSString *)text initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSString *))reply {
    reply(nil);
    [self deny:web];
}
- (void)webView:(WKWebView *)web runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
    initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))reply {
    reply(nil);
    [self deny:web];
}
- (void)webView:(WKWebView *)web requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin
    initiatedByFrame:(WKFrameInfo *)frame type:(WKMediaCaptureType)type decisionHandler:(void (^)(WKPermissionDecision))reply {
    reply(WKPermissionDecisionDeny);
    [self deny:web];
}
- (void)webView:(WKWebView *)web requestDeviceOrientationAndMotionPermissionForOrigin:(WKSecurityOrigin *)origin
    initiatedByFrame:(WKFrameInfo *)frame decisionHandler:(void (^)(WKPermissionDecision))reply {
    reply(WKPermissionDecisionDeny);
    [self deny:web];
}
- (void)webView:(WKWebView *)web requestGeolocationPermissionForOrigin:(WKSecurityOrigin *)origin
    initiatedByFrame:(WKFrameInfo *)frame decisionHandler:(void (^)(WKPermissionDecision))reply {
    reply(WKPermissionDecisionDeny);
    [self deny:web];
}

- (void)reset { [self close:self.page reason:@"已手动停止并清空"]; }
- (void)inactive { [self close:self.page reason:@"已离开前台，页面已清空"]; }
- (void)lost:(NSNotification *)note {
    if (note.object == _window) [self inactive];
}
- (void)thermal:(NSNotification *)note {
    Page113 *page = self.page;
    if (!page || cool113()) return;
    page.hot = YES;
    if (NSThread.isMainThread) [self close:page reason:@"温控中止，页面已清空"];
    else dispatch_async(dispatch_get_main_queue(), ^{
        [self close:page reason:@"温控中止，页面已清空"];
    });
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (self.page) [self current:self.page];
}
- (void)viewWillDisappear:(BOOL)animated {
    [self inactive];
    [super viewWillDisappear:animated];
}
- (void)didReceiveMemoryWarning {
    [self close:self.page reason:@"内存压力，页面已清空"];
    [super didReceiveMemoryWarning];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    [(WebController113 *)self.window.rootViewController inactive];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [WebController113 new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene {
    if (scene == self.window.windowScene) [(WebController113 *)self.window.rootViewController inactive];
}
- (void)sceneDidEnterBackground:(UIScene *)scene {
    if (scene == self.window.windowScene) [(WebController113 *)self.window.rootViewController inactive];
}
- (void)sceneDidDisconnect:(UIScene *)scene {
    if (self.window.windowScene && scene != self.window.windowScene) return;
    [(WebController113 *)self.window.rootViewController inactive];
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
