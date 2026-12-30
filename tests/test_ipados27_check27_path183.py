# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the manual dual-path controller with in-memory paths, monitors and clock."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import re
import runpy
import sys
import tempfile
import unittest

BASE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = BASE["HERE"]
VERIFY = runpy.run_path(str(HERE / "verify.py"))

DOUBLES = r"""
static BOOL hot, noWifi;
static __weak Monitor *wireless;
static Monitor *nw_path_monitor_create_with_type(int type) {
    assert(type == nw_interface_type_wifi);
    Monitor *m = noWifi ? nil : [Monitor new];
    wireless = m;
    return m;
}
static double now;
static double CACurrentMediaTime(void) { return now; }
static BOOL cool(void) { return !hot; }
static dispatch_block_t onMain;
static void enqueue(dispatch_queue_t q, dispatch_block_t b) {
    assert(q == dispatch_get_main_queue() && !onMain);
    onMain = [b copy];
}
enum { UIControlStateNormal = 0 };
@interface Alarm : NSObject
@property double due;
@property BOOL invalid;
@property(copy) void (^fire)(Alarm *);
@end
@implementation Alarm
+ (Alarm *)timerWithTimeInterval:(double)t repeats:(BOOL)repeats block:(void (^)(Alarm *))block {
    assert(t > 0 && t <= 12 && !repeats);
    Alarm *alarm = [Alarm new]; alarm.due = now + t; alarm.fire = block; return alarm;
}
- (void)invalidate { self.invalid = YES; }
@end
static __weak Alarm *pending;
@interface RunLoop : NSObject @end
@implementation RunLoop
+ (RunLoop *)mainRunLoop { return [RunLoop new]; }
- (void)addTimer:(Alarm *)alarm forMode:(NSString *)mode {
    assert([mode isEqual:NSRunLoopCommonModes]);
    pending = alarm;
}
@end
#define CHECK27_PATH183 1
#define NSTimer Alarm
#define NSRunLoop RunLoop
#import "CheckPath183.h"
#undef NSRunLoop
#undef NSTimer
#define dispatch_async enqueue
"""

