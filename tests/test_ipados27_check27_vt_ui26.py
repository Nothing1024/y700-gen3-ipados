# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the text and VT controls with local Foundation doubles in both configurations."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

HOST = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = HOST["HERE"]

MODEL = r"""
#import "Check27Text.h"
#import "PreviewVT.h"
#import <dispatch/dispatch.h>
#include <assert.h>
#include <stdatomic.h>

enum { UISceneActivationStateForegroundActive, UIFontTextStyleFootnote, UIFontTextStyleBody, UIControlEventTouchUpInside };
#define UIWindowDidResignKeyNotification @"resign"
#define UIWindowDidBecomeHiddenNotification @"hide"
#define NSProcessInfoThermalStateDidChangeNotification @"heat"
@interface Fake : NSObject
@property(nonatomic, strong) Fake *window, *windowScene, *configuration, *viewIfLoaded, *textColor, *image;
@property(nonatomic, copy) NSString *title, *text;
@property BOOL isKeyWindow, hidden, enabled, cancelled;
@property NSInteger activationState;
@end
@implementation Fake
- (Fake *)view { return self.viewIfLoaded; }
- (void)setText:(NSString *)s { assert(NSThread.isMainThread); _text = [s copy]; }
- (void)cancel { self.cancelled = YES; }
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (void)didReceiveMemoryWarning {}
+ (instancetype)labelColor { return nil; }
+ (instancetype)secondaryLabelColor { return [self new]; }
+ (instancetype)systemRedColor { return nil; }
+ (instancetype)tintedButtonConfiguration { return [self new]; }
+ (instancetype)buttonWithConfiguration:(Fake *)config primaryAction:(id)action {
    (void)action;
    Fake *b = [self new]; b.enabled = YES; b.configuration = config; return b;
}
- (void)addTarget:(id)owner action:(SEL)sel forControlEvents:(int)e {
    assert(owner && (sel == @selector(toggleVT) || sel == @selector(toggleText)) && e == UIControlEventTouchUpInside);
}
- (void)addArrangedSubview:(Fake *)v { assert(v); }
@end
#define UIButtonConfiguration Fake
#define UIButton Fake
#define UIColor Fake
typedef Fake UIWindow, UIWindowScene, UILabel, UIStackView, UIScrollView;
static UILabel *label(NSString *s, int style) {
    assert(style == UIFontTextStyleFootnote || style == UIFontTextStyleBody);
    Fake *l = [Fake new]; l.text = s; return l;
}
static dispatch_queue_t worker;
static dispatch_semaphore_t entered, releaseWorker;
static dispatch_block_t alarmBlock;
static _Atomic bool hot, expired;
static BOOL cool(void) { return !hot; }
static double CACurrentMediaTime(void) { return expired ? 8. : 2.; }
static void waitFor(dispatch_semaphore_t sem) {
    assert(!dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC)));
}
static dispatch_time_t timer(dispatch_time_t start, int64_t delta) {
    assert(start == DISPATCH_TIME_NOW && delta == 6*NSEC_PER_SEC);
    return 6;
}
static void schedule(dispatch_time_t when, dispatch_queue_t q, dispatch_block_t b) {
    assert(when == 6 && q == dispatch_get_main_queue() && !alarmBlock);
    alarmBlock = b;
}
enum { Pass, Fail, Missing, Duplicate, BadIndex, Stopped, Partial, Empty };
static int mode, calls;
static CheckResult late;
// SAMPLE
NSString *Check27TextTest(CheckAllowed allowed, BOOL *passed) {
    assert(!NSThread.isMainThread && allowed() && passed);
    dispatch_assert_queue(worker);
    ++calls;
    if (mode == Partial) {
        dispatch_semaphore_signal(entered);
        waitFor(releaseWorker);
        assert(!allowed());
        return @"stale";
    }
    *passed = mode == Pass;
    if (mode == Stopped) return nil;
    if (mode == Missing) return @"混排未完成 · 系统字体不可用";
    return *passed ? @"混排通过" : @"混排待确认";
}
#if CHECK27_PREVIEW
PreviewVTStatus RunPreviewVT(CheckAllowed allowed, CheckResult result) {
    assert(!NSThread.isMainThread && allowed());
    dispatch_assert_queue(worker);
    ++calls;
    late = result;
    result(0, mode == Empty ? @"" : @"H.264 detail", mode != Fail);
    if (mode == Partial) {
        dispatch_semaphore_signal(entered);
        waitFor(releaseWorker);
        assert(!allowed());
    }
    if (mode != Missing) result(mode == Duplicate ? 0 : mode == BadIndex ? 2 : 1, @"HEVC detail", YES);
    return mode == Stopped ? PreviewVTStopped : mode == Fail ? PreviewVTFailed : PreviewVTOK;
}
#endif
@interface Controller : Fake {
@public
    Fake *_power, *_observe, *_play, *_run, *_path, *_route, *_screen, *_status, *_progress;
    BOOL _powerPendingOrShown;
    BOOL _played;
    __weak Fake *_previewWindow;
    id _link;
    dispatch_queue_t _work;
    // IVARS
}
@property BOOL running, previewing;
@property(atomic,strong) NSProgress *vtRun, *textRun;
@end
@implementation Controller
- (void)install {
    // OBSERVERS
}
- (void)stopPreview:(NSString *)s { (void)s; }
- (void)finish:(NSString *)s { (void)s; }
- (void)endDragSample:(NSString *)s { (void)s; }
#define dispatch_time timer
#define dispatch_after schedule
// METHODS
#undef dispatch_after
#undef dispatch_time
@end

static Controller *c;
static UIWindow *w;
static void startCase(int next) {
    c = [Controller new]; c->_work = worker; c->_jobs = dispatch_group_create();
    w = [Fake new]; w.isKeyWindow = YES; w.windowScene = [Fake new];
    c.viewIfLoaded = [Fake new]; c.viewIfLoaded.window = w;
    c->_observe = [Fake new]; c->_run = [Fake new]; c->_play = [Fake new]; c->_route = [Fake new];
    c->_observe.enabled = c->_run.enabled = c->_play.enabled = YES;
    mode = next; calls = 0; late = nil; alarmBlock = nil; hot = expired = false;
    c->_status = [Fake new]; c->_progress = [Fake new];
    [c install]; [c addTextTo:[Fake new]];
    assert(c->_textButton.enabled && !c.textRun && !c->_textSample.text.length);
#if CHECK27_PREVIEW
    [c addVTTo:[Fake new]];
    assert(!c.vtRun && !calls && [c->_vtButton.configuration.title isEqual:@"检查系统解码 · 720p"]);
#endif
}
#if CHECK27_PREVIEW
static void begin(void) {
    [c toggleVT];
    assert(c.vtRun && alarmBlock && !c->_run.enabled && !c->_play.enabled && !c->_observe.enabled && !c->_textButton.enabled);
    assert(c->_vtButton.enabled && [c->_vtButton.configuration.title containsString:@"停止"]);
}
#endif
static void barrier(void) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    dispatch_async(worker, ^{ dispatch_semaphore_signal(done); });
    waitFor(done);
}
static void show(void) {
    __block BOOL done = NO;
    dispatch_async(dispatch_get_main_queue(), ^{ done = YES; });
    [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.02]];
    assert(done);
}
#if CHECK27_PREVIEW
static void ended(NSString *reason) {
    assert(!c.vtRun && c->_observe.enabled && !c->_vtButton.enabled && c->_textButton.enabled);
    NSString *s = c->_vtStatus.text;
    assert([s containsString:reason]);
    NSString *row = c->_vtRows[0].text;
    if (late) late(0, @"obsolete", YES);
    alarmBlock(); [c toggleVT]; show();
    assert(!c.vtRun && [s isEqual:c->_vtStatus.text] && [row isEqual:c->_vtRows[0].text]);
}
static void reports(void) {
    for (int m=Pass; m<=Empty; ++m) {
        if (m == Partial) continue;
        startCase(m);
        BOOL run = m%2, play = (m/2)%2;
        c->_run.enabled = run; c->_play.enabled = play;
        Fake *path = c->_path = [Fake new]; c->_observe.enabled = NO;
        begin(); assert(path.cancelled && !c->_path);
        barrier(); show();
        assert(calls == 1 && run == c->_run.enabled && play == c->_play.enabled);
        ended(m == Pass ? @"核验完成" : m == Stopped ? @"中止" :
              m == Fail || m == Missing ? @"未通过" : @"分段结果异常");
        if (m == Pass || m == Fail) {
            assert([c->_vtRows[0].text isEqual:@"H.264 detail"] && [c->_vtRows[1].text isEqual:@"HEVC detail"]);
            assert([c->_vtStatus.text containsString:m == Pass ? @"核验通过 2 / 2" : @"核验通过 1 / 2"]);
        }
    }
}
#endif
static void interrupts(BOOL text) {
    for (int i=0; i<13; ++i) {
        startCase(Pass);
        if (text) [c toggleText];
#if CHECK27_PREVIEW
        else begin();
#endif
        barrier(); // All callbacks are queued, none has reached the UI.
        NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
        [center postNotificationName:UIWindowDidResignKeyNotification object:[Fake new]];
        assert(text ? c.textRun : c.vtRun);
        switch (i) {
            case 0:
                if (text) [c toggleText];
#if CHECK27_PREVIEW
                else [c toggleVT];
#endif
                break;
            case 1: [center postNotificationName:UIWindowDidResignKeyNotification object:w]; break;
            case 2: [center postNotificationName:UIWindowDidBecomeHiddenNotification object:w]; break;
            case 3: w.windowScene = [Fake new]; break;
            case 4: w.windowScene.activationState = 1; break;
            case 5: [c inactive]; break;
            case 6: [c scrollViewWillBeginDragging:nil]; break;
            case 7: hot = true; break;
            case 8: expired = true; break;
            case 9: [c viewWillDisappear:YES]; break;
            case 10: [c didReceiveMemoryWarning]; break;
            case 11: w.hidden = YES; break;
            case 12: w.isKeyWindow = NO; break;
        }
        show();
        assert(c->_run.enabled && c->_play.enabled);
        if (text) {
            assert(!c.textRun && c->_textButton.enabled && !c->_textSample.text.length);
            assert(![c->_textStatus.text containsString:@"通过"]);
            continue;
        }
#if CHECK27_PREVIEW
        ended(@"已返回 0 / 2");
        assert([c->_vtRows[0].text containsString:@"未测"] && [c->_vtRows[1].text containsString:@"未测"]);
#endif
    }
}
#if CHECK27_PREVIEW
static void blocked(void) {
    for (int i=0; i<2; ++i) {
        startCase(Partial); begin(); waitFor(entered); show();
        assert(c.vtRun && [c->_vtRows[0].text isEqual:@"H.264 detail"]);
        if (i) {
            dispatch_async(dispatch_get_global_queue(0,0), ^{
                hot = true;
                [NSNotificationCenter.defaultCenter postNotificationName:NSProcessInfoThermalStateDidChangeNotification
                                                                  object:nil];
                hot = false;
                dispatch_semaphore_signal(entered);
            });
            waitFor(entered); show();
        } else alarmBlock();
        assert(!c.vtRun && c->_observe.enabled);
        dispatch_semaphore_signal(releaseWorker);
        barrier(); show(); ended(i ? @"温控中止" : @"超时");
        assert([c->_vtStatus.text containsString:@"已返回 1 / 2"] && [c->_vtRows[1].text containsString:@"未测"]);
    }
}
#endif
static void textReports(void) {
    startCase(Pass);
    c.running = YES; [c toggleText]; c.running = NO;
    c->_link = @1; [c toggleText]; c->_link = nil;
    w.hidden = YES; [c toggleText]; w.hidden = NO;
    w.isKeyWindow = NO; [c toggleText]; w.isKeyWindow = YES;
    hot = true; [c toggleText]; hot = false;
#if CHECK27_PREVIEW
    c.previewing = YES; [c toggleText]; c.previewing = NO;
    c.vtRun = [NSProgress discreteProgressWithTotalUnitCount:2]; [c toggleText]; c.vtRun = nil;
#endif
    assert(!alarmBlock && !c.textRun);
    Fake *path = c->_path = [Fake new]; c->_observe.enabled = NO;
    dispatch_block_t previous = nil;
    NSArray *outcomes = @[@"通过", @"待确认", @"未完成", @"停止"];
    for (int m=0; m<4; ++m) {
        mode = (int[]){Pass, Fail, Missing, Stopped}[m];
        alarmBlock = nil;
        BOOL run = m & 1, play = m & 2 ? YES : NO;
        c->_run.enabled = run; c->_play.enabled = play;
        [c toggleText];
        assert(c.textRun && path.cancelled && !c->_path && alarmBlock && !c->_run.enabled && !c->_observe.enabled);
        if (previous) previous(); // A prior deadline must not cancel the retest.
        assert(!c.textRun.cancelled);
#if CHECK27_PREVIEW
        assert(!c->_vtButton.enabled && !c->_play.enabled);
#endif
        barrier(); show();
        assert(calls == m+1 && !c.textRun && c->_textButton.enabled && c->_observe.enabled);
        assert(c->_run.enabled == run && c->_play.enabled == play);
        assert([c->_textSample.text isEqual:Check27TextSample()]);
        assert([c->_textStatus.text containsString:outcomes[m]]);
        assert(!!c->_textStatus.textColor == (m != 0));
        previous = alarmBlock;
    }
}

static void textBlocked(void) {
    for (int i=0; i<3; ++i) {
        startCase(Partial);
        [c toggleText]; waitFor(entered); show();
        NSProgress *task = c.textRun;
        if (i == 0) [c toggleText];
        if (i == 1) alarmBlock();
        if (i == 2) {
            dispatch_async(dispatch_get_global_queue(0,0), ^{
                hot = true;
                [NSNotificationCenter.defaultCenter postNotificationName:NSProcessInfoThermalStateDidChangeNotification
                                                                  object:nil];
                hot = false;
                dispatch_semaphore_signal(entered);
            });
            waitFor(entered); show();
        }
        assert(task.cancelled && !c->_textButton.enabled && c->_observe.enabled);
        NSString *saved = c->_textStatus.text;
        for (int n=0; n<100; ++n) [c toggleText];
        assert(c.textRun == task && calls == 1);
        [c check];
        assert(c->_run.enabled && [c->_status.text containsString:@"未启动"]);
#if CHECK27_PREVIEW
        [c toggleVT]; assert(!c->_vtTried && [c->_vtStatus.text containsString:@"未启动"]);
        [c togglePreview]; assert(!c->_played && [c->_progress.text containsString:@"未启动"]);
#endif
        dispatch_semaphore_signal(releaseWorker); barrier(); show();
        assert([saved isEqual:c->_textStatus.text] && c->_textButton.enabled && !c.textRun);
        assert(!c->_textSample.text.length && calls == 1);
    }
    startCase(Pass);
    dispatch_group_async(c->_jobs, worker, ^{ waitFor(releaseWorker); });
    [c check];
    assert(c->_run.enabled && [c->_status.text containsString:@"未启动"]);
    [c toggleText]; assert([c->_textStatus.text containsString:@"排队"]);
    expired = true; dispatch_semaphore_signal(releaseWorker);
    barrier(); show();
    assert(!calls && !c.textRun && [c->_textStatus.text containsString:@"超时"]);
    startCase(Pass);
    dispatch_group_async(c->_jobs, worker, ^{ waitFor(releaseWorker); });
    [c toggleText]; [c toggleText];
    NSProgress *queued = c.textRun;
    for (int i=0; i<100; ++i) [c toggleText];
    assert(queued.cancelled && c.textRun == queued && !c->_textButton.enabled);
    dispatch_semaphore_signal(releaseWorker); barrier(); show();
    assert(!calls && !c.textRun && [c->_textStatus.text containsString:@"手动停止"]);
}
int main(void) {
    @autoreleasepool {
        worker = dispatch_queue_create("local.vt", DISPATCH_QUEUE_SERIAL);
        entered = dispatch_semaphore_create(0); releaseWorker = dispatch_semaphore_create(0);
        textReports(); textBlocked(); interrupts(YES);
#if CHECK27_PREVIEW
        startCase(Pass);
        c.running = YES; [c toggleVT]; c.running = NO;
        c.previewing = YES; [c toggleVT]; c.previewing = NO;
        c->_link = @1; [c toggleVT]; c->_link = nil;
        hot = true; [c toggleVT]; hot = false;
        w.hidden = YES; [c toggleVT]; w.hidden = NO;
        w.isKeyWindow = NO; [c toggleVT]; w.isKeyWindow = YES;
        assert(!c.vtRun && !alarmBlock && c->_vtButton.enabled);
        dispatch_async(worker, ^{ waitFor(releaseWorker); });
        begin(); expired = true; dispatch_semaphore_signal(releaseWorker);
        barrier(); show(); ended(@"超时"); assert(!calls);
        reports(); interrupts(NO); blocked();
#endif
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class VTControls(unittest.TestCase):
    def test_foreground_results_and_cancellation(self):
        source = (HERE / "Main.m").read_text()

        def section(start, stop):
            i = source.index(start)
            return source[i:source.index(stop, i)]

        methods = section("- (void)cancelPath {", "- (void)observeOnce {")
        methods += section("- (void)check {", "    [self cancelPath];") + "assert(0);\n}\n"
        methods += section("- (BOOL)deferBusyJob:", "- (void)addPreviewTo:") + "#endif\n"
        methods += "#if CHECK27_PREVIEW\n" + section("- (void)togglePreview {", "    CADisplayLink *link =")
        methods += "assert(0);\n}\n#endif\n"
        methods += section("- (void)didReceiveMemoryWarning {", "- (void)endDragSample:")
        methods += section("- (void)scrollViewWillBeginDragging:", "    if (self.previewing)") + "#endif\n}\n"
        methods += section("- (void)inactive {", "@end")
        registration = [line for line in section("- (void)viewDidLoad {", "- (void)viewDidAppear:").splitlines()
                        if "NSNotificationCenter *center" in line or "@selector(windowLost:)" in line]
        code = MODEL.replace("// METHODS", methods).replace("// OBSERVERS", "\n".join(registration))
        code = code.replace("// IVARS", section("dispatch_group_t _jobs;", "UIButton *_play;") + "\n#endif\n")
        sample = (HERE / "Check27Text.m").read_text()
        code = code.replace("// SAMPLE", sample[sample.index("NSString *Check27TextSample("):sample.index("\n}") + 2])
        with tempfile.TemporaryDirectory() as tmp:
            for preview in (0, 1):
                with self.subTest(preview=preview):
                    HOST["build_and_replay"](code, HERE, Path(tmp), preview)


if __name__ == "__main__":
    unittest.main()
