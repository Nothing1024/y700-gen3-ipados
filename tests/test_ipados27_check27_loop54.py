# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the opt-in B-picture loop using only Foundation, fake clocks and counted image tokens."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

UI = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_local_ui33.py")))
HERE, HOST = UI["HERE"], UI["HOST"]

FAKES = r"""
static _Atomic unsigned living, peak, jobs, produced;
static _Atomic uint64_t stamp;
static unsigned launch;
static bool hotReader;
enum { Normal, Leave, Stop, Heat, Hide, Timeout, Pressure, Delayed, TailError, Short, Busy, BadIndex };
static int scenario;
@interface Token : NSObject @end
@implementation Token
- (instancetype)init {
    if ((self = [super init])) {
        unsigned n = ++living;
        assert(n <= 2); // displayed image plus one pending handoff
        if (n > peak) peak = n;
    }
    return self;
}
- (void)dealloc { --living; }
@end
static PreviewSample measure(uint64_t cpu, unsigned frame) {
    assert(!NSThread.isMainThread && frame < 30);
    uint64_t bytes = (cpu ? 50 : jobs ? 30+jobs : 20+launch)*1048576ull;
    if (!cpu && jobs == 3) bytes = 0; // no valid reading this round
    return (PreviewSample){cpu ? produced*1000000ull : 0, bytes};
}
#define previewSample measure
#define clock_gettime_nsec_np(clock) ((clock) == CLOCK_UPTIME_RAW ? (uint64_t)stamp : 100ull)
"""

WORKER = r"""
static CheckAllowed previous;
static PreviewSink stale;
PreviewStatus RunPreviewUntil(double until, CheckAllowed allowed, PreviewSink sink) {
    dispatch_assert_queue(worker);
    assert(!NSThread.isMainThread && allowed());
    assert(until > CACurrentMediaTime() && until <= CACurrentMediaTime()+4 && until <= 22.);
    if (previous) assert(!previous() && !stale(0, 0, (__bridge CGImageRef)@"obsolete"));
    previous = allowed; stale = sink;
    unsigned n = ++jobs;
    assert(n <= PreviewRounds);
    produced = 0;
    for (unsigned i=0; i<60; ++i) {
        if (n == 2 && i == 30 && scenario == Short) return PreviewOK;
        ++produced;
        @autoreleasepool {
            Token *image = [Token new];
            unsigned frame = n==2 && scenario==BadIndex ? 1 : i%30;
            if (!sink(i/30, frame, (__bridge CGImageRef)image)) return PreviewStopped;
        }
    }
    if (n==2 && scenario==Delayed) {
        dispatch_semaphore_signal(entered); take(unblock);
        assert(!allowed() && !sink(0, 0, (__bridge CGImageRef)@"obsolete"));
    }
    return n==2 && scenario==TailError ? PreviewFrameError : PreviewOK;
}
"""

