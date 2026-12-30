# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the preview controller with synthetic scroll geometry and 60 image tokens."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

EXIT = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_preview_exit45.py")))
HOST, HERE = EXIT["HOST"], EXIT["HERE"]

GEOMETRY = r"""
#define CGRectGetHeight NSHeight
#define CGRectContainsRect NSContainsRect
#define CGRectIsEmpty NSIsEmptyRect
@property CGRect bounds;
@property BOOL tracking, dragging, decelerating, needsLayout;
@property(copy) void (^pendingLayout)(void);
@property unsigned moves;
@property(strong) Fake *superview;
@end
@implementation Fake
- (void)setNeedsLayout { self.needsLayout = YES; }
- (void)viewDidLayoutSubviews {}
- (void)layoutIfNeeded {
    if (self.pendingLayout) self.pendingLayout();
    self.pendingLayout = nil;
}
- (CGRect)convertRect:(CGRect)rect fromView:(Fake *)view {
    assert(view && NSThread.isMainThread);
    rect.origin.y += 320.; // The button starts near the bottom of a 372 pt viewport.
    return rect;
}
- (void)scrollRectToVisible:(CGRect)rect animated:(BOOL)animated {
    assert(!animated && NSThread.isMainThread && !self.tracking && !self.dragging && !self.decelerating);
    CGRect b = self.bounds;
    assert(rect.size.height <= b.size.height);
    if (rect.origin.y < b.origin.y) b.origin.y = rect.origin.y;
    if (NSMaxY(rect) > NSMaxY(b)) b.origin.y = NSMaxY(rect) - b.size.height;
    self.bounds = b;
    ++self.moves;
}
"""

REPLAY = r"""
static int exercise(bool compact) {
    c = [Controller new]; c->_jobs = dispatch_group_create(); c->_work = worker;
    c.viewIfLoaded = [Fake new]; w = c.viewIfLoaded.window = [Fake new]; w.windowScene = [Fake new];
    w.isKeyWindow = YES;
    c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
    c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
    c->_play.enabled=c->_observe.enabled=c->_run.enabled=YES; c->_screen.hidden=YES;
    Fake *player = c->_screen.superview = [Fake new], *scroll = [Fake new], *fit = [Fake new];
    // CONNECT
    scroll.bounds = NSMakeRect(0.,0.,500.,compact ? 372. : 820.);
    [c togglePreview];
    assert(c.previewing && !fit.active && !scroll.moves);
    [c viewDidLayoutSubviews];
    assert(!scroll.moves);
    Fake *link = c->_previewLink;
    unsigned visible=0, hidden=0;
    for (unsigned i=0; i<60; ++i) {
        SPIN(c->_pendingImage);
        link.timestamp = 1. + i/30.;
        link.targetTimestamp = link.timestamp + 1./30.;
        [c previewTick:link];
        assert(c->_accepted == i+1 && !c->_pendingImage && c->_screen.image);
        if (compact && i==30) scroll.bounds=NSMakeRect(0.,scroll.bounds.origin.y,380.,186.);
        // Fake Auto Layout with a 44 pt button, 20 pt progress line and two 12 pt gaps.
        const double header=88.;
        double h=fmin(260.,scroll.bounds.size.width*9./16.);
        if (fit.active) h=fmin(h,scroll.bounds.size.height-header);
        assert(h > 0);
        NSRect area=NSMakeRect(0.,0.,scroll.bounds.size.width,header+h);
        if (i==0 || i==30) scroll.pendingLayout=^{ player.bounds=area; };
        if (i==0) {
            scroll.tracking=YES; [c viewDidLayoutSubviews]; scroll.tracking=NO;
            scroll.dragging=YES; [c viewDidLayoutSubviews]; scroll.dragging=NO;
            scroll.decelerating=YES; [c viewDidLayoutSubviews]; scroll.decelerating=NO;
            assert(!scroll.moves);
        }
        [c viewDidLayoutSubviews];
        [c viewDidLayoutSubviews]; // repeated layout must leave a visible player alone
        [scroll layoutIfNeeded];
        NSRect rect=[scroll convertRect:player.bounds fromView:player];
        if (NSContainsRect(scroll.bounds,rect)) ++visible;
        if (NSMaxY(scroll.bounds) <= NSMinY(rect)+header) ++hidden;
    }
#if CHECK27_PREVIEW_LOCAL
    link.timestamp += 1./30.; link.targetTimestamp += 1./30.;
    [c previewTick:link];
    SPIN(!c.localRun);
#else
    SPIN(!c.previewing);
#endif
    [c viewDidLayoutSubviews];
    assert(!fit.active && !c.previewing && [c->_progress.text containsString:@"校验完成"]);
    printf("local=%d metal=%d compact=%d accepted=%u whole=%u below=%u moves=%u\n",
           CHECK27_PREVIEW_LOCAL,CHECK27_PREVIEW_METAL,compact,c->_accepted,visible,hidden,scroll.moves);
    return visible!=60 || scroll.moves!=(compact ? 2u : 0u);
}

static int drag(void) {
    c = [Controller new]; c->_jobs = dispatch_group_create(); c->_work = worker;
    c.viewIfLoaded = [Fake new]; w = c.viewIfLoaded.window = [Fake new]; w.windowScene = [Fake new];
    w.isKeyWindow = YES;
    c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
    c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
    c->_play.enabled=c->_observe.enabled=c->_run.enabled=YES; c->_screen.hidden=YES;
    Fake *player = c->_screen.superview = [Fake new], *scroll = [Fake new], *fit = [Fake new];
    // CONNECT
    scroll.bounds=NSMakeRect(0.,0.,500.,372.);
    player.bounds=NSMakeRect(0.,0.,500.,348.);
    [c togglePreview];
    SPIN(c->_pendingImage);
    Fake *link = c->_previewLink;
    link.timestamp=1.; link.targetTimestamp=1.+1./30.;
    [c previewTick:link];
    [c scrollViewWillBeginDragging:scroll];
    [c viewDidLayoutSubviews];
    assert(!scroll.moves);
#if CHECK27_PREVIEW_LOCAL
    assert(!c.previewing);
    SPIN(!c.localRun);
#else
    assert(c.previewing);
    [c inactive];
#endif
    assert(!fit.active);
    SPIN(!dispatch_group_wait(c->_jobs,DISPATCH_TIME_NOW));
    return 0;
}
int main(void) {
    @autoreleasepool {
        worker=dispatch_queue_create("preview.viewport",DISPATCH_QUEUE_SERIAL);
        int failures=exercise(true);
        failures+=exercise(false);
        failures+=drag();
        return failures;
    }
}
"""


