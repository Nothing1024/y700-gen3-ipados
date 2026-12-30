# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in combined image page. Replay only the controller with in-memory doubles."""
import os
from pathlib import Path
import plistlib
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
APP = HERE.parent/"tools/tb321fu-check27"
MEDIA = runpy.run_path(str(APP/"media_build.py"))
OLD = runpy.run_path(str(HERE/"test_ipados27_check27_images72.py"))
MAIN = OLD["MAIN"]
HEADER = "HEICSoftware132.h"


class SoftwarePage(unittest.TestCase):
    def test_manual_only(self):
        self.assertEqual(MAIN.count("imageSoftware132("), 1)
        self.assertEqual(MAIN.count("imageMeasure("), 1)
        self.assertIn("action:@selector(software132) forControlEvents:UIControlEventTouchUpInside", MAIN)
        self.assertNotIn("[self software132]", MAIN)
        self.assertIn("CHECK27_HEIC_SOFTWARE != 1 || CHECK27_MEDIA != 1", MAIN)
        for invalid in (1, None, "True"):
            with self.assertRaises(ValueError):
                MEDIA["definitions"](invalid)

    @unittest.skipUnless(sys.platform == "darwin", "uses plutil")
    def test_one_header_no_new_resources_or_frameworks(self):
        hd = MEDIA["HD"]
        deps = {"Support/"+name: name.encode() for name in
                (*hd["HEADERS"], *hd["SEALED"], hd["LICENSE"], "FFmpeg.txt")}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with patch.dict(hd["sources"].__globals__, libraries=lambda temp, support: deps):
                old = MEDIA["sources"](root)
                files = MEDIA["sources"](root, heic_software=True)
            pbx = MEDIA["PBX"]
            self.assertEqual(len(old), 49)
            self.assertEqual(set(files), {*old, HEADER})
            for name in set(old)-{pbx}:
                self.assertEqual(files[name], old[name], name)
            self.assertEqual(files[HEADER], (APP/HEADER).read_bytes())
            self.assertNotIn(HEADER, MEDIA["IMAGES"]["sources"]())
            MEDIA["export"](root/"optional", files)
            objects = plistlib.loads(files[pbx])["objects"]
            target, = [o for o in objects.values() if o["isa"] == "PBXNativeTarget"]
            for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
                settings = objects[key]["buildSettings"]
                self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"],
                                 ["$(inherited)", *MEDIA["DEFINES"], "CHECK27_HEIC_SOFTWARE=1"])
                self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *MEDIA["LINK"]])
            for i, wrong in enumerate(({**old, HEADER: files[HEADER]}, {**old, pbx: files[pbx]},
                                       {**files, HEADER: b"bad"}, {**files, "Check27Images.m": b"bad"},
                                       {**files, "AppImageFixtures69.h": b"bad"})):
                with self.assertRaises(ValueError):
                    MEDIA["export"](root/f"wrong{i}", wrong)

    @unittest.skipUnless(sys.platform == "darwin", "uses Foundation only")
    def test_controller(self):
        methods = MAIN[MAIN.index("- (void)refreshSummary {"):MAIN.index("- (void)show:")]
        methods += MAIN[MAIN.index("- (void)toggle {"):MAIN.index("- (void)viewDidLayoutSubviews {")]
        # Keep the original fake dispatch queues, monotonic clock and ImageIO call counter.
        pre = OLD["CONTROL"].split("@interface Placeholder")[0].replace(
            "bool rgbOnly, measured;", "bool rgbOnly, measured, reference; unsigned w, h;"
            " uint8_t expected[1], storage[1], difference[1];").replace(
            "errors,fill_rgba,checked;", "errors,fill_rgba,checked,changed,peak_rgb,alpha_errors,elapsed_us;")
        pre = pre.replace("struct { const char *stage;", "struct AppImage69 { const char *stage;")
        code = pre + EXERCISE.replace("// METHODS", methods)
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/"ui"
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT", None)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-DCHECK27_HEIC_SOFTWARE=1", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-framework", "Foundation", "-o", exe],
                           input=code, text=True, cwd=td, env=env, check=True, timeout=30)
            subprocess.run([exe], cwd=td, env=env, check=True, timeout=8)


