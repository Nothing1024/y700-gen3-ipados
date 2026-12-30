# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real Check27 button and presentation code on Foundation doubles."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
HOST = runpy.run_path(str(HERE / 'test_ipados27_check27_present57.py'))
MAIN = (HOST['HERE'] / 'Main.m').read_text()


def span(first, last):
    i = MAIN.index(first)
    return MAIN[i:MAIN.index(last, i)]


UI = r'''
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define CGRectUnion NSUnionRect
#define CGRectGetWidth NSWidth
#define CGRectGetHeight NSHeight
typedef Mock UIStackView, UIButton, UILabel, UIScrollView, NSLayoutConstraint;
#define UIButtonConfiguration Mock
enum { UIControlEventTouchUpInside, UIFontTextStyleFootnote, UIFontTextStyleCaption1,
       UILayoutPriorityDefaultHigh=750 };
static BOOL noScroll;
#if CHECK27_PREVIEW_LOCAL
static BOOL reader;
static BOOL tb_frame_local_busy(void) { return reader; }
#endif
@implementation Mock (Layout)
+ (Mock *)tintedButtonConfiguration { return [Mock new]; }
+ (Mock *)buttonWithConfiguration:(Mock *)cfg primaryAction:(id)a {
    assert(!a);
    Mock *v = [Mock new];
    v.enabled = YES;
    v.configuration = cfg;
    return v;
}
- (void)addTarget:(id)t action:(SEL)s forControlEvents:(int)e {
    assert(t && s==@selector(togglePresent) && e==UIControlEventTouchUpInside);
}
- (Mock *)heightAnchor { return self; }
- (Mock *)constraintEqualToConstant:(double)n { assert(n==64); return self; }
- (void)addArrangedSubview:(Mock *)v { assert(v); }
- (void)layoutIfNeeded {}
- (CGRect)convertRect:(CGRect)rect fromView:(Mock *)v { (void)rect; return v.frame; }
- (void)scrollRectToVisible:(CGRect)r animated:(BOOL)animated {
    assert(!animated && r.size.height==120);
    if (!noScroll) self.bounds=CGRectMake(0,r.origin.y,320,180);
}
@end
static BOOL cool(void) { return coolEnough(); }
static Mock *label(NSString *text,int style) {
    assert(style==UIFontTextStyleFootnote || style==UIFontTextStyleCaption1);
    Mock *v = [Mock new]; v.text=text; return v;
}
@interface Page : NSObject @end
@implementation Page
- (void)viewWillDisappear:(BOOL)a { (void)a; }
- (void)didReceiveMemoryWarning {}
@end
@interface Controller : Page {
@public
    Mock *_observe, *_run, *_path, *_textButton, *_link, *_textWindow;
    Mock *_vtButton, *_vtWindow, *_vtStill, *_screen, *_play, *_previewWindow;
    BOOL _vtTried, _played;
    dispatch_group_t _jobs;
    // FIELDS
}
@property BOOL running, previewing;
@property(strong) NSProgress *textRun, *vtRun, *localRun;
@property(strong) Mock *viewIfLoaded;
@end
@implementation Controller
- (Mock *)view { return self.viewIfLoaded; }
- (void)expirePower {}
- (void)cancelPath {}
- (void)endDragSample:(NSString *)s { (void)s; }
- (void)finish:(NSString *)s { (void)s; }
- (void)stopText:(NSString *)s { (void)s; }
- (void)stopVT:(NSString *)s { (void)s; }
- (void)stopPreview:(NSString *)s { (void)s; }
// METHODS
@end
'''

