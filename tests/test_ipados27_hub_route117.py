# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the video hub's actual route and scene code using Foundation only."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
PAGES = (
    ("Delivery", "Check27Delivery", "Check27Delivery", "activeTicket", "begin:"),
    ("Reader", "Check27SystemHD", "SystemHDController", "activeRead", "toggle"),
    ("Play", "Check27HDPlay", "HDPlayController", "active108", "toggle"),
)


def body(source, signature):
    start = source.index(signature)
    level = 0
    for i in range(source.index("{", start), len(source)):
        level += (source[i] == "{") - (source[i] == "}")
        if level == 0:
            return source[start:i+1] + "\n"
    raise ValueError(signature)


MODEL = r'''
#import <Foundation/Foundation.h>
#define CHECK27_VIDEO_HUB 1
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%d %s\n", __LINE__, #x); exit(1); } } while (0)
@class UIViewController, UIButton, UIWindow, UISceneSession, UISceneConnectionOptions;
@protocol UIWindowSceneDelegate <NSObject> @end
#define UIResponder NSObject
enum { UISceneActivationStateForegroundActive=0, UIApplicationStateActive=0 };
@interface UIScene : NSObject
@property(nonatomic, weak) id delegate;
@property(nonatomic) int activationState;
@end
@implementation UIScene @end
@interface UIWindowScene : UIScene @end
@implementation UIWindowScene @end
@interface UIApplication : NSObject
@property(nonatomic) int applicationState;
@end
@implementation UIApplication
+ (instancetype)sharedApplication { static UIApplication *app; return app ?: (app = [self new]); }
@end
@interface UIView : NSObject
@property(nonatomic, weak) UIWindow *window;
@property(nonatomic) BOOL hidden;
@property(nonatomic) double alpha;
@property(nonatomic, copy) NSString *text;
@end
@implementation UIView @end
@interface UIButton : NSObject
@property(nonatomic, copy) NSString *accessibilityHint;
@property(nonatomic) BOOL enabled;
@property(nonatomic, copy) void (^tap)(void);
@end
@implementation UIButton @end

// Simulate a synchronous scene change during construction or relinquishment.
static void (^onMake)(void), (^onLeave)(void);
static unsigned constructed;
static id activeTicket, activeRead, active108;
@interface UIViewController : NSObject {
@public UIButton *_back117;
    UIView *_answer;
    BOOL _canAnswer;
    unsigned _answerClip, cancellations;
}
@property(nonatomic, strong) UIView *viewIfLoaded;
@property(nonatomic, strong) UIViewController *presentedViewController;
@end
@implementation UIViewController
- (instancetype)init {
    if ((self = [super init])) {
        ++constructed;
        _viewIfLoaded = [UIView new];
        _viewIfLoaded.alpha = 1;
        _answer = [UIView new];
        _canAnswer = YES;
        _answerClip = 1;
        void (^invoke)(void) = onMake;
        onMake = nil;
        if (invoke) invoke();
    }
    return self;
}
- (void)controls {}
- (void)cancel:(NSString *)reason {
    CHECK(reason.length);
    ++cancellations;
    void (^invoke)(void) = onLeave;
    onLeave = nil;
    if (invoke) invoke();
}
- (void)stop:(NSString *)reason { [self cancel:reason]; }
- (void)finish:(NSString *)reason detail:(NSString *)detail { CHECK(!detail); [self cancel:reason]; }
@end

@interface UIWindow : UIView
@property(nonatomic) BOOL isKeyWindow;
@property(nonatomic, strong) UIWindowScene *windowScene;
@property(nonatomic, strong) UIViewController *rootViewController;
@end
@implementation UIWindow
- (instancetype)initWithWindowScene:(UIWindowScene *)scene {
    if ((self = [super init])) { _windowScene = scene; self.alpha = 1; }
    return self;
}
- (void)makeKeyAndVisible { self.isKeyWindow = YES; }
- (void)setRootViewController:(UIViewController *)root {
    _rootViewController.viewIfLoaded.window = nil;
    _rootViewController = root;
    root.viewIfLoaded.window = self;
}
@end
'''

