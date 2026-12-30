# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One manual selection per process. No UIKit, playback, input, signing, or device."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27/Check27Media.m'
MAIN = SRC.read_text()


def section(start, stop):
    i = MAIN.index(start)
    return MAIN[i:MAIN.index(stop, i)]


class MediaUI(unittest.TestCase):
    def test_launch_stays_idle(self):
        self.assertEqual(MAIN.count('UIApplicationMain('), 1)
        for name in ('Check27MediaLayer', 'Check27MediaHD', 'Check27MediaImages'):
            self.assertEqual(MAIN.count(name + '()'), 1)
            self.assertIn(name + '()', section('- (void)choose:', '@end'))
        for token in ('AVPlayer', 'UIImage', 'Audio', 'Network', 'toggle', 'NSUserDefaults',
                      'beginBackgroundTask', 'UINavigationController', 'UITabBarController', 'presentViewController:',
                      'dispatch_', 'idleTimerDisabled', 'NSURL', 'playback', 'UIViewControllerTransitioning'):
            self.assertNotIn(token, MAIN)
        menu = section('- (UIButton *)button:', '- (BOOL)visibleIn:')
        for token in ('if (!mediaChosen)', 'UIControlEventTouchUpInside', 'safeAreaLayoutGuide',
                      'contentLayoutGuide', 'numberOfLines = 0', '全程静音', '目视确认', '实测缓冲',
                      '首帧缩略图', '完全退出应用', 'adjustsFontForContentSizeCategory'):
            self.assertIn(token, menu)
        self.assertNotIn('[self choose:', menu)

    def test_original_page_contracts(self):
        # These are the inputs to the exporter's delegate-to-factory transformation.
        for name in ('Check27Layer.m', 'Check27HD.m', 'Check27Images.m'):
            page = SRC.with_name(name).read_text()
            for token in ('UIWindowDidBecomeHiddenNotification', 'UIWindowDidResignKeyNotification',
                          '@selector(lost:)', '[self inactive]', 'NSProcessInfoThermalStateSerious',
                          '@selector(toggle)', 'UIControlEventTouchUpInside', '- (void)inactive {'):
                self.assertIn(token, page, name)
            self.assertNotIn('[self toggle]', page, name)
        layer = SRC.with_name('Check27Layer.m').read_text()
        for token in ('player.muted = YES', 'player.volume = 0', 'player.allowsExternalPlayback = NO',
                      'AVMediaTypeAudio', 'AVPlayerTimeControlStatusPaused'):
            self.assertIn(token, layer)
        self.assertNotIn('muted = NO', layer)

    @unittest.skipUnless(sys.platform == 'darwin', 'Foundation host required')
    def test_menu_and_lifecycle(self):
        text = (HOST.replace('// ACTUAL STATE', section('extern UIViewController', 'static UILabel *mediaLabel'))
                .replace('// ACTUAL MENU', section('@interface MediaMenu', '- (UIButton *)button:'))
                .replace('// ACTUAL CHOICE', section('- (BOOL)visibleIn:', '@interface AppDelegate')))
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, TMPDIR=td, HOME=td, CLANG_MODULE_CACHE_PATH=td + '/cache')
            env.pop('SDKROOT', None)
            exe = Path(td) / 'menu'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-x', 'objective-c', '-', '-fobjc-arc',
                            '-Wall', '-Wextra', '-Werror', '-O1', '-framework', 'Foundation', '-o', exe],
                           text=True, input=text, check=True, timeout=20, env=env, cwd=td)
            libraries = subprocess.check_output(['otool', '-L', exe], text=True, env=env)
            for name in ('UIKit', 'AppKit', 'Network.framework', 'AVFoundation', 'AudioToolbox', 'libavcodec'):
                self.assertNotIn(name, libraries)
            for choice in ('0', '1', '2'):
                subprocess.run([exe, choice], check=True, env=env, timeout=4, cwd=td)


