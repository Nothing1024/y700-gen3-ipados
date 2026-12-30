# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check27HD UI regression. Synthetic lifecycle only, no UIKit, device or real codec."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
MAIN = (APP/"Check27HD.m").read_text()


class HDUI(unittest.TestCase):
    def test_manual_scope_and_guards(self):
        self.assertEqual(MAIN.count("UIApplicationMain("), 1)
        self.assertEqual(MAIN.count("RunPreviewHDUntil("), 1)
        self.assertEqual(MAIN.count("CGImageCreate("), 1)
        setup = MAIN[MAIN.index("- (void)viewDidLoad"):MAIN.index("- (void)controls")]
        self.assertIn("DISPATCH_QUEUE_SERIAL", setup)
        self.assertNotIn("[self toggle]", setup)
        self.assertNotIn("RunPreviewHDUntil(", setup)
        self.assertLess(setup.index("(void)hdCool()"), setup.index("NSProcessInfoThermalStateDidChangeNotification"))
        for token in ("UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                      "sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:",
                      "NSProcessInfoThermalStateSerious", "hdPicture(pixels)", "rgba.length!=HDStillBytes",
                      "HDStillWidth*4", "kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big",
                      "kCGColorSpaceSRGB", "音频关闭", "软件解码", "首帧缩略图", "不能验证硬件解码"):
            self.assertIn(token, MAIN)
        for token in ("UIImagePicker", "PHPhoto", "NSURL", "_socket", "AVPlayer", "Audio", "IOSurface",
                      "CVPixelBuffer", "VideoToolbox", "NSUserDefaults", "writeToFile", "os_log",
                      "NSLog", "UIPasteboard", "beginBackgroundTask", "idleTimerDisabled"):
            self.assertNotIn(token, MAIN)

    @unittest.skipUnless(sys.platform=="darwin", "Foundation-only host replay")
    def test_host_replay(self):
        methods = MAIN[MAIN.index("- (void)controls"):MAIN.index("@end\n\n@interface SceneDelegate")]
        within = MAIN[MAIN.index("static BOOL hdWithin"):MAIN.index("static UIImage *hdPicture")]
        source = HOST.replace("// REAL METHODS", methods).replace("// REAL TIME GATE", within)
        self.run_source(source)

    @unittest.skipUnless(sys.platform=="darwin", "memory-only CoreGraphics test")
    def test_still_bytes_and_lifetime(self):
        wrap = MAIN[MAIN.index("static UIImage *hdPicture"):MAIN.index("static UILabel *hdLabel")]
        self.run_source(STILL.replace("// REAL PICTURE", wrap),
                        "-framework", "CoreGraphics", "-framework", "CoreFoundation")

    def run_source(self, source, *extra):
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT", None)
            exe = Path(td)/"hd-ui"
            subprocess.run(["xcrun","--sdk","macosx","clang","-x","objective-c","-","-I",APP,
                            "-DCHECK27_PREVIEW_HD=1","-fobjc-arc","-Wall","-Wextra","-Werror","-O1",
                            "-fsanitize=address,undefined","-fno-sanitize-recover=all","-framework","Foundation",
                            *extra,"-o",exe],input=source,text=True,check=True,cwd=td,env=env,timeout=20)
            libs = subprocess.check_output(["otool","-L",exe],text=True,env=env)
            for name in ("UIKit", "QuartzCore", "AVFoundation", "AudioToolbox", "Network.framework", "libavcodec"):
                self.assertNotIn(name, libs)
            subprocess.run([exe],env=env,cwd=td,check=True,timeout=6)


