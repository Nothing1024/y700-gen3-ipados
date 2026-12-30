# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Clock, queue and pixel-lifetime replay. No UIKit, AVFoundation or device calls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
SOURCE = (APP / "Check27Samples135.m").read_text()


def section(start, end):
    pos = SOURCE.index(start)
    return SOURCE[pos:SOURCE.index(end, pos+len(start))]


class SamplesUI(unittest.TestCase):
    def test_manual_boundary(self):
        self.assertEqual(SOURCE.count("UIApplicationMain("), 1)
        self.assertEqual(SOURCE.count("RunSamples135("), 1)
        self.assertEqual(SOURCE.count("enqueueSampleBuffer:"), 1)
        self.assertEqual(SOURCE.count("copyDisplayedPixelBuffer]"), 1)
        self.assertNotIn("[self toggle]", SOURCE)
        for forbidden in ("UIImage", "IOSurface", "AVPlayer", "NSURL", "Audio", "VideoToolbox",
                          "displayImmediately", "DisplayImmediately", "DISPATCH_TIME_FOREVER",
                          "idleTimerDisabled", "dispatch_sync(", "NSLog(", "UIPasteboard"):
            self.assertNotIn(forbidden, SOURCE)
        for term in ("UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                     "sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:",
                     "didReceiveMemoryWarning", "viewWillDisappear:", "viewWillTransitionToSize:",
                     "scrollViewWillBeginDragging:", "NSProcessInfoThermalStateDidChangeNotification",
                     "DidFailToDecodeNotification", "RequiresFlushToResumeDecodingDidChangeNotification",
                     "ReadyForDisplayDidChangeNotification", "history135[index]", "active135 != job",
                     "owner.run == job && owner->_timer == timer", "owner->_mounted", "job.tap = tap",
                     "job.deadline = tap+HDSeconds", "self.run != job", "job.ack != Count135"):
            self.assertIn(term, SOURCE)

    def test_single_wait_and_cleanup(self):
        self.assertEqual(SOURCE.count("dispatch_semaphore_wait("), 1)
        for body, terms in (
            (section("- (void)startWorker:", "- (void)toggle"),
             ("job.group,_decoder", "SampleSink135 sink", "n != job.ack", "CFRetain(sample)",
              "owner->_pending", "job.deadline-CACurrentMediaTime()", "dispatch_semaphore_wait(",
              "if (!job.live)", "job.ack != n+1", "RunSamples135(", "status != PreviewHDOK",
              "f.confirmed != Count135", "a.frame >= b.frame", "match135(a.frame")),
            (section("- (void)finish:", "- (BOOL)accept:"),
             ("[job stop:", "[_link invalidate]", "removeObserver:", "removeFromSuperlayer",
              "_previous = _latest = nil", "dispatch_group_async(group,_render",
              "flushWithRemovalOfDisplayedImage:YES", "dispatch_group_notify(group",
              "active135 != job", "settled135(", "provisional && !timely", "active135 = nil", "owner.run = nil")),
            (section("- (void)answer:", "- (void)selected"),
             ("answer = sender.selectedSegmentIndex", "if (sender == _answer)",
              "sender.selectedSegmentIndex = UISegmentedControlNoSegment", "sender != _answer", "_answerClip != clip+1", "answers135[clip]", "ownsWindow",
              "answer135(", "_answerClip = 0", "answers135[clip] ="))):
            offset = 0
            for term in terms:
                offset = body.index(term, offset) + len(term)

    @unittest.skipUnless(sys.platform == "darwin", "requires Foundation")
    def test_scheduler_on_synthetic_renderer(self):
        code = (STUB + section("// POLICY135_BEGIN", "// POLICY135_END")
                + section("@interface Sample135", "// Application state")
                + CONTROLLER + section("- (void)answer:", "- (void)selected")
                + section("- (void)submit:", "- (void)startWorker:")
                + SCENARIOS)
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/"synthetic"
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT", None)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-fblocks", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-framework", "Foundation", "-o", exe],
                           input=code, text=True, cwd=td, env=env, check=True, timeout=30)
            subprocess.run([exe], cwd=td, env=env, check=True, timeout=8)