HOST = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
@class UIWindow;
@protocol UIWindowSceneDelegate @end
@interface UIScene : NSObject @end
@implementation UIScene @end
enum { UISceneActivationStateForegroundActive = 0 };
@interface UIWindowScene : UIScene
@property NSInteger activationState;
@end
@implementation UIWindowScene @end
@interface UIView : NSObject
@property(weak) UIWindow *window;
@property BOOL hidden;
@property NSRect bounds;
- (NSRect)convertRect:(NSRect)rect toView:(UIView *)view;
@end
@implementation UIView
- (NSRect)convertRect:(NSRect)rect toView:(UIView *)view { return rect; }
@end
@interface UILabel : UIView
@property(copy) NSString *text;
@end
@implementation UILabel @end
@interface UIScrollView : UIView
@property BOOL dragging, decelerating;
- (void)scrollRectToVisible:(NSRect)rect animated:(BOOL)animated;
@end
@implementation UIScrollView
- (void)scrollRectToVisible:(NSRect)rect animated:(BOOL)animated {}
@end
@interface UIButton : UIView
@property BOOL enabled;
@end
@implementation UIButton @end
@interface UIViewController : NSObject
@property(strong) UIView *viewIfLoaded;
@property(strong) UIViewController *presentedViewController;
@end
@implementation UIViewController @end
@interface UIWindow : UIView
@property(strong) UIWindowScene *windowScene;
@property(strong) UIViewController *rootViewController;
@property BOOL isKeyWindow;
@property double alpha;
@end
@implementation UIWindow
- (instancetype)initWithWindowScene:(UIWindowScene *)s {
    if ((self=[super init])) { _windowScene=s; _alpha=1; }
    return self;
}
- (void)makeKeyAndVisible { self.isKeyWindow=YES; }
@end
static NSInteger heat;
@interface FakeProcess : NSObject @end
@implementation FakeProcess
+ (FakeProcess *)processInfo { return [FakeProcess new]; }
- (NSInteger)thermalState { return heat; }
@end
#define NSProcessInfo FakeProcess
#define UIResponder NSObject
#define UISceneSession NSObject
#define UISceneConnectionOptions NSObject
// ACTUAL STATE
// ACTUAL MENU
- (void)prepare:(UIWindow *)w {
    self.viewIfLoaded=[UIView new];
    self.viewIfLoaded.window=w;
    _page=[UIScrollView new];
    _page.window=w;
    _notice=[UILabel new];
    _choices=@[[UIButton new],[UIButton new],[UIButton new]];
    for (UIButton *b in _choices) { b.window=w; b.enabled=YES; }
}
- (UIButton *)item:(NSUInteger)i { return _choices[i]; }
- (UIScrollView *)scroll { return _page; }
// ACTUAL CHOICE