SCENARIOS = r"""
static void tick(Fake *link, uint64_t gap) {
    stamp += gap;
    link.timestamp = CACurrentMediaTime();
    link.targetTimestamp = link.timestamp + 1./30.;
    @autoreleasepool { [c previewTick:link]; }
}
static void play(int which) {
    scenario=which; jobs=0; ++launch; stamp=2000000000ull;
    dispatch_block_t obsolete = timer;
    [c togglePreview];
    NSProgress *task = c.localRun;
    Fake *link = c->_previewLink;
    assert(c.previewing && task && task.totalUnitCount==5 && link);
    assert(!c->_run.enabled && !c->_vtButton.enabled && !c->_observe.enabled);
    unsigned shown = 0;
    for (unsigned r=0; r<(which==Normal?5u:2u); ++r) {
        if (r==1 && which==BadIndex) break;
        SPIN(c->_pendingImage);
        if (obsolete) obsolete();
        obsolete = timer;
        assert(task==c.localRun && c.previewing && c->_series.completed == r && !c->_accepted);
        assert(jobs==r+1 && produced==1 && link==c->_previewLink);
        if (r) assert(c->_screen.image && !c->_screen.hidden);
        for (unsigned i=0; i<60; ++i) {
            if (r==1 && which==Short && i==30) break;
            if (which==Busy && i==1) {
                // The next image cannot arrive until we drain the fake main queue.
                stamp += 35000000;
                link.timestamp = CACurrentMediaTime()-.004;
                link.targetTimestamp = link.timestamp+1./120.;
                [c previewTick:link]; // before the next 30 fps slot
                stamp += 45000000;
                link.timestamp = CACurrentMediaTime()-.021;
                link.targetTimestamp = CACurrentMediaTime()-.004;
                [c previewTick:link]; // 4 ms beyond target, no image yet
                [c previewTick:link]; // duplicate
                assert(c->_accepted==1 && !c->_pendingImage);
            }
            SPIN(c->_pendingImage);
            if (r==1 && i==10 && which>=Leave && which<=Pressure) {
                switch (which) {
                    case Leave: [c inactive]; break;
                    case Stop: [c togglePreview]; break;
                    case Heat: hot=true; [c localThermal:nil]; hot=false; [c previewTick:link]; break;
                    case Hide: w.hidden=YES; [c previewTick:link]; w.hidden=NO; break;
                    case Timeout: stamp=(uint64_t)(c->_previewDeadline*1e9)+1; [c previewTick:link]; break;
                    case Pressure: [c didReceiveMemoryWarning]; break;
                }
                assert(!c.previewing && task.cancelled);
                break;
            }
            assert(produced==i+1 && !c->_run.enabled);
            tick(link, i ? 33333333ull : 200000000ull);
            ++shown;
            assert(c->_accepted==i+1 && c->_series.delivered==shown && !c->_pendingImage);
        }
        if (c->_accepted!=60) break;
        [c previewTick:link]; // duplicate final target must not release the last slot
        assert(task.completedUnitCount==r && c->_screen.image);
        hotReader = which==Busy;
        tick(link,33333333ull);
        if (which==Busy) break;
        if (r==1 && which==Delayed) {
            take(entered);
            [c inactive]; [c togglePreview];
            assert(task.cancelled && c.localRun==task && !c.previewing && !c->_play.enabled);
            dispatch_semaphore_signal(unblock);
        }
    }
    SPIN(!c.localRun);
    hotReader=false;
    SPIN(!living);
    assert(peak==2 && !c->_screen.image && c->_screen.hidden && !c->_pendingImage);
    assert(!c.previewing && !c->_previewAck && !c->_previewLink && !c->_played && link.cancelled);
    assert(c->_play.enabled && c->_run.enabled && c->_observe.enabled && c->_textButton.enabled);
    NSString *text=c->_progress.text;
    assert([text containsString:@"校验完成"]==(which==Normal));
    assert(c->_series.delivered==shown && task.cancelled && task.completedUnitCount==c->_series.completed);
    if (which==Normal) {
        assert(jobs==5 && shown==300 && c->_series.completed==5 && c->_previewMetrics.longGaps==4);
        assert([text containsString:@"300 / 300"] && [text containsString:@"完整通过 5 / 5"]);
        assert([text containsString:@"轮间最长 233.3 ms"] && [text containsString:@"CPU 累计 300.0 ms"]);
        assert([text containsString:@"31.0 32.0 缺测 34.0 35.0"]);
        assert([text containsString:@"有效显示回调 295 次 · 跳过 0 次"]);
        assert([text containsString:@"到达时已过显示目标 0 次"] && ![text containsString:@"最多晚"]);
        assert([text containsString:@"不代表屏幕实际刷新率"]);
        if (launch>1) assert(c->_series.previousStart==(19+launch)*1048576ull);
    } else {
        assert(c->_series.completed==1 && jobs==(which==Busy?1u:2u));
        assert([text containsString:@"完整通过 1 / 5"]);
        if (which==Short) assert(shown==90 && [text containsString:@"不足"]);
        if (which==TailError) assert(shown==120 && [text containsString:@"像素校验失败"]);
        if (which==BadIndex) assert(shown==60 && [text containsString:@"顺序错误"]);
        if (which==Timeout) assert([text containsString:@"超时"]);
        if (which==Busy) {
            assert([text containsString:@"有效显示回调 61 次 · 跳过 1 次"]);
            assert([text containsString:@"到达时已过显示目标 1 次 · 最多晚 4000 µs · 最长连续 1 次"]);
            assert([text containsString:@"未到交接时点 1 次 · 到点无待交图 1 次"]);
        }
    }
    timer(); [c previewTick:link];
    assert(text==c->_progress.text && !c.previewing && !previous());
    printf("case=%d jobs=%u accepted=%u complete=%u alive=%u peak=%u\n",
           which, jobs, shown, c->_series.completed, living, peak);
}
int main(void) {
    @autoreleasepool {
        worker=dispatch_queue_create("loop.replay",DISPATCH_QUEUE_SERIAL);
        entered=dispatch_semaphore_create(0); unblock=dispatch_semaphore_create(0);
        c=[Controller new]; c->_jobs=dispatch_group_create(); c->_work=worker;
        c.viewIfLoaded=[Fake new]; w=c.viewIfLoaded.window=[Fake new]; w.windowScene=[Fake new];
        c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
        c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
        c->_play.enabled=c->_observe.enabled=c->_run.enabled=w.isKeyWindow=YES;
        for (int i=Normal; i<=BadIndex; ++i) play(i);
        play(Normal);
        stale=nil; previous=nil;
    }
}
"""