STILL = r"""
#import "PreviewHD.h"
#import <CoreGraphics/CoreGraphics.h>
#include <assert.h>
@interface UIImage : NSObject
@property(nonatomic) CGImageRef cg;
@end
@implementation UIImage
+ (instancetype)imageWithCGImage:(CGImageRef)cg {
    UIImage *wrapper=[self new];
    wrapper.cg=CGImageRetain(cg);
    return wrapper;
}
- (void)dealloc { CGImageRelease(_cg); }
@end
// REAL PICTURE

int main(void) {
    @autoreleasepool {
        assert(HDStillWidth==320 && HDStillHeight==180 && HDStillBytes==230400);
        assert(!hdPicture(nil) && !hdPicture([NSMutableData dataWithLength:HDStillBytes-1]) &&
               !hdPicture([NSMutableData dataWithLength:HDStillBytes+1]));
        UIImage *kept;
        @autoreleasepool {
            NSMutableData *draft=[NSMutableData dataWithLength:HDStillBytes];
            uint8_t *p=draft.mutableBytes;
            for (unsigned i=0;i<HDStillBytes/4;i++) {
                p[4*i]=i%320; p[4*i+1]=i/320; p[4*i+2]=(uint8_t)(i*97); p[4*i+3]=255;
            }
            kept=hdPicture([draft copy]);
            memset(p,0,draft.length);
        }
        assert(kept && kept.cg && CGImageGetWidth(kept.cg)==320 && CGImageGetHeight(kept.cg)==180);
        assert(CGImageGetBitsPerPixel(kept.cg)==32 && CGImageGetBytesPerRow(kept.cg)==1280);
        CGColorSpaceRef space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        NSMutableData *target=[NSMutableData dataWithLength:HDStillBytes];
        CGContextRef dst=CGBitmapContextCreate(target.mutableBytes,320,180,8,1280,space,
                             kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
        assert(dst);
        CGContextSetBlendMode(dst,kCGBlendModeCopy);
        CGContextDrawImage(dst,CGRectMake(0,0,320,180),kept.cg);
        CGContextRelease(dst);
        CGColorSpaceRelease(space);
        const uint8_t *p=target.bytes;
        for (unsigned i=0;i<HDStillBytes/4;i++) {
            assert(p[4*i]==(uint8_t)(i%320) && p[4*i+1]==i/320 &&
                   p[4*i+2]==(uint8_t)(i*97) && p[4*i+3]==255);
        }
    }
}
"""