static int calls, selected=-1, stops, behavior;
static MediaMenu *menu;
static SceneDelegate *delegate;
static UIWindowScene *scene;
@interface Module : UIViewController <Check27MediaPage> @end
@implementation Module
- (void)inactive { stops++; }
@end
static UIViewController *makePage(int i) {
    ++calls;
    selected=i;
    if (behavior==1) return nil;
    if (behavior==2) return [UIViewController new];
    if (behavior==3) heat=NSProcessInfoThermalStateSerious;
    if (behavior==4) [delegate sceneWillResignActive:scene];
    if (behavior==5) [menu choose:[menu item:(i+1)%3]];
    if (behavior==6) [delegate sceneDidDisconnect:scene];
    if (behavior==7) delegate.window.isKeyWindow=NO;
    return [Module new];
}
UIViewController *Check27MediaLayer(void) { return makePage(0); }
UIViewController *Check27MediaHD(void) { return makePage(1); }
UIViewController *Check27MediaImages(void) { return makePage(2); }
static void connectMenu(void) {
    delegate=[SceneDelegate new];
    scene=[UIWindowScene new];
    [delegate scene:scene willConnectToSession:nil options:nil];
    menu=(MediaMenu *)delegate.window.rootViewController;
    assert([menu isKindOfClass:MediaMenu.class]);
    [menu prepare:delegate.window];
}
int main(int argc,char **argv) {
    @autoreleasepool {
        assert(argc==2);
        int choice=atoi(argv[1]);
        connectMenu();
        UIWindow *w=delegate.window;
        UIWindowScene *other=[UIWindowScene new];
        SceneDelegate *second=[SceneDelegate new];
        [second scene:other willConnectToSession:nil options:nil];
        assert(!second.window);
        UIButton *button=[menu item:choice];
        [menu choose:button];
        [delegate sceneDidBecomeActive:other];
        [menu choose:button];
        [delegate sceneDidBecomeActive:scene];
        [menu choose:nil];
        [menu choose:[UIButton new]];
        w.alpha=.5; [menu choose:button]; w.alpha=1;
        w.isKeyWindow=NO; [menu choose:button]; w.isKeyWindow=YES;
        w.hidden=YES; [menu choose:button]; w.hidden=NO;
        w.windowScene=other; [menu choose:button]; w.windowScene=scene;
        scene.activationState=1; [menu choose:button]; scene.activationState=0;
        button.enabled=NO; [menu choose:button]; button.enabled=YES;
        button.hidden=YES; [menu choose:button]; button.hidden=NO;
        button.window=nil; [menu choose:button]; button.window=w;
        menu.viewIfLoaded.hidden=YES; [menu choose:button]; menu.viewIfLoaded.hidden=NO;
        menu.presentedViewController=[Module new]; [menu choose:button]; menu.presentedViewController=nil;
        menu.scroll.dragging=YES; [menu choose:button]; menu.scroll.dragging=NO;
        menu.scroll.decelerating=YES; [menu choose:button]; menu.scroll.decelerating=NO;
        [delegate sceneDidEnterBackground:scene]; [menu choose:button];
        [delegate sceneDidBecomeActive:scene];
        heat=NSProcessInfoThermalStateSerious; [menu choose:button];
        heat=NSProcessInfoThermalStateCritical; [menu choose:button];
        assert(!calls && !stops && !mediaChosen && !mediaOpening);
        for (behavior=1;behavior<=4;behavior++) {
            heat=0;
            [menu choose:button];
            assert(calls==behavior && !mediaChosen && !mediaOpening && w.rootViewController==menu);
            [delegate sceneDidBecomeActive:scene];
        }
        behavior=7;
        [menu choose:button];
        assert(calls==5 && !mediaChosen && !mediaOpening && w.rootViewController==menu);
        w.isKeyWindow=YES;
        behavior=6;
        [menu choose:button];
        assert(!delegate.window && !mediaWindow && !mediaChosen && !mediaOpening && calls==6);
        MediaMenu *old=menu;
        connectMenu();
        [delegate sceneDidBecomeActive:scene];
        [old choose:button];
        assert(calls==6);
        behavior=5;
        heat=NSProcessInfoThermalStateFair;
        [menu choose:[menu item:choice]];
        UIViewController *root=delegate.window.rootViewController;
        assert([root isKindOfClass:Module.class] && selected==choice && calls==7 && mediaChosen && !mediaOpening);
        [menu choose:[menu item:0]];
        [delegate sceneWillResignActive:other];
        [delegate sceneDidEnterBackground:other];
        [delegate sceneDidDisconnect:other];
        assert(!stops && delegate.window.rootViewController==root);
        [delegate sceneWillResignActive:scene];
        [delegate sceneDidEnterBackground:scene];
        [delegate sceneDidBecomeActive:scene];
        [delegate sceneDidDisconnect:scene];
        assert(stops==3 && !delegate.window && !mediaWindow && mediaChosen);
        connectMenu();
        [delegate sceneDidBecomeActive:scene];
        [menu choose:[menu item:1]];
        assert(calls==7 && stops==3 && delegate.window.rootViewController==menu);
    }
    return 0;
}
'''

if __name__ == '__main__':
    unittest.main()