CASES = r'''
static Controller *c;
static Mock *scroll;
static void setup(int which) {
    begin(which);
    session=nil;
    c=[Controller new];
    c.viewIfLoaded=[Mock new]; c.viewIfLoaded.window=window;
    c->_jobs=dispatch_group_create();
    scroll=[Mock new]; scroll.window=window; scroll.bounds=CGRectMake(0,0,320,180);
    c->_run=[Mock new]; c->_observe=[Mock new]; c->_textButton=[Mock new];
    c->_observe.enabled=c->_textButton.enabled=YES; // The image test has already run.
#if CHECK27_PREVIEW
    c->_play=[Mock new]; c->_vtButton=[Mock new]; c->_vtButton.enabled=YES;
    c->_vtStill=[Mock new]; c->_screen=[Mock new];
    c->_vtStill.image=c->_screen.image=[Mock new];
#endif
    [c addPresentTo:[Mock new] scroll:scroll];
    assert(!task && !timer && !c->_present && c->_presentHost.hidden && c->_presentButton.enabled);
    host=c->_presentHost;
    host.layer=[Mock new]; host.superview=host.window=window;
    host.alpha=1; host.bounds=CGRectMake(0,0,320,64);
    host.frame=CGRectMake(0,456,320,64);
    c->_presentButton.frame=CGRectMake(0,400,320,44);
}
static void reject(void) {
    [c togglePresent];
    assert(!task && !timer && !visibleLayer && !c->_present && host.hidden && c->_presentButton.enabled);
}
static void guards(void) {
    setup(Auto);
    window.isKeyWindow=NO; reject(); window.isKeyWindow=YES;
    window.hidden=YES; reject(); window.hidden=NO;
    window.windowScene.activationState=1; reject(); window.windowScene.activationState=0;
    c.running=YES; reject(); c.running=NO;
    c->_path=[Mock new]; reject(); c->_path=nil;
    c->_observe.enabled=NO; reject(); c->_observe.enabled=YES;
    c->_link=[Mock new]; reject(); c->_link=nil;
    scroll.dragging=YES; reject(); scroll.dragging=NO;
    scroll.decelerating=YES; reject(); scroll.decelerating=NO;
    c.textRun=[NSProgress new]; reject(); c.textRun=nil;
    dispatch_group_enter(c->_jobs); reject(); dispatch_group_leave(c->_jobs);
#if CHECK27_PREVIEW
    c.vtRun=[NSProgress new]; reject(); c.vtRun=nil;
    c.previewing=YES; reject(); c.previewing=NO;
#if CHECK27_PREVIEW_LOCAL
    c.localRun=[NSProgress new]; reject(); c.localRun=nil;
    reader=YES; reject(); reader=NO;
#endif
#endif
    power.thermalState=NSProcessInfoThermalStateSerious; reject();
    power.thermalState=NSProcessInfoThermalStateCritical; reject();
    power.thermalState=NSProcessInfoThermalStateNominal;
    scroll.bounds=CGRectMake(0,0,320,119); reject();
    scroll.bounds=CGRectMake(0,0,320,180); noScroll=YES; reject(); noScroll=NO;
    host.frame=CGRectMake(0,456,127,64); reject();
    // An ancestor can still be invisible after scrolling. Completion is synchronous.
    host.frame=CGRectMake(0,456,320,64); host.alpha=0; [c togglePresent];
    assert(!c->_present && host.hidden && !task && !timer && c->_observe.enabled && !c->_run.enabled);
    assert([c->_presentStatus.text containsString:@"不可见"]);
}
static void launch(int which) {
    setup(which);
    [c togglePresent];
    assert(c->_present && task && timer && !host.hidden && scroll.bounds.origin.y==400);
    assert(!c->_observe.enabled && !c->_run.enabled && !c->_textButton.enabled && c->_presentButton.enabled);
    [c observeOnce]; [c check]; [c toggleText];
#if CHECK27_PREVIEW
    assert(!c->_play.enabled && !c->_vtButton.enabled);
    assert(c->_screen.hidden && !c->_screen.image && c->_vtStill.hidden && !c->_vtStill.image);
    [c togglePreview]; [c toggleVT];
#endif
    session=c->_present; perform(nil);
    assert(visibleLayer && display && !display.cancelled);
}
static void ended(NSString *expected) {
    assert(!c->_present && !visibleLayer && display.cancelled && host.hidden);
    assert(!c->_run.enabled && c->_textButton.enabled && c->_observe.enabled && !c->_presentButton.enabled);
#if CHECK27_PREVIEW
    assert(!c->_play.enabled && c->_vtButton.enabled);
#endif
    NSString *saved=c->_presentStatus.text;
    assert([saved containsString:expected]);
    [c togglePresent]; timer(); pump();
    assert(saved==c->_presentStatus.text && !task && !visibleLayer);
}
int main(void) {
    @autoreleasepool {
        inbox=[NSMutableArray array];
        gated=dispatch_semaphore_create(0); releaseGate=dispatch_semaphore_create(0);
        guards();
        launch(Auto); frame(100.01); frame(100.02); tick(101.5,.01);
        ended(@"相邻呈现 1 段 · 平均 10.00 ms");
        launch(Good); frame(100.01); clockNow=102; timer();
        ended(@"相邻呈现间隔缺测");
        NSString *saved=c->_presentStatus.text;
        sent[0].presentedTime=100.02; sent[0].shown(sent[0]); sent[0].done(sent[0]); pump();
        assert(saved==c->_presentStatus.text);
        for (unsigned n=0;n<7;++n) {
            launch(Hold);
            [c windowLost:[NSNotification notificationWithName:@"lost" object:[Mock new]]];
            assert(visibleLayer);
            tick(100.01,.01);
            perform(^{
                switch (n) {
                  case 0: [c togglePresent]; break;
                  case 1: [c windowLost:[NSNotification notificationWithName:@"hide" object:window]]; break;
                  case 2: [c inactive]; break;
                  case 3: [c viewWillDisappear:YES]; break;
                  case 4: [c didReceiveMemoryWarning]; break;
                  case 5: [c scrollViewWillBeginDragging:scroll]; break;
                  default:
                    power.thermalState=NSProcessInfoThermalStateSerious;
                    [NSNotificationCenter.defaultCenter postNotificationName:@"heat" object:nil];
                }
                assert(!visibleLayer && host.hidden && !c->_present);
            });
            assert(!commits);
            ended((@[@"手动停止",@"失焦",@"离开前台",@"离开页面",@"内存压力",@"开始滚动",@"温控中止"])[n]);
        }
        launch(Auto);
        __weak Controller *page=c;
        c=nil;
        assert(!page && !visibleLayer && display.cancelled);
        timer(); pump();
        assert(!visibleLayer && !task);
        printf("Check27 foreground presentation preview=%d local=%d passed\n", CHECK27_PREVIEW,CHECK27_PREVIEW_LOCAL);
    }
}
'''


