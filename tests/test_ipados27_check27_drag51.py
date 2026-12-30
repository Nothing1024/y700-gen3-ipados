# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise Check27's drag sample across focus changes with synthetic time and local doubles."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

HOST = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = HOST["HERE"]

MODEL = r"""
#import "Checks.h"
#include <assert.h>
#define CHECK27_PREVIEW_LOCAL CHECK27_PREVIEW
enum { UISceneActivationStateForegroundActive = 0 };
static BOOL cool(void) { return YES; }
static void (^deadline)(void);
#define dispatch_after(t, q, block) (deadline = [block copy])

@interface Fake : NSObject
@property(strong) Fake *window, *windowScene;
@property BOOL isKeyWindow, hidden, enabled;
@property int activationState;
@property unsigned stops;
@property double timestamp;
@property(copy) NSString *text;
@end
@implementation Fake
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (Fake *)displayLinkWithTarget:(id)t selector:(SEL)sel { assert(t && sel); return [Fake new]; }
+ (id)mainRunLoop { return nil; }
- (void)addToRunLoop:(id)loop forMode:(id)mode { (void)loop; (void)mode; }
- (void)invalidate { ++_stops; }
@end
typedef Fake UIWindow, UIWindowScene, UIScrollView, CADisplayLink;
#define NSRunLoop Fake
@interface Controller : Fake {
@public
    Fake *_timing, *_link, *_observe, *_run, *_path, *_textWindow, *_vtWindow, *_previewWindow;
    BOOL _previewUserScrolled;
    Frames _frames;
    unsigned _actions;
}
@property(strong) Fake *viewIfLoaded, *vtRun, *localRun;
@property BOOL running, previewing;
@end
@implementation Controller
- (Fake *)view { return self.viewIfLoaded; }
- (void)cancelPath {}
- (void)expirePower {}
- (void)finish:(NSString *)reason { (void)reason; }
- (void)stopText:(NSString *)reason { (void)reason; }
- (void)stopVT:(NSString *)reason { (void)reason; }
- (void)stopPreview:(NSString *)reason { (void)reason; }
// METHODS
@end

static void tick(Controller *c, Fake *link, double t) {
    link.timestamp = t;
    [c tick:link];
}
static int replay(int mode) {
    Controller *c = [Controller new];
    c.viewIfLoaded = [Fake new];
    Fake *w = c.viewIfLoaded.window = [Fake new];
    w.windowScene = [Fake new];
    w.isKeyWindow = YES;
    c->_timing = [Fake new];
    c->_observe = [Fake new];
    c->_run = [Fake new];
    c->_run.enabled = c->_observe.enabled = YES;

    [c scrollViewWillBeginDragging:nil];
    Fake *link = c->_link;
    assert(link && deadline);
    void (^oldTimeout)(void) = deadline;
    tick(c, link, 1.000);
    tick(c, link, 1.016);
    [c scrollViewDidEndDragging:nil willDecelerate:YES];
    [c windowLost:[NSNotification notificationWithName:@"other" object:[Fake new]]];
    [c observeOnce]; [c check];
    assert(c->_link == link && !link.stops && !c->_actions);
    if (mode == 0 || mode == 1) {
        if (mode == 0) w.isKeyWindow = NO;
        else w.hidden = YES;
        [c windowLost:[NSNotification notificationWithName:@"lost" object:w]];
        w.isKeyWindow = YES;
        w.hidden = NO;
    } else if (mode == 2) [c viewWillDisappear:YES];
    else [c inactive];
    [c observeOnce]; [c check];
    tick(c, link, 2.516);  // Return without a scene deactivation or another drag.
    [c scrollViewDidEndDecelerating:nil];
    BOOL valid = c->_actions == 2 && c->_frames.intervals == 1 && c->_frames.over20 == 0 &&
                 [c->_timing.text containsString:@"最长 16.0 ms"] && link.stops == 1 && !c->_link;
    printf("preview=%d interrupt=%d actions=%u/2 intervals=%u max_ms=%.1f pass=%d\n",
           CHECK27_PREVIEW, mode, c->_actions, c->_frames.intervals, c->_frames.maxMs, valid);
    [c scrollViewWillBeginDragging:nil];
    Fake *next = c->_link;
    assert(next && next != link);
    oldTimeout();
    tick(c, link, 3.1);
    assert(c->_link == next && !c->_frames.intervals && !c->_frames.last);
    tick(c, next, 3.2); tick(c, next, 3.23);
    [c scrollViewDidEndDragging:nil willDecelerate:NO];
    deadline(); deadline = nil;
    assert(next.stops == 1 && !c->_link && c->_frames.intervals == 1 && c->_frames.over20 == 1);
    return !valid;
}
int main(void) {
    @autoreleasepool {
        int failures = 0;
        for (int mode = 0; mode < 4; ++mode) failures += replay(mode);
        return failures;
    }
}
"""


def controller():
    source = (HERE / "Main.m").read_text()

    def section(first, last):
        start = source.index(first)
        return source[start:source.index(last, start)]

    methods = section("- (void)windowLost:", "- (void)observeOnce {")
    # Stop at each entry guard. Never perform power, path, image or media work.
    methods += section("- (void)observeOnce {", "    _observe.enabled = NO;") + "    ++_actions;\n}\n"
    methods += section("- (void)check {", "    if ([self deferBusyJob:") + "    ++_actions;\n}\n"
    methods += section("- (void)viewWillDisappear:", "- (void)dealloc")
    methods += section("- (void)endDragSample:", "@end")
    return MODEL.replace("// METHODS", methods)


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires Mac SDK")
class DragFocus(unittest.TestCase):
    def test_foreground_drag_interruption_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            for preview in (0, 1):
                with self.subTest(preview=preview):
                    HOST["build_and_replay"](controller(), HERE, Path(tmp), preview)


if __name__ == "__main__":
    unittest.main()
