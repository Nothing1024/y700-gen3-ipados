# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run AppImage69.h in isolation. No application bootstrap or media input."""
from pathlib import Path
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-app27"
BUILD = runpy.run_path(str(APP/"build.py"))
V17 = dict.fromkeys(("suite","phases","mtu","text_steps","orientation","early_repeat",
                     "power_state","image_pair"),True)


class Options(unittest.TestCase):
    def test_explicit_flag_and_old_inputs(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__) as module:
            module["build_executable"] = compiler = Mock()
            build(Path("."),**V17)
            self.assertEqual(compiler.call_args.kwargs,V17)
            build(Path("."),image_eager=True,**V17)
            self.assertEqual(compiler.call_args.kwargs,dict(V17,image_eager=True))
            for key in V17:
                with self.assertRaises(ValueError):
                    build(Path("."),image_eager=True,**(V17 | {key:False}))
            for value in (1,0,None,"1",[],{}):
                with self.assertRaises(ValueError):
                    build(Path("."),image_eager=value,**V17)
            self.assertEqual(compiler.call_count,2)
        self.assertEqual(BUILD["IMAGE_EAGER_FLAGS"],["-DTB_APP_IMAGE_EAGER=1"])


SOURCE = r"""
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "AppImageFixtures69.h"
#define CHECK(p) do { if (!(p)) { fprintf(stderr, "case %d line %d\n", mode, __LINE__); exit(1); } } while (0)

enum Case {
    Keep, Solid, Wrong, OnlyAlpha, OnlyRGB, Partial, Good, OptionsFail, NoImage,
    Incomplete, BadSize, NoSpace, Guard, PostIncomplete, PreExpired, Deadline, ReleaseLate,
    ZeroInterval, SubMicrosecond, WebP, Count
};
static int mode, calls, drawn, dictionary, statuses;
static uint64_t ns, cap;
static const unsigned char *fixture;
static uint8_t *base;
static CFDictionaryRef stub_options(CFAllocatorRef a, const void **keys, const void **values,
                               CFIndex n, const CFDictionaryKeyCallBacks *k, const CFDictionaryValueCallBacks *v) {
    ++dictionary;
    CHECK(n==2 && mode!=WebP);
    return mode==OptionsFail ? NULL : CFDictionaryCreate(a,keys,values,n,k,v);
}
static CGImageSourceRef stub_source(CFDataRef bytes, CFDictionaryRef opts) {
    CHECK(!opts && CFDataGetBytePtr(bytes)==fixture);
    return (CGImageSourceRef)CFRetain(bytes);
}
static CGImageRef create(CGImageSourceRef s, size_t index, CFDictionaryRef opts) {
    ++calls;
    CHECK(s && !index && calls==1);
    if (mode==WebP || !TB_APP_IMAGE_EAGER) CHECK(!opts);
    else {
        CHECK(opts && CFDictionaryGetCount(opts)==2);
        CHECK(CFDictionaryGetValue(opts,kCGImageSourceShouldCacheImmediately)==kCFBooleanTrue);
        CHECK(CFDictionaryGetValue(opts,kCGImageSourceShouldCache)==kCFBooleanTrue);
    }
    if (mode==Deadline) ns=cap;
    else if (mode!=ZeroInterval) ns+=mode==SubMicrosecond ? 1 : mode==Good ? 1000 : 1001;
    return mode==NoImage ? NULL : (CGImageRef)CFRetain(s);
}
static CGImageSourceStatus state(CGImageSourceRef s, size_t index) {
    ++statuses;
    CHECK(s && !index);
    return mode==Incomplete || (mode==PostIncomplete && drawn) ? kCGImageStatusIncomplete : kCGImageStatusComplete;
}
static void *reserve(size_t bytes) {
    CHECK(bytes==(mode==WebP?2048:32768)+32);
    return base=mode==NoSpace?NULL:malloc(bytes);
}
static void draw(CGContextRef ctx, CGRect frame, CGImageRef image) {
    static const uint8_t rgb[8][3]={{48,32,8},{212,196,173},{80,64,40},{240,224,201},
                                     {151,135,111},{60,44,20},{182,166,142},{114,98,75}};
    ++drawn;
    CHECK(ctx && image && frame.origin.x==0 && frame.origin.y==0);
    CHECK(CGContextGetInterpolationQuality(ctx)==kCGInterpolationNone);
    CHECK(CGBitmapContextGetData(ctx)==base+16);
    CHECK(CGBitmapContextGetBytesPerRow(ctx)==(mode==WebP?128:512));
    CHECK(CGBitmapContextGetBitsPerComponent(ctx)==8);
    CHECK(CGBitmapContextGetAlphaInfo(ctx)==kCGImageAlphaPremultipliedLast);
    CHECK(CFEqual(CGColorSpaceGetName(CGBitmapContextGetColorSpace(ctx)),kCGColorSpaceSRGB));
    if (mode==WebP) { CHECK(frame.size.width==32 && frame.size.height==16); return; }
    CHECK(frame.size.width==128 && frame.size.height==64);
    for (unsigned y=0;y<64;++y) for (unsigned x=0;x<128;++x) {
        const unsigned tile=(y/32)*4+x/32;
        uint8_t *p=base+16+(y*128+x)*4;
        const unsigned initial=TB_APP_IMAGE_EAGER && ((x+y)%2)?90:165;
        for (int i=0;i<4;++i) CHECK(p[i]==initial);
        if (mode==Keep || (mode==Partial && !tile)) continue;
        if (mode==Solid) { memset(p,165,4); continue; }
        if (mode!=OnlyAlpha) memcpy(p,rgb[tile],3);
        if (mode!=OnlyRGB) p[3]=255;
        if (mode==Wrong) { p[3]=254; if (!tile) p[2]=165; }
    }
    // This byte is within the caller's allocation and outside its pixel area.
    if (mode==Guard) base[16+32768]=0;
}
static void release_image(CGImageRef image) {
    if (mode==ReleaseLate) ns=cap;
    CFRelease(image);
}
static uint64_t clock_ns(void) {
    uint64_t now=ns;
    if (mode==OptionsFail && ns==1000) ns+=1000;
    return now;
}
#define clock_gettime_nsec_np(c) clock_ns()
#if TB_APP_IMAGE_EAGER
#define CFDictionaryCreate stub_options
#endif
#define CGImageSourceCreateWithData stub_source
#define CGImageSourceGetType(s) (mode==WebP?CFSTR("org.webmproject.webp"):CFSTR("public.heic"))
#define CGImageSourceGetCount(s) 1
#define CGImageSourceGetStatus(s) kCGImageStatusComplete
#define CGImageSourceCreateImageAtIndex create
#define CGImageSourceGetStatusAtIndex state
#define CGImageGetWidth(i) (mode==BadSize?127:mode==WebP?32:128)
#define CGImageGetHeight(i) (mode==WebP?16:64)
#define CGImageRelease release_image
#define CGContextDrawImage draw
#define malloc reserve
#include "AppImage69.h"

int main(void) {
    (void)stub_options;
    for (mode=0;mode<(TB_APP_IMAGE_EAGER?Count:3);++mode) {
        calls=drawn=dictionary=statuses=0;
        fixture=mode==WebP?tb69WebP:tb69HEIC;
        ns=1000; cap=ns+(mode==WebP?100000000:250000000);
        if (mode==PreExpired) ns=cap;
        struct AppImage69 r=app_image69(mode==WebP?App69WebP:App69HEIC,cap);
        CHECK(calls==(mode!=OptionsFail && mode!=PreExpired));
        CHECK(dictionary==(TB_APP_IMAGE_EAGER && mode!=PreExpired && mode!=WebP));
        if (mode==Incomplete || mode==NoImage || mode==BadSize || mode==Deadline) CHECK(!drawn);
        if (mode==Good) CHECK(drawn==1 && statuses==2);
        if (mode==WebP) CHECK(drawn==1 && statuses==1);
        char line[512]="{\"n\":1";
        if (mode==WebP) CHECK(append_image69(line,sizeof line,"webp",&r));
        struct AppImage69 unused={0};
        CHECK(append_image69(line,sizeof line,"heic",mode==WebP?&unused:&r));
        printf("%s}\n",line);
        CHECK(!append_image69(line,strlen(line)+1,"heic",&r));
    }
}
"""