CASES = r"""
#define HAS(s) [c->_watchText183.text containsString:@s]
static void idle(void) {
    assert(!c->_watch183 && c->_observe.enabled && starts == cancels);
}
static void begin(void) {
    idle();
    int before = starts;
    [c togglePath183];
    assert(c->_watch183 && !c->_observe.enabled && [c->_watchButton183.text isEqual:@"停止观察"]);
    assert(starts == before + !noWifi + !noMonitor && pending.due == now + 2);
    [c observeOnce];
    assert(!c->_path && !reads);
}
static void fireAt(double t) {
    Alarm *alarm = pending; assert(alarm && !alarm.invalid);
    now = t; alarm.fire(alarm);
}
// Exhaust every length-five trace. The oracle uses adjacent, deduplicated
// symbols and an explicit break for on-demand, invalid and mismatched paths.
static void traces(void) {
    const int input[] = {16, 17, 32, 48, 0};
    for (int restricted = 0; restricted < 2; ++restricted) {
        for (int bits = 0; bits < 3125; ++bits) {
            TBPathLane183 lane = {0};
            char chain[6] = {0};
            int n = 0, value = bits;
            for (int step = 0; step < 5; ++step, value /= 5) {
                int k = value % 5;
                TBPathUpdate183(&lane, restricted, @(input[k]));
                char sym = k == 2 ? 'U' : (k == 1 || (!k && !restricted)) ? 'S' : 'X';
                if (!n || chain[n-1] != sym) chain[n++] = sym;
            }
            assert(lane.lost == (strstr(chain, "SU") != NULL));
            assert(lane.recovered == (strstr(chain, "SUS") != NULL));
            assert(lane.becameAvailable == (!strncmp(chain, "US", 2) || strstr(chain, "XUS")));
            assert(lane.gap == (strchr(chain, 'X') != NULL));
        }
    }
    puts("6250 synthetic per-monitor state traces matched");
}
static void paths(void) {
    // High nibble: satisfied, unsatisfied, satisfiable. Low bit: uses Wi-Fi.
    begin();
    current.update(@16); wireless.update(@32);
    assert(HAS("默认路径　可用，未使用 Wi-Fi") && HAS("限定 Wi-Fi　无可用路径") && !HAS("曾"));
    current.update(@17); wireless.update(@17);
    assert(HAS("默认路径　可用，使用 Wi-Fi\n") && HAS("曾由无到有") && !HAS("曾丢失"));
    wireless.update(@17); wireless.update(@32); wireless.update(@32);
    assert(HAS("曾丢失") && !HAS("恢复"));
    current.update(@16); assert(!HAS("恢复"));
    wireless.update(@17); assert(HAS("曾丢失后恢复"));
    fireAt(2); assert(pending.due == 12);
    fireAt(12); idle(); assert(HAS("已结束") && HAS("恢复"));
    [c inactive]; assert(!HAS("恢复") && HAS("重新点按"));
    begin();
    current.update(@17); current.update(@32); current.update(@48);
    assert(HAS("按需") && !HAS("恢复")); current.update(@17);
    wireless.update(@17); wireless.update(@32); wireless.update(@16);
    assert(HAS("限定 Wi-Fi　状态无效，缺测"));
    wireless.update(@17);
    assert(HAS("状态不连续") && !HAS("恢复") && !HAS("曾由无到有"));
    wireless.update(@32); wireless.update(@0); wireless.update(@17);
    assert(!HAS("恢复"));
    [c togglePath183]; idle(); assert(HAS("手动停止"));
}
static void timing(void) {
    now = 20; begin();
    Monitor *old = current; Alarm *prior = pending;
    now = 21.999; wireless.update(@32);
    now = 22; old.update(@16); // Deliver before the overdue timer.
    assert(old.cancelled && !wireless.cancelled && HAS("默认路径　首个回调超时，缺测"));
    fireAt(22.1); assert(pending.due == 32.);
    old.update(@17); wireless.update(@17); assert(HAS("曾由无到有") && HAS("超时"));
    wireless.update(@32);
    now = 32; wireless.update(@17); // No recovery at the observation deadline.
    idle(); assert(HAS("已结束") && !HAS("恢复"));
    begin(); prior.fire(prior); old.update(@17); assert(!HAS("曾") && HAS("等待"));
    fireAt(33); assert(pending.due == 34); // Early alarm is rescheduled.
    fireAt(34); idle(); assert(HAS("默认路径　首个回调超时") && HAS("限定 Wi-Fi　首个回调超时"));
    begin(); current.update(@32); fireAt(36);
    assert(HAS("限定 Wi-Fi　首个回调超时") && !current.cancelled);
    current.update(@16); assert(HAS("曾由无到有"));
    fireAt(46); idle();
    begin(); Monitor *stopped = wireless; now = 48;
    stopped.cancelled = YES; ++cancels; stopped.stopped(); // Never cancel a stopped monitor twice.
    idle(); assert(HAS("限定 Wi-Fi　首个回调超时"));
}
static void failures(void) {
    noWifi = YES; noMonitor = YES; [c togglePath183]; idle(); assert(HAS("观察不可用") && !HAS("超时"));
    noMonitor = NO; begin(); assert(HAS("限定 Wi-Fi　观察不可用"));
    current.update(@16); [c togglePath183]; idle();
    noWifi = NO; noMonitor = YES; begin(); assert(HAS("默认路径　观察不可用"));
    wireless.update(@17); [c togglePath183]; idle();
    noMonitor = NO; begin();
    Monitor *m = wireless; m.update(@17); m.cancelled = YES; ++cancels; m.stopped();
    m.update(@32); m.update(@17); current.update(@16);
    assert(HAS("限定 Wi-Fi　观察不可用") && !HAS("恢复"));
    [c togglePath183]; idle();
}
static void lifecycle(void) {
    int prior = starts;
    hot = YES; [c togglePath183]; hot = NO;
    c.running = YES; [c togglePath183]; c.running = NO;
    c->_resume = @1; [c togglePath183]; c->_resume = nil;
    c->_link = @1; [c togglePath183]; c->_link = nil;
    w.hidden = YES; [c togglePath183]; w.hidden = NO;
    device.applicationState = 1; [c togglePath183]; device.applicationState = 0;
    assert(starts == prior); idle();
    begin(); Monitor *m = current; Alarm *old = pending;
    [NSNotificationCenter.defaultCenter postNotificationName:UIWindowDidResignKeyNotification object:w];
    idle(); assert(m.cancelled && old.invalid);
    begin(); old.fire(old); m.update(@16); m.stopped(); assert(HAS("等待") && !HAS("可用"));
    w.windowScene = [UIWindowScene new]; current.update(@17); idle(); assert(HAS("中止"));
    begin(); device.applicationState = 1; wireless.update(@17); idle(); device.applicationState = 0;
    begin(); [c viewWillDisappear:NO]; idle();
    begin(); [c inactive]; idle();
    begin(); [c cancelPath]; idle();
    begin(); hot = YES; [c imageThermal:nil]; assert(onMain); onMain(); onMain = nil; idle(); hot = NO;
    begin(); hot = YES; [c imageThermal:nil]; hot = NO;
    [c togglePath183]; idle(); begin(); onMain(); onMain = nil;
    assert(c->_watch183 && !c->_observe.enabled); // The previous thermal event cannot stop a new session.
    [c togglePath183]; idle();
    begin(); hot = YES; wireless.update(@17); idle(); hot = NO;
    begin(); __weak Controller *owner = c; __weak TBPathWatch183 *watch = c->_watch183;
    Monitor *a = current, *b = wireless; Alarm *timer = pending;
    c = nil; a.update(@17); b.update(@32); timer.fire(timer);
    assert(!owner && !watch && a.cancelled && b.cancelled && timer.invalid && starts == cancels);
}
int main(void) {
    @autoreleasepool {
        device = [UIDevice new];
        w = [UIWindow new]; w.windowScene = [UIWindowScene new]; w.isKeyWindow = YES;
        c = [Controller new]; c.viewIfLoaded = [View new]; c.viewIfLoaded.window = w;
        c->_observe = [View new]; c->_observe.enabled = YES; c->_jobs = dispatch_group_create();
        c->_watchText183 = [View new]; c->_watchButton183 = [View new];
        [c install]; assert(!starts); traces(); paths(); timing(); failures(); lifecycle();
        printf("synthetic monitor starts=%d cancels=%d, no real path subscriptions\n", starts, cancels);
    }
}
"""