REPLAY = r'''
static void busy(unsigned mask) {
    activeTicket = mask & 1 ? [NSObject new] : nil;
    activeRead = mask & 2 ? [NSObject new] : nil;
    active108 = mask & 4 ? [NSObject new] : nil;
    CHECK(VideoDeliveryBusy117() == !!(mask & 1));
    CHECK(VideoReaderBusy117() == !!(mask & 2));
    CHECK(VideoPlayBusy117() == !!(mask & 4));
}
static void connect(SceneDelegate *s, UIWindowScene *scene) {
    scene.delegate = s;
    [s scene:scene willConnectToSession:nil options:nil];
}
// Fault injection only. The production constructors do not induce these events.
static void invalidate(int fault, SceneDelegate *s, SceneDelegate *other) {
    switch (fault) {
        case 0: s.window.windowScene.delegate = other; break;
        case 1: busy(2); break;
        case 2: s.window.isKeyWindow = NO; break;
        case 3: s.page = VideoDelivery117(); break;
        case 4: s.route = VideoRoutePlay117; break;
    }
}
int main(void) { @autoreleasepool {
    for (int from = -1; from <= 5; ++from) for (int to = -1; to <= 5; ++to)
        for (int mask = 0; mask < 16; ++mask) {
            BOOL edge = (!from && to >= 1 && to <= 4) || (!to && from >= 1 && from <= 4);
            CHECK(permits117(from,to,!!(mask&1),!!(mask&2),!!(mask&4),!!(mask&8)) == (edge && mask == 3));
        }
    SceneDelegate *s = [SceneDelegate new], *other = [SceneDelegate new];
    UIWindowScene *scene = [UIWindowScene new], *second = [UIWindowScene new];
    [s scene:[UIScene new] willConnectToSession:nil options:nil];
    CHECK(!s.window);
    connect(s,scene);
    connect(other,second);
    UIWindow *w = s.window;
    CHECK(w && owner117 == s && !s.page && !s.route && !other.window && constructed == 1);
    TBVideoMenuController117 *menu = (id)w.rootViewController;
    CHECK([menu isKindOfClass:TBVideoMenuController117.class]);
    connect(s,scene);
    CHECK(w == s.window && menu == w.rootViewController);

#define REJECT(test,undo) do { test; unsigned before = constructed; [menu openPlay]; \
    CHECK(constructed == before && !s.page && !s.route && w.rootViewController == menu); undo; } while (0)
    REJECT(w.isKeyWindow = NO, w.isKeyWindow = YES);
    REJECT(w.hidden = YES, w.hidden = NO);
    REJECT(w.alpha = 0.98, w.alpha = 1);
    REJECT(menu.viewIfLoaded.hidden = YES, menu.viewIfLoaded.hidden = NO);
    REJECT(menu.viewIfLoaded.alpha = 0.1, menu.viewIfLoaded.alpha = 1);
    REJECT(menu.viewIfLoaded.window = nil, menu.viewIfLoaded.window = w);
    REJECT(menu.presentedViewController = [UIViewController new], menu.presentedViewController = nil);
    REJECT(scene.delegate = other, scene.delegate = s);
    REJECT(scene.activationState = 1, scene.activationState = 0);
    REJECT(UIApplication.sharedApplication.applicationState = 1, UIApplication.sharedApplication.applicationState = 0);
    for (unsigned mask = 1; mask < 8; ++mask) REJECT(busy(mask), busy(0));
    VideoChoose117(nil, VideoRouteDelivery117);
    VideoChoose117(menu, (VideoRoute117)5);
    NSOperationQueue *queue = [NSOperationQueue new];
    [queue addOperationWithBlock:^{ CHECK(!NSThread.isMainThread); [menu openReader]; }];
    [queue waitUntilAllOperationsAreFinished];
    CHECK(!s.route && !s.page);
    __weak UIViewController *released;
    UIButton *late;
    @autoreleasepool {
        UIViewController<VideoPage117> *temporary = VideoDelivery117();
        released = temporary;
        late = VideoBack117(temporary);
    }
    CHECK(!released); // The action must not retain a discarded controller.
    late.tap();
    CHECK(!s.route && !s.page);
    for (int k = 0; k < 5; ++k) {
        onMake = ^{ invalidate(k,s,other); };
        [menu openReader];
        CHECK(!onMake && w.rootViewController == menu && !changing117);
        scene.delegate = s; busy(0); w.isKeyWindow = YES; s.page = nil; s.route = VideoRouteHome117;
    }

    CHECK(!recording119 && !VideoBegin119(0) && !Values119().length);
    for (int i = 0; i < 4; ++i) {
        menu->_wait119[i] = [UIView new]; menu->_wait119[i].hidden = YES;
        menu->_wait119[i].text = @"wait"; menu->_entry119[i] = [UIButton new];
    }
    busy(2);
    w.isKeyWindow = NO; [menu openPlay]; w.isKeyWindow = YES;
    CHECK(menu->_wait119[2].hidden && !menu->_entry119[2].accessibilityHint);
    for (int i = 0; i < 4; ++i) {
        VideoChoose117(menu, (VideoRoute117)(i+1));
        for (int k = 0; k < 4; ++k) {
            CHECK(menu->_wait119[k].hidden == (i != k));
            CHECK((menu->_entry119[k].accessibilityHint != nil) == (i == k));
        }
        CHECK(!s.page && !s.route && !changing117);
    }
    busy(2); [menu openSummary]; busy(0);
    CHECK(!s.page && !s.route);
    [menu openSummary];
    CHECK(s.route == VideoRouteSummary119 && s.page == w.rootViewController);
    VideoSummaryPage119 *summary = (id)s.page;
    summary->_toggle = [UIButton new]; summary->_toggle.enabled = YES;
    summary->_values = [UIView new]; summary->_values.text = @"record";
    [summary lost119:[NSNotification notificationWithName:@"hidden" object:other]];
    CHECK(summary->_toggle.enabled && summary->_values.text.length == 6);
    [summary toggle];
    CHECK(recording119 && !VideoBegin119(8));
    uint64_t first = VideoBegin119(1);
    VideoResult119 value = { VideoChecked119, 3, {0, INT64_MIN, -12911} };
    VideoCommit119(first,value);
    VideoAnswer119(first,2); VideoAnswer119(first,1);
    CHECK([Values119() hasPrefix:@"119,2,1,1,1,2,0,,-12911,"]);
    uint64_t secondRun = VideoBegin119(2);
    VideoCommit119(secondRun,value);
    VideoBegin119(2);
    VideoCommit119(secondRun,value); // Late result cannot replace a newer interruption.
    CHECK([Values119() containsString:@"119,3,3,2,0,0,,"]);
    CHECK(rows119[1].answer == 2 && rows119[2].value.count == 0);
    [summary toggle];
    CHECK(!recording119 && !Values119().length);
    [summary toggle]; VideoCommit119(first,value);
    CHECK(recording119 && !Values119().length);
    [summary toggle];
    [s sceneWillResignActive:scene];
    [summary toggle];
    CHECK(!recording119 && !summary->_toggle.enabled);
    summary->_toggle.enabled = YES; summary->_values.hidden = NO; summary->_values.text = @"example";
    [summary lost119:[NSNotification notificationWithName:@"hidden" object:w]];
    CHECK(!summary->_toggle.enabled && summary->_values.hidden && !summary->_values.text.length);
    VideoChoose117(summary,VideoRouteHome117);
    CHECK(!s.page && !s.route);
    Class types[] = {Nil, Check27Delivery.class, SystemHDController.class, HDPlayController.class};
    for (int route = 1; route <= 3; ++route) {
        TBVideoMenuController117 *home = (id)w.rootViewController;
        unsigned count = constructed;
        onMake = ^{ [home openDelivery]; }; // Nested menu action while selecting.
        if (route == 1) [home openDelivery];
        if (route == 2) [home openReader];
        if (route == 3) [home openPlay];
        UIViewController<VideoPage117> *page = s.page;
        CHECK(!changing117 && constructed == count+1 && s.route == route);
        CHECK(w.rootViewController == page && [page isKindOfClass:types[route]]);
        page->_back117 = VideoBack117(page);
        UIButton *back = page->_back117;
        [home openReader]; // Stale second tap on the old menu.
        VideoChoose117(page, VideoRoutePlay117);
        [s sceneWillResignActive:second];
        [s sceneDidEnterBackground:second];
        [s sceneDidDisconnect:second];
        CHECK(s.page == page && !page->cancellations && w == s.window);
        for (unsigned mask = 1; mask < 8; ++mask) {
            busy(mask);
            [page controls];
            CHECK(back.enabled == !(mask & (1u << (route-1))));
            back.tap(); // Also simulate a queued action past the disabled button.
            CHECK(s.page == page && w.rootViewController == page && !page->cancellations);
        }
        [s sceneWillResignActive:scene];
        [s sceneDidEnterBackground:scene];
        CHECK(page->cancellations == 2 && !back.enabled);
        CHECK(route != 1 || !page->_canAnswer);
        CHECK(route != 3 || !page->_answerClip);
        back.tap();
        CHECK(s.page == page); // Cancelled, but cleanup has not returned.
        busy(0);
        [page controls];
        CHECK(back.enabled);
        for (int k = 0; k < 5; ++k) {
            if (k == 4 && route == VideoRoutePlay117) continue;
            onLeave = ^{ invalidate(k,s,other); };
            back.tap();
            CHECK(!onLeave && w.rootViewController == page && !changing117);
            scene.delegate = s; busy(0); w.isKeyWindow = YES; s.page = page; s.route = route;
        }
        unsigned left = page->cancellations;
        back.tap();
        CHECK(page->cancellations == left+1 && !s.route && !s.page && w.rootViewController != home);
        [home openPlay];
        back.tap();
        CHECK(!s.route && w.rootViewController != page && !changing117);
    }

    TBVideoMenuController117 *last = (id)w.rootViewController;
    [last openReader];
    UIViewController<VideoPage117> *reader = s.page;
    busy(2);
    [s sceneDidDisconnect:scene];
    CHECK(!s.window && !s.page && !owner117 && reader->cancellations == 1 && VideoReaderBusy117());
    connect(other,second);
    TBVideoMenuController117 *next = (id)other.window.rootViewController;
    next->_wait119[2] = [UIView new]; next->_wait119[2].hidden = YES;
    [next openPlay]; CHECK(!next->_wait119[2].hidden);
    CHECK(!other.route && !other.page); // Outgoing worker still holds the process lease.
    busy(0);
    [last openDelivery];
    [s sceneDidDisconnect:scene];
    CHECK(owner117 == other && !other.route && other.window.rootViewController == next);
    [next openPlay];
    CHECK(other.route == VideoRoutePlay117);
    VideoChoose117(reader, VideoRouteHome117);
    CHECK(other.page && other.route == VideoRoutePlay117);
    onMake = ^{ [other sceneDidDisconnect:second]; };
    VideoChoose117(other.page, VideoRouteHome117);
    CHECK(!owner117 && !other.window && !other.page && !changing117);
    connect(s,scene);
    [(TBVideoMenuController117 *)s.window.rootViewController openDelivery];
    UIWindow *outgoing = s.window;
    UIViewController *detaching = s.page;
    onLeave = ^{ [s sceneDidDisconnect:scene]; };
    VideoChoose117(detaching, VideoRouteHome117);
    CHECK(!owner117 && !s.window && !s.page && !changing117 && outgoing.rootViewController == detaching);
    puts("route replay passed");
    return 0;
} }
'''


