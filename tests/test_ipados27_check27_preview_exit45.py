# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the original non-MP4 controller with fake scene changes and a bounded serial worker."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

LOCAL = runpy.run_path(str(Path(__file__).with_name('test_ipados27_check27_local_ui33.py')))
HOST, HERE = LOCAL['HOST'], LOCAL['HERE']

WORKER = r"""
enum { Play, Block, Missing, TailError, OutOfOrder };
static int mode;
static _Atomic unsigned sent;
static CheckAllowed last;
#if CHECK27_PREVIEW_METAL
PreviewStatus RunPreviewUntil(double until, CheckAllowed allowed, PreviewSink sink) {
    assert(until == 6.);
#else
PreviewStatus RunPreview(CheckAllowed allowed, PreviewSink sink) {
#endif
    dispatch_assert_queue(worker);
    assert(!NSThread.isMainThread);
    last = allowed;
    if (mode == Missing) return PreviewOK;
    if (mode == Block) {
        dispatch_semaphore_signal(entered);
        take(unblock);
        assert(!allowed() && !sink(0, 0, (__bridge CGImageRef)@"token"));
        return PreviewOK; // Simulate a late terminal callback.
    }
    for (unsigned i=0; i<60; ++i) {
        ++sent;
        if (!sink(i/30, mode == OutOfOrder ? 1 : i%30, (__bridge CGImageRef)@"token")) return PreviewStopped;
    }
    return mode == TailError ? PreviewFrameError : PreviewOK;
}
"""

SCENARIOS = r"""
static int failures;
#define EXPECT(cond) do { if (!(cond)) { ++failures; fprintf(stderr,"case %d failed: %s\n",which,#cond); } } while(0)
enum { Normal, Leave, LostKey, Hide, ReplaceScene, ReplaceWindow, LastInactive, LateError,
       LateReply, EarlySuccess, WrongOrder, Interrupted, OffKey, Hidden, LastWindow, TimeLimit, Pressure };
static int scenario(int which) {
    c=[Controller new]; c->_jobs=dispatch_group_create(); c->_work=worker;
    c.viewIfLoaded=[Fake new]; w=c.viewIfLoaded.window=[Fake new]; w.windowScene=[Fake new];
    c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
    c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
    c->_play.enabled=c->_observe.enabled=c->_run.enabled=YES; c->_screen.hidden=YES; c->_progress.text=@"";
    w.isKeyWindow=which!=OffKey; w.hidden=which==Hidden;
    timer=nil; sent=0; last=nil; mode=Play;
    if (which==LateReply) mode=Block;
    if (which==EarlySuccess) mode=Missing;
    if (which==WrongOrder) mode=OutOfOrder;
    if (which==LateError) mode=TailError;
    [c togglePreview];
    if (which==OffKey || which==Hidden) {
        EXPECT(!c.previewing && !c->_played && !timer);
        if (c.previewing) [c inactive];
        return 0;
    }
    assert(c.previewing && timer);
    Fake *link = c->_previewLink;
    if (which==LateReply) {
        take(entered); [c inactive]; dispatch_semaphore_signal(unblock);
    } else if (which!=EarlySuccess && which!=WrongOrder) {
        int limit=(which==Normal || which==LastInactive || which==LateError || which==LastWindow) ? 60 : 30;
        for (int i=0;i<limit;++i) {
            SPIN(c->_pendingImage);
            assert(c->_accepted==(unsigned)i && sent==(unsigned)i+1);
            link.timestamp = 1. + i/30.;
            link.targetTimestamp = link.timestamp + 1./30.;
            [c previewTick:link];
        }
        if (which==LastInactive) [c inactive];
        if (which==LastWindow) w.hidden=YES; // Terminal block queued but not yet delivered.
        if (limit==30) {
            SPIN(c->_pendingImage);
            [c windowLost:[NSNotification notificationWithName:@"other" object:[Fake new]]];
            assert(c.previewing && c->_accepted==30 && c->_pendingImage);
            link.timestamp+=1./30.; link.targetTimestamp+=1./30.;
            switch(which) {
                case Leave: [c viewWillDisappear:YES]; break;
                case LostKey: w.isKeyWindow=NO; [c windowLost:[NSNotification notificationWithName:@"lost" object:w]]; break;
                case Hide: w.hidden=YES; break;
                case ReplaceScene: w.windowScene=[Fake new]; break;
                case ReplaceWindow: {
                    Fake *next=[Fake new]; next.isKeyWindow=YES; next.windowScene=w.windowScene;
                    c.viewIfLoaded.window=next; break;
                }
                case Interrupted: [c inactive]; break;
                case TimeLimit: expired=true; break;
                case Pressure: [c didReceiveMemoryWarning]; break;
            }
            if (which==Leave || which==LostKey) EXPECT(!c.previewing && link.cancelled);
            [c previewTick:link];
            expired=false;
            EXPECT(!c.previewing && link.cancelled && !last() && c->_accepted==30);
            if (c.previewing) [c inactive];
        }
    }
    SPIN(!c.previewing);
    EXPECT(!c->_pendingImage && !c->_previewAck && link.cancelled);
    EXPECT(c->_run.enabled && c->_observe.enabled && c->_played && !c->_play.enabled);
    EXPECT([c->_progress.text containsString:@"校验完成"] == (which==Normal));
    EXPECT((bool)c->_screen.image == (which==Normal) && c->_screen.hidden == (which!=Normal));
    if (which==LateError) EXPECT([c->_progress.text containsString:@"像素校验失败"]);
    if (which==WrongOrder) EXPECT([c->_progress.text containsString:@"顺序错误"]);
    if (which==EarlySuccess) EXPECT([c->_progress.text containsString:@"不足"]);
    return 0;
}
int main(void) {
    @autoreleasepool {
        worker=dispatch_queue_create("check.preview.exit",DISPATCH_QUEUE_SERIAL);
        entered=dispatch_semaphore_create(0); unblock=dispatch_semaphore_create(0);
        for (int i=Normal;i<=Pressure;++i) {
            scenario(i);
            NSString *s=c->_progress.text;
            SPIN(!dispatch_group_wait(c->_jobs, DISPATCH_TIME_NOW));
            dispatch_semaphore_t done=dispatch_semaphore_create(0);
            dispatch_async(dispatch_get_main_queue(), ^{ dispatch_semaphore_signal(done); });
            SPIN(!dispatch_semaphore_wait(done, DISPATCH_TIME_NOW));
            if (timer) timer();
            assert(!c.previewing && [c->_progress.text isEqual:s] && !c->_pendingImage);
        }
    }
    return failures ? 1 : 0;
}
"""


