# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the iOS controller's drag metrics with synthetic CA time, screens and links."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

FOCUS = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_drag51.py")))
HOST, HERE = FOCUS["HOST"], FOCUS["HERE"]

CASES = r"""
static Controller *begin(NSInteger cap) {
    Controller *c = [Controller new];
    c.viewIfLoaded = [Fake new];
    Fake *w = c.viewIfLoaded.window = [Fake new];
    w.windowScene = [Fake new];
    w.windowScene.screen = [Fake new];
    w.windowScene.screen.maximumFramesPerSecond = cap;
    w.isKeyWindow = YES;
    c->_timing = [Fake new];
    now = 100; hot = NO; delay = 0;
    [c scrollViewWillBeginDragging:nil];
    assert(c->_link && deadline && c->_drag.start == now);
    return c;
}
static void step(Controller *c, double t, double target, double entry) {
    now = entry;
    c->_link.timestamp = t;
    c->_link.targetTimestamp = target;
    [c tick:c->_link];
}
#define SHOW(s) assert([c->_timing.text containsString:@s])
static void fixed(unsigned hz) {
    Controller *c = begin(165);
    NSString *prior = c->_timing.text;
    delay = .02; // Entry is sampled before the slow thermal predicate.
    for (unsigned i = 0; i <= hz; ++i) {
        double t = 100. + (double)i / hz;
        step(c, t, t + 1./hz, t + .001);
        assert([prior isEqual:c->_timing.text]);
    }
    [c scrollViewDidEndDragging:nil willDecelerate:NO];
    assert(c->_frames.intervals == hz && c->_drag.targets == hz+1);
    assert(c->_drag.entryPairs == hz && c->_drag.entryOver10 == (hz == 60 ? 60 : 0));
    assert(!c->_drag.entryOver20 && !c->_drag.entryOver50);
    assert(fabs(c->_drag.longestEntryMs - 1000./hz) < .000001);
    assert(!c->_drag.late && !c->_drag.ignored && !c->_drag.invalidTarget);
    assert(fabs(c->_frames.totalMs - 1000.) < .0001);
    assert(fabs(c->_drag.minSlot - 1./hz) < 1e-12 && fabs(c->_drag.maxSlot - 1./hz) < 1e-12);
    assert(c->_drag.over10 == (hz == 60 ? 60 : 0) && !c->_frames.over20 && !c->_drag.over50);
    SHOW("仅计回调"); SHOW("本屏上限 165 Hz");
    if (hz == 60) SHOW("目标间隔 16.7 ms");
    if (hz == 120) SHOW("目标间隔 8.3 ms");
    if (hz == 165) SHOW("目标间隔 6.1 ms");
    printf("%s\n", c->_timing.text.UTF8String);
    deadline = nil;
}
static void entryPacing(void) {
    // Identical reference stamps and zero missed targets can hide uneven main-thread delivery.
    for (int jitter = 0; jitter < 2; ++jitter) {
        Controller *c = begin(165);
        for (int i = 0; i <= 20; ++i) {
            double stamp = 100. + i/165.;
            step(c, stamp, stamp + 1./165., stamp + (jitter && i%2 ? .0059 : .0001));
        }
        [c scrollViewDidEndDragging:nil willDecelerate:NO];
        assert(!c->_drag.late && !c->_drag.over10 && c->_frames.intervals == 20);
        assert(c->_drag.entryPairs == 20 && c->_drag.entryOver10 == (jitter ? 10 : 0));
        assert(!c->_drag.entryOver20 && !c->_drag.entryOver50);
        if (jitter) { SHOW("主线程入口 20 段 · 最长 11.86 ms"); SHOW("各 10/0/0 次"); }
        else SHOW("主线程入口 20 段 · 最长 6.06 ms");
        deadline = nil;
    }
    Controller *c = begin(120);
    double t = 100.;
    step(c, t, t+.004, t+.001);
    const double gaps[] = {.010, .010000001, .020, .020000001, .050, .050000001};
    for (int i = 0; i < 6; ++i) {
        t += gaps[i];
        step(c, t, t+.004, t+.001);
    }
    [c scrollViewDidEndDragging:nil willDecelerate:YES];
    [c scrollViewDidEndDecelerating:nil];
    assert(c->_drag.entryPairs == 6 && c->_drag.entryOver10 == 5);
    assert(c->_drag.entryOver20 == 3 && c->_drag.entryOver50 == 1);
    deadline = nil;
}
static void entryBoundaries(void) {
    Controller *c = begin(120);
    Fake *old = c->_link;
    step(c, 100., 100.01, 100.001);
    [c scrollViewWillBeginDragging:nil];
    step(c, 100.010, 100.020, 100.011);
    assert(!c->_drag.entryPairs && !c->_frames.intervals);
    [c tick:old];
    step(c, 100.020, 100.030, 100.021);
    assert(!c->_drag.entryPairs && c->_frames.intervals == 1);
    step(c, 100.030, NAN, 100.031);
    step(c, 100.040, 100.050, 100.041);
    step(c, 100.040, 100.050, 100.042); // Repeated stamp.
    step(c, 100.050, 100.065, 100.061);
    step(c, 100.060, 100.070, 100.061); // Equal entry time, valid reference stamp.
    step(c, 100.070, 100.080, 100.071);
    assert(!c->_drag.entryPairs);
    step(c, 100.080, 100.090, 100.081);
    step(c, 100.090, 100.100, 108.1);
    assert(!c->_link && c->_drag.entryPairs == 1 && c->_drag.longestEntryMs == 10.);
    assert(c->_frames.intervals == 7 && c->_drag.targets == 7 && !c->_drag.late);
    assert(c->_drag.ignored == 1 && c->_drag.invalidTarget == 1);
    SHOW("主线程入口 1 段 · 最长 10.00 ms");
    deadline = nil;
}
static void variable(void) {
    Controller *c = begin(120);
    step(c, 100., 100.01, 100.01); // Exact target is on time.
    step(c, 100.01, 100.03, 100.031);
    step(c, 100.03, 100.04, 100.0415);
    step(c, 100.08, 100.10, 100.081);
    step(c, 100.131, 100.141, 100.140);
    [c scrollViewDidEndDragging:nil willDecelerate:YES];
    assert(c->_link);
    [c scrollViewDidEndDecelerating:nil];
    assert(c->_drag.targets == 5 && c->_drag.late == 2 && fabs(c->_drag.worstLate-.0015)<1e-10);
    assert(c->_drag.over10 == 3 && c->_frames.over20 == 2 && c->_drag.over50 == 1);
    SHOW("目标间隔 10.0–20.0 ms"); SHOW("迟到 2/5"); SHOW("最迟 1.50 ms");
    SHOW("最长 51.0 ms"); SHOW("各 3/2/1 次");
    printf("%s\n", c->_timing.text.UTF8String);
    deadline = nil;
}
static void invalid(void) {
    Controller *c = begin(0);
    step(c, NAN, 100.01, 100.);
    step(c, 99., 100., 99.99);
    step(c, 91., 100., 100.);
    step(c, 100., 100.1, NAN);
    step(c, 100.1, 100.2, 100.);
    step(c, 100., 100., 100.01); // Keep timestamp, discard only target.
    step(c, 100., 100.2, 100.01);
    step(c, 99.99, 100.1, 100.01);
    step(c, 100.001, 100.1, 100.005);
    step(c, 100.01, 100., 100.02);
    step(c, 100.02, NAN, 100.03);
    step(c, 100.03, INFINITY, 100.04);
    step(c, 100.04, 108.05, 100.05);
    assert(c->_drag.ignored == 8 && c->_drag.invalidTarget == 5 && !c->_drag.targets);
    assert(c->_frames.intervals == 4 && c->_frames.maxMs == 10 && !c->_drag.over10);
    deadline(); deadline = nil;
    SHOW("本屏上限未知"); SHOW("目标间隔与迟到次数缺测"); SHOW("跳过 8 次，目标无效 5 次");
    c = begin(60);
    step(c, 99., 100., 100.);
    step(c, 107.01, 107.02, 107.01);
    assert(c->_drag.ignored == 1 && !c->_frames.intervals && c->_frames.last == 107.01);
    deadline(); deadline = nil;
    c = begin(60);
    // Only callbacks with both interval endpoints in the drag window count.
    step(c, 99., 99.016, 100.001);
    step(c, 99.999, 100.015, 100.002);
    assert(c->_drag.ignored == 2 && !c->_frames.last && !c->_drag.targets);
    step(c, 100., 100.016, 100.003);
    step(c, 100.016, 100.032, 100.017);
    assert(c->_drag.targets == 2 && !c->_drag.late);
    assert(c->_frames.intervals == 1 && c->_frames.maxMs == 16 && !c->_frames.over20);
    deadline(); deadline = nil;
}
#if CHECK27_PREVIEW
static void stillFocus(void) {
    Controller *c = begin(165);
    Fake *window = c.viewIfLoaded.window;
    c->_vtStill = [Fake new];
    c->_vtStill.window = window;
    c->_vtStill.image = [NSObject new];
    [c windowLost:[NSNotification notificationWithName:@"other" object:[Fake new]]];
    assert(c->_vtStill.image && !c->_vtStill.hidden && c->_link);
    [c windowLost:[NSNotification notificationWithName:@"own" object:window]];
    assert(!c->_vtStill.image && c->_vtStill.hidden && !c->_link);
    deadline = nil;
}
#endif
static void stops(void) {
    Controller *c = begin(120);
    Fake *old = c->_link;
    dispatch_block_t expired = deadline;
    [c scrollViewWillBeginDragging:nil];
    assert(old.stops == 1 && c->_link != old);
    hot = YES; expired(); [c tick:old];
    assert(c->_link && !c->_drag.targets);
    step(c, 100., 100.01, 100.005);
    assert(!c->_link && !c->_drag.targets);
    SHOW("温控中止"); SHOW("间隔样本不足"); SHOW("主线程入口间隔缺测");
    [c scrollViewWillBeginDragging:nil];
    assert(!c->_link);
    c = begin(120);
    step(c, 100., 100.01, 100.);
    step(c, 107.99, 108.01, 108.); // Queued timeout has not run yet.
    assert(!c->_link && c->_drag.targets == 1 && !c->_frames.intervals);
    SHOW("达到时限");
    c = begin(120);
    c.viewIfLoaded.window.windowScene.screen = [Fake new];
    step(c, 100., 100.01, 100.);
    assert(!c->_link && !c->_drag.targets);
    SHOW("屏幕切换");
    deadline = nil;
}
int main(void) {
    @autoreleasepool {
        for (int i = 0; i < 4; ++i) assert(!replay(i));
#if CHECK27_PREVIEW
        stillFocus();
#endif
        fixed(60); fixed(120); fixed(165); entryPacing(); entryBoundaries(); variable(); invalid(); stops();
    }
}
"""


