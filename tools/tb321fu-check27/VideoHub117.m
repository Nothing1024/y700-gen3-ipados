// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "VideoHub117.h"

// All transitions run on the main thread. The controller, not a navigation
// container, must own the window so its original visibility tests still apply.
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, strong) UIViewController<VideoPage117> *page;
@property(nonatomic) VideoRoute117 route;
@end

// The app requests a single window. Also reject reentry during a scene change,
// including a late tap on the root of the outgoing window.
static __weak SceneDelegate *owner117;
static BOOL changing117;

static BOOL permits117(VideoRoute117 from, VideoRoute117 to, BOOL current,
                       BOOL visible, BOOL occupied, BOOL changing) {
    if (!current || !visible || occupied || changing) return NO;
    if (from == VideoRouteHome117)
        return to == VideoRouteDelivery117 || to == VideoRouteReader117 || to == VideoRoutePlay117 ||
               to == VideoRouteSummary119;
    return to == VideoRouteHome117 &&
           (from == VideoRouteDelivery117 || from == VideoRouteReader117 || from == VideoRoutePlay117 ||
            from == VideoRouteSummary119);
}

static BOOL foreground117(UIWindow *window, UIViewController *origin) {
    return window && window.isKeyWindow && !window.hidden && window.alpha >= 0.99 &&
           window.windowScene.activationState == UISceneActivationStateForegroundActive &&
           UIApplication.sharedApplication.applicationState == UIApplicationStateActive &&
           window.rootViewController == origin && !origin.presentedViewController &&
           origin.viewIfLoaded.window == window && !origin.viewIfLoaded.hidden &&
           origin.viewIfLoaded.alpha >= 0.99;
}

void VideoChoose117(UIViewController *origin, VideoRoute117 next) {
    if (!NSThread.isMainThread || !origin) return;
    SceneDelegate *scene = owner117;
    UIWindow *window = scene.window;
    VideoRoute117 start = scene.route;
    // Recheck after constructing the destination and after the old page
    // relinquishes its views. Either step can synchronously enter UIKit.
    BOOL (^eligible)(BOOL, BOOL) = ^BOOL(BOOL reentry, BOOL first) {
        BOOL current = scene && window && scene == owner117 && window == scene.window &&
                       window.windowScene.delegate == scene && scene.route == start &&
                       (start == VideoRouteHome117 ? !scene.page : origin == scene.page);
        BOOL visible = foreground117(window, origin);
        BOOL busy = VideoDeliveryBusy117() || VideoReaderBusy117() || VideoPlayBusy117();
        // A new scene can show the menu before the previous worker drains.
        // Only respond to a current foreground tap denied solely for that reason.
        if (first && busy && start == VideoRouteHome117 &&
            permits117(start, next, current, visible, NO, reentry))
            VideoMenuWait119(origin, next);
        return permits117(start, next, current, visible, busy, reentry);
    };
    if (!eligible(changing117, YES)) return;

    changing117 = YES;
    @try {
        UIViewController<VideoPage117> *page = nil;
        switch (next) {
            case VideoRouteDelivery117: page = VideoDelivery117(); break;
            case VideoRouteReader117: page = VideoReader117(); break;
            case VideoRoutePlay117: page = VideoPlay117(); break;
            case VideoRouteSummary119: page = VideoSummary119(); break;
            case VideoRouteHome117: break;
        }
        UIViewController *root = next == VideoRouteHome117 ? VideoMenu117() : page;
        if (!root || !eligible(NO, NO)) return;
        [scene.page inactive];
        if (!eligible(NO, NO)) return;
        scene.page = page;
        scene.route = next;
        window.rootViewController = root;
    } @finally {
        changing117 = NO;
    }
}

UIButton *VideoBack117(UIViewController<VideoPage117> *owner) {
    __weak UIViewController *weakOwner = owner;
    UIButton *button = [UIButton buttonWithType:UIButtonTypeSystem];
    button.titleLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    button.titleLabel.adjustsFontForContentSizeCategory = YES;
    button.titleLabel.numberOfLines = 0;
    button.contentHorizontalAlignment = UIControlContentHorizontalAlignmentLeading;
    [button setTitle:@"返回视频自检" forState:UIControlStateNormal];
    button.accessibilityHint = @"返回后会离开本页。请先记下所需详情。";
    [button.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    UIAction *back = [UIAction actionWithHandler:^(UIAction *action) {
        (void)action;
        VideoChoose117(weakOwner, VideoRouteHome117);
    }];
    [button addAction:back forControlEvents:UIControlEventPrimaryActionTriggered];
    return button;
}

@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class] || owner117.window || self.window) return;
    self.route = VideoRouteHome117;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    owner117 = self;
    self.window.rootViewController = VideoMenu117();
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene {
    if (scene == self.window.windowScene) [self.page inactive];
}
- (void)sceneDidEnterBackground:(UIScene *)scene {
    if (scene == self.window.windowScene) [self.page inactive];
}
- (void)sceneDidDisconnect:(UIScene *)scene {
    if (scene != self.window.windowScene) return;
    [self.page inactive];
    self.page = nil;
    self.window = nil;
    if (owner117 == self) owner117 = nil;
}
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
