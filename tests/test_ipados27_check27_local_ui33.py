# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Local MP4 controls with a fake scene, synthetic tokens and no media I/O."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

HOST = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = HOST["HERE"]

MODEL = r"""
#define CHECK27_PREVIEW_LOCAL 1
#define CHECK27_PREVIEW_FULL_RES 1
#define TB_AV_LOCAL 1
#import "PreviewMetrics.h"
#include <assert.h>
#include <stdatomic.h>
#define CGImageRetain(image) CFRetain((CFTypeRef)(image))
#define previewSample(cpu,frame) ((void)(cpu), (void)(frame), (PreviewSample){0})
#define CAFrameRateRangeMake(a,b,c) (a)
enum { UISceneActivationStateForegroundActive };
static dispatch_block_t duringWrap;
@interface Fake : NSObject
@property(strong) Fake *viewIfLoaded, *window, *windowScene, *configuration, *image;
@property(copy) NSString *text, *title;
@property BOOL isKeyWindow, hidden, enabled, cancelled, active;
@property int activationState, preferredFrameRateRange;
@property double targetTimestamp, timestamp;
@end
@implementation Fake
- (Fake *)view { return self.viewIfLoaded; }
- (void)cancel { self.cancelled = YES; }
- (void)invalidate { self.cancelled = YES; }
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (void)didReceiveMemoryWarning {}
- (void)setNeedsLayout {}
- (instancetype)initWithCGImage:(CGImageRef)i {
    assert(NSThread.isMainThread && [(__bridge id)i isEqual:@"token"]);
    if (duringWrap) duringWrap();
    return [super init];
}
- (Fake *)displayLinkWithTarget:(id)t selector:(SEL)s {
    assert(t && s == @selector(previewTick:));
    return [Fake new];
}
- (void)addToRunLoop:(NSRunLoop *)r forMode:(NSString *)mode {
    assert(r == NSRunLoop.mainRunLoop && [mode isEqual:NSRunLoopCommonModes]);
}
@end
typedef Fake UIWindow, UIWindowScene, UIButton, UILabel, UIImageView, CADisplayLink, UIScrollView, NSLayoutConstraint;
#define UIImage Fake
#define UIButtonConfiguration Fake
static dispatch_queue_t worker;
static dispatch_semaphore_t entered, unblock;
static dispatch_block_t timer;
static _Atomic bool hot, expired;
static BOOL cool(void) { return !hot; }
static double CACurrentMediaTime(void) { return expired ? 6. : 2.; }
static void schedule(dispatch_time_t t, dispatch_queue_t q, dispatch_block_t b) {
    assert(t && q == dispatch_get_main_queue()); timer = b;
}
static void take(dispatch_semaphore_t s) {
    assert(!dispatch_semaphore_wait(s, dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC)));
}
#if CHECK27_PREVIEW_LOCAL && !defined(CHECK27_REPLAY_READER)
static bool tb_frame_local_busy(void) { return false; }
#endif
enum { Play, FileError, Empty, BadIndex, OutOfOrder, Block };
static int mode;
static _Atomic unsigned runs, sent;
static CheckAllowed last;
PreviewStatus RunPreviewUntil(double until, CheckAllowed allowed, PreviewSink sink) {
    dispatch_assert_queue(worker);
    assert(!NSThread.isMainThread && until == 6.);
    if (!allowed()) return PreviewStopped;
    ++runs; last = allowed;
    if (mode == FileError) return PreviewLocalError;
    if (mode == Empty) return PreviewOK;
    if (mode == Block) {
        dispatch_semaphore_signal(entered); take(unblock);
        assert(!allowed() && !sink(0, 0, (__bridge CGImageRef)@"token"));
        return PreviewOK;
    }
    for (unsigned i = 0; i < 60; ++i) {
        ++sent;
        unsigned n = mode == BadIndex ? 30 : mode == OutOfOrder ? 1 : i % 30;
        if (!sink(i / 30, n, (__bridge CGImageRef)@"token")) return PreviewStopped;
    }
    return PreviewOK;
}
// Count worker releases synchronously, independent of thread scheduling.
static unsigned releases;
static dispatch_semaphore_t watched;
static long signalWorker(dispatch_semaphore_t ack) {
    if (ack == watched) ++releases;
    return dispatch_semaphore_signal(ack);
}
#define dispatch_semaphore_signal signalWorker
#define dispatch_after schedule
@interface Controller : Fake
@property BOOL running, previewing;
@property(strong) NSProgress *textRun, *vtRun, *localRun;
@end
@implementation Controller {
@public
    Fake *_power, *_route, *_path, *_observe, *_textButton, *_run, *_vtButton, *_timing, *_link;
    BOOL _powerPendingOrShown;
    __weak Fake *_vtWindow, *_textWindow;
    BOOL _vtTried;
    dispatch_group_t _jobs;
    dispatch_queue_t _work;
    // FIELDS
}
- (void)stopVT:(NSString *)s { (void)s; }
- (void)stopText:(NSString *)s { (void)s; }
- (void)finish:(NSString *)s { (void)s; }
- (void)endDragSample:(NSString *)s { (void)s; }
// METHODS
@end
#undef dispatch_semaphore_signal
static Controller *c;
static Fake *w;
#define SPIN(test) do { for (int step=0; !(test); ++step) { \
    assert(step<1000); [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.001]]; \
} } while (0)
static void start(int m) {
    mode=m; sent=0;
    [c togglePreview];
    assert(c.previewing && c.localRun && c->_played && c->_play.enabled && !c->_accepted && !c->_nextTarget);
    assert(!c->_run.enabled && !c->_vtButton.enabled && !c->_observe.enabled && !c->_textButton.enabled);
    assert([c->_progress.text containsString:@"读取"] && timer);
}
static void end(NSString *reason, unsigned count) {
    SPIN(!c.localRun);
    assert(!c.previewing && !c->_played && !c->_pendingImage && !c->_screen.image && c->_screen.hidden);
    assert(!c->_previewAck && !c->_previewLink && c->_accepted == count);
    assert(c->_observe.enabled && c->_textButton.enabled && c->_play.enabled && c->_vtButton.enabled != c->_vtTried);
    assert([c->_progress.text containsString:reason] && [c->_play.configuration.title containsString:@"CPU 软解"]);
    assert([c->_play.configuration.title containsString:@"运动样片"] == (CHECK27_PREVIEW_MOTION && !CHECK27_PREVIEW_REORDER));
    assert([c->_play.configuration.title containsString:@"B 帧样片"] == CHECK27_PREVIEW_REORDER);
}
static void play(int interrupt) {
    dispatch_block_t oldTimer = timer;
    CheckAllowed stale = last;
    unsigned before = runs;
    start(Play);
    watched = c->_previewAck;
    releases = 0;
    Fake *link = c->_previewLink;
    // The initial read may take many callbacks. It cannot advance the movie clock.
    link.timestamp = .5;
    link.targetTimestamp = .5 + 1./30.;
    [c previewTick:link];
    assert(!c->_nextTarget && !releases);
    for (unsigned i=0; i<60; ++i) {
        SPIN(c->_pendingImage);
        if (oldTimer) oldTimer();
        assert(!stale || !stale());
        assert(c.previewing && c->_accepted==i && sent==i+1);
        link.timestamp = 1. + i/30.;
        link.targetTimestamp = link.timestamp + 1./30.;
        [c previewTick:link];
        assert(c->_screen.image && !c->_screen.hidden && c->_accepted==i+1 && !c->_pendingImage);
    }
    // Even a worker that returns immediately after its last sink cannot clear
    // this frame before its slot ends. Ignore duplicates and a 120 Hz early tick.
    assert(releases == 59);
    Fake *image = c->_screen.image;
    [c previewTick:link];
    link.timestamp = link.targetTimestamp;
    link.targetTimestamp += 1./120.;
    [c previewTick:link];
    assert(releases == 59 && c->_screen.image == image && c->_accepted == 60);
    if (interrupt == 1) [c inactive];
    else if (interrupt == 2) timer();
    else if (interrupt == 3) { hot = true; [c previewTick:link]; hot = false; }
    else {
        link.targetTimestamp = link.timestamp + 1./30.;
        [c previewTick:link];
        [c previewTick:link];
    }
    assert(releases == 60);
    watched = nil;
    end(interrupt == 1 ? @"中止" : interrupt == 2 ? @"超时" :
        interrupt == 3 ? @"温控" : @"校验完成",60);
    assert(runs==before+1 && [c->_progress.text containsString:@"60 / 60"]);
}
// Faults between the callback's first gate and the actual image assignment.
static void stopDuringWrap(void) {
    for (int n=0; n<5; ++n) {
        start(Play);
        Fake *link = c->_previewLink;
        unsigned before = n == 0 ? 0 : n == 1 ? 59 : 1;
        for (unsigned i=0; i<=before; ++i) {
            SPIN(c->_pendingImage);
            link.timestamp = 1. + i/30.;
            link.targetTimestamp = link.timestamp + 1./30.;
            if (i == before) duringWrap = ^{
                switch (n) {
                    case 0: expired = true; break;
                    case 1: [c.localRun cancel]; break;
                    case 2: hot = true; break;
                    case 3: w.hidden = YES; break;
                    case 4: [c inactive]; break;
                }
            };
            [c previewTick:link];
        }
        duringWrap = nil;
        expired = hot = false;
        w.hidden = NO;
        assert(!c.previewing && link.cancelled && !c->_pendingImage && !c->_screen.image);
        assert(c->_accepted == before && sent == before + 1 && !last());
        end(n == 0 ? @"超时" : n <= 2 ? @"温控" : @"中止", before);
    }
}
static void interrupts(void) {
    for (int n=0; n<11; ++n) {
        start(Play); SPIN(c->_pendingImage);
        Fake *link=c->_previewLink;
        switch(n) {
            case 0: [c togglePreview]; break;
            case 1: [c inactive]; break;
            case 2: [c didReceiveMemoryWarning]; break;
            case 3: [c viewWillDisappear:YES]; break;
            case 4: [c windowLost:[NSNotification notificationWithName:@"hide" object:w]]; break;
            case 5: w.hidden=YES; [c previewTick:link]; w.hidden=NO; break;
            case 6: w.windowScene=[Fake new]; [c previewTick:link]; break;
            case 7: hot=true; [c localThermal:nil]; hot=false; [c previewTick:link]; break;
            case 8: expired=true; [c previewTick:link]; expired=false; break;
            case 9: timer(); break;
            case 10: [c scrollViewWillBeginDragging:nil]; break;
        }
        assert(!c.previewing && link.cancelled);
        end(n==7 ? @"温控" : n==8 || n==9 ? @"超时" : n==0 ? @"停止" : @"中止",0);
    }
}
int main(void) {
    @autoreleasepool {
        worker=dispatch_queue_create("check.local.replay", DISPATCH_QUEUE_SERIAL);
        entered=dispatch_semaphore_create(0); unblock=dispatch_semaphore_create(0);
        c=[Controller new]; c->_jobs=dispatch_group_create(); c->_work=worker;
        c.viewIfLoaded=[Fake new]; w=c.viewIfLoaded.window=[Fake new]; w.windowScene=[Fake new];
        c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
        c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
        c->_play.enabled=c->_observe.enabled=c->_run.enabled=YES;
        [c togglePreview]; w.isKeyWindow=YES; w.hidden=YES; [c togglePreview]; w.hidden=NO;
        c.running=YES; [c togglePreview]; c.running=NO;
        c->_link=[Fake new]; [c togglePreview]; c->_link=nil;
        hot=true; [c togglePreview]; hot=false;
        c.textRun=[NSProgress discreteProgressWithTotalUnitCount:1]; [c togglePreview]; c.textRun=nil;
        c.vtRun=[NSProgress discreteProgressWithTotalUnitCount:1]; [c togglePreview]; c.vtRun=nil;
        dispatch_group_enter(c->_jobs); [c togglePreview]; dispatch_group_leave(c->_jobs);
        assert(!c.localRun && !timer && !runs && [c->_progress.text containsString:@"未启动"]);
        Fake *path=c->_path=[Fake new]; c->_observe.enabled=NO;
        start(FileError); end(@"解封装",0); assert(!sent && path.cancelled && c->_run.enabled);
        start(Empty); end(@"不足",0);
        start(BadIndex); end(@"无效",0);
        start(OutOfOrder); end(@"顺序",0);
        for (int i=0; i<4; ++i) play(i);
        interrupts();
        stopDuringWrap();
        c->_run.enabled=NO; c->_vtTried=YES;
        start(Block); take(entered);
        NSProgress *token=c.localRun; unsigned before=runs;
        [c togglePreview];
        for (int i=0; i<100; ++i) [c togglePreview];
        assert(token.cancelled && c.localRun==token && !c->_play.enabled && !c->_observe.enabled);
        dispatch_semaphore_signal(unblock); end(@"停止",0); assert(runs==before && !c->_run.enabled);
        play(0); assert(!c->_run.enabled);
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class LocalControls(unittest.TestCase):
    def test_single_slot_and_manual_retry(self):
        source = (HERE / "Main.m").read_text()

        def section(start, stop):
            pos = source.index(start)
            return source[pos:source.index(stop, pos)]

        fields = section("UIButton *_play;", "\n#endif\n}")
        methods = section("- (void)cancelPath {", "- (void)observeOnce {")
        methods += section("- (BOOL)deferBusyJob:", "- (void)addTextTo:")
        methods += section("- (void)viewWillDisappear:", "- (void)dealloc")
        methods += section("#if CHECK27_PREVIEW_LOCAL\n- (NSString *)localTitle {",
                           "\n#endif\n\n- (void)didReceiveMemoryWarning")
        methods += section("- (void)didReceiveMemoryWarning {", "- (void)endDragSample:")
        methods += section("- (void)scrollViewWillBeginDragging:", "    if (self.previewing)") + "#endif\n}\n"
        methods += section("- (void)inactive {", "@end")
        self.assertIn("@selector(localThermal:)", section("- (void)addPreviewTo:", "- (NSString *)localTitle"))
        code = MODEL.replace("// FIELDS", fields).replace("// METHODS", methods)
        with tempfile.TemporaryDirectory() as tmp:
            HOST["build_and_replay"](code, HERE, Path(tmp), 1)
            flags = "#define CHECK27_PREVIEW_MOTION 1\n#define TB_FRAME_MOTION 1\n"
            HOST["build_and_replay"](flags + code, HERE, Path(tmp), 1)
            flags += "#define CHECK27_PREVIEW_REORDER 1\n#define TB_FRAME_REORDER 1\n"
            HOST["build_and_replay"](flags + code, HERE, Path(tmp), 1)


if __name__ == "__main__":
    unittest.main()