def controller():
    # Import Foundation before selecting the iOS branch in the extracted methods.
    code = FOCUS["controller"]().split("int main(void)")[0]
    source = (HERE / "Main.m").read_text()
    first = source.index("- (void)clearVTStill {")
    clear = source[first:source.index("\n}", first) + 2]
    for old, new in (
        ("@implementation Controller", "@implementation Controller\n" + clear),
        ("Fake *_timing,", "Fake *_present, *_vtStill, *_timing,"),
        ("@implementation Fake", "@implementation Fake\n- (void)stop:(NSString *)why { (void)why; assert(0); }"),
        ("@property BOOL isKeyWindow,", "@property(strong) id image;\n@property BOOL isKeyWindow,"),
        ('#import "Checks.h"', '#import "Check27Drag.h"\n#undef TARGET_OS_IOS\n#define TARGET_OS_IOS 1'),
        ("Fake *window, *windowScene;", "Fake *window, *windowScene, *screen;"),
        ("@property double timestamp;", "@property double timestamp, targetTimestamp;\n"
         "@property NSInteger maximumFramesPerSecond;"),
        ("typedef Fake UIWindow,", "typedef Fake UIScreen, UIWindow,"),
        ("Frames _frames;", "Frames _frames; Check27Drag _drag; __weak UIScreen *_dragScreen;"),
        ("static BOOL cool(void) { return YES; }", "static BOOL hot; static double now, delay;\n"
         "static BOOL cool(void) { now += delay; return !hot; }\n"
         "static double CACurrentMediaTime(void) { return now; }"),
        ("w.windowScene = [Fake new];", "w.windowScene = [Fake new]; w.windowScene.screen = [Fake new]; now=.5;"),
        ("link.timestamp = t;", "link.timestamp = t; link.targetTimestamp = t+.016; now=t+.001;"),
    ):
        assert code.count(old) == 1, old
        code = code.replace(old, new)
    return code + CASES


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires Mac SDK")
class DragCadence(unittest.TestCase):
    def test_drag_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            for preview in (0, 1):
                with self.subTest(preview=preview):
                    HOST["build_and_replay"](controller(), HERE, Path(tmp), preview)


if __name__ == "__main__":
    unittest.main()
