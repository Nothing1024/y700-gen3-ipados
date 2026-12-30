# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the fixed RGB-only reader without opening an image or calling a framework."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-app27"
HEADER = APP / "AppRGB91.h"


def array(text, name):
    body = text.split(name, 1)[1].split("{", 1)[1].split("};", 1)[0]
    return list(map(int, re.findall(r"\d+", body)))


class RGB91(unittest.TestCase):
    def test_same_calibration_layout_and_color_reference(self):
        src = HEADER.read_text()
        front = (TOOLS / "tb321fu-check27/Check27Images.h").read_text()
        ref = (APP / "AppImage69.h").read_text()
        self.assertEqual(array(src, "known[]"), array(front, "known[]"))
        def layout(text, name):
            body = text.split("static bool "+name+"(", 1)[1].split("{", 1)[1].split("}", 1)[0]
            return "".join(body.split())
        self.assertEqual(layout(src, "app91_rgbx"), layout(front, "imageRGBX"))
        rgba = array(ref, "heic[8][4]")
        self.assertEqual(len(rgba), 32)
        self.assertEqual(array(src, "rgb[8][3]"), [v for i, v in enumerate(rgba) if i % 4 != 3])
        self.assertEqual(src.count("CGImageSourceCreateImageAtIndex("), 1)
        self.assertEqual(src.count("CGDataProviderCopyData("), 2)
        self.assertEqual(src.count("CGContextDrawImage("), 1)
        self.assertNotIn("CGContextDrawImage", src.split("static void app91_measure", 1)[1])
        self.assertNotIn("dispatch_", src)

    def run_private(self, check):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env = {**os.environ, "HOME": d, "TMPDIR": d, "CLANG_MODULE_CACHE_PATH": d+"/modules"}
            env.pop("SDKROOT", None)
            def run(*args):
                return subprocess.check_output(args, cwd=root, env=env, text=True, timeout=30)
            check(root, run)

    @unittest.skipUnless(sys.platform == "darwin", "requires Apple SDK")
    def test_ios_syntax_only(self):
        def check(root, run):
            # Use the real declarations but never produce a media binary.
            wrapper = root / "syntax.m"
            wrapper.write_text('#include "AppRGB91.h"\n'
                               'struct AppRGB91 test(uint64_t t, uint64_t cap, AppRGB91Allowed allowed) {\n'
                               '    return app_rgb91(t, cap, allowed);\n}\n')
            sdk = run("xcrun", "--sdk", "iphoneos", "--show-sdk-path").strip()
            run("xcrun", "--sdk", "iphoneos", "clang", "-fsyntax-only", "-std=gnu17",
                "-target", "arm64e-apple-ios27.0", "-isysroot", sdk, "-I", APP,
                "-fobjc-arc", "-fblocks", "-fobjc-exceptions", "-fno-modules",
                "-Wall", "-Wextra", "-Werror", wrapper)
        self.run_private(check)

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS Objective-C runtime")
    def test_only_synthetic_byte_provider(self):
        def check(root, run):
            # Keep all functions unchanged. Replace the SDK includes and fixture
            # declarations only. No compressed bytes are part of this executable.
            body = HEADER.read_text().split('#include "AppImageFixtures69.h"\n', 1)[1]
            self.assertNotIn("#include", body)
            source = root / "replay.m"
            source.write_text(STUB + body + MAIN)
            exe = root / "replay"
            obj = root / "replay.o"
            # Separate compilation from linking. The ARC driver otherwise
            # links Foundation automatically even in this framework-free test.
            run("xcrun", "--sdk", "macosx", "clang", "-std=gnu17", "-O1", "-fobjc-arc",
                "-fblocks", "-fobjc-exceptions", "-fno-modules", "-Wall", "-Wextra", "-Werror",
                "-c", source, "-o", obj)
            run("xcrun", "--sdk", "macosx", "clang", obj, "-lobjc", "-o", exe)
            paths = {s.strip().split()[0] for s in run("xcrun", "otool", "-L", exe).splitlines()[1:]}
            self.assertEqual(paths, {"/usr/lib/libSystem.B.dylib", "/usr/lib/libobjc.A.dylib"})
            for symbol in run("xcrun", "nm", "-u", exe).splitlines():
                # A global callback uses the Blocks ABI exported by libSystem.
                if symbol != "__NSConcreteGlobalBlock":
                    self.assertNotRegex(symbol, r"_(?:CG|CF|NS|clock_gettime)")
            self.assertEqual(run(exe).strip(), "RGB91 synthetic replay passed")
        self.run_private(check)


