# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise actual CoreText runs. Faults affect local query results only."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-app27"
CHECK = TOOLS / "tb321fu-check27"
CLIENT = r"""
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#include <assert.h>
#include <stdatomic.h>
#include <unistd.h>
#import "Check27Text.h"
#define TB_APP_TEXT_STEPS 1
#define TB_APP_TEXT_TIMING 1
#import "AppTextTiming26.h"

enum Fault { Clean, BadGlyph, BadRange, NoFont, WrongCount, NoHit, BadCaret, Missing, Last };
static enum Fault fault;
static unsigned changed;
static CFIndex affected;
static void localGlyphs(CTRunRef run, CFRange range, CGGlyph *glyphs) {
    CTRunGetGlyphs(run,range,glyphs);
    if ((fault != BadGlyph && fault != Missing) || changed) return;
    CFIndex at[96];
    assert(range.length > 0 && range.length <= 96);
    CTRunGetStringIndices(run,range,at);
    CFDictionaryRef attrs = CTRunGetAttributes(run);
    CTFontRef font = CFDictionaryGetValue(attrs,kCTFontAttributeName);
    CFIndex limit = CTFontGetGlyphCount(font);
    assert(limit > 0 && limit <= UINT16_MAX);
    for (CFIndex i=0; i<range.length; ++i) if (at[i] == affected) {
        glyphs[i] = fault == Missing ? 0 : (CGGlyph)limit;
        ++changed;
    }
}
static CFRange localRange(CTRunRef run) {
    CFRange span = CTRunGetStringRange(run);
    if (fault == BadRange && !changed) { ++span.location; ++changed; }
    return span;
}
static CFDictionaryRef localAttributes(CTRunRef run) {
    if (fault == NoFont) { ++changed; return NULL; }
    return CTRunGetAttributes(run);
}
static CFIndex localCount(CTLineRef line) {
    return CTLineGetGlyphCount(line) + (fault == WrongCount);
}
static CFIndex localHit(CTLineRef line, CGPoint position) {
    return fault == NoHit ? kCFNotFound : CTLineGetStringIndexForPosition(line,position);
}
static CGFloat localCaret(CTLineRef line, CFIndex i, CGFloat *other) {
    return fault == BadCaret && i == 1 ? NAN : CTLineGetOffsetForStringIndex(line,i,other);
}
#define CTRunGetGlyphs localGlyphs
#define CTRunGetStringRange localRange
#define CTRunGetAttributes localAttributes
#define CTLineGetGlyphCount localCount
#define CTLineGetStringIndexForPosition localHit
#define CTLineGetOffsetForStringIndex localCaret
// APP TEXT
#import "Check27Text.m"

static void sample(void) {
    changed = 0;
    struct AppSuite s = {.text_deadline=clock_gettime_nsec_np(CLOCK_MONOTONIC)+1500ull*NSEC_PER_MSEC};
    suite_text(&s);
    assert(atomic_load(&s.text_steps)==31 && text_timing_mark(&s.text_timing,0,s.text_deadline));
    struct TextTiming partial = {0};
    text_timing_snapshot(&partial,&s.text_timing,31);
    assert(partial.step[3].complete && !partial.step[4].complete);
    char timing[256] = {0};
    assert(append_text_timing(timing,sizeof timing,&s.text_timing) && !strstr(timing,"[null"));
    if (fault == BadGlyph || fault == BadRange || fault == NoFont) assert(changed);
    const char *expected = fault == Clean ? "ok" : fault == Missing ? "missing" :
                           fault == NoFont || fault == WrongCount ? "runs" : "layout";
    assert(!strcmp(s.text,expected) && s.missing == (fault == Missing));
    assert(s.layout == (fault == Clean || fault == Missing));
    assert(s.glyphs == (!strcmp(expected,"runs") ? 0 : 6));
}
static void foreground(void) {
    changed = 0;
    BOOL passed = NO;
    NSString *report = Check27TextTest(^BOOL{return YES;}, &passed);
    assert(report);
    if (fault == BadGlyph || fault == BadRange || fault == NoFont) assert(changed);
    if (fault == Clean) {
        assert([report containsString:@"显式换行保留"]);
    } else {
        assert(!passed && ![report containsString:@"混排通过"]);
        if (fault == BadGlyph || fault == NoHit || fault == BadCaret || fault == Missing)
            assert([report containsString:@"待确认"]);
        else assert([report containsString:@"字形映射不可用"]);
    }
}
int main(void) {
    alarm(18);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        for (fault=Clean;fault<Last;++fault) @autoreleasepool {
            affected = 1; // 中 in the probe
            sample();
            affected = (CFIndex)[Check27TextSample() rangeOfString:@"吗"].location;
            foreground();
            if (fault == BadGlyph) {
                affected = (CFIndex)[Check27TextSample() rangeOfString:@"👩🏽‍💻"].location;
                foreground();
            }
        }
        exit(0);
    });
    dispatch_main();
}
"""


def client():
    source = (APP / "AppSuite27.h").read_text()
    fields = source[source.index("struct AppSuite {"):source.index("static void suite_sql(")]
    begin = source.index("#if TB_APP_TEXT_STEPS\nenum { TextFont")
    text = source[begin:source.index("static void suite_pdf(", begin)]
    return CLIENT.replace("// APP TEXT", fields + text)


@unittest.skipUnless(sys.platform == "darwin", "requires CoreText")
class RunChecks(unittest.TestCase):
    def test_actual_runs_and_invalid_results(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "Text"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-Wall", "-Wextra", "-Werror",
                            "-fobjc-arc", "-fblocks", "-O1", "-I", APP, "-I", CHECK,
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "objective-c", "-", "-framework", "Foundation", "-framework",
                            "CoreFoundation", "-framework", "CoreGraphics", "-framework", "CoreText",
                            "-o", exe], input=client(), text=True, check=True, timeout=60, env=env)
            subprocess.run([exe], check=True, timeout=20, env=env)


if __name__ == "__main__":
    unittest.main()