HOST = r"""
#import "PreviewHD.h"
#include <math.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"HD case %u line %d\n",fault,__LINE__); exit(1); } } while(0)
enum { Good, Failed, Stopped, Missing, Short, Long, PictureError, SlowWorker, HotWorker, SlowPicture };
static unsigned fault, calls, pictures;
static BOOL cool=YES, mainThread=YES, wantHEVC;
static double now=10, wantedDeadline;
static double CACurrentMediaTime(void) { return now; }
static BOOL hdCool(void) { return cool; }
// REAL TIME GATE
static dispatch_block_t pending, timer;
static NSMutableArray *replies;
static void enqueue(BOOL mainQueue, dispatch_block_t work) {
    if (mainQueue) [replies addObject:[work copy]];
    else { CHECK(!pending); pending=[work copy]; }
}
static void execute(void) {
    CHECK(pending && mainThread);
    dispatch_block_t work=pending; pending=nil;
    mainThread=NO; work(); mainThread=YES;
}
static dispatch_block_t take(void) {
    CHECK(replies.count);
    dispatch_block_t block=replies.firstObject; [replies removeObjectAtIndex:0];
    return block;
}
static void drain(void) { while (replies.count) take()(); }
#define dispatch_after(when,q,...) do { timer=[(__VA_ARGS__) copy]; } while (0)
#define dispatch_async(q,...) enqueue((q),(__VA_ARGS__))
#define dispatch_get_main_queue() YES
@interface ThreadStub : NSObject
@end
@implementation ThreadStub
+ (BOOL)isMainThread { return mainThread; }
@end
#define NSThread ThreadStub

PreviewHDStatus RunPreviewHDUntil(BOOL hevc, double deadline, CheckAllowed allowed,
                                  PreviewHDProgress progress, NSString **detail, NSData **rgba) {
    CHECK(!mainThread && hevc==wantHEVC && deadline==wantedDeadline && allowed());
    CHECK(detail && rgba && !*detail && !*rgba); ++calls;
    NSMutableString *message=[@"阶段一" mutableCopy];
    progress(message); [message setString:@"阶段二"]; progress(message);
    if (fault==HotWorker || fault==SlowWorker) {
        double saved=now;
        if (fault==HotWorker) cool=NO;
        else now=deadline;
        CHECK(!allowed()); now=saved; cool=YES;
        CHECK(!allowed()); // a failed worker gate stays failed
    }
    *detail=fault==Failed?@"CRC 不符":fault==Stopped?@"解码中止":@"CRC 已通过";
    if (fault!=Missing)
        *rgba=[NSData dataWithBytesNoCopy:calloc(1,HDStillBytes+1)
                      length:HDStillBytes+(fault==Long)-(fault==Short) freeWhenDone:YES];
    // Deliberately send plausible bytes even on failure.
    return fault==Failed?PreviewHDFailed:fault==Stopped?PreviewHDStopped:PreviewHDOK;
}

@interface View : NSObject
@property(nonatomic,strong) View *window, *windowScene;
@property(nonatomic,weak) id rootViewController;
@property(nonatomic,strong) NSString *text, *accessibilityValue;
@property(nonatomic,strong) NSObject *image;
@property(nonatomic) BOOL enabled, isKeyWindow, hidden, dragging, decelerating;
@property(nonatomic) NSInteger selectedSegmentIndex, activationState;
@property(nonatomic) double alpha;
@property(nonatomic) NSRect bounds;
@end
@implementation View
- (void)setTitle:(NSString *)title forState:(NSUInteger)state { CHECK(!state); self.text=title; }
- (NSRect)convertRect:(NSRect)rect fromView:(View *)unused { (void)unused; return rect; }
@end
typedef View UIWindow, UIScrollView;
typedef NSObject UIImage;
enum { UISceneActivationStateForegroundActive=1, UIControlStateNormal=0 };
#define CGRectIsEmpty NSIsEmptyRect
#define CGRectContainsRect NSContainsRect
static UIImage *hdPicture(NSData *data) {
    CHECK(mainThread && data.length==HDStillBytes && (fault==Good || fault==PictureError || fault==SlowPicture));
    pictures++;
    if (fault==SlowPicture) now=wantedDeadline;
    return fault==PictureError?nil:data;
}
@interface Parent : NSObject
@property(nonatomic,strong) View *viewIfLoaded;
@property(nonatomic,strong) NSObject *presentedViewController;
@end
@implementation Parent
- (void)viewDidLayoutSubviews {}
- (void)viewWillDisappear:(BOOL)animated { (void)animated; }
- (void)didReceiveMemoryWarning {}
@end
@interface HDController : Parent
@property(atomic,strong) NSProgress *run;
@end
@implementation HDController {
@public
    View *_choice,*_button,*_page,*_still,*_status,*_details,*_summary;
    __weak View *_window,*_scene;
    NSString *_history[2];
    BOOL _busy, _work;
}
- (instancetype)init {
    if ((self=[super init])) {
        self.viewIfLoaded=[View new];
        View *w=[View new]; self.viewIfLoaded.window=w; w.isKeyWindow=YES; w.alpha=1;
        w.windowScene=[View new]; w.windowScene.activationState=1; w.rootViewController=self;
        _choice=[View new]; _button=[View new]; _page=[View new]; _still=[View new];
        _status=[View new]; _details=[View new]; _summary=[View new];
        _button.window=w; _page.bounds=NSMakeRect(0,0,640,500); _button.bounds=NSMakeRect(0,0,300,48);
        _history[0]=_history[1]=@"未运行";
        [self selected]; [self controls];
    }
    return self;
}
// REAL METHODS
@end

static void start(HDController *c, BOOL hevc, unsigned test) {
    CHECK(!c->_busy && !pending && !replies.count && c->_choice.enabled && c->_button.enabled);
    now+=10;
    fault=test; wantHEVC=hevc; wantedDeadline=now+6;
    c->_choice.selectedSegmentIndex=hevc;
    [c selected]; [c toggle];
    CHECK(c->_busy && !c->_choice.enabled && pending && !c->_still.image && !c.run.cancelled);
}
static void noResult(HDController *c, unsigned n) {
    drain();
    CHECK(!c->_busy && !c->_still.image && !pending && pictures==n && c->_button.enabled);
}
int main(void) {
    @autoreleasepool {
        replies=[NSMutableArray array];
        HDController *c=[HDController new]; View *w=c.viewIfLoaded.window;
        CHECK(!pending && !c.run && [c->_status.text containsString:@"等待"]);
        CHECK(hdWithin(10,16)); now=16; CHECK(!hdWithin(10,16));
        now=NAN; [c toggle]; CHECK(!pending); now=17;
        cool=NO; [c toggle]; CHECK(!pending); cool=YES;
        w.isKeyWindow=NO; [c toggle]; CHECK(!pending); w.isKeyWindow=YES;
        c->_choice.selectedSegmentIndex=-1; [c toggle]; CHECK(!pending);
        start(c,NO,Good); now+=1; execute(); CHECK(calls==1 && replies.count==3);
        take()(); CHECK([c->_details.text isEqualToString:@"阶段一"]);
        take()(); CHECK([c->_details.text isEqualToString:@"阶段二"]);
        drain(); CHECK(!c->_busy && c->_still.image && pictures==1);
        dispatch_block_t oldTimer=timer;
        start(c,YES,Good); oldTimer(); CHECK(!c.run.cancelled);
        execute(); drain(); CHECK(calls==2 && pictures==2 && c->_still.image);
        [c inactive]; CHECK(!c->_still.image && !c->_details.text.length);
        unsigned n=pictures;
        for (unsigned f=Failed; f<=Long; ++f) {
            start(c,YES,f); execute(); noResult(c,n);
            CHECK(![c->_status.text containsString:@"核验通过"]);
            if (f==Failed) CHECK([c->_details.text containsString:@"CRC 不符"]);
            if (f>=Missing) CHECK(!c->_details.text.length);
        }
        start(c,NO,PictureError); execute(); noResult(c,++n);
        CHECK([c->_status.text containsString:@"缩略图创建失败"]);
        start(c,NO,SlowPicture); execute(); noResult(c,++n);
        start(c,NO,HotWorker); execute(); noResult(c,n);
        start(c,NO,SlowWorker); execute(); noResult(c,n);
        unsigned m=calls;
        start(c,YES,Good); [c toggle]; [c toggle];
        CHECK(c->_busy && c.run.cancelled && !c->_button.enabled); execute(); noResult(c,n);
        start(c,NO,Good); now=wantedDeadline; execute(); noResult(c,n);
        start(c,NO,Good); now=wantedDeadline; timer(); execute(); noResult(c,n);
        start(c,NO,Good); now-=1; execute(); noResult(c,n);
        CHECK(calls==m);
        start(c,NO,Good); execute(); now=wantedDeadline; noResult(c,n);
        start(c,YES,Good); execute(); cool=NO; noResult(c,n); cool=YES;
        start(c,YES,Good); execute(); [c inactive]; noResult(c,n);
        start(c,YES,Good); execute(); [c scrollViewWillBeginDragging:nil]; noResult(c,n);
        start(c,YES,Good); execute(); [c didReceiveMemoryWarning]; noResult(c,n);
        start(c,YES,Good); execute(); [c viewWillDisappear:NO]; noResult(c,n);
        start(c,YES,Good); execute(); c->_choice.selectedSegmentIndex=0; noResult(c,n);
        start(c,NO,Good); execute(); w.hidden=YES; [c viewDidLayoutSubviews]; w.hidden=NO; noResult(c,n);
        start(c,NO,Good); execute(); w.windowScene.activationState=0; noResult(c,n); w.windowScene.activationState=1;
        start(c,NO,Good); execute(); w.windowScene=[View new]; w.windowScene.activationState=1; noResult(c,n);
        start(c,NO,Good); execute(); c->_page.decelerating=YES; noResult(c,n); c->_page.decelerating=NO;
        start(c,NO,Good); execute(); c->_button.bounds=NSMakeRect(0,480,300,48); noResult(c,n);
        c->_button.bounds=NSMakeRect(0,0,300,48);
        start(c,NO,Good); execute();
        [c lost:[NSNotification notificationWithName:@"unrelated" object:[View new]]]; CHECK(!c.run.cancelled);
        [c lost:[NSNotification notificationWithName:@"mine" object:w]]; noResult(c,n);
        start(c,YES,Good); execute(); cool=NO; [c thermal:nil]; cool=YES; noResult(c,n);
        start(c,NO,Good); execute();
        dispatch_block_t delayed=take();
        mainThread=NO; cool=NO; [c thermal:nil]; cool=YES; mainThread=YES;
        CHECK(c.run.cancelled); take()(); take()(); CHECK(!c->_busy);
        dispatch_block_t staleHeat=take();
        start(c,YES,Good); delayed(); staleHeat();
        CHECK(!c.run.cancelled && !c->_details.text.length); execute(); drain();
        CHECK(c->_still.image && pictures==n+1 && !c->_busy);
        [c didReceiveMemoryWarning]; CHECK(!c->_still.image);
    }
}
"""

if __name__=="__main__":
    unittest.main()