STUB = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); exit(1); } } while (0)
static const unsigned char tb69HEIC[432] = {0}; // opaque dummy, never decoded
enum { CLOCK_MONOTONIC=7, kCGImageByteOrderDefault=0, kCGImageAlphaNoneSkipLast=5,
       kCGImageAlphaPremultipliedLast=1, kCGImageByteOrder32Big=4096, kCGColorSpaceModelRGB=1,
       kCGBlendModeCopy=2, kCGInterpolationNone=0, kCGRenderingIntentDefault=0, kCGImageStatusComplete=0 };
typedef const char *CFStringRef;
#define kCGColorSpaceSRGB "sRGB"
#define CFSTR(x) (x)
#define CFEqual(a,b) (!strcmp(a,b))
#define kCFAllocatorNull NULL
enum { CDATA=1, CPROV, SPACE, CIMG, CCOPY, CTX, DATA, SOURCE, IMAGE, COPY };
static unsigned handles[11];
typedef unsigned *CFTypeRef;
typedef CFTypeRef CFDataRef, CGImageSourceRef, CGImageRef, CGColorSpaceRef, CGDataProviderRef, CGContextRef;
enum Fault { Normal, CalCopy, CalRGB, CalAlpha, GuardL, GuardR, CalLayout, NoSource, NoType,
             BadType, TwoImages, BadStatus, NoImage, NotDecoded, Mask, Mapping, Width, Height,
             Bits, Depth, Stride, Order, NoSpace, Color, Model, Components, NoProvider, NoCopy,
             CopyStatus, Short, Long, NoBytes, ThrowDraw, ThrowCreate, ThrowCopy, LateCreate,
             LateCopy, LateCleanup, Rollback, FrozenCreate, FrozenCopy };