STUB = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <math.h>
#include <stdbool.h>
#define CADisplayLink MockLink135
#define AVSampleBufferVideoRenderer MockRenderer135
enum { HDSeconds=6, AVQueuedSampleBufferRenderingStatusRendering=1,
       AVQueuedSampleBufferRenderingStatusFailed=2 };
typedef BOOL (^CheckAllowed)(void);
typedef CFTypeRef CMSampleBufferRef, CVPixelBufferRef, CMTimebaseRef;
typedef struct { int timescale, epoch; double seconds; } CMTime;
#define CMTIME_IS_NUMERIC(t) isfinite((t).seconds)
#define CMTimeGetSeconds(t) ((t).seconds)
#define CMTimeCompare(x,y) ((x).seconds != (y).seconds)
#define CMSampleBufferGetImageBuffer(x) (x)
#define CVPixelBufferRelease(x) CFRelease(x)
static double now, media, rate;
static bool cool;
static unsigned sent, copies, pauses, resumes;
static int fault;
static uint8_t identity[30];
static dispatch_block_t busy, reply;
static void queue(bool main, dispatch_block_t block) {
    if (main) { assert(!reply); reply = [block copy]; }
    else { assert(!busy); busy = [block copy]; }
}
#define dispatch_group_async(group,q,...) queue(q,(__VA_ARGS__))
#define dispatch_async(q,...) queue(q,(__VA_ARGS__))
#define dispatch_get_main_queue() true
static void step(bool main) {
    dispatch_block_t task = main ? reply : busy;
    assert(task);
    if (main) reply = nil; else busy = nil;
    task();
}
static double CACurrentMediaTime(void) { return now; }
static BOOL cool135(void) { return cool; }
static CMTime CMTimebaseGetTime(CMTimebaseRef b) {
    assert(b);
    return (CMTime){1000,0,media};
}
static double CMTimebaseGetEffectiveRate(CMTimebaseRef b) { assert(b); return rate; }
static int CMTimebaseSetRate(CMTimebaseRef b, double r) {
    assert(b && rate!=r);
    if ((!r && fault==10) || (r && fault==11 && pauses)) return -1;
    if (!r && fault==18) media=.14;
    if (r && pauses && fault==19) media=.14;
    if (r) ++resumes; else ++pauses;
    rate = r;
    return 0;
}
@interface AVSampleBufferVideoRenderer : NSObject
@property CFTypeRef timebase;
@property BOOL requiresFlushToResumeDecoding, isReadyForMoreMediaData;
@property NSInteger status;
@property NSError *error;
- (void)enqueueSampleBuffer:(CMSampleBufferRef)sample;
- (CVPixelBufferRef)copyDisplayedPixelBuffer;
@end
@implementation AVSampleBufferVideoRenderer
- (void)enqueueSampleBuffer:(CMSampleBufferRef)sample {
    assert(self.isReadyForMoreMediaData && sent < 30 && [(__bridge NSNumber *)sample unsignedIntValue]==sent+1);
    assert((sent==0) == (rate==0));
    ++sent;
    if (fault==12) @throw [NSException exceptionWithName:@"send" reason:nil userInfo:nil];
    if (fault==13) now=16;
    if (fault==17 && sent==2) media=2./30.;
    _status=1;
}
- (CVPixelBufferRef)copyDisplayedPixelBuffer {
    assert(rate==0 && pauses==copies+1 && copies<2 && sent>=2);
    ++copies;
    now+=.004;
    if (fault==1) return NULL;
    if (fault==2) @throw [NSException exceptionWithName:@"copy" reason:nil userInfo:nil];
    if (fault==3) now=16;
    if (fault==4) media+=.01;
    if (fault==5) cool=false;
    return CFRetain((__bridge CFTypeRef)@(sent-1));
}
@end
static int readback135(BOOL hevc, CVPixelBufferRef image,
        CVPixelBufferRef a, const uint8_t *aa, CVPixelBufferRef b, const uint8_t *bb,
        CheckAllowed gate, BOOL *same, unsigned *tags) {
    assert(!hevc && gate() && !rate && a && b && aa==identity+sent-1 && bb==identity+sent-2);
    assert([(__bridge NSNumber *)a unsignedIntValue]==sent);
    assert([(__bridge NSNumber *)b unsignedIntValue]==sent-1);
    if (!image) return -1;
    if (fault==6) return -2;
    if (fault==7) return -5;
    if (fault==8) return -4;
    if (fault==9) return (int)sent;
    *same = YES; *tags = 7;
    if (fault==14) return -3;
    if (fault==15) { *same=NO; *tags=3; }
    if (fault==16) { *same=NO; return 0; }
    return (int)sent-2;
}
@interface CADisplayLink : NSObject
@property double targetTimestamp, timestamp;
@property BOOL isReadyForDisplay;
@property NSString *text;
@end
@implementation CADisplayLink @end
"""

CONTROLLER = r"""
#define SamplesController135 Page
enum { UISegmentedControlNoSegment = -1 };
@interface UISegmentedControl : NSObject
@property NSInteger selectedSegmentIndex;
@property BOOL enabled, hidden, dragging, decelerating, clipped;
@end
@implementation UISegmentedControl @end
static Job135 *active135;
static NSString *answers135[2];
static NSArray *options135(void) { return @[@"motion",@"still",@"none",@"unknown"]; }
@interface Page : NSObject {
@public BOOL _mounted, _busy, _sending, _render, stopped;
    UISegmentedControl *_choice, *_answer, *_page;
    NSUInteger _answerClip;
    Flow135 _flow;
    Copy135 _copy[2];
    CADisplayLink *_layer, *_link, *_details;
    Sample135 *_pending, *_latest, *_previous;
}
@property Job135 *run;
@end
@implementation Page
- (instancetype)init {
    self=[super init];
    _run=[Job135 new]; _run.tap=10; _run.deadline=16;
    _run.wake=dispatch_semaphore_create(0);
    _run.renderer=[AVSampleBufferVideoRenderer new];
    _run.clock=@1; _run.renderer.timebase=_run.base;
    _run.renderer.isReadyForMoreMediaData=YES;
    _link=[CADisplayLink new]; _layer=[CADisplayLink new];
    _mounted=_layer.isReadyForDisplay=YES;
    now=10; media=rate=0; sent=copies=pauses=resumes=0; cool=true;
    return self;
}
- (void)finish:(NSString *)reason detail:(NSString *)detail {
    assert(!detail); [self.run stop:reason]; stopped=YES;
    _pending=_latest=_previous=nil;
}
- (BOOL)accept:(Job135 *)job {
    if (stopped || job!=self.run) return NO;
    if (job.live && !issue135(job.renderer)) return YES;
    [self finish:@"refused" detail:nil]; return NO;
}
- (NSString *)report:(Job135 *)job { (void)job; return @""; }
- (BOOL)ownsWindow { return YES; }
- (BOOL)inView:(UISegmentedControl *)view { return !view.clipped; }
- (void)controls {}
- (void)offer {
    unsigned n=_flow.offered;
    assert(n==_run.ack && !_pending && accept135(&_flow,n));
    _pending = [Sample135 new];
    _pending.index=n; _pending.held=@(n+1); _pending.storage=identity+n;
}
- (void)pulse:(int)hz {
    now+=1./hz;
    media+=rate/hz;
    _link.timestamp=now; _link.targetTimestamp=now+1./hz;
    [self tick:_link];
}
"""

SCENARIOS = r"""
@end
static void pump(Page *page) {
    for(int i=0; i<4 && busy; ++i) {
        step(false); assert(reply); step(true);
    }
    (void)page;
    assert(!busy && !reply);
}
static void play(int hz, int error) {
    fault=error;
    Page *p=[Page new];
    for(int t=0; t<320 && !p->stopped && p.run.ack<30; ++t) {
        if (p->_flow.offered==p.run.ack) [p offer];
        [p pulse:hz];
        pump(p);
    }
    bool recoverable = fault==0 || fault==1 || fault==6 || fault==7 || fault==14 || fault==15 || fault==16;
    if (!recoverable) {
        assert(p->stopped && p.run.ack<30 && !p->_copy[0].checked && copies<=1);
        return;
    }
    assert(!p->stopped && sent==30 && p.run.ack==30 && p->_flow.confirmed==30);
    assert(p->_flow.media>=1 && now-p->_flow.last>=period135 && !p->_flow.late);
    assert(copies==2 && pauses==2 && resumes==3);
    assert(p->_flow.pulses>=(unsigned)hz && p->_flow.pulses<=(unsigned)hz+3);
    assert(!p->_flow.copyTicks && !p->_flow.sendingTicks);
    assert(!p->_flow.missing && !p->_flow.backpressure && !p->_flow.retries);
    assert(fabs(p->_flow.pulseMax-(1./hz+.004))<1e-10);
    for(int i=0;i<2;++i) {
        Copy135 c=p->_copy[i];
        assert(c.checked && window135(c.media)==i && fabs(c.pause-.004)<1e-10);
        assert(result135(c).length);
        if (!fault) assert(match135(c.frame,30,c.tags) && c.same);
        else if (fault==15) assert(!match135(c.frame,30,c.tags) && !c.same);
        else if (fault==16) assert(c.frame==0 && !c.same);
        else assert(c.frame==(fault==1?-1:fault==6?-2:fault==7?-5:-3));
    }
    if (!fault) assert(p->_copy[0].frame<p->_copy[1].frame);
}
static void answers(void) {
    Page *p=[Page new]; p.run=nil;
    p->_choice=[UISegmentedControl new]; p->_page=[UISegmentedControl new];
    UISegmentedControl *a=p->_answer=[UISegmentedControl new];
    a.enabled=YES; p->_answerClip=1; p->_flow.sent=1;
    for (int i=0;i<4;++i) {
        a.selectedSegmentIndex=0;
        a.clipped=i==0; p->_page.dragging=i==1; p->_page.decelerating=i==2;
        if (i==3) p->_flow.sent=1;
        else p->_flow.sent=2;
        [p answer:a];
        assert(a.selectedSegmentIndex==-1 && !answers135[0] && p->_answerClip==1);
    }
    p->_flow.sent=2; a.selectedSegmentIndex=0; [p answer:a];
    assert([answers135[0] isEqualToString:@"motion"] && !p->_answerClip);
    a.selectedSegmentIndex=1; [p answer:a];
    assert([answers135[0] isEqualToString:@"motion"] && !answers135[1]);
}
static void timings(void) {
    fault=0;
    Page *p=[Page new];
    [p pulse:60]; assert(!p->_flow.pulses && !p->_flow.missing);
    [p offer]; [p pulse:60]; pump(p); [p offer]; [p pulse:60];
    assert(busy && p->_flow.pulses==1);
    [p tick:p->_link]; assert(p->_flow.pulses==1 && !p->_flow.sendingTicks);
    [p pulse:60]; assert(p->_flow.sendingTicks==1 && p->_flow.pulses==2);
    step(false); step(true); assert(!p->stopped && sent==2);
    [p pulse:60]; assert(p->_flow.missing==1 && !p->_flow.backpressure);
    [p offer]; [p pulse:30]; pump(p);
    assert(sent==3 && fabs(p->_flow.pulseMax-1./30.)<1e-10);
    [p pulse:30]; assert(pauses==1 && busy);
    [p pulse:60]; assert(p->_flow.copyTicks==1 && p->_flow.sendingTicks==1);
    pump(p); assert(copies==1 && !p->stopped);
    // Enter a copy window after the next sample expired, during the stop,
    // or just as playback resumes. None of the three is a valid copy.
    for(int test=0; test<3; ++test) {
        fault=test==0?0:test+17;
        p=[Page new];
        for(int n=0; n<(test?3:2); ++n) {
            [p offer]; [p pulse:30]; pump(p);
        }
        assert(!p->stopped && sent==(test?3:2));
        [p offer]; media=.110-1./30.; [p pulse:30]; pump(p);
        assert(p->stopped && !p->_copy[0].checked && sent==(test?3:2));
        assert(pauses==(test!=0) && copies==(test==2));
    }
}
static void interruptions(void) {
    fault=0;
    Page *p=[Page new]; [p offer]; [p pulse:30];
    assert(busy); p.run.renderer.isReadyForMoreMediaData=NO;
    pump(p); assert(!sent && p->_pending && !p->_busy && p->_flow.retries==1);
    p.run.renderer.isReadyForMoreMediaData=YES;
    [p pulse:30]; pump(p); assert(sent==1 && p.run.ack==1);
    [p offer]; [p pulse:30]; step(false);
    [p finish:@"lost" detail:nil]; step(true);
    assert(p.run.ack==1 && sent==2 && !p->_pending && !p->_latest);
    fault=17;
    p=[Page new]; [p offer]; [p pulse:30]; pump(p);
    [p offer]; [p pulse:30]; pump(p);
    assert(p->stopped && sent==2 && p->_flow.sent==2);
    assert(p.run.ack==1 && p->_flow.confirmed==1 && !p->_pending);
    fault=0;
    for (int i=0;i<3;++i) {
        p=[Page new];
        for (int n=0;n<20;++n) {
            if (p->_flow.offered==p.run.ack) [p offer];
            [p pulse:30];
            if (pauses) break;
            pump(p);
        }
        assert(busy && pauses==1);
        if (i==0) [p.run changed];
        if (i==1) [p finish:@"lost" detail:nil];
        step(false);
        if (i==2) [p.run changed];
        step(true);
        assert(p->stopped && !p->_copy[0].checked && copies==(i==2));
    }
    p=[Page new]; [p offer]; [p pulse:30]; pump(p); [p offer];
    p.run.renderer.isReadyForMoreMediaData=NO;
    for (int i=0;i<6;++i) [p pulse:30];
    assert(p->stopped && sent==1 && p.run.ack==1 && p->_flow.backpressure==2);
    p=[Page new]; [p offer]; [p pulse:30]; pump(p); --now;
    assert(!p.run.live);
}
int main(void) {
    @autoreleasepool {
        assert(!valid135(0,0,0) && !valid135(10,10,16) && !valid135(10,11,10.5));
        assert(!valid135(10,10,NAN) && valid135(10,10,15.999));
        assert(settled135(10,12,15.99,true,false));
        assert(!settled135(10,12,16,true,false) && !settled135(10,12,11.9,true,false));
        assert(!settled135(10,12,13,false,false) && !settled135(10,12,13,true,true));
        assert(window135(.10)==0 && window135(.45)==-1 && window135(.55)==1 && window135(.93)==-1);
        assert(!match135(1,1,7) && !match135(-1,30,7) && !match135(2,30,5));
        assert(!answer135(1,0) && answer135(1,1) && !answer135(0,3) && answer135(30,0) && !answer135(2,4));
        Flow135 f = {0};
        assert(!accept135(&f,1) && accept135(&f,0) && !accept135(&f,0));
        assert(tick135(&f,1,2)==1 && tick135(&f,1,2)==0 && tick135(&f,1,1.5)==-1);
        assert(tick135(&f,NAN,3)==-1 && !advance135(&f,1));
        assert(plan135(&f,1,true)==Grant135 && plan135(&f,1,true)==Hold135);
        assert(!delivered135(&f,1,1,0) && delivered135(&f,0,1,0));
        assert(!delivered135(&f,0,1,0));
        assert(f.confirmed==1 && f.sent==1);
        // Both the exact end of the interval and any later return stop delivery.
        for (unsigned n=1; n<30; ++n) {
            double end=(n+1)/30.;
            for (int edge=-1;edge<=1;++edge) {
                Flow135 a={.offered=n+1,.sent=n,.confirmed=n,.running=true,.last=1};
                double at=edge<0?nextafter(end,0):edge>0?nextafter(end,INFINITY):end;
                assert(delivered135(&a,n,1.01,at)==(edge<0));
                assert(a.sent==n+1 && a.confirmed==n+(edge<0 && n<29));
                assert(a.late==1);
            }
        }
        for (int e=-1;e<=1;++e) {
            Flow135 g={.offered=2,.sent=1,.confirmed=1,.running=true,.last=10.05};
            assert(delivered135(&g,1,10.10+e*1e-9,.04));
            assert(g.gaps==(e>=0));
        }
        Copy135 sample={.checked=YES,.frame=4,.media=.110};
        assert([result135(sample) containsString:@"样本时间 133.3 ms"]);
        sample.frame=-3;
        assert(![result135(sample) containsString:@"样本时间"]);
        int rates[]={30,32,55,60,120,165};
        for (unsigned i=0;i<sizeof(rates)/sizeof(rates[0]);++i) play(rates[i],0);
        Flow135 h={.running=true};
        assert(!pulse135(&h,NAN,0,0) && pulse135(&h,12.,0,0) && !pulse135(&h,11.,0,0));
        assert(h.pulses==1 && h.pulseStart==12. && h.pulseLast==12.);
        answers(); timings();
        for (int i=1;i<=16;++i) play(30,i);
        interruptions();
    }
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
