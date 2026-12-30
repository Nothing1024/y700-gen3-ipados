# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run Check27's window and scene methods on phase values. No UIKit events or UI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"


MODEL = r"""
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#include <assert.h>
#include <math.h>

typedef enum { UIInterfaceOrientationUnknown, UIInterfaceOrientationPortrait,
               UIInterfaceOrientationPortraitUpsideDown, UIInterfaceOrientationLandscapeLeft,
               UIInterfaceOrientationLandscapeRight } UIInterfaceOrientation;
enum { UITouchPhaseBegan, UITouchPhaseMoved, UITouchPhaseStationary,
       UITouchPhaseEnded, UITouchPhaseCancelled };
enum { UIEventTypeTouches = 1, UITouchTypeDirect = 2 };

@interface Phase : NSObject
@property int type, phase;
@end
@implementation Phase @end
static double delivered = 10, stamp = 10;
#define CACurrentMediaTime() delivered
@interface Batch : NSObject
@property NSTimeInterval timestamp;
@property int type;
@property(copy) NSArray *values;
@end
@implementation Batch
- (NSArray *)touchesForWindow:(id)window { return self.values; }
@end
@interface Summary : NSObject
@property(copy) NSString *text;
@property unsigned writes;
@end
@implementation Summary
@synthesize text = _text;
- (void)setText:(NSString *)value { _text = [value copy]; ++_writes; }
- (NSString *)text { return _text; }
@end
@interface Geometry : NSObject
@property UIInterfaceOrientation interfaceOrientation;
@property(getter=isInteractivelyResizing) BOOL resizing;
@property CGRect bounds;
@property(readonly) Geometry *coordinateSpace;
@end
@implementation Geometry
- (Geometry *)coordinateSpace { return self; }
@end
@interface Scene : NSObject
@property(strong) Geometry *effectiveGeometry;
@end
@implementation Scene @end
@interface Controller : NSObject
@property unsigned stops;
@end
@implementation Controller
- (void)inactive { ++_stops; }
@end
@interface Window : NSObject
@property(strong) Scene *windowScene;
@property(strong) Controller *rootViewController;
@property(getter=isKeyWindow) BOOL key;
@property unsigned forwards;
@end
@implementation Window
- (instancetype)initWithWindowScene:(Scene *)scene {
    if ((self = [super init])) _windowScene = scene;
    return self;
}
- (void)consumeSnapshot:(Batch *)unused { ++_forwards; }
- (void)becomeKeyWindow { _key = YES; }
- (void)resignKeyWindow { _key = NO; }
- (void)makeKeyAndVisible { [self becomeKeyWindow]; }
@end
@protocol UIWindowSceneDelegate
@optional
- (void)windowScene:(Scene *)scene didUpdateEffectiveGeometry:(Geometry *)old;
- (void)sceneDidBecomeActive:(Scene *)scene;
- (void)sceneDidDisconnect:(Scene *)scene;
@end
#define UIEvent Batch
#define UITouch Phase
#define UILabel Summary
#define UIWindow Window
#define UIWindowScene Scene
#define UIWindowSceneGeometry Geometry
#define UIScene Scene
#define UISceneSession NSObject
#define UISceneConnectionOptions NSObject
#define UIResponder NSObject
#define sendEvent consumeSnapshot

// ACTUAL METHODS

// Each character represents one phase in a complete window snapshot.
// p is a non-finger source, * is a non-touch event and ? is an unrelated phase.
static void batch(TouchWindow *w, const char *phases) {
    Batch *b = [Batch new];
    b.timestamp = stamp;
    b.type = *phases == '*' ? 0 : UIEventTypeTouches;
    NSMutableArray *items = [NSMutableArray array];
    for (const char *p = phases; *p; ++p) {
        Phase *v = [Phase new];
        v.type = *p == 'p' ? 0 : UITouchTypeDirect;
        const char *alphabet = "bmsec?";
        const char *phase = strchr(alphabet, *p);
        v.phase = phase ? (int)(phase - alphabet) : UITouchPhaseBegan;
        [items addObject:v];
    }
    b.values = items;
    unsigned before = w.forwards;
    [w consumeSnapshot:b];
    assert(w.forwards == before + 1);
}
static void observed(TouchWindow *w, const char *phases, double source, double entry) {
    stamp = source;
    delivered = entry;
    batch(w, phases);
}
#define HAS(T) do { if (![label.text containsString:@T]) { \
    fprintf(stderr, "line %d expected %s in %s\n", __LINE__, T, label.text.UTF8String); \
    return 1; } } while (0)
int main(void) {
    @autoreleasepool {
        Scene *s = [Scene new];
        Geometry *g = s.effectiveGeometry = [Geometry new];
        g.interfaceOrientation = UIInterfaceOrientationPortrait;
        g.bounds = CGRectMake(0, 0, 600, 800);
        SceneDelegate *d = [SceneDelegate new];
        [d scene:s willConnectToSession:nil options:nil];
        TouchWindow *w = (TouchWindow *)d.window;
        Summary *label = [Summary new];
        w.summary = label;
        if ([d respondsToSelector:@selector(sceneDidBecomeActive:)]) [d sceneDidBecomeActive:s];

        batch(w, "b");
        HAS("在按 1 指"); HAS("按下 1"); HAS("界面竖屏"); HAS("转向 0"); HAS("尺寸变化 0");
        unsigned writes = label.writes;
        for (const char **p = (const char *[]){"*e", "p", "", "?", "s", 0}; *p; ++p) batch(w,*p);
        for (int i=0;i<1000;++i) batch(w, "m");
        assert(label.writes == writes);
        batch(w, "sbp");
        HAS("在按 2 指"); HAS("峰值 2 指"); HAS("移动 1000"); HAS("按下 2");
        batch(w, "se");
        HAS("在按 1 指"); HAS("抬起 1");
        batch(w, "c");
        HAS("在按 0 指"); HAS("取消 1"); HAS("峰值 2 指");

        // A geometry notification with unchanged dimensions preserves active touches.
        batch(w, "bb");
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("在按 2 指");
        g.bounds = CGRectMake(0, 0, 820, 600);
        [d windowScene:[Scene new] didUpdateEffectiveGeometry:nil];
        HAS("在按 2 指"); HAS("尺寸变化 0");
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("在按 — 指"); HAS("转向 0"); HAS("尺寸变化 1"); HAS("取消 1");
        batch(w, "m"); batch(w, "cc");
        HAS("在按 — 指"); HAS("取消 3");
        g.resizing = YES;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        batch(w, "b"); HAS("在按 — 指");
        g.resizing = NO;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        batch(w, "s"); HAS("在按 — 指");
        batch(w, "b"); HAS("在按 1 指");

        // Rotation can also change size. A half-turn need not change size.
        g.bounds = CGRectMake(0, 0, 800, 600);
        g.interfaceOrientation = UIInterfaceOrientationLandscapeLeft;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("在按 — 指"); HAS("界面左横屏"); HAS("转向 1"); HAS("尺寸变化 2");
        g.interfaceOrientation = UIInterfaceOrientationLandscapeRight;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("界面右横屏"); HAS("转向 2"); HAS("尺寸变化 2");
        g.interfaceOrientation = UIInterfaceOrientationUnknown;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("方向未知"); HAS("转向 2");
        g.interfaceOrientation = UIInterfaceOrientationPortraitUpsideDown;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("倒竖屏"); HAS("转向 2");

        batch(w,"b"); [w resignKeyWindow]; batch(w,"b"); HAS("在按 — 指");
        g.interfaceOrientation = UIInterfaceOrientationPortrait;
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        [w becomeKeyWindow]; batch(w,"m"); HAS("在按 — 指"); HAS("转向 2");
        batch(w,"b"); HAS("在按 1 指");
        [d sceneWillResignActive:s]; batch(w,"b"); HAS("在按 — 指");
        g.bounds = CGRectMake(0, 0, 600, 800);
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        [d sceneDidBecomeActive:s]; batch(w,"s"); HAS("在按 — 指"); HAS("尺寸变化 2");
        batch(w,"b"); batch(w,"e"); HAS("在按 0 指"); HAS("取消 3");
        // Two fingers per batch must use one event timestamp, never two.
        observed(w, "bb", 11.000, 11.002);
        HAS("本次事件到窗口  1 次  均 2.0  峰 2.0 ms"); HAS("相邻移动间隔  —");
        writes = label.writes;
        observed(w, "mm", 11.010, 11.014);
        observed(w, "sm", 11.018, 11.024);
        observed(w, "ss", 14.000, 14.000);
        observed(w, "mm", 15.000, 15.008);
        assert(label.writes == writes);
        observed(w, "es", 15.020, 15.030);
        HAS("在按 1 指"); HAS("本次事件到窗口  5 次  均 6.0  峰 10.0 ms");
        HAS("相邻移动间隔  1 次  均 8.0  峰 8.0 ms");
        observed(w, "c", 15.050, 15.062);
        HAS("在按 0 指"); HAS("6 次  均 7.0  峰 12.0 ms"); HAS("跳过 0");
        observed(w, "m", 16, 16.500); HAS("在按 0 指"); observed(w, "e", 17, 17.500);
        HAS("6 次  均 7.0  峰 12.0 ms");
        // A stationary long press has no movement cadence.
        observed(w, "b", 18, 18.001); observed(w, "e", 24, 24.003);
        HAS("2 次  均 2.0  峰 3.0 ms"); HAS("相邻移动间隔  —");
        observed(w, "b", 25, 25.001);
        observed(w, "m", 25.020, 25.050);
        observed(w, "m", 25.020, 25.051);
        observed(w, "m", 25.019, 25.052);
        observed(w, "m", 26, 25.053);
        observed(w, "m", NAN, 25.054);
        observed(w, "m", 25.055, INFINITY);
        observed(w, "m", 25.060, 25.061);
        observed(w, "e", 25.080, 25.084);
        HAS("跳过 5"); HAS("相邻移动间隔  —"); HAS("4 次  均 9.0  峰 30.0 ms");
        observed(w, "b", 26, 26.003); observed(w, "m", 26.01, 26.011);
        [w resignKeyWindow]; HAS("本次事件到窗口  —");
        delivered = 29; [w becomeKeyWindow];
        observed(w, "m", 29.01, 29.04); observed(w, "e", 29.04, 29.05);
        HAS("本次事件到窗口  —"); HAS("相邻移动间隔  —");
        observed(w, "b", 27, 30); HAS("跳过 1"); HAS("本次事件到窗口  —");
        HAS("在按 — 指");
        observed(w, "m", 30.010, 30.011); observed(w, "c", 30.020, 30.021);
        HAS("在按 — 指"); HAS("跳过 1"); HAS("本次事件到窗口  —");
        [d sceneWillResignActive:s]; [d sceneDidBecomeActive:s];
        observed(w, "b", 31, 31.0); HAS("1 次  均 0.0  峰 0.0 ms");
        g.bounds = CGRectMake(0,0,640,800); [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("本次事件到窗口  —"); HAS("跳过 0");
        // A queued begin from the old size cannot start a new timing sample.
        observed(w, "bb", 30.990, 31.001); HAS("在按 — 指"); HAS("跳过 1");
        observed(w, "mm", 31.010, 31.011); observed(w, "mm", 31.020, 31.021);
        observed(w, "cc", 31.030, 31.031);
        HAS("在按 — 指"); HAS("本次事件到窗口  —"); HAS("相邻移动间隔  —");
        observed(w, "bb", 31.040, 31.041); HAS("在按 2 指"); HAS("跳过 0");
        observed(w, "ec", 31.050, 31.051); HAS("在按 0 指");
        HAS("本次事件到窗口  2 次  均 1.0  峰 1.0 ms");
        observed(w, "b", 32, 32.001); [d sceneDidDisconnect:s]; HAS("在按 — 指");
        HAS("本次事件到窗口  —");
        assert(w.rootViewController.stops == 3);
    }
    return 0;
}
"""


def exercise(folder, work, sanitize=False):
    source = (folder / "Main.m").read_text()
    methods = source[source.index("@interface TouchWindow"):source.index("static UILabel *label")]
    methods += source[source.index("@interface SceneDelegate"):source.index("@interface AppDelegate")]
    code = MODEL.replace("// ACTUAL METHODS", methods)
    binary = work / "phase-test"
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fmodules",
                    "-fmodules-cache-path=" + str(work / "Modules"), "-Wall", "-Wextra", "-Werror",
                    "-O2", *(["-fsanitize=address,undefined"] if sanitize else []),
                    "-x", "objective-c", "-", "-o", binary],
                   input=code, text=True, check=True, env=env, timeout=90)
    subprocess.run([binary], check=True, timeout=10, env=env)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Mac SDK")
class InputSummary(unittest.TestCase):
    def test_phases_geometry_and_focus(self):
        with tempfile.TemporaryDirectory() as tmp:
            exercise(HERE, Path(tmp))


if __name__ == "__main__":
    unittest.main()
