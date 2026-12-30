# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline frontend tests. No UIKit execution or device input."""
import os
from pathlib import Path
import plistlib
import runpy
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
EXPORT = runpy.run_path(str(APP/"image_build.py"))
MAIN = (APP/"Check27Images.m").read_text()
HEADER = (APP/"Check27Images.h").read_text()


class Images(unittest.TestCase):
    def test_one_attempt_and_foreground_guards(self):
        self.assertNotIn("Check27Images", (APP/EXPORT["PBX"]).read_text())
        self.assertEqual(MAIN.count("imageMeasure("),1)
        self.assertEqual(HEADER.count("CGImageSourceCreateImageAtIndex("),1)
        self.assertEqual(HEADER.count("CGContextDrawImage("),1)
        for text in ("imageWithData:", "imageNamed:", "UIImagePicker", "NSURL", "IOSurface",
                     "CVPixelBuffer", "VideoToolbox", "Audio", "AVPlayer", "NSLog", "NSUserDefaults",
                     "UIPasteboard", "writeToFile:", "socket(", "UIEvent", "PHPhoto"):
            self.assertNotIn(text,MAIN+HEADER)
        for text in ("sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:",
                     "UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                     "didReceiveMemoryWarning", "viewWillDisappear:", "scrollViewWillBeginDragging:",
                     "owner.task==task", "w.isKeyWindow", "w.windowScene==_scene", "imageWithin(start",
                     "NSProcessInfoThermalStateSerious", "DISPATCH_QUEUE_SERIAL"):
            self.assertIn(text,MAIN)
        self.assertLess(MAIN.index("(void)cool();"),MAIN.index("NSProcessInfoThermalStateDidChangeNotification"))
        self.assertIn("_images[0].image=picture(r->storage+App69Guard",MAIN)
        self.assertIn("_images[1].image=picture(r->expected",MAIN)
        self.assertIn("_images[2].image=picture(r->difference",MAIN)
        self.assertIn('@"HEIC 只读 RGB"',MAIN)
        self.assertIn('@"RGB 通过，透明度未验"',MAIN)
        self.assertIn('@"RGB 超限，透明度未验"',MAIN)
        self.assertIn("_choice.selectedSegmentIndex=0;",MAIN)
        self.assertIn("_history[4]",MAIN)

    @unittest.skipUnless(sys.platform=="darwin","uses plutil")
    def test_self_contained_project(self):
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)/"manual"
            EXPORT["export"](dest)
            with self.assertRaises(ValueError):
                EXPORT["export"](dest)
            files=EXPORT["sources"]()
            self.assertEqual(set(files),{EXPORT["PBX"],"AppImage69.h","AppImageFixtures69.h",
                "Check27Images.h","Check27Images.m","PrivacyInfo.xcprivacy","Info.plist"})
            objects=plistlib.loads(files[EXPORT["PBX"]])["objects"]
            def names(kind):
                phase,=[o for o in objects.values() if o["isa"]==kind]
                return [objects[objects[k]["fileRef"]]["path"] for k in phase["files"]]
            self.assertEqual(names("PBXSourcesBuildPhase"),["Check27Images.m"])
            self.assertEqual(names("PBXResourcesBuildPhase"),["PrivacyInfo.xcprivacy"])
            self.assertEqual(names("PBXFrameworksBuildPhase"),[])
            info=plistlib.loads(files["Info.plist"])
            self.assertFalse(any(k.endswith("UsageDescription") for k in info))
            self.assertFalse(info["UIApplicationSceneManifest"]["UIApplicationSupportsMultipleScenes"])
            for name,data in files.items():
                path=dest/name
                path.write_bytes(data[:-1])
                with self.assertRaises(ValueError,msg=name):
                    EXPORT["verify"](dest)
                path.write_bytes(data)
            (dest/"other.heic").write_bytes(b"")
            with self.assertRaises(ValueError):
                EXPORT["verify"](dest)

    @unittest.skipUnless(sys.platform=="darwin","uses CoreGraphics and Foundation")
    def test_local_buffers(self):
        with tempfile.TemporaryDirectory() as td:
            tmp=Path(td)
            exe=tmp/"images"
            env=dict(os.environ,HOME=td,TMPDIR=td,CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT",None)
            subprocess.run(["xcrun","--sdk","macosx","clang","-x","c","-","-std=gnu17","-fblocks",
                            "-Wall","-Wextra","-Werror","-O1","-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all","-I",APP,"-I",APP.parent/"tb321fu-app27",
                            "-framework","CoreFoundation","-framework","CoreGraphics","-framework","ImageIO",
                            "-o",exe],input=MOCK,text=True,cwd=tmp,env=env,check=True,timeout=20)
            symbols=subprocess.check_output(["nm","-uj",exe],env=env,text=True)
            for name in ("_CGImageSourceCreateImageAtIndex","_UIApplicationMain","_socket","_nw_","_Audio"):
                self.assertNotIn(name,symbols)
            subprocess.run([exe],cwd=tmp,env=env,check=True,timeout=6)

    @unittest.skipUnless(sys.platform=="darwin","uses Foundation only")
    def test_manual_cancellation(self):
        methods=MAIN[MAIN.index("- (void)stop:"):MAIN.index("- (void)show:")]
        methods+=MAIN[MAIN.index("- (void)toggle"):MAIN.index("- (void)viewWillDisappear:")]
        code=CONTROL.replace("// INSERT ACTUAL METHODS",methods)
        code=code.replace("// INSERT OUTCOME",MAIN[MAIN.index("static NSString *outcome"):MAIN.index("@interface ImageController")])
        with tempfile.TemporaryDirectory() as td:
            tmp=Path(td)
            exe=tmp/"control"
            env=dict(os.environ,HOME=td,TMPDIR=td,CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT",None)
            subprocess.run(["xcrun","--sdk","macosx","clang","-x","objective-c","-","-fobjc-arc",
                            "-Wall","-Wextra","-Werror","-O1","-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all","-framework","Foundation","-o",exe],
                           input=code,text=True,cwd=tmp,env=env,check=True,timeout=20)
            libs=subprocess.check_output(["otool","-L",exe],env=env,text=True)
            for name in ("UIKit","ImageIO","AVFoundation","Network.framework","AudioToolbox"):
                self.assertNotIn(name,libs)
            subprocess.run([exe],cwd=tmp,env=env,check=True,timeout=6)


MOCK = r"""
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <time.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "AppImageFixtures69.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"case %d line %d\n",fault,__LINE__); exit(1); } } while (0)
enum { Match, NoSource, NoImage, Short, WrongSize, NoDraw, Solid, Shift, WrongRGB, WrongAlpha, Guard,
       CalBytes, CalDraw, CalGuard, CalBudget, OtherOrder, OtherGamut, BadStride, Absent, NoCopy,
       Truncated, Padded, IncompleteCopy, CopyBudget, Swap };
static unsigned fault, mode, calls, draws, steps, stop;
static unsigned sources, calibrations, reads;
static const uint8_t *reference;
static uint64_t tick;
static CGImageSourceRef source72(CFDataRef d,CFDictionaryRef opts) {
    CHECK(!opts && ++sources==1 && CFDataGetBytePtr(d)==(mode?tb69HEIC:tb69WebP));
    if (mode==3) CHECK(calibrations==1 && draws==1);
    return fault==NoSource?NULL:(CGImageSourceRef)CFRetain(d);
}
// RGBX source for the fourth selection. Feed the real C implementation only
// synthetic bytes. No framework decodes a compressed image in this test.
static CGImageRef rgb73(void) {
    uint8_t data[516*64];
    size_t stride=fault==BadStride?516:512;
    memset(data,0xa5,sizeof data);
    for (unsigned i=0;i<8192;++i) {
        uint8_t *p=data+(i/128)*stride+4*(i%128);
        memcpy(p,reference+4*i,3);
        p[3]=fault==WrongAlpha?0:(uint8_t)(i*89);
        if (fault==Swap) {uint8_t tmp=p[0]; p[0]=p[2]; p[2]=tmp;}
    }
    if (fault==Shift) data[0]++;
    if (fault==WrongRGB) data[0]+=2;
    CFDataRef d=CFDataCreate(NULL,data,stride*64);
    CGDataProviderRef p=CGDataProviderCreateWithCFData(d);
    CGColorSpaceRef s=CGColorSpaceCreateWithName(fault==OtherGamut?kCGColorSpaceDisplayP3:kCGColorSpaceSRGB);
    CGImageRef image=CGImageCreate(128,64,8,32,stride,s,
        fault==OtherOrder?(kCGImageAlphaNoneSkipLast|kCGImageByteOrder32Big):kCGImageAlphaNoneSkipLast,
        p,NULL,false,kCGRenderingIntentDefault);
    CHECK(image);
    CGColorSpaceRelease(s);CGDataProviderRelease(p);CFRelease(d);
    return image;
}
static CGImageRef decode72(CGImageSourceRef s,size_t index,CFDictionaryRef opts) {
    CHECK(s && !index && ++calls==1);
    if (mode==2) {
        CHECK(opts && CFDictionaryGetCount(opts)==2);
        CHECK(CFDictionaryGetValue(opts,kCGImageSourceShouldCache)==kCFBooleanTrue);
        CHECK(CFDictionaryGetValue(opts,kCGImageSourceShouldCacheImmediately)==kCFBooleanTrue);
    } else CHECK(!opts);
    tick+=1001;
    if (fault==NoImage) return NULL;
    return mode==3?rgb73():(CGImageRef)CFRetain(s);
}
static CGDataProviderRef provider73(CGImageRef image) {
    if (fault==Absent && calls) return NULL;
    return CGImageGetDataProvider(image);
}
static CFDataRef copy73(CGDataProviderRef provider) {
    CHECK(mode==3 && provider);
    if (!calls) CHECK(++calibrations==1);
    else CHECK(++reads==1);
    if (calls && fault==NoCopy) return NULL;
    CFDataRef copy=CGDataProviderCopyData(provider);
    CHECK(copy && CFDataGetLength(copy)==(calls?32768:32));
    if (!calls && fault==CalBytes) {
        CFRelease(copy);
        return CFDataCreate(NULL,(const uint8_t [32]){0},32);
    }
    if (calls && (fault==Truncated || fault==Padded)) {
        CFRelease(copy);
        return CFDataCreate(NULL,(const uint8_t [32769]){0},fault==Padded?32769:32767);
    }
    tick+=((calls && fault==CopyBudget) || (!calls && fault==CalBudget))?6000000000ull:2001;
    return copy;
}
static void draw72(CGContextRef ctx,CGRect frame,CGImageRef image) {
    if (mode==3) {
        CHECK(!calls && calibrations && ++draws==1 && frame.size.width==8 && frame.size.height==1);
        CGContextDrawImage(ctx,frame,image);
        uint8_t *p=CGBitmapContextGetData(ctx);
        if (fault==CalDraw) p[3]--;
        if (fault==CalGuard) p[32]=0;
        return;
    }
    CHECK(image && ++draws==1 && frame.size.width==(mode?128:32));
    size_t n=mode?32768:2048;
    uint8_t *dst=CGBitmapContextGetData(ctx);
    CHECK(dst && dst!=reference);
    for (unsigned i=0;i<n;++i) {
        unsigned x=(i/4)%(mode?128:32), y=(i/4)/(mode?128:32);
        CHECK(dst[i]==(mode && ((x+y)%2)?90:165));
    }
    if (fault==NoDraw) return;
    if (fault==Solid) {memset(dst,165,n);return;}
    memcpy(dst,reference,n);
    if (fault==Shift) ++dst[0];
    if (fault==WrongRGB) dst[1]+=15;
    if (fault==WrongAlpha) --dst[3];
    if (fault==Guard) dst[n]=0; // Inside the receipt's trailing guard bytes.
}
#define clock_gettime_nsec_np(id) (++tick)
#define CGImageSourceCreateWithData source72
#define CGImageSourceGetType(s) (mode?CFSTR("public.heic"):CFSTR("org.webmproject.webp"))
#define CGImageSourceGetCount(s) 1
#define CGImageSourceGetStatus(s) kCGImageStatusComplete
#define CGImageSourceCreateImageAtIndex decode72
#define CGImageSourceGetStatusAtIndex(s,i) ((!(s) || (i)!=0 || fault==Short || (fault==IncompleteCopy && reads))?kCGImageStatusIncomplete:kCGImageStatusComplete)
#define CGImageGetWidth(i) ((fault==WrongSize && calls)?0:mode==3?CGImageGetWidth(i):mode?128:32)
#define CGImageGetHeight(i) (mode==3?CGImageGetHeight(i):mode?64:16)
#define CGImageGetDataProvider provider73
#define CGDataProviderCopyData copy73
#define CGImageRelease(i) CFRelease(i)
#define CGContextDrawImage draw72
#include "Check27Images.h"
static ImageReceipt r;
static void one(unsigned test, unsigned cancel) {
    fault=test; calls=draws=steps=0; stop=cancel;
    calibrations=sources=reads=0;
    memset(&r,0,sizeof r);
    reference=r.expected;
    const uint64_t begin=tick;
    imageMeasure(&r,(enum ImageMode)mode,^bool{ return ++steps<stop && imageWithin(begin,tick); });
    CHECK(calls<=sources && sources<=1 && reads<=calls);
    CHECK(mode==3 ? draws<=calibrations && calibrations<=1 : draws<=calls && !reads && !calibrations);
}
int main(void) {
    CHECK(!imageWithin(100,99) && imageWithin(100,6000000099ull) && !imageWithin(100,6000000100ull));
    for (mode=0; mode<=2; ++mode) {
        one(Match,100);
        CHECK(r.reference && r.measured && !r.check.changed && r.check.checked==(mode?8192:512));
        CHECK(!strcmp(r.check.stage,"ok") && r.check.create_us==2 && r.difference[0]==0);
        unsigned limit=steps;
        for (unsigned i=1; i<=limit; ++i) {
            one(Match,i);
            CHECK(!r.measured && !strcmp(r.check.stage,"stopped"));
        }
        one(NoSource,100); CHECK(!r.measured && !calls && r.reference);
        one(NoImage,100); CHECK(!r.measured && calls && !draws);
        one(Short,100); CHECK(!r.measured && draws==(mode!=2));
        one(WrongSize,100); CHECK(!draws && !r.measured);
        one(Guard,100); CHECK(!r.measured && !strcmp(r.check.stage,"guard"));
        one(NoDraw,100); CHECK(r.measured && r.check.errors==r.check.checked && r.check.alpha_errors==r.check.checked);
        if (mode) {
            CHECK(r.check.fill_rgba==8192 && r.check.peak_rgb==157);
            one(Solid,100); CHECK(r.check.fill_rgba==4096 && r.check.peak_rgb==157);
        }
        one(Shift,100); CHECK(r.check.errors==(!mode) && r.check.changed==1 && r.difference[0]==32);
        one(WrongRGB,100); CHECK(r.check.errors==1 && r.difference[0]==255 && r.difference[1]==255);
        one(WrongAlpha,100); CHECK(r.check.alpha_errors==1 && r.difference[0]==255 &&
                                   r.difference[1]==0 && r.difference[2]==255 && r.difference[3]==255);
    }
    mode=ImageRGB;
    one(Match,100);
    CHECK(r.rgbOnly && r.calibrated && r.measured && r.reference && r.check.checked==8192);
    CHECK(calls==1 && reads==1 && !strcmp(r.check.stage,"rgbOK"));
    CHECK(!r.check.changed && !r.check.errors && r.copy_us==3 && r.check.create_us==2);
    unsigned limit=steps;
    for (unsigned i=1; i<=limit; i++) {
        one(Match,i);
        CHECK(!r.measured && !strcmp(r.check.stage,"stopped"));
    }
    for (unsigned f=CalBytes; f<=CalGuard; f++) {
        one(f,100);
        CHECK(!r.measured && !r.calibrated && !calls && !sources && !reads);
        CHECK(!strcmp(r.check.stage,"calibration"));
    }
    one(CalBudget,100); CHECK(!r.measured && !sources && !draws && !strcmp(r.check.stage,"stopped"));
    one(NoSource,100); CHECK(!r.measured && !calls && !reads);
    one(NoImage,100); CHECK(!r.measured && calls && !reads);
    one(Short,100); CHECK(!r.measured && calls && !reads);
    one(WrongSize,100); CHECK(!r.measured && !reads && !strcmp(r.check.stage,"rgbLayout"));
    for (unsigned f=OtherOrder; f<=BadStride; f++) {
        one(f,100);
        CHECK(!r.measured && !reads && !strcmp(r.check.stage,"rgbLayout"));
    }
    one(Absent,100); CHECK(!r.measured && !reads && !strcmp(r.check.stage,"provider"));
    for (unsigned f=NoCopy; f<=IncompleteCopy; f++) {
        one(f,100);
        CHECK(!r.measured && reads==1 && !r.check.checked);
        CHECK(!strcmp(r.check.stage,f==NoCopy || f==IncompleteCopy?"copy":"length"));
    }
    one(CopyBudget,100); CHECK(!r.measured && !strcmp(r.check.stage,"stopped"));
    one(WrongAlpha,100); CHECK(r.measured && !r.check.changed && !r.check.errors);
    for (unsigned i=0;i<8192;i++) CHECK(r.storage[App69Guard+4*i+3]==255);
    one(Shift,100);
    CHECK(r.measured && r.check.changed==1 && !r.check.errors && r.check.peak_rgb==1);
    CHECK(r.storage[App69Guard]==reference[0]+1 && r.difference[0]==32 && r.difference[1]==32);
    one(WrongRGB,100);
    CHECK(!r.measured && r.check.errors==1 && r.check.peak_rgb==2 && !strcmp(r.check.stage,"rgbPixels"));
    one(Swap,100);
    CHECK(!r.measured && r.check.errors==8192 && r.check.checked==8192 && reads==1);
    for (unsigned i=0; i<App69Max; i++)
        CHECK(r.storage[App69Guard+i]==0xa5 && r.difference[i]==0);
}
"""


CONTROL = r"""
#import <Foundation/Foundation.h>
#include <stdbool.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d\n",__LINE__); exit(1); } } while (0)
enum ImageMode { ImageWebP, ImageHEIC, ImageEager, ImageRGB };
static enum ImageMode selectedMode;
typedef bool (^ImageAllowed)(void);
typedef struct {
    int marker;
    bool rgbOnly, measured;
    struct { const char *stage; unsigned errors,fill_rgba,checked; } check;
} ImageReceipt;
// INSERT OUTCOME
static BOOL visible, cold;
static unsigned shown, measured;
static uint64_t ns;
static dispatch_block_t timer, worker, reply;
static void enqueue(bool isMain,dispatch_block_t block) {
    if (isMain) { CHECK(!reply); reply=[block copy]; }
    else { CHECK(!worker); worker=[block copy]; }
}
static void deliver(void) {
    CHECK(reply);
    dispatch_block_t b=reply; reply=nil; b();
}
static void runOne(void) {
    CHECK(worker);
    dispatch_block_t b=worker; worker=nil; b();
}
static uint64_t imageClock(void) { return ns; }
static bool cool(void) { return cold; }
static bool imageWithin(uint64_t start,uint64_t now) { return now>=start && now-start<6000000000ull; }
static void imageMeasure(ImageReceipt *r,enum ImageMode mode,ImageAllowed allowed) {
    CHECK(mode==selectedMode && allowed());
    r->marker=42;
    ++measured;
}
#define dispatch_after(when,queue,...) do {timer=[(__VA_ARGS__) copy];} while (0)
#define dispatch_async(queue,...) enqueue((queue),(__VA_ARGS__))
#define dispatch_get_main_queue() true
@interface Placeholder : NSObject
@property NSInteger selectedSegmentIndex;
@property NSString *text;
@property NSObject *windowScene;
@property Placeholder *window;
@end
@implementation Placeholder
@end
@interface ImageController : NSObject
@property(atomic,strong) NSProgress *task;
@property Placeholder *viewIfLoaded;
@end
@implementation ImageController {
    Placeholder *_window, *_status, *_choice;
    NSObject *_scene;
    NSString *_history[4];
    bool _work;
}
- (instancetype)init {
    if ((self=[super init])) {
        self.viewIfLoaded=[Placeholder new]; self.viewIfLoaded.window=[Placeholder new];
        _choice=[Placeholder new]; _choice.selectedSegmentIndex=selectedMode;
        _status=[Placeholder new]; _work=false;
    }
    return self;
}
- (BOOL)visible { return visible; }
- (void)controls {}
- (void)refreshSummary {}
- (void)clear {}
- (void)show:(const ImageReceipt *)r mode:(enum ImageMode)mode {
    CHECK(r && r->marker==42 && mode==selectedMode); ++shown;
}
// INSERT ACTUAL METHODS
@end
int main(void) {
    @autoreleasepool {
        ImageReceipt report={.rgbOnly=true,.measured=true,.check={.stage="rgbOK",.checked=8192}};
        CHECK([outcome(&report) isEqualToString:@"RGB 通过，透明度未验"]);
        report.measured=false; report.check.errors=1; report.check.stage="rgbPixels";
        CHECK([outcome(&report) isEqualToString:@"RGB 超限，透明度未验"]);
        report.check.stage="calibration"; CHECK([outcome(&report) containsString:@"未读取 HEIC"]);
        report.check.stage="rgbLayout"; CHECK([outcome(&report) containsString:@"RGB 未验"]);
        report.check.stage="copy"; CHECK([outcome(&report) containsString:@"未取得完整拷贝"]);
        report.rgbOnly=false; report.measured=true; report.check.fill_rgba=8192;
        CHECK([outcome(&report) isEqualToString:@"目标与初值完全相同"]);
    }
    for (selectedMode=ImageEager; selectedMode<=ImageRGB; ++selectedMode) @autoreleasepool {
        shown=measured=0;
        ns=0;
        ImageController *c=[ImageController new];
        CHECK(!worker && !c.task && !shown && !measured);
        cold=YES; visible=NO; [c toggle]; CHECK(!worker);
        cold=NO; visible=YES; [c toggle]; CHECK(!worker);
        cold=YES; [c toggle]; CHECK(c.task && worker);
        dispatch_block_t old=timer;
        [c toggle]; [c toggle]; CHECK(c.task.cancelled);
        runOne(); deliver(); CHECK(!c.task && !shown && !measured);
        [c toggle]; old(); CHECK(!c.task.cancelled); runOne(); deliver();
        CHECK(!c.task && shown==1 && measured==1);
        [c toggle]; runOne(); [c inactive]; deliver(); CHECK(!c.task && shown==1);
        [c toggle]; runOne(); visible=NO; deliver(); visible=YES; CHECK(shown==1);
        [c toggle]; ns+=6000000000ull; timer(); CHECK(c.task.cancelled);
        runOne(); deliver(); CHECK(!c.task && shown==1);
        [c toggle]; runOne(); ns+=6000000000ull; deliver(); CHECK(shown==1);
        [c toggle]; cold=NO; [c thermal:nil]; cold=YES;
        CHECK(c.task.cancelled);
        runOne(); deliver(); CHECK(!c.task && shown==1);
        [c toggle]; runOne(); cold=NO; deliver(); cold=YES; CHECK(shown==1);
        [c toggle];
        [c lost:[NSNotification notificationWithName:@"unrelated" object:[Placeholder new]]];
        CHECK(!c.task.cancelled);
        [c lost:[NSNotification notificationWithName:@"own" object:c.viewIfLoaded.window]];
        runOne(); deliver(); CHECK(!c.task && shown==1);
        [c toggle]; runOne(); deliver(); CHECK(!c.task && shown==2);
    }
}
"""


if __name__=="__main__":
    unittest.main()
