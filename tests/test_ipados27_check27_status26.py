# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay Check27's actual path and power button against local Foundation doubles."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
DEV = Path(os.environ.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer"))
BIN = DEV / "Toolchains/XcodeDefault.xctoolchain/usr/bin"
SDK = DEV / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"

MODEL = r"""
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <assert.h>
#include <math.h>
enum { UISceneActivationStateForegroundActive, UIApplicationStateActive = 0 };
typedef enum { UIDeviceBatteryStateUnknown, UIDeviceBatteryStateUnplugged,
               UIDeviceBatteryStateCharging, UIDeviceBatteryStateFull } UIDeviceBatteryState;
#define UISceneWillDeactivateNotification @"scene"
#define UISceneDidEnterBackgroundNotification @"background"
#define UISceneDidDisconnectNotification @"disconnect"
#define UIApplicationWillResignActiveNotification @"app"
#define UIApplicationDidEnterBackgroundNotification @"sleep"
#define UIWindowDidResignKeyNotification @"lost"
#define UIWindowDidBecomeHiddenNotification @"hidden"
@interface UIWindowScene : NSObject
@property NSInteger activationState;
@end
@implementation UIWindowScene @end
@interface UIWindow : NSObject
@property(strong) UIWindowScene *windowScene;
@property BOOL isKeyWindow, hidden;
@end
@implementation UIWindow @end
@interface View : NSObject
@property(strong) UIWindow *window;
@property(copy) NSString *text;
@property BOOL enabled;
@end
@implementation View @end
static BOOL monitoring, noMonitor;
static int loans, returns, reads, starts, cancels;
static float level;
static UIDeviceBatteryState battery;
static dispatch_block_t onRead;
@interface UIDevice : NSObject
@property BOOL batteryMonitoringEnabled, lowPowerModeEnabled;
@property NSProcessInfoThermalState thermalState;
@property NSInteger applicationState;
@end
static UIDevice *device;
@implementation UIDevice
+ (instancetype)currentDevice { return device; }
+ (instancetype)processInfo { return device; }
+ (instancetype)sharedApplication { return device; }
- (BOOL)batteryMonitoringEnabled { return monitoring; }
- (void)setBatteryMonitoringEnabled:(BOOL)b {
    assert(b != monitoring);
    monitoring = b;
    if (b) ++loans; else ++returns;
}
- (UIDeviceBatteryState)batteryState { assert(monitoring); return battery; }
- (float)batteryLevel {
    assert(monitoring && NSThread.isMainThread);
    ++reads;
    if (onRead) onRead();
    return level;
}
@end
#define UIApplication UIDevice
#define NSProcessInfo UIDevice
typedef NSNumber *nw_path_t;
enum { nw_path_status_invalid, nw_path_status_satisfied, nw_path_status_unsatisfied,
       nw_path_status_satisfiable, nw_interface_type_wifi = 1 };
@interface Monitor : NSObject
@property(copy) void (^update)(nw_path_t);
@property(copy) dispatch_block_t stopped;
@property BOOL mainQueue, cancelled;
@end
@implementation Monitor @end
typedef Monitor *nw_path_monitor_t;
static __weak Monitor *current;
static Monitor *nw_path_monitor_create(void) {
    Monitor *m = noMonitor ? nil : [Monitor new];
    current = m;
    return m;
}
static void nw_path_monitor_set_queue(Monitor *m, dispatch_queue_t q) { m.mainQueue = q == dispatch_get_main_queue(); }
static void nw_path_monitor_set_cancel_handler(Monitor *m, dispatch_block_t b) { m.stopped = b; }
static void nw_path_monitor_set_update_handler(Monitor *m, void (^b)(nw_path_t)) { m.update = b; }
static void nw_path_monitor_start(Monitor *m) {
    assert(m.mainQueue && m.stopped && m.update && starts == cancels);
    ++starts;
}
static void nw_path_monitor_cancel(Monitor *m) {
    assert(NSThread.isMainThread && !m.cancelled);
    m.cancelled = YES; ++cancels; m.stopped(); // force a synchronous cancellation callback
}
static int nw_path_get_status(nw_path_t p) { return p.intValue >> 4; }
static bool nw_path_uses_interface_type(nw_path_t p, int type) { assert(type == 1); return p.intValue & 1; }
static bool nw_path_has_ipv4(nw_path_t p) { return p.intValue & 2; }
static bool nw_path_has_ipv6(nw_path_t p) { return p.intValue & 4; }
static bool nw_path_has_dns(nw_path_t p) { return p.intValue & 8; }
#import "Check27Power.h"
#define TB_CHECK_PATH_IMPLEMENTATION
#import "CheckPath27.h"
#undef NSProcessInfo
// SUMMARY
@interface Page : NSObject
- (void)viewWillDisappear:(BOOL)animated;
@end
@implementation Page
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
@end
@interface Controller : Page {
@public View *_power, *_route, *_observe;
    BOOL _powerPendingOrShown;
    TBCheckPath27 *_path;
    __weak UIWindow *_vtWindow, *_textWindow, *_previewWindow;
    id _link;
}
@property BOOL running, previewing;
@property(strong) NSProgress *vtRun;
@property(strong) View *viewIfLoaded;
@end
@implementation Controller
- (void)install {
    // REGISTRATION
}
- (void)stopPreview:(NSString *)s { (void)s; }
- (void)stopVT:(NSString *)s { (void)s; }
- (void)stopText:(NSString *)s { (void)s; }
- (void)finish:(NSString *)s { (void)s; }
- (void)endDragSample:(NSString *)s { (void)s; }
// BUTTON
@end

static Controller *c;
static UIWindow *w;
static Monitor *begin(void) {
    int prior = starts;
    [c observeOnce]; [c observeOnce];
    assert(starts == prior+1 && current && !current.cancelled && c->_path && !c->_observe.enabled);
    assert([c->_route.text containsString:@"正在读取"]);
    return current;
}
static void idle(void) {
    assert(c->_observe.enabled && !c->_path && starts == cancels && loans == returns);
}
#define ROUTE(s) assert([c->_route.text containsString:@s])
#define POWER(s) assert([c->_power.text containsString:@s])
static void power(void) {
    int prior = reads;
    w.isKeyWindow = NO; [c observeOnce]; w.isKeyWindow = YES;
    w.hidden = YES; [c observeOnce]; w.hidden = NO;
    w.windowScene.activationState = 1; [c observeOnce]; w.windowScene.activationState = 0;
    c.running = YES; [c observeOnce]; c.running = NO;
    c->_link = @1; [c observeOnce]; c->_link = nil;
#if CHECK27_PREVIEW
    c.previewing = YES; [c observeOnce]; c.previewing = NO;
    c.vtRun = [NSProgress discreteProgressWithTotalUnitCount:2]; [c observeOnce]; c.vtRun = nil;
#endif
    idle(); assert(reads == prior);
    onRead = ^{ [c observeOnce]; assert(!Check27PowerSnapshot(w)); };
    begin().update(@31); idle(); onRead = nil;
    assert(reads == prior+1 && loans == 1 && !monitoring);
    POWER("电量 65%"); POWER("正在充电"); POWER("热状态 正常");
    monitoring = YES; level = NAN; device.thermalState = (NSProcessInfoThermalState)99;
    device.lowPowerModeEnabled = YES;
    begin().update(@31); idle();
    POWER("电量 缺测"); POWER("热状态 缺测"); POWER("低电量模式 开启"); assert(monitoring && loans == 1);
    monitoring = NO; level = 1; battery = (UIDeviceBatteryState)99;
    begin().update(@31); idle(); POWER("电池状态 缺测"); POWER("电量 缺测");
    battery = UIDeviceBatteryStateCharging;
    onRead = ^{ battery = UIDeviceBatteryStateFull; };
    begin().update(@31); idle(); onRead = nil; POWER("电池状态 缺测");
    NSString *saved = c->_power.text;
    onRead = ^{ w.hidden = YES; };
    [c observeOnce]; idle(); onRead = nil; w.hidden = NO;
    assert(!monitoring && ![saved isEqual:c->_power.text]); POWER("已过期");
    begin().update(@31); idle(); POWER("电量 100%"); POWER("已充满");
}
static void snapshotLifetime(void) {
    level = .99f;
    for (int n=0;n<4;n++) {
        battery = UIDeviceBatteryStateCharging;
        Monitor *old = begin();
        old.update(@31); idle(); POWER("不自动刷新"); POWER("正在充电");
        ROUTE("不自动刷新"); ROUTE("Wi-Fi 是");
        battery = UIDeviceBatteryStateUnplugged;
        const int before = reads, requests = starts;
        [NSNotificationCenter.defaultCenter postNotificationName:UIWindowDidResignKeyNotification object:[UIWindow new]];
        POWER("正在充电"); ROUTE("Wi-Fi 是");
        void (^interrupt)(void) = ^{
            if (n == 0) [c inactive];
            else if (n == 3) [c viewWillDisappear:YES];
            else {
                NSString *name = n == 1 ? UIWindowDidResignKeyNotification : UIWindowDidBecomeHiddenNotification;
                [NSNotificationCenter.defaultCenter postNotificationName:name object:w];
            }
        };
        interrupt();
        idle(); POWER("已过期");
        old.update(@31); old.stopped();
        ROUTE("重新点按"); assert(![c->_route.text containsString:@"Wi-Fi"]);
        assert(![c->_power.text containsString:@"正在充电"] && reads==before && starts==requests);
        begin().update(@32); idle(); POWER("电池供电"); POWER("电量 99%"); ROUTE("暂无可用路径");
        // A synchronous notification can run and return to the same scene
        // while batteryLevel is on the stack. Do not publish or start a path.
        battery = UIDeviceBatteryStateCharging;
        onRead = interrupt;
        [c observeOnce]; onRead = nil;
        idle(); POWER("已过期");
        ROUTE("重新点按"); assert(![c->_route.text containsString:@"暂无可用路径"]);
        assert(!monitoring && starts==requests+1 && reads==before+2);
        begin().update(@31); idle(); POWER("正在充电"); ROUTE("Wi-Fi 是");
    }
}
static void paths(void) {
    NSArray *states = @[@"系统路径信息缺测", @"有可用路径", @"暂无可用路径", @"按需连接"];
    for (int status=0; status<=3; ++status) for (int bits=0; bits<16; ++bits) {
        Monitor *m = begin();
        m.update(@(status*16 + bits)); idle();
        NSString *s = c->_route.text;
        assert([s containsString:states[status]]);
        if (status) {
            assert([s containsString:bits&1 ? @"Wi-Fi 是" : @"Wi-Fi 否"]);
            assert([s containsString:bits&2 ? @"IPv4 支持" : @"IPv4 不支持"]);
            assert([s containsString:bits&4 ? @"IPv6 支持" : @"IPv6 不支持"]);
            assert([s containsString:bits&8 ? @"DNS 配置 有" : @"DNS 配置 无"]);
        } else assert(![s containsString:@"Wi-Fi"]);
        m.update(@31); m.stopped(); assert([s isEqual:c->_route.text]);
    }
    noMonitor = YES; [c observeOnce]; idle(); noMonitor = NO; ROUTE("路径信息缺测");
    begin().update(@999); idle(); ROUTE("路径信息缺测");
    begin().stopped(); idle(); ROUTE("路径信息缺测");
    Monitor *old = begin();
    [c inactive]; idle(); ROUTE("中止");
    Monitor *next = begin();
    old.update(@31); old.stopped(); ROUTE("正在读取"); assert(!c->_observe.enabled);
    [c cancelPath]; [c cancelPath]; next.update(@31); idle(); ROUTE("中止");
    begin();
    [NSNotificationCenter.defaultCenter postNotificationName:UISceneWillDeactivateNotification object:w.windowScene];
    idle(); ROUTE("未激活"); POWER("已过期");
    Monitor *leaving = begin();
    [c viewWillDisappear:YES]; idle(); ROUTE("中止");
    Monitor *fresh = begin();
    leaving.update(@31); leaving.stopped(); ROUTE("正在读取");
    fresh.update(@32); idle(); ROUTE("暂无可用路径");
    begin().update(@31); idle(); ROUTE("Wi-Fi 是");
}
static int focus(void) {
    const char *cases[] = {"resign then regain", "hide then reveal", "not key", "hidden",
                           "scene replaced", "window replaced"};
    int failures = 0;
    for (int n=0; n<6; ++n) {
        UIWindowScene *scene = w.windowScene;
        Monitor *m = begin();
        NSString *note = n == 0 ? UIWindowDidResignKeyNotification : UIWindowDidBecomeHiddenNotification;
        [NSNotificationCenter.defaultCenter postNotificationName:note object:[UIWindow new]];
        assert(!m.cancelled);
        if (n == 0 || n == 2) w.isKeyWindow = NO;
        else if (n == 1 || n == 3) w.hidden = YES;
        else if (n == 4) w.windowScene = [UIWindowScene new];
        else {
            UIWindow *other = [UIWindow new];
            other.isKeyWindow = YES; other.windowScene = scene; c.viewIfLoaded.window = other;
        }
        if (n < 2) {
            [NSNotificationCenter.defaultCenter postNotificationName:note object:w];
            w.isKeyWindow = YES; w.hidden = NO; // regain focus before the stale update
        }
        BOOL prompt = n >= 2 || m.cancelled;
        m.update(@31); idle();
        if (!prompt || ![c->_route.text containsString:@"中止"]) {
            fprintf(stderr, "stale path (%s)\n", cases[n]); ++failures;
        }
        w.isKeyWindow = YES; w.hidden = NO; w.windowScene = scene; c.viewIfLoaded.window = w;
    }
    return failures;
}
int main(void) {
    @autoreleasepool {
        device = [UIDevice new]; level = .65f; battery = UIDeviceBatteryStateCharging;
        w = [UIWindow new]; w.windowScene = [UIWindowScene new]; w.isKeyWindow = YES;
        c = [Controller new]; c.viewIfLoaded = [View new]; c.viewIfLoaded.window = w;
        c->_power = [View new]; c->_route = [View new]; c->_observe = [View new]; c->_observe.enabled = YES;
        [c install]; power(); snapshotLifetime(); paths();
        int failures = focus();
        Monitor *silent = begin();
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:2.15]];
        silent.update(@31); idle(); ROUTE("两秒内");
        Monitor *retired = begin(); __weak Controller *weak = c; c = nil;
        retired.update(@31); assert(!weak && retired.cancelled && starts == cancels);
        return failures != 0;
    }
}
"""


def exercise(folder, work, preview):
    source = (folder / "Main.m").read_text()
    summary = source[source.index("static NSString *pathSummary("):source.index("@interface Controller")]
    button = source[source.index("- (void)cancelPath {"):source.index("- (void)finish:")]
    leave = source.index("- (void)viewWillDisappear:")
    button += source[leave:source.index("- (void)dealloc", leave)]
    button += source[source.index("- (void)inactive {"):source.index("@end", source.index("- (void)inactive {"))]
    load = source[source.index("- (void)viewDidLoad {"):source.index("- (void)viewDidAppear:")]
    registration = [line for line in load.splitlines() if "NSNotificationCenter *center" in line
                    or "@selector(windowLost:)" in line]
    code = MODEL.replace("// SUMMARY", summary).replace("// BUTTON", button).replace(
        "// REGISTRATION", "\n".join(registration))
    build_and_replay(code, folder, work, preview)


def build_and_replay(code, folder, work, preview):
    for name in ("UIKit", "Network"):
        (work / name).mkdir(exist_ok=True)
        (work / name / (name + ".h")).write_text("// Declarations supplied by the replay.\n")
    binary = work / "local"
    env = dict(os.environ, TMPDIR=str(work), HOME=str(work))
    env.pop("SDKROOT", None)
    subprocess.run([BIN / "clang", "-isysroot", SDK, "-Wall", "-Wextra", "-Werror", "-fobjc-arc",
                    "-fblocks", "-fno-modules", "-O2", "-I", work, "-I", folder, "-framework", "Foundation",
                    f"-DCHECK27_PREVIEW={preview}", "-x", "objective-c", "-", "-o", binary],
                   input=code, text=True, env=env, timeout=60, check=True)
    libs = subprocess.check_output([BIN / "otool", "-L", binary], env=env, text=True, timeout=10)
    refs = subprocess.check_output([BIN / "nm", "-u", binary], env=env, text=True, timeout=10)
    if ("Foundation.framework" not in libs or not refs.strip()
            or re.search(r"(UIKit|Network|VideoToolbox|AVFoundation|AudioToolbox)\.framework", libs)
            or re.search(r"_nw_|_VTDecompression|_OBJC_CLASS_\$_(UI|NSProcessInfo)", refs)):
        raise AssertionError("Missing local path, power or UI stand-ins")
    subprocess.run([binary], env=env, timeout=10, check=True)


@unittest.skipUnless(sys.platform == "darwin" and SDK.is_dir(), "requires macOS SDK")
class ButtonReplay(unittest.TestCase):
    def test_power_and_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            for preview in (0, 1):
                with self.subTest(preview=preview):
                    exercise(HERE, Path(tmp), preview)


if __name__ == "__main__":
    unittest.main()