static enum Fault fault;
static unsigned alive, seen, releases, throwRelease, opens, copies, creates, draws, gates;
static unsigned stopAt, lateAt, throwAt, cases;
static const uint64_t queued=1000000000ull, budget=250000000ull;
static uint64_t tick;
static uint8_t swatch[32], pixels[32768], *draw;
static CFTypeRef make(unsigned i) {
    CHECK(i>0 && i<=10 && !(seen & (1u<<i)));
    handles[i]=i;
    seen |= 1u<<i; alive |= 1u<<i;
    return handles+i;
}
static void CFRelease(CFTypeRef o) {
    CHECK(o && (alive & (1u<<*o)));
    alive &= ~(1u<<*o);
    if (fault==LateCleanup && *o==DATA) tick=queued+budget;
    if (++releases == throwRelease) @throw (id)0;
}
static uint64_t clock_gettime_nsec_np(int clock) {
    CHECK(clock==CLOCK_MONOTONIC);
    return tick;
}
static bool permit(void) {
    ++gates;
    if (gates==lateAt) tick=queued+budget;
    if (gates==throwAt) @throw (id)0;
    return gates!=stopAt;
}
static CFDataRef CFDataCreateWithBytesNoCopy(void *a, const uint8_t *bytes, unsigned n, void *b) {
    CHECK(!a && !b);
    if (n==32) { memcpy(swatch,bytes,n); return make(CDATA); }
    CHECK(bytes==tb69HEIC && n==432 && draws==1 && !alive && ++opens==1);
    return make(DATA);
}
static CGDataProviderRef CGDataProviderCreateWithCFData(CFDataRef d) {
    CHECK(*d==CDATA); return make(CPROV);
}
static CGColorSpaceRef CGColorSpaceCreateWithName(CFStringRef name) {
    CHECK(!strcmp(name,"sRGB")); return make(SPACE);
}
static CGImageRef CGImageCreate(int w,int h,int b,int p,int stride,CGColorSpaceRef s,int info,
                                CGDataProviderRef pr,const void *decode,bool interp,int intent) {
    CHECK(w==8 && h==1 && b==8 && p==32 && stride==32 && *s==SPACE && info==5 && *pr==CPROV);
    CHECK(!decode && !interp && !intent);
    return make(CIMG);
}
#define CGImageIsMask(i) (*(i)==IMAGE && fault==Mask)
#define CGImageGetDecode(i) (*(i)==IMAGE && fault==Mapping)
#define CGImageGetWidth(i) (*(i)==CIMG?8u:fault==Width?127u:128u)
#define CGImageGetHeight(i) (*(i)==CIMG?1u:fault==Height?63u:64u)
#define CGImageGetBitsPerComponent(i) (*(i)==IMAGE && fault==Bits?10:8)
#define CGImageGetBitsPerPixel(i) (*(i)==IMAGE && fault==Depth?24:32)
#define CGImageGetBytesPerRow(i) (*(i)==CIMG?32u:fault==Stride?520u:512u)
#define CGImageGetBitmapInfo(i) (*(i)==CIMG?(fault==CalLayout?0:5):(fault==Order?0x4005:5))
#define CGImageGetColorSpace(i) (*(i)==IMAGE && fault==NoSpace?NULL:(i))
#define CGColorSpaceGetName(i) (*(i)==IMAGE && fault==Color?"other":"sRGB")
#define CGColorSpaceGetModel(i) (*(i)==IMAGE && fault==Model?0:1)
#define CGColorSpaceGetNumberOfComponents(i) (*(i)==IMAGE && fault==Components?4:3)
static CGDataProviderRef CGImageGetDataProvider(CGImageRef i) {
    return *i==CIMG?handles+CPROV:fault==NoProvider?NULL:i;
}
static CFDataRef CGDataProviderCopyData(CGDataProviderRef p) {
    if (*p==CPROV) { if (fault==CalCopy) swatch[3]^=1; return make(CCOPY); }
    CHECK(*p==IMAGE && ++copies==1);
    if (fault!=FrozenCopy) tick+=2001;
    if (fault==ThrowCopy) @throw (id)0;
    if (fault==LateCopy) tick=queued+budget;
    if (fault==Rollback) tick-=3000;
    return fault==NoCopy?NULL:make(COPY);
}
#define CFDataGetLength(d) (*(d)==CCOPY?32:fault==Short?32767:fault==Long?32769:32768)
static const uint8_t *CFDataGetBytePtr(CFDataRef d) {
    CHECK(*d==CCOPY || *d==COPY);
    return *d==CCOPY?swatch:fault==NoBytes?NULL:pixels;
}
static CGContextRef CGBitmapContextCreate(uint8_t *out,int w,int h,int bits,int stride,CGColorSpaceRef s,int flags) {
    CHECK(w==8 && h==1 && stride==32 && bits==8 && *s==SPACE && flags==4097);
    draw=out; return make(CTX);
}
#define CGContextSetBlendMode(ctx,mode) CHECK(*(ctx)==CTX && (mode)==2)
#define CGContextSetInterpolationQuality(ctx,v) CHECK(*(ctx)==CTX && !(v))
#define CGRectMake(x,y,w,h) ((x)+(y)+(w)*(h))
static void CGContextDrawImage(CGContextRef ctx,int count,CGImageRef image) {
    CHECK(*ctx==CTX && *image==CIMG && count==8 && ++draws==1);
    if (fault==ThrowDraw) @throw (id)0;
    memcpy(draw,swatch,32);
    for (int i=3;i<32;i+=4) draw[i]=255;
    if (fault==CalRGB) draw[2]^=1;
    if (fault==CalAlpha) draw[3]=0;
    if (fault==GuardL) draw[-1]^=1;
    if (fault==GuardR) draw[32]^=1;
}
static CGImageSourceRef CGImageSourceCreateWithData(CFDataRef d,const void *opts) {
    CHECK(*d==DATA && !opts); return fault==NoSource?NULL:make(SOURCE);
}
#define CGImageSourceGetType(s) (fault==NoType?NULL:fault==BadType?"other":"public.heic")
#define CGImageSourceGetCount(s) (fault==TwoImages?2:1)
#define CGImageSourceGetStatus(s) (fault==BadStatus)
#define CGImageSourceGetStatusAtIndex(s,i) (fault==NotDecoded || (copies && fault==CopyStatus))
static CGImageRef CGImageSourceCreateImageAtIndex(CGImageSourceRef s, int i, const void *opts) {
    CHECK(*s==SOURCE && !i && !opts && ++creates==1);
    if (fault!=FrozenCreate) tick+=1001;
    if (fault==LateCreate) tick=queued+budget;
    if (fault==ThrowCreate) @throw (id)0;
    return fault==NoImage?NULL:make(IMAGE);
}
"""

MAIN = r"""
static const uint8_t expected[8][3]={
    {48,32,8},{212,196,173},{80,64,40},{240,224,201},
    {151,135,111},{60,44,20},{182,166,142},{114,98,75}
};
static void reset(enum Fault f) {
    CHECK(!alive);
    fault=f;
    tick=queued+1000000;
    seen=releases=throwRelease=opens=copies=creates=draws=gates=0;
    stopAt=throwAt=lateAt=0;
    for (unsigned i=0;i<8192;i++) {
        memcpy(pixels+4*i,expected[(i/4096)*4+(i%128)/32],3);
        pixels[4*i+3]=(uint8_t)i;
    }
}
static struct AppRGB91 run(const char *stage, uint64_t cap) {
    ++cases;
    struct AppRGB91 r=app_rgb91(queued,cap,^bool{ return permit(); });
    CHECK(!alive && draws<=1 && copies<=creates && creates<=opens && opens<=1);
    if (strcmp(stage,r.stage))
        fprintf(stderr,"case %d gate %u release %u expected %s got %s\n",fault,gates,releases,stage,r.stage);
    CHECK(!strcmp(stage,r.stage));
    if (!strcmp(stage,"budget") || !strcmp(stage,"exception") || !strcmp(stage,"stopped")) {
        CHECK(!r.checked && !r.changed && !r.errors && !r.peak_rgb &&
              !r.create_us && !r.copy_us && !r.elapsed_us);
    } else {
        CHECK(r.elapsed_us && r.elapsed_us<=250000);
        CHECK(r.create_us==creates*2 && r.copy_us==copies*3);
        CHECK(r.create_us+r.copy_us<=r.elapsed_us+1);
        if (strcmp(stage,"rgbOK") && strcmp(stage,"rgbPixels"))
            CHECK(!r.checked && !r.changed && !r.errors && !r.peak_rgb);
    }
    return r;
}
int main(void) {
    const uint64_t cap=queued+budget+100000;
    CHECK(app_rgb91_deadline(queued,cap)==queued+budget);
    CHECK(app_rgb91_deadline(queued,queued+10)==queued+10);
    CHECK(!app_rgb91_deadline(0,cap) && !app_rgb91_deadline(queued,0));
    CHECK(!app_rgb91_deadline(queued,UINT64_MAX) && !app_rgb91_deadline(queued,queued));
    CHECK(!app_rgb91_deadline(UINT64_MAX-5,UINT64_MAX-1));
    reset(Normal);
    struct AppRGB91 r=run("rgbOK",cap);
    CHECK(r.checked==8192 && !r.errors && !r.changed && !r.peak_rgb);
    CHECK(draws==1 && creates==1 && copies==1 && releases==10);
    CHECK(r.elapsed_us==1004 && r.create_us==2 && r.copy_us==3);
    const unsigned boundaries=gates;
    CHECK(boundaries>20);
    reset(Normal);
    for (unsigned i=0;i<8192;i++) {
        pixels[4*i+i%3]++;
        pixels[4*i+3]^=255;
    }
    r=run("rgbOK",cap);
    CHECK(r.checked==8192 && r.changed==8192 && !r.errors && r.peak_rgb==1);
    reset(Normal);
    for (unsigned i=0;i<8192;i++) pixels[4*i+i%3]+=(i%2)?1:2;
    r=run("rgbPixels",cap);
    CHECK(r.checked==8192 && r.changed==8192 && r.errors==4096 && r.peak_rgb==2);
    reset(Normal);
    pixels[2]=255;
    pixels[32766]=0;
    r=run("rgbPixels",cap);
    CHECK(r.checked==8192 && r.changed==2 && r.errors==2 && r.peak_rgb==247);

    for (int f=CalCopy;f<=CalLayout;++f) {
        reset(f); run("calibration",cap);
        CHECK(!opens && !creates && !copies);
    }
    for (int f=NoSource;f<=NoBytes;++f) {
        const char *why=f==NoSource?"source":f<=BadStatus?"container":f<=NotDecoded?"decode":
                        f<=Components?"rgbLayout":f==NoProvider?"provider":f<=CopyStatus?"copy":"length";
        reset(f); run(why,cap);
        CHECK(!copies || f>=NoCopy);
    }
    for (int f=ThrowDraw;f<=ThrowCopy;++f) { reset(f); run("exception",cap); }
    for (unsigned i=1;i<=10;++i) {
        reset(Normal); throwRelease=i;
        run("exception",cap);
        CHECK(releases==(i<=6?6:10));
        CHECK(i>6 || !opens);
    }
    for (int f=LateCreate;f<=FrozenCopy;++f) { reset(f); run("budget",cap); }
    for (unsigned i=1;i<=boundaries;++i) {
        reset(Normal); stopAt=i; run("stopped",cap); CHECK(gates==i);
        reset(Normal); lateAt=i; run("budget",cap); CHECK(gates==i);
        reset(Normal); throwAt=i; run("exception",cap); CHECK(gates==i);
    }
    reset(Normal); tick=queued-1; run("budget",cap); CHECK(!gates && !seen);
    reset(Normal); tick=queued+budget; run("budget",cap); CHECK(!gates && !seen);
    reset(Normal); run("budget",0); CHECK(!gates && !seen);
    reset(Normal); run("budget",UINT64_MAX); CHECK(!gates && !seen);
    reset(Normal); run("budget",queued); CHECK(!gates && !seen);
    reset(Normal); run("budget",queued+1000000); CHECK(!gates && !seen);
    reset(Normal); run("budget",queued+1003002);
    reset(Normal); run("rgbOK",queued+1003003);
    reset(Normal); tick=queued+budget-3003; r=run("rgbOK",cap); CHECK(r.elapsed_us==250000);
    reset(Normal); tick=queued+budget-3002; run("budget",cap);
    reset(Normal); r=app_rgb91(queued,cap,NULL); CHECK(!strcmp(r.stage,"stopped") && !seen);
    fprintf(stderr,"%u synthetic calls including null callback, %u gates, 10 release faults\n",cases+1,boundaries);
    puts("RGB91 synthetic replay passed");
    return 0;
}
"""

if __name__ == "__main__":
    unittest.main()
