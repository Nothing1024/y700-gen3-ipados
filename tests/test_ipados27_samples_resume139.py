# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the real 135 controls and cleanup around scene replacement, without a UI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
SRC = (APP / "Check27Samples135.m").read_text()


def part(a, b):
    pos = SRC.index(a)
    return SRC[pos:SRC.index(b, pos + len(a))]


@unittest.skipUnless(sys.platform == "darwin", "requires Foundation")
class Reconnect(unittest.TestCase):
    def test_replaced_before_flush(self):
        code = (PRE + part("static bool valid135(", "static bool accept135(")
                + part("static bool answer135(", "// POLICY135_END")
                + part("@interface Job135", "static NSString *issue135")
                + part("static Job135 *active135", "static NSArray<NSString *> *options135")
                + PAGE + part("- (void)controls {", "- (void)answer:")
                + part("- (void)selected {", "- (NSString *)report:")
                + part("- (void)finish:", "- (BOOL)accept:")
                + part("- (void)inactive {", "- (void)lost:")
                + part("- (void)didReceiveMemoryWarning", "\n@end")
                + part("- (void)toggle {", "    NSUInteger index = _choice.selectedSegmentIndex;\n    if (index >= 2")
                + MAIN)
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT", None)
            exe = Path(td)/"resume"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-",
                            "-fobjc-arc", "-fblocks", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-framework", "Foundation", "-o", exe],
                           input=code, text=True, cwd=td, env=env, check=True, timeout=30)
            subprocess.run([exe], cwd=td, env=env, check=True, timeout=12)


PRE = r"""
#import <Foundation/Foundation.h>
#include <math.h>
#include <stdbool.h>
enum { HDSeconds=6, Count135=30, UIControlStateNormal=0, UISegmentedControlNoSegment=-1 };
typedef CFTypeRef CMTimebaseRef;
static double now=10;
static BOOL cool135(void) { return YES; }
static double CACurrentMediaTime(void) { return now; }
static unsigned failures, starts;
#define REQUIRE(expr) do { if (!(expr)) { fprintf(stderr,"FAIL %s\n", #expr); ++failures; } } while (0)

@interface Control139 : NSObject
@property BOOL hidden, enabled;
@property NSString *title, *text;
@property NSInteger selectedSegmentIndex;
@end
@implementation Control139
- (void)setEnabled:(BOOL)b forSegmentAtIndex:(NSUInteger)n { (void)b; (void)n; }
- (void)setTitle:(NSString *)title forState:(int)s { (void)s; self.title=title; }
- (void)removeFromSuperlayer {}
- (void)invalidate {}
@end

#define AVSampleBufferVideoRenderer TestFlush139
@class SamplesController135;
@interface TestFlush139 : NSObject
@property(nonatomic,copy) dispatch_block_t pending;
@end
@implementation TestFlush139
- (void)flushWithRemovalOfDisplayedImage:(BOOL)remove completionHandler:(dispatch_block_t)done {
    self.pending=done;
}
@end
"""

