# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the foreground text sample and failure distinctions on a Mac without UIKit events."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
TEST = r"""
#import "Check27Text.h"
#import <CoreText/CoreText.h>
#include <unistd.h>
#include <assert.h>
enum Fault { Clean, Partial, Split, HardBreak, NoHit, NoGlyph, Blank, Quote, Mono, TooHot, Expired,
             NoAdvance, Styled };
static enum Fault fault;
static unsigned drawn, occupied[3];

// A style span can break emoji shaping without changing NSString's cluster boundaries.
static CTFramesetterRef styleTail(CFAttributedStringRef original) {
    if (fault != Styled) return CTFramesetterCreateWithAttributedString(original);
    NSMutableAttributedString *s = [(__bridge NSAttributedString *)original mutableCopy];
    CTFontRef font = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem,22,CFSTR("zh-Hans"));
    assert(font);
    [s addAttribute:(__bridge NSString *)kCTFontAttributeName value:(__bridge id)font
              range:[s.string rangeOfString:@"💻"]];
    CFRelease(font);
    return CTFramesetterCreateWithAttributedString((__bridge CFAttributedStringRef)s);
}
static void readAdvances(CTRunRef run, CFRange r, CGSize *out) {
    CTRunGetAdvances(run,r,out);
    if (fault == NoAdvance) memset(out,0,sizeof(*out)*r.length);
    if (fault != Styled) return;
    NSRange worker = [Check27TextSample() rangeOfString:@"👩🏽‍💻"];
    CFIndex indices[96];
    assert(drawn >= 1 && drawn <= 3 && r.length <= 96);
    CTRunGetStringIndices(run,r,indices);
    for (CFIndex i=0; i<r.length; ++i)
        if (indices[i] >= 0 && NSLocationInRange((NSUInteger)indices[i],worker) && out[i].width>0)
            ++occupied[drawn-1];
}

static CFRange visibleRange(CTFrameRef f) {
    CFRange r=CTFrameGetVisibleStringRange(f);
    if (fault==Partial && r.length>0) --r.length;
    return r;
}
static CFRange lineRange(CTLineRef line) {
    CFRange r=CTLineGetStringRange(line);
    if (fault==Split) {
        NSRange e=[Check27TextSample() rangeOfString:@"🙂"];
        if (r.location <= (CFIndex)e.location && (CFIndex)NSMaxRange(e) <= r.location+r.length)
            r.length=(CFIndex)e.location+1-r.location;
    }
    if (fault==HardBreak) {
        CFIndex n=(CFIndex)[Check27TextSample() rangeOfString:@"\n"].location;
        if (r.location<n && r.location+r.length>=n) r.length=n+2-r.location;
    }
    return r;
}
static CFIndex hitTest(CTLineRef line, CGPoint p) {
    return fault==NoHit ? kCFNotFound : CTLineGetStringIndexForPosition(line,p);
}
static void readGlyphs(CTRunRef run, CFRange r, CGGlyph *out) {
    CTRunGetGlyphs(run,r,out);
    if (fault==NoGlyph) memset(out,0,sizeof(*out)*r.length);
}
static void drawFrame(CTFrameRef f, CGContextRef ctx) {
    ++drawn;
    if (fault==Blank) return;
    CGContextSaveGState(ctx);
    CTFrameDraw(f,ctx);
    CGContextRestoreGState(ctx);
    if (fault==Quote) {
        // Remove a single quote cell in the scratch bitmap, without touching the glyph runs.
        CFIndex index=(CFIndex)[Check27TextSample() rangeOfString:@"「"].location;
        CFArrayRef lines=CTFrameGetLines(f);
        for (CFIndex i=0; i<CFArrayGetCount(lines); ++i) {
            CTLineRef line=CFArrayGetValueAtIndex(lines,i);
            CFRange r=CTLineGetStringRange(line);
            if (r.location>index || r.location+r.length<=index) continue;
            CGPoint point;
            CTFrameGetLineOrigins(f,CFRangeMake(i,1),&point);
            CGFloat up,down;
            CTLineGetTypographicBounds(line,&up,&down,NULL);
            CGFloat left=CTLineGetOffsetForStringIndex(line,index,NULL);
            CGFloat right=CTLineGetOffsetForStringIndex(line,index+1,NULL);
            CGContextClearRect(ctx,CGRectMake(point.x+left,point.y-down,right-left,up+down));
        }
    }
    if (fault==Mono) {
        CGContextFlush(ctx);
        uint8_t *p=CGBitmapContextGetData(ctx);
        size_t size=CGBitmapContextGetBytesPerRow(ctx)*CGBitmapContextGetHeight(ctx);
        for (size_t i=0;i<size;i+=4) p[i]=p[i+1]=p[i+2]=0;
    }
}

// Only the private test translation unit calls these fixtures.
#define CTFrameGetVisibleStringRange visibleRange
#define CTLineGetStringRange lineRange
#define CTLineGetStringIndexForPosition hitTest
#define CTRunGetGlyphs readGlyphs
#define CTRunGetAdvances readAdvances
#define CTFramesetterCreateWithAttributedString styleTail
#define CTFrameDraw drawFrame
#import "TestText.m"

static void expect(enum Fault f, NSString *marker) {
    @autoreleasepool {
        fault=f; drawn=0;
        BOOL ok=YES;
        NSString *report=Check27TextTest(^BOOL{return YES;},&ok);
        if (f==TooHot || f==Expired) {
            assert(!report && !ok && drawn==1);
            return;
        }
        assert(report && !ok && [report containsString:marker]);
        if (f==NoHit || f==NoGlyph || f==Blank || f==Mono || f==Quote)
            assert([report containsString:@"待确认"] && drawn==3);
        if (f==Quote) assert(![report containsString:@"可见引号 12/12"]);
    }
}
int main(void) {
    alarm(20);
    @autoreleasepool {
        BOOL onMain=YES;
        assert(!Check27TextTest(^BOOL{return YES;},&onMain) && !onMain);
    }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        @autoreleasepool {
            __block unsigned gates=0;
            BOOL passed=NO;
            NSString *report=Check27TextTest(^BOOL{++gates;return YES;},&passed);
            assert(report && gates>10 && drawn==3);
            assert([report containsString:@"显式换行保留"] && [report containsString:@"同宽复测"]);
            assert([report containsString:passed ? @"混排通过" : @"混排待确认"]);
            puts(report.UTF8String);
            for (unsigned stop=1;stop<=gates;++stop) @autoreleasepool {
                __block unsigned calls=0;
                BOOL ok=YES;
                assert(!Check27TextTest(^BOOL{return ++calls!=stop;},&ok) && !ok && calls==stop);
            }
            printf("Stopped at each of %u gates\n",gates);
            expect(Partial,@"部分文字未排入");
            expect(Split,@"行边界切开组合字符");
            expect(HardBreak,@"显式换行未生效");
            expect(NoHit,@"行内模拟命中 0");
            expect(NoGlyph,@"有字形 0");
            expect(Blank,@"含墨迹 0");
            expect(Quote,@"可见引号");
            expect(Mono,@"其中彩色 0");
            expect(NoAdvance,@"仅一个有效字形占宽 0/6");
            fault=Styled; drawn=0;
            report=Check27TextTest(^BOOL{return YES;},&passed);
            assert(report && drawn);
            // A different OS may keep the ligature intact despite the style change.
            for (unsigned i=0; i<3; ++i) if (occupied[i]>1)
                assert(!passed && ![report containsString:@"仅一个有效字形占宽 6/6"]);
            expect(TooHot,nil);
            expect(Expired,nil);
        }
        exit(0);
    });
    dispatch_main();
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires the local Mac Core Text SDK")
class CheckText(unittest.TestCase):
    def test_real_and_faults(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            t = Path(folder)
            src = (APP / "Check27Text.m").read_text()
            for old, new in (("process.systemUptime >= end",
                              "process.systemUptime + (drawn && fault == Expired ? 6. : 0.) >= end"),
                             ("process.thermalState >= NSProcessInfoThermalStateSerious",
                              "(drawn && fault == TooHot ? NSProcessInfoThermalStateSerious : process.thermalState)"
                              " >= NSProcessInfoThermalStateSerious")):
                self.assertEqual(src.count(old), 1)
                src = src.replace(old, new)
            (t / "TestText.m").write_text(src)
            (t / "Driver.m").write_text(TEST)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                            "-fmodules-cache-path=" + str(t / "Modules"), "-Os", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", APP,
                            t / "Driver.m", "-o", t / "Test"], env=env, check=True, timeout=60)
            subprocess.run([t / "Test"], env=env, check=True, timeout=23)


if __name__ == "__main__":
    unittest.main()