def model():
    header = (APP / "VideoHub117.h").read_text().split("#import <UIKit/UIKit.h>", 1)[1]
    hub = (APP / "VideoHub117.m").read_text()
    menu = (APP / "VideoMenu117.m").read_text()
    code = [MODEL, header, hub[hub.index("@interface SceneDelegate"):hub.index("UIButton *VideoBack117(")]]
    # Execute the real weak back action without button styling or UIKit.
    back = body(hub, "UIButton *VideoBack117(")
    action = back.split("^(UIAction *action) {", 1)[1].split("    }];", 1)[0]
    code += [back[:back.index("    UIButton *button")], "UIButton *b = [UIButton new]; b.tap = ^{ id action = nil;\n",
             action, "}; return b; }\n",
             hub[hub.index("@implementation SceneDelegate"):hub.index("@interface AppDelegate")],
             "@interface TBVideoMenuController117 : UIViewController { @public UIView *_wait119[4]; UIButton *_entry119[4]; }\n"
             "- (void)waiting119:(VideoRoute117)route;\n@end\n",
             body(menu, "void VideoMenuWait119("), "@implementation TBVideoMenuController117\n",
             body(menu, "- (void)waiting119:(VideoRoute117)route {")]
    code += [body(menu, "- (void)open" + route) for route, *_ in PAGES]
    code += [body(menu, "- (void)openSummary"), "@end\n", body(menu, "UIViewController *VideoMenu117(")]
    code += [menu[menu.index("// Eight fixed slots."):menu.index("@interface VideoSummaryPage119")],
             "@interface VideoSummaryPage119 : UIViewController <VideoPage117> "
             "{ @public UIButton *_toggle; UIView *_values, *_state; } @end\n"
             "@implementation VideoSummaryPage119\n- (void)refresh {}\n",
             body(menu, "- (void)toggle {"), body(menu, "- (void)inactive {"),
             body(menu, "- (void)lost119:"), "@end\n",
             body(menu, "UIViewController<VideoPage117> *VideoSummary119(")]
    for route, filename, cls, _, _ in PAGES:
        source = (APP / (filename + ".m")).read_text()
        enabled = re.search(r"_back117\.enabled\s*=[^;]+;", body(source, "- (void)controls {")).group()
        code += [f"@interface {cls} : UIViewController <VideoPage117> @end\n@implementation {cls}\n",
                 "- (void)controls { " + enabled + " }\n", body(source, "- (void)inactive {"), "@end\n",
                 body(source, f"UIViewController<VideoPage117> *Video{route}117("),
                 body(source, f"BOOL Video{route}Busy117(")]
    return "".join(code) + REPLAY