def controller():
    source = (HERE / 'Main.m').read_text()

    def section(start, stop):
        i = source.index(start)
        return source[i:source.index(stop, i)]

    fields = section('UIButton *_play;', '\n#endif\n}')
    methods = section('- (void)cancelPath {', '- (void)observeOnce {')
    methods += section('- (BOOL)deferBusyJob:', '- (void)addTextTo:')
    methods += section('- (void)viewWillDisappear:', '- (void)dealloc')
    methods += section('#if CHECK27_PREVIEW_LOCAL\n- (NSString *)localTitle {',
                       '\n#endif\n\n- (void)didReceiveMemoryWarning')
    methods += section('- (void)didReceiveMemoryWarning {', '- (void)endDragSample:')
    methods += section('- (void)inactive {', '@end')
    base = LOCAL['MODEL']
    fake = base[base.index('#import "PreviewMetrics.h"'):base.index('enum { Play,')]
    fake += WORKER + base[base.index('#define dispatch_after schedule'):base.index('static void start(int m)')]
    return fake.replace('// FIELDS', fields).replace('// METHODS', methods) + SCENARIOS


@unittest.skipUnless(sys.platform == 'darwin' and HOST['SDK'].is_dir(), 'requires macOS SDK')
class PreviewExit(unittest.TestCase):
    def test_normal_terminal_and_late_callbacks(self):
        for flags in ('', '#define CHECK27_PREVIEW_FULL_RES 1\n#define CHECK27_PREVIEW_METAL 1\n'):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                HOST['build_and_replay'](flags + controller(), HERE, Path(tmp), 1)


if __name__ == '__main__':
    unittest.main()