PAGE = r"""
@interface Base139 : NSObject
@end
@implementation Base139
- (void)didReceiveMemoryWarning {}
@end
@interface SamplesController135 : Base139 {
@public
    Control139 *_choice, *_button, *_answer, *_question, *_status, *_history, *_details;
    Control139 *_link, *_timer, *_layer;
    NSArray *_observers;
    id _pending, _previous, _latest;
    dispatch_queue_t _render;
    BOOL _complete, _front;
    unsigned _answerClip;
    struct { unsigned sent; } _flow;
}
@property(atomic,strong) Job135 *run;
@end
@implementation SamplesController135
- (instancetype)init {
    self=[super init]; _front=YES;
    _choice=[Control139 new]; _button=[Control139 new]; _answer=[Control139 new];
    _question=[Control139 new]; _status=[Control139 new]; _history=[Control139 new];
    _details=[Control139 new]; _render=dispatch_queue_create("tests.139",DISPATCH_QUEUE_SERIAL);
    return self;
}
- (BOOL)ownsWindow { return _front; }
- (BOOL)visible { return _front; }
- (NSString *)report:(Job135 *)job { return job.hevc ? @"B" : @"A"; }
"""
MAIN = r"""
    if (tap && _button.enabled) ++starts;
}
@end

static SamplesController135 *page(unsigned clip) {
    SamplesController135 *p=[SamplesController135 new];
    p->_choice.selectedSegmentIndex=clip;
    [p selected];
    return p;
}
static SamplesController135 *start(BOOL complete) {
    history135[0]=history135[1]=reports135[0]=reports135[1]=nil;
    now=10;
    SamplesController135 *p=page(0);
    Job135 *j=p.run=active135=[Job135 new];
    j.tap=10; j.deadline=16;
    j.wake=dispatch_semaphore_create(0); j.group=dispatch_group_create();
    j.renderer=[TestFlush139 new];
    p->_link=[Control139 new]; p->_timer=[Control139 new];
    p->_complete=complete; p->_flow.sent=complete?30:3;
    if (complete) [p finish:@"completed" detail:@"verified"];
    else [p inactive];
    // Render queue has invoked flush. The renderer still owns the completion.
    dispatch_sync(p->_render, ^{});
    REQUIRE(active135==j && j.renderer.pending && !p->_link && !p->_timer);
    return p;
}
static void drain(void) {
    Job135 *job=active135;
    dispatch_block_t leave=job.renderer.pending;
    job.renderer.pending=nil;
    if (!leave) exit(2);
    leave(); leave(); // Duplicate callback must not release twice.
    __block BOOL returned=NO;
    dispatch_group_notify(job.group, dispatch_get_main_queue(), ^{
        returned=YES; CFRunLoopStop(CFRunLoopGetMain());
    });
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 1, false);
    REQUIRE(returned && !active135);
}
static void replaced(BOOL complete) {
    __weak SamplesController135 *old;
    __weak SamplesController135 *brief;
    @autoreleasepool {
        SamplesController135 *p=start(complete); old=p;
        p->_front=NO;
        [p inactive]; [p inactive];
    }
    REQUIRE(!old);
    @autoreleasepool {
        SamplesController135 *p=page(1); brief=p;
        p->_front=NO; [p inactive];
    }
    REQUIRE(!brief);
    SamplesController135 *next=page(complete?0:1);
    next->_choice.selectedSegmentIndex=complete?1:0; [next selected];
    REQUIRE(!next->_button.enabled && !next->_answer.enabled);
    next->_choice.selectedSegmentIndex=complete?0:1; [next selected];
    REQUIRE(!next->_button.enabled && !next->_answer.enabled);
    if (next->_button.enabled) [next toggle]; // On a stale page this reports busy.
    now=12;
    drain();
    REQUIRE([next->_history.text containsString:history135[0]]);
    REQUIRE(!next->_answer.enabled && !next.run && !starts && !history135[1]);
    if (complete) {
        REQUIRE([history135[0] containsString:@"未采信"]);
        REQUIRE([next->_status.text isEqualToString:history135[0]] && !next->_button.enabled);
        REQUIRE([next->_details.text containsString:@"verified"]);
    } else {
        REQUIRE(next->_button.enabled && !next->_details.text.length);
        REQUIRE(![next->_status.text containsString:@"正在收尾"]);
    }
}
int main(void) {
    @autoreleasepool {
        replaced(NO); replaced(YES);
        for (int i=0;i<4;i++) {
            SamplesController135 *p=start(YES);
            if (i==1) { p->_front=NO; [p inactive]; p->_front=YES; }
            if (i==3) [p didReceiveMemoryWarning];
            now=i==2?16:12;
            drain();
            REQUIRE(!p.run && !p->_button.enabled && p->_choice.enabled);
            REQUIRE((i==0)==p->_answer.enabled);
            REQUIRE((i==0)==[p->_status.text isEqualToString:@"completed"]);
            p->_choice.selectedSegmentIndex=1; [p selected];
            REQUIRE(p->_button.enabled && !p->_answer.enabled && !starts);
        }
    }
    return failures ? 1 : 0;
}
"""

if __name__ == "__main__":
    unittest.main()