EXERCISE = r"""
enum { App69Guard=0, UIControlStateNormal=0, UISceneActivationStateForegroundActive=1 };
static int calls, fault;
static void imageSoftware132(ImageReceipt *r,uint64_t start,ImageAllowed gate) {
    CHECK(worker==nil && start==100 && gate());
    ++calls;
    r->reference=r->measured=true;
    r->w=128; r->h=64;
    r->storage[0]=1; r->expected[0]=2; r->difference[0]=3;
    r->check.stage="softwareOK"; r->check.checked=8192;
    if (fault==1) { r->check.stage="draw"; r->check.changed=1; r->measured=false; }
    if (fault==2) r->check.checked=8191;
    if (fault==3) r->check.alpha_errors=1;
    if (fault==4) r->check.stage="fixture";
    if (fault==5) r->measured=false;
}
static NSNumber *picture(const uint8_t *bytes,unsigned w,unsigned h) {
    CHECK(w==128 && h==64);
    if (fault==6) ns+=6000000000ull;
    return @(*bytes);
}
@interface UI : NSObject
@property BOOL enabled, hidden, dragging, decelerating, isKeyWindow;
@property NSInteger selectedSegmentIndex, activationState, bounds;
@property double alpha;
@property NSString *text,*accessibilityValue;
@property NSNumber *image;
@property UI *window,*windowScene;
@property(weak) id rootViewController;
- (void)setTitle:(NSString *)title forState:(int)state;
- (NSInteger)convertRect:(NSInteger)rect fromView:(UI *)view;
- (void)viewWillDisappear:(BOOL)animated;
- (void)didReceiveMemoryWarning;
@end
@implementation UI
- (void)setTitle:(NSString *)title forState:(int)state { (void)state; self.text=title; }
- (NSInteger)convertRect:(NSInteger)rect fromView:(UI *)view { (void)view; return rect; }
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (void)didReceiveMemoryWarning {}
@end
typedef UI UIButton, UIWindow, UIScrollView;
#define CGRectIsEmpty(x) ((x)==0)
#define CGRectContainsRect(page,child) ((page)>=(child))
@interface ImageController : UI
@property(atomic,strong) NSProgress *task;
@property UI *viewIfLoaded, *presentedViewController;
@end
@implementation ImageController {
@public UI *_window,*_scene,*_choice,*_button,*_softwareButton,*_page,*_images[3],*_summary,*_status,*_details;
    NSString *_history[4], *_softwareHistory;
    BOOL _softwareActive, _softwareUsed;
    bool _work;
}
- (instancetype)init {
    if ((self=[super init])) {
        self.viewIfLoaded=[UI new];
        UI *w=self.viewIfLoaded.window=[UI new];
        w.isKeyWindow=YES; w.alpha=1; w.rootViewController=self;
        w.windowScene=[UI new]; w.windowScene.activationState=1;
        _choice=[UI new]; _choice.selectedSegmentIndex=selectedMode;
        _button=[UI new]; _softwareButton=[UI new];
        _page=[UI new]; _button.bounds=_softwareButton.bounds=_page.bounds=1;
        _button.window=_softwareButton.window=w;
        _summary=[UI new]; _status=[UI new]; _details=[UI new];
        for (int i=0;i<3;++i) _images[i]=[UI new];
        for (int i=0;i<4;++i) _history[i]=@"system";
        _softwareHistory=@"未运行"; [self selected]; [self controls];
    }
    return self;
}
- (void)show:(const ImageReceipt *)r mode:(enum ImageMode)mode {
    CHECK(r && r->marker==42 && mode==selectedMode); ++shown;
}
// METHODS
@end
static ImageController *fresh(void) {
    ns=100; calls=measured=shown=0; cold=YES; visible=YES;
    selectedMode=ImageHEIC;
    ImageController *c=[ImageController new];
    CHECK(!worker && !reply && !c.task && c->_softwareButton.enabled && c->_button.enabled);
    return c;
}
static void unchanged(ImageController *c) {
    for(int i=0;i<4;++i) CHECK([c->_history[i] isEqual:@"system"]);
}
int main(void) {
    @autoreleasepool {
        ImageController *c=fresh();
        CHECK([c->_softwareButton.text isEqual:@"HEIC 软件对照"]);
        c->_softwareButton.bounds=2; [c software132];
        CHECK(!worker && !c->_softwareUsed);
        c->_softwareButton.bounds=1; cold=NO; [c software132]; cold=YES;
        CHECK(!worker && !c->_softwareUsed);
        [c toggle]; CHECK(worker && !c->_softwareButton.enabled);
        [c software132]; CHECK(!c.task.cancelled && !c->_softwareUsed);
        dispatch_block_t stale=timer;
        runOne(); deliver(); CHECK(shown==1 && measured==1 && !calls);
        c->_choice.selectedSegmentIndex=-1; c->_button.bounds=2;
        [c software132]; stale(); [c toggle];
        CHECK(!c.task.cancelled && !c->_button.enabled && !c->_choice.enabled);
        runOne(); deliver(); unchanged(c);
        CHECK(!c.task && calls==1 && shown==1 && measured==1);
        CHECK([c->_softwareHistory containsString:@"完全一致"] && !c->_softwareButton.enabled);
        for (int i=0;i<3;++i) CHECK(c->_images[i].image.intValue==i+1);
        [c software132]; CHECK(!worker);
        [c inactive]; CHECK([c->_softwareHistory containsString:@"过期"]);
        c->_choice.selectedSegmentIndex=selectedMode;
        c->_button.bounds=1; [c toggle]; runOne(); deliver();
        CHECK(calls==1 && measured==2 && shown==2 && !c->_softwareButton.enabled);
    }
    for (fault=1;fault<=6;++fault) @autoreleasepool {
        ImageController *c=fresh(); [c software132]; runOne(); deliver();
        CHECK(!c.task && calls==1 && !shown && !measured && ![c->_softwareHistory containsString:@"完全一致"]);
        CHECK(!c->_images[0].image && !c->_images[2].image);
        if (fault==1) CHECK([c->_status.text containsString:@"绘图读回不符"]);
        if (fault==6) CHECK(!c->_images[1].image);
        unchanged(c);
    }
    fault=0;
    for(int i=0;i<10;++i) @autoreleasepool {
        ImageController *c=fresh(); [c software132];
        if (i!=0) runOne();
        switch (i) {
            case 0: [c software132]; runOne(); break;
            case 1: [c inactive]; break;
            case 2: [c viewWillDisappear:YES]; break;
            case 3: [c didReceiveMemoryWarning]; break;
            case 4: [c scrollViewWillBeginDragging:c->_page]; break;
            case 5: timer(); break;
            case 6: ns+=6000000000ull; break;
            case 7: cold=NO; [c thermal:nil]; cold=YES; break;
            case 8: [c lost:[NSNotification notificationWithName:@"focus" object:c->_window]]; break;
            case 9: c->_softwareButton.bounds=2; break;
        }
        CHECK(c.task && !c->_button.enabled); deliver(); unchanged(c);
        CHECK(!c.task && calls==(i!=0) && !measured && !shown && !c->_softwareButton.enabled);
        CHECK(!c->_images[0].image && !c->_images[1].image && !c->_images[2].image);
        [c software132]; CHECK(!worker);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