def controller():
    source = (HERE / "Main.m").read_text()
    code = EXIT["controller"]().split("static int failures;")[0]
    code = code.replace("- (void)setNeedsLayout {}", "")
    code = code.replace("@end\n@implementation Fake", GEOMETRY).replace(
        "typedef Fake UIWindow,", "typedef Fake UIView, UIWindow,")
    worker = EXIT["WORKER"]
    code = code.replace(worker, worker.replace("#if CHECK27_PREVIEW_METAL",
                                               "#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL"))
    start = source.index("- (void)scrollViewWillBeginDragging:")
    methods = source[start:source.index("    if (self.running || !cool())", start)] + " (void)scroll;\n}\n"
    connection = ""
    if "- (void)viewDidLayoutSubviews {" in source:
        start = source.index("- (void)viewDidLayoutSubviews {")
        methods += source[start:source.index("#if CHECK27_PREVIEW_LOCAL\n- (NSString *)localTitle", start)]
        connection = "c->_previewScroll = scroll; c->_previewFit = fit;"
    code = code.replace("- (void)cancelPath {", methods + "\n- (void)cancelPath {")
    return code + REPLAY.replace("// CONNECT", connection)


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class Viewport(unittest.TestCase):
    def test_layout_contract(self):
        source = (HERE / "Main.m").read_text()
        self.assertIn("_previewScroll = scroll;", source)
        self.assertIn("[self.viewIfLoaded setNeedsLayout];", source)
        self.assertIn("initWithArrangedSubviews:@[_play, _progress, _screen]", source)
        self.assertIn("player.heightAnchor constraintLessThanOrEqualToAnchor:_previewScroll.frameLayoutGuide.heightAnchor", source)
        self.assertIn("_screen.contentMode = UIViewContentModeScaleAspectFit;", source)

    def test_edge_resize_stable_and_drag(self):
        for local in (0, 1):
            for metal in (0, 1):
                flags = f"#define CHECK27_PREVIEW_LOCAL {local}\n#define TB_AV_LOCAL {local}\n"
                flags += f"#define CHECK27_PREVIEW_METAL {metal}\n#define CHECK27_PREVIEW_FULL_RES {int(local or metal)}\n"
                with self.subTest(local=local, metal=metal), tempfile.TemporaryDirectory() as tmp:
                    HOST["build_and_replay"](flags + controller(), HERE, Path(tmp), 1)


if __name__ == "__main__":
    unittest.main()
