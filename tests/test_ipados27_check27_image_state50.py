# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay only Check27's main-check control and lifetimes with Foundation stand-ins."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

HOST = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = HOST["HERE"]

MODEL = r"""
#import "Checks.h"
#import <dispatch/dispatch.h>
#include <assert.h>
#include <stdio.h>

enum { UISceneActivationStateForegroundActive = 0 };
#define UIWindowDidResignKeyNotification @"resign"
#define UIWindowDidBecomeHiddenNotification @"hide"
#define NSProcessInfoThermalStateDidChangeNotification @"image-heat"
@interface Fake : NSObject
@property(strong) Fake *window, *windowScene, *viewIfLoaded, *textColor, *image;
@property(copy) NSString *text;
@property BOOL enabled, hidden, isKeyWindow;
@property int activationState;
@end
@implementation Fake
- (Fake *)view { return self.viewIfLoaded; }
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (void)didReceiveMemoryWarning {}
+ (instancetype)labelColor { return nil; }
+ (instancetype)systemRedColor { return nil; }
@end
typedef Fake UIWindow, UIWindowScene, UILabel;
#define UIColor Fake

// Deterministic worker and main callbacks. Nothing is submitted to a framework.
static dispatch_block_t job, alarmBlock;
static NSMutableArray *pending;
static BOOL hot, late;
static int calls, rowsStarted;
static BOOL cool(void) { return !hot; }
static double CACurrentMediaTime(void) { return late ? 6. : 2.; }
static void after(dispatch_time_t when, dispatch_queue_t q, dispatch_block_t block) {
    assert(when && q == dispatch_get_main_queue() && !alarmBlock);
    alarmBlock = block;
}
static void enqueue(dispatch_queue_t q, dispatch_block_t block) {
    assert(q == dispatch_get_main_queue());
    [pending addObject:[block copy]];
}
static void submit(dispatch_group_t group, dispatch_queue_t q, dispatch_block_t block) {
    assert(!job && !q);
    dispatch_group_enter(group);
    job = ^{ block(); dispatch_group_leave(group); };
}
static void drain(void) {
    for (dispatch_block_t callback in [pending copy]) callback();
    [pending removeAllObjects];
}
static void interrupt(int mode);
static int during;
void RunChecks(CheckAllowed ready, CheckResult result) {
    static const unsigned order[CheckCount] = {0,1,2,3,4,8,9,5,6,7};
    ++calls;
    for (int i=0; i<CheckCount && ready(); ++i) {
        ++rowsStarted;
        if (during == -2 && !i) interrupt(14); // Inside the first synchronous call.
        result(order[i], @"synthetic", YES);
        if (during >= 0 && !i) { drain(); interrupt(during); }
    }
}
@interface Controller : Fake {
@public
    Fake *_power, *_route, *_observe, *_status, *_run, *_textButton, *_play, *_vtButton, *_screen;
    Fake *_textWindow, *_vtWindow, *_previewWindow, *_link;
    NSProgress *_path;
    BOOL _powerPendingOrShown, _played, _vtTried;
    dispatch_queue_t _work;
    dispatch_group_t _jobs;
    NSMutableArray<UILabel *> *_rows;
    NSArray<NSString *> *_names;
}
@property BOOL running, previewing;
@property(strong) NSProgress *textRun, *vtRun;
@property(atomic,strong) NSProgress *imageRun;
@end
@implementation Controller
- (void)install {
    // OBSERVERS
}
- (void)stopText:(NSString *)s { (void)s; }
- (void)stopPreview:(NSString *)s { (void)s; }
- (void)stopVT:(NSString *)s { (void)s; }
- (void)endDragSample:(NSString *)s { (void)s; }
#define dispatch_async enqueue
#define dispatch_after after
#define dispatch_group_async submit
// METHODS
@end

static Controller *c;
static UIWindow *w;
static void reset(void) {
    c = [Controller new];
    w = [Fake new]; w.isKeyWindow = YES; w.windowScene = [Fake new];
    c.viewIfLoaded = [Fake new]; c.viewIfLoaded.window = w;
    for (Fake *b in @[(c->_run=[Fake new]),(c->_observe=[Fake new]),(c->_textButton=[Fake new]),
                      (c->_play=[Fake new]),(c->_vtButton=[Fake new])]) b.enabled = YES;
    c->_jobs = dispatch_group_create(); c->_status = [Fake new];
    c->_rows = [NSMutableArray new];
    NSMutableArray *names = [NSMutableArray new];
    for (int i=0; i<CheckCount; ++i) { [c->_rows addObject:[Fake new]]; [names addObject:@"item"]; }
    c->_names = names;
    calls = rowsStarted = 0; during = -1; pending = [NSMutableArray new];
    job = nil; alarmBlock = nil; hot = late = NO;
    [c install];
}
static void interrupt(int mode) {
    switch (mode) {
    case 0: w.isKeyWindow = NO;
        [NSNotificationCenter.defaultCenter postNotificationName:@"resign" object:w];
        w.isKeyWindow = YES; break;
    case 1: w.hidden = YES;
        [NSNotificationCenter.defaultCenter postNotificationName:@"hide" object:w];
        w.hidden = NO; break;
    case 2: [c viewWillDisappear:YES]; break;
    case 3: [c didReceiveMemoryWarning]; break;
    case 4: [c inactive]; break;
    case 5: w.windowScene = [Fake new]; break;
    case 6: w.isKeyWindow = NO; break;
    case 7: w.hidden = YES; break;
    case 8: w.windowScene = nil; break;
    case 9: c.viewIfLoaded.window = nil; break;
    case 10: w.windowScene.activationState = 1; break;
    case 11: hot = YES; break;
    case 12: late = YES; break;
    case 13: c.viewIfLoaded.window = [Fake new]; c.viewIfLoaded.window.windowScene = w.windowScene;
        c.viewIfLoaded.window.isKeyWindow = YES; break;
    case 14: // A serious state is notified, then clears before the next poll.
        hot = YES;
        [NSNotificationCenter.defaultCenter postNotificationName:NSProcessInfoThermalStateDidChangeNotification
                                                          object:nil];
        hot = NO; break;
    }
}
static int shown(void) {
    int count = 0;
    for (UILabel *row in c->_rows) count += !!row.text.length;
    return count;
}
int main(void) {
    @autoreleasepool {
        int invalid = 0, stale = 0, passed = 0, blocked = 0, lost = 0;
        for (int mode=6; mode<=11; ++mode) {
            reset(); interrupt(mode); [c check];
            invalid += c.running || job || !c->_run.enabled;
        }
        for (int mode=0; mode<14; ++mode) for (int phase=0; phase<3; ++phase) {
            reset(); [c check]; assert(c.running && job && !c->_run.enabled);
            if (phase == 0) interrupt(mode);
            if (phase == 1) during = mode;
            job();
            if (phase == 2) interrupt(mode);
            drain();
            int count = shown();
            int expected = phase == 1 ? 1 : 0;
            stale += count > expected;
            lost += count < expected;
            passed += [c->_status.text containsString:@"常规检测通过"];
            blocked += c.running || !c->_observe.enabled || !c->_textButton.enabled || c->_run.enabled;
#if CHECK27_PREVIEW
            blocked += !c->_play.enabled || !c->_vtButton.enabled;
#endif
            NSString *last = c->_status.text;
            alarmBlock(); [c check];
            assert([last isEqualToString:c->_status.text] && shown() == count && calls == 1);
        }
        int resumed = 0;
        const int started[] = {0, 1, CheckCount, 1};
        for (int phase=0; phase<4; ++phase) {
            reset(); [c check];
            if (!phase) interrupt(14);
            if (phase==1) during = 14;
            if (phase==3) during = -2;
            job();
            if (phase==2) interrupt(14); // All results still queued on the main thread.
            drain(); alarmBlock();
            printf("pulse=%d started=%d shown=%d stopped=%d\n",phase,rowsStarted,shown(),
                   [c->_status.text containsString:@"温控中止"]);
            resumed += rowsStarted != started[phase] || shown() != (phase==1) ||
                       c.running || c.imageRun || ![c->_status.text containsString:@"温控中止"] ||
                       !c->_observe.enabled || !c->_textButton.enabled || c->_run.enabled;
        }
        reset(); interrupt(14); // An earlier pulse must not affect a new check.
        dispatch_group_enter(c->_jobs); [c check];
        assert(!job && c->_run.enabled && [c->_status.text containsString:@"未启动"]);
        dispatch_group_leave(c->_jobs); [c check];
        [NSNotificationCenter.defaultCenter postNotificationName:@"resign" object:[Fake new]];
        assert(c.running && job);
        job(); drain(); alarmBlock();
        assert(shown()==10 && [c->_status.text containsString:@"8 / 8"] && [c->_status.text containsString:@"2 / 2"]);
        printf("preview=%d invalid_starts=%d/6 stale_cases=%d/42 stale_pass=%d/42 "
               "bad_controls=%d lost_completed_rows=%d normal=10/10\n",CHECK27_PREVIEW,invalid,stale,passed,blocked,lost);
        return invalid || stale || passed || blocked || lost || resumed;
    }
}
"""


def assemble(source):
    def span(start, end):
        off = source.index(start)
        return source[off:source.index(end, off)]
    install = [line for line in span("- (void)viewDidLoad {", "- (void)viewDidAppear:").splitlines()
               if "NSNotificationCenter *center" in line or "@selector(windowLost:)" in line
               or "@selector(imageThermal:)" in line]
    methods = span("- (void)cancelPath {", "- (void)observeOnce {")
    methods += span("- (void)finish:", "- (void)addTextTo:")
    methods += span("- (void)viewWillDisappear:", "- (void)dealloc")
    methods += span("- (void)didReceiveMemoryWarning {", "- (void)endDragSample:")
    methods += span("- (void)inactive {", "@end")
    return MODEL.replace("// OBSERVERS", "\n".join(install)).replace("// METHODS", methods)


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class ImageState(unittest.TestCase):
    def test_window_ownership_deadline_and_interruption(self):
        code = assemble((HERE / "Main.m").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            for preview in (0,1):
                with self.subTest(preview=preview):
                    HOST["build_and_replay"](code, HERE, Path(tmp), preview)


if __name__ == "__main__":
    unittest.main()