def controller():
    src = (HERE / "Main.m").read_text()
    def cut(a, b):
        i = src.index(a)
        return src[i:src.index(b, i)]
    fields = cut("UIButton *_play;", "\n#endif\n}")
    methods = "".join(cut(*pair) for pair in (
        ("- (void)cancelPath {", "- (void)observeOnce {"),
        ("- (BOOL)deferBusyJob:", "- (void)addTextTo:"),
        ("#if CHECK27_PREVIEW_LOCAL\n- (NSString *)localTitle {", "\n#endif\n\n- (void)didReceiveMemoryWarning"),
        ("- (void)didReceiveMemoryWarning {", "- (void)endDragSample:"),
        ("- (void)inactive {", "@end")))
    template = UI["MODEL"]
    prefix = template[:template.index("enum { Play,")]
    prefix = (prefix.replace('#define previewSample(cpu,frame) ((void)(cpu), (void)(frame), (PreviewSample){0})', FAKES)
              .replace("@interface Fake : NSObject", "@interface Fake : NSObject\n@property(strong) Token *token;")
              .replace('assert(NSThread.isMainThread && [(__bridge id)i isEqual:@"token"]);', 'assert(NSThread.isMainThread);')
              .replace("return [super init];", "if ((self = [super init])) self.token = (__bridge Token *)i; return self;")
              .replace("bool hot, expired;", "bool hot;")
              .replace("expired ? 6. : 2.", "stamp / 1e9")
              .replace("busy(void) { return false;", "busy(void) { return hotReader;"))
    body = template[template.index("#define dispatch_after schedule"):template.index("static void start(int m)")]
    body = body.replace("#undef dispatch_semaphore_signal", "")
    return prefix + WORKER + body.replace("// FIELDS", fields).replace("// METHODS", methods) + SCENARIOS


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class LoopReplay(unittest.TestCase):
    def test_five_rounds_and_reentry(self):
        flags = ("#define CHECK27_PREVIEW_MOTION 1\n#define TB_FRAME_MOTION 1\n"
                 "#define CHECK27_PREVIEW_REORDER 1\n#define TB_FRAME_REORDER 1\n"
                 "#define CHECK27_PREVIEW_LOOP 1\n")
        for gpu in (0, 1):
            with self.subTest(metal=gpu), tempfile.TemporaryDirectory() as tmp:
                HOST["build_and_replay"](flags + f"#define CHECK27_PREVIEW_METAL {gpu}\n" + controller(),
                                         HERE, Path(tmp), 1)


if __name__ == "__main__":
    unittest.main()