def replay_source():
    src = (HERE / "Main.m").read_text()

    def section(start, end):
        first = src.index(start)
        return src[first:src.index(end, first)]

    hooks = section("- (BOOL)resumeIdle {", "- (void)toggleResume {")
    hooks += section("#ifdef CHECK27_PATH183\n- (BOOL)pathWindow183:", "- (void)finish:")
    hooks += section("- (void)imageThermal:", "- (void)check {")
    hooks += section("- (void)viewWillDisappear:", "- (void)dealloc")
    hooks += section("- (void)inactive {", "@end")
    install = [s for s in section("- (void)viewDidLoad {", "- (void)viewDidAppear:").splitlines()
               if "NSNotificationCenter *center" in s or "@selector(windowLost:)" in s]
    # Extend the established one-monitor doubles, preserving their cancellation re-entry.
    model = BASE["MODEL"].split("static Monitor *begin(void) {", 1)[0]
    substitutions = {
        "@property BOOL enabled;": "@property BOOL enabled, dragging, decelerating;",
        "@implementation View @end": """@implementation View
- (void)setTitle:(NSString *)s forState:(int)state { assert(!state); self.text = s; }
@end""",
        "starts == cancels": "starts - cancels < 2",
        "// SUMMARY": DOUBLES + section("static NSString *pathSummary(", "@interface Controller"),
        "    id _link;": """    id _link, _resume, _present;
    View *_presentScroll, *_watchText183, *_watchButton183;
    TBPathWatch183 *_watch183;
    dispatch_group_t _jobs;""",
        "@property BOOL running, previewing;": """@property BOOL running, previewing;
@property(strong) NSProgress *textRun, *imageRun;
@property(atomic, strong) TBPathWatch183 *watch183;""",
        "// REGISTRATION": "\n".join(install),
        "// BUTTON": hooks,
    }
    for key, value in substitutions.items():
        if model.count(key) != 1:
            raise AssertionError(f"Cannot extend the status26 fixture at {key}")
        model = model.replace(key, value)
    return model + CASES


class PathWatch183(unittest.TestCase):
    def test_separate_configuration(self):
        parse = VERIFY["parse_options"]
        self.assertFalse(parse([]).path_watch)
        self.assertTrue(parse(["--path-watch"]).path_watch)
        for flag in ["--host-test", "--reference", "--preview", "--preview-local", "--preview-neon"]:
            with self.subTest(flag=flag), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                parse(["--path-watch", flag])
        for wrong in [dict(mac=True), dict(mac=False, preview=HERE), dict(mac=False, metal=True)]:
            with self.assertRaises(ValueError):
                VERIFY["build"](None, path_watch=True, **wrong)
        header = (HERE / "CheckPath183.h").read_text()
        self.assertEqual(set(re.findall(r"\b(nw_\w+)\(", header)), {
            "nw_path_monitor_create", "nw_path_monitor_create_with_type", "nw_path_monitor_set_queue",
            "nw_path_monitor_set_cancel_handler", "nw_path_monitor_set_update_handler", "nw_path_monitor_start",
            "nw_path_monitor_cancel", "nw_path_uses_interface_type"})
        self.assertNotRegex(header, r"NSURL|SCNetwork|CNCopy|NEHotspot|NSFile|NSUserDefaults|socket\(|connect\(")

    @unittest.skipUnless(sys.platform == "darwin" and BASE["SDK"].is_dir(), "requires macOS SDK")
    def test_production_watch_and_controller(self):
        with tempfile.TemporaryDirectory() as tmp:
            BASE["build_and_replay"](replay_source(), HERE, Path(tmp), 0)


if __name__ == "__main__":
    unittest.main()