def controller():
    fields = span('    Check27Present *_present;', '\n#endif')
    # Stop at the presentation block's own closing brace and iOS guard.
    # A separate optional path monitor may precede cancelPath.
    methods = span('- (void)addPresentTo:', '\n}\n#endif') + '\n}\n'
    methods += span('- (BOOL)deferBusyJob:', '- (void)addTextTo:')
    methods += span('- (void)windowLost:', '- (void)observeOnce')
    methods += span('- (void)viewWillDisappear:', '- (void)dealloc')
    methods += span('- (void)dealloc {', '\n}') + '\n}\n'
    methods += span('- (void)didReceiveMemoryWarning {', '- (void)endDragSample:')
    methods += span('- (void)inactive {', '@end')
    methods += span('- (void)scrollViewWillBeginDragging:', '    [self cancelPath];') + '(void)scroll;\n}\n'
    methods += span('- (void)clearVTStill {', '\n#endif')
    # Entry guards only. Going past one while presenting is always an error.
    for name, end in (('observeOnce', '    _observe.enabled = NO;'), ('check', '    if ([self deferBusyJob:'),
                      ('toggleText', '    if (!cool())'), ('togglePreview', '    if ([self deferBusyJob:'),
                      ('toggleVT', '    if ([self deferBusyJob:')):
        methods += span('- (void)' + name + ' {', end) + 'assert(0);\n}\n'
    ui = UI.replace('// FIELDS', fields).replace('// METHODS', methods)
    # Extend the existing mock declarations. The module itself is unmodified.
    model = HOST['MODEL'].replace('@property CGFloat alpha;', '''@property CGFloat alpha;
@property BOOL enabled, dragging, decelerating, active;
@property int priority;
@property(strong) Mock *configuration, *image;
@property(copy) NSString *text, *title;''')
    cases = HOST['CASES']
    helpers = cases[:cases.index('static void start(void)')] + cases[cases.index('static void tick('):cases.index('static void show(')]
    return model + ui, helpers + CASES


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
class ControllerPresentation(unittest.TestCase):
    def test_button_gates_and_lifecycle(self):
        load = span('- (void)viewDidLoad {', '- (void)viewDidAppear:')
        self.assertEqual(load.count('[self addPresentTo:body scroll:scroll]'), 1)
        self.assertNotIn('togglePresent', load)
        self.assertEqual(MAIN.count('startInView:'), 1)
        replay = HOST['PresentReplay']('test_presentation')
        model, cases = controller()
        for preview, local in ((0, 0), (1, 0), (1, 1)):
            flags = f'#define CHECK27_PREVIEW {preview}\n#define CHECK27_PREVIEW_LOCAL {local}\n'
            with self.subTest(preview=preview, local=local), patch.dict(
                    replay.test_presentation.__globals__, MODEL=flags + model, CASES=cases):
                replay.test_presentation()

    def test_project_membership_and_export(self):
        project = runpy.run_path(str(HERE / 'test_ipados27_check27_local_export33.py'))
        verify = project['VERIFY']['verify_project']
        preview = project['PREVIEW']
        self.assertEqual(verify().count('Check27Present.m'), 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (*preview['ARCHIVES'], preview['RELEASE'] + '/COPYING.LGPLv2.1'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            dest = root / 'Export'
            preview['private_project'](dest, root)
            self.assertEqual(verify(dest).count('Check27Present.m'), 1)
            for name in ('Check27Present.h', 'Check27Present.m'):
                saved = (HOST['HERE'] / name).read_bytes()
                self.assertEqual(saved, (dest / name).read_bytes())
                (dest / name).write_bytes(b'')
                with self.assertRaisesRegex(ValueError, 'presentation'):
                    verify(dest)
                (dest / name).write_bytes(saved)


if __name__ == '__main__':
    unittest.main()