@unittest.skipUnless(sys.platform=="darwin","requires CoreGraphics and ImageIO headers")
class ImageEager(unittest.TestCase):
    def replay(self,eager):
        with tempfile.TemporaryDirectory() as temp:
            exe=Path(temp)/"simulate"
            env=dict(os.environ,HOME=temp,TMPDIR=temp,CLANG_MODULE_CACHE_PATH=temp+"/modules")
            env.pop("SDKROOT",None)
            subprocess.run(["xcrun","--sdk","macosx","clang","-x","c","-","-std=gnu17",
                            "-DTB_APP_IMAGE_PAIR=1",f"-DTB_APP_IMAGE_EAGER={eager}","-I",APP,
                            "-fblocks","-Wall","-Wextra","-Werror","-O1","-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all","-framework","CoreFoundation","-framework","CoreGraphics",
                            "-framework","ImageIO","-o",exe],env=env,input=SOURCE,text=True,check=True,timeout=20)
            symbols=subprocess.check_output(["nm","-uj",exe],env=env,timeout=5)
            for substring in (b"_CGImageSourceCreateImageAtIndex",b"_socket",b"_connect",b"_IOSurface",b"_VTDecompression"):
                self.assertNotIn(substring,symbols)
            lines=subprocess.check_output([exe],env=env,text=True,timeout=5).splitlines()
        return list(map(json.loads,lines))

    def test_v17_ambiguity_and_v18_evidence(self):
        previous=[row["heic"] for row in self.replay(0)]
        self.assertEqual(len(previous),3)
        self.assertEqual(previous,[previous[0]]*3)
        rows=self.replay(1)
        extra={"fill_rgb","fill_alpha","fill_rgba","create_us"}
        self.assertEqual(set(previous[0])&extra,set())
        self.assertEqual(set(rows[-1]["webp"])&extra,set())
        items=[row["heic"] for row in rows]
        self.assertEqual([r["stage"] for r in items],
                         ["pixels"]*6+["ok","source","decode","decode","layout","memory","guard",
                                      "render","budget","budget","budget","budget","ok","skipped"])
        for i,r in enumerate(items):
            self.assertTrue(extra<=r.keys())
            self.assertIs(r["late"],r["stage"]=="budget")
            if r["stage"] in ("budget","skipped"):
                self.assertFalse(any(v for k,v in r.items() if k not in ("stage","late")))
            expected=0 if r["stage"] in ("skipped","source","budget") else 1 if i in (6,18) else 2
            self.assertEqual(r["create_us"],expected)
            self.assertLessEqual(expected,r["elapsed_us"])
            if i<3:
                self.assertEqual((r["checked"],r["errors"],r["alpha_errors"],r["peak_rgb"]),(8192,8192,8192,157))
            if i>=6:
                self.assertFalse(r["fill_rgb"] or r["fill_alpha"] or r["fill_rgba"])
        self.assertEqual([(r["fill_rgb"],r["fill_alpha"],r["fill_rgba"]) for r in items[:6]],
                         [(8192,8192,8192),(4096,4096,4096),(0,0,0),(8192,0,0),(0,8192,0),(1024,1024,1024)])
        self.assertEqual(items[5]["errors"],1024)
        self.assertEqual(items[6]["checked"],8192)


if __name__=="__main__":
    unittest.main()