class HubRoute(unittest.TestCase):
    def test_summary_is_optional_and_read_only(self):
        menu = (APP / "VideoMenu117.m").read_text()
        self.assertIn("_values.editable = NO", menu)
        self.assertIn("_values.selectable = YES", menu)
        self.assertIn("_values.dataDetectorTypes = UIDataDetectorTypeNone", menu)
        self.assertNotRegex(menu, r"UIPasteboard|NSUserDefaults|writeTo|NSURLSession|UIActivityViewController")
        self.assertIn("VideoRouteSummary119", body(menu, "- (void)openSummary"))
        for name, signatures in (("Check27HDPlay", ("- (void)tick:", "- (void)receive:")),
                                 ("Check27Delivery", ("- (void)pulse:", "static D97Decision D97Step("))):
            source = (APP / (name + ".m")).read_text()
            for sig in signatures:
                self.assertNotIn("119", body(source, sig))

    def test_manual_entries_and_cleanup(self):
        menu = (APP / "VideoMenu117.m").read_text()
        hub = (APP / "VideoHub117.m").read_text()
        self.assertIn("addAction:back forControlEvents:UIControlEventPrimaryActionTriggered", hub)
        self.assertNotRegex(body(menu, "- (void)viewDidLoad {"), r"VideoChoose117\(|\[self open")
        self.assertIn("action:action forControlEvents:UIControlEventPrimaryActionTriggered", menu)
        for route, filename, _, token, start in PAGES:
            with self.subTest(route=route):
                src = (APP / (filename + ".m")).read_text()
                loaded = body(src, "- (void)viewDidLoad {")
                self.assertEqual(menu.count("@selector(open" + route + ")"), 1)
                self.assertIn("_back117 = VideoBack117(self)", loaded)
                self.assertIn("@selector(" + start + ")", loaded)
                self.assertNotRegex(src, r"\[self (?:toggle\b|begin:)")
                self.assertIn("[self inactive]", body(src, "- (void)viewWillDisappear:"))
                self.assertNotRegex(loaded, r"\b(?:startWorker|dispatch_group_async|HDRead82Until|RunHDPlay108)\b")
                self.assertRegex(src, rf"\b{token} = (?:self\.job = )?job;")
                release = src.index(f"if ({token} != job) return;")
                notify = src.rindex("dispatch_group_notify(", 0, release)
                self.assertIn("dispatch_get_main_queue()", src[notify:release])
                clear = src.index(f"{token} = nil;", release)
                self.assertIn(" controls]", src[clear:src.index("});", clear)])
                self.assertEqual(src.count(f"{token} = nil;"), 2 if route == "Reader" else 1)
                if route == "Reader":
                    # The only earlier release is the timeout before dispatch.
                    self.assertLess(src.index("activeRead = nil;"), src.index("dispatch_group_async("))
                self.assertNotIn(f"{token} = nil;", body(src, "- (void)inactive {"))

    @unittest.skipUnless(sys.platform == "darwin", "requires host Foundation")
    def test_real_router(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            exe = Path(tmp) / "hub"
            subprocess.run(["/usr/bin/clang", "-x", "objective-c", "-fobjc-arc", "-fblocks",
                            "-Wall", "-Wextra", "-Werror", "-fno-modules", "-framework", "Foundation",
                            "-", "-o", exe], input=model(), env=env, cwd=tmp, text=True, check=True, timeout=30)
            images = subprocess.check_output(["/usr/bin/otool", "-L", exe], env=env, cwd=tmp, text=True, timeout=5)
            self.assertNotRegex(images, r"/(?:UIKit|AppKit|AVFoundation|AVKit|Metal|VideoToolbox)\.framework/")
            output = subprocess.check_output([exe], env=env, cwd=tmp, text=True, timeout=5)
        self.assertEqual(output.strip(), "route replay passed")


if __name__ == "__main__":
    unittest.main()
