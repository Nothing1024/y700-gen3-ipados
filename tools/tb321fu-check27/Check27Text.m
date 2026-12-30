// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Check27Text.h"
#import <CoreText/CoreText.h>
#include <time.h>

NSString *Check27TextSample(void) {
    return @"小林：“订单 27 到了吗？”\n回复：「到了🙂」 👩🏽‍💻 周五见。";
}

enum { Small = 168, Wide = 312, Height = 156, Pad = 8, Scale = 2, Limit = 96, MaxLines = 10 };
typedef struct {
    unsigned rows, visible, glyphs, ink, hits, color, emoji, single, quotes, quoteEdges;
    uint64_t setup, layout, draw, cpu;
    BOOL unusual;
} TextReadings;

static uint64_t tick(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

// Coverage checks the run's own glyph range without assuming a particular font.
// Invisible controls, surrogate pairs and joiners need not generate individual glyphs.
typedef struct { BOOL present, missingAdvance; unsigned advances; } GlyphInfo;
static BOOL coverage(CTLineRef line, NSUInteger length, GlyphInfo info[Limit]) {
    CFArrayRef runs = CTLineGetGlyphRuns(line);
    CFIndex remaining = CTLineGetGlyphCount(line);
    if (!runs || CFArrayGetCount(runs) > Limit || remaining < 1 || remaining > Limit) return NO;
    for (CFIndex i=0; i<CFArrayGetCount(runs); ++i) {
        CTRunRef run = CFArrayGetValueAtIndex(runs, i);
        CFIndex n = CTRunGetGlyphCount(run);
        if (n < 0 || n > remaining) return NO;
        if (!n) continue;
        remaining -= n;
        CFRange span = CTRunGetStringRange(run);
        if (span.location < 0 || span.length < 1 || span.location >= (CFIndex)length ||
            span.length > (CFIndex)length - span.location) return NO;
        // A fallback run has its own glyph space, independent of the initial font.
        CFDictionaryRef attrs = CTRunGetAttributes(run);
        CTFontRef face = attrs ? CFDictionaryGetValue(attrs,kCTFontAttributeName) : NULL;
        if (!face || CFGetTypeID(face) != CTFontGetTypeID()) return NO;
        CFIndex glyphCount = CTFontGetGlyphCount(face);
        if (glyphCount <= 0) return NO;
        CGGlyph glyph[Limit] = {0};
        CFIndex at[Limit];
        CGSize advances[Limit] = {0};
        for (CFIndex j=0; j<n; ++j) at[j] = kCFNotFound;
        CTRunGetGlyphs(run, CFRangeMake(0,n), glyph);
        CTRunGetStringIndices(run, CFRangeMake(0,n), at);
        CTRunGetAdvances(run, CFRangeMake(0,n), advances);
        for (CFIndex j=0; j<n; ++j) {
            if (at[j] < span.location || at[j] >= span.location + span.length || !isfinite(advances[j].width))
                return NO;
            GlyphInfo *entry = &info[at[j]];
            BOOL valid = glyph[j] && glyph[j] < glyphCount;
            if (valid) entry->present = YES;
            if (advances[j].width > 0) {
                ++entry->advances;
                if (!valid) entry->missingAdvance = YES;
            }
        }
    }
    return remaining == 0;
}

// Only examine the interior of this cluster's advance. Font-specific outlines are not compared.
static BOOL painted(const uint8_t *pixels, int width, int height, BOOL flip, CGRect r, BOOL *color) {
    if (!(r.size.width > 0 && r.size.height > 0 && CGRectGetMinX(r) >= 0 && CGRectGetMinY(r) >= 0 &&
          CGRectGetMaxX(r) <= width && CGRectGetMaxY(r) <= height)) return NO;
    int x0 = (int)ceil(CGRectGetMinX(r)), x1 = (int)floor(CGRectGetMaxX(r));
    int y0 = (int)ceil(CGRectGetMinY(r)), y1 = (int)floor(CGRectGetMaxY(r));
    BOOL ink = NO;
    for (int y=y0+1; y<y1-1; ++y) {
        const uint8_t *row = pixels + 4*width*(flip ? height-1-y : y);
        for (int x=x0+1; x<x1-1; ++x) {
            const uint8_t *p = row + 4*x;
            if (p[3] < 32) continue;
            ink = YES;
            if (MAX(p[0],MAX(p[1],p[2])) - MIN(p[0],MIN(p[1],p[2])) > 20) *color = YES;
        }
    }
    return ink;
}

static NSString *inspectText(CTFrameRef frame, NSString *s, int w, int h, const uint8_t *pixels,
                             TextReadings *t, CheckAllowed allowed) {
    CFRange visible = CTFrameGetVisibleStringRange(frame);
    if (visible.location || visible.length != (CFIndex)s.length) return @"部分文字未排入画框";
    CFArrayRef lines = CTFrameGetLines(frame);
    CFIndex count = lines ? CFArrayGetCount(lines) : 0;
    if (count < 1 || count > MaxLines || s.length > Limit) return @"行数异常";
    t->rows = (unsigned)count;
    CGPoint origins[MaxLines];
    CTFrameGetLineOrigins(frame, CFRangeMake(0,count), origins);
    // An opaque point in the margin identifies row order without assuming a platform orientation.
    BOOL flip = pixels[4*w*(h-1)+3] != 0;
    if ((pixels[3] != 0) == flip) return @"无法确认位图方向";
    NSUInteger newline = [s rangeOfString:@"\n"].location;
    NSRange face = [s rangeOfString:@"🙂"], worker = [s rangeOfString:@"👩🏽‍💻"];
    NSCharacterSet *spaces = NSCharacterSet.whitespaceAndNewlineCharacterSet;
    NSUInteger next = 0;
    BOOL separated = NO;
    for (CFIndex i=0; i<count; ++i) {
        if (!allowed()) return @"已停止";
        CTLineRef line = CFArrayGetValueAtIndex(lines,i);
        CFRange range = CTLineGetStringRange(line);
        if (range.location < 0 || range.length <= 0 || range.location >= (CFIndex)s.length ||
            range.length > (CFIndex)s.length-range.location) return @"文字范围异常";
        NSUInteger begin = (NSUInteger)range.location, end = begin + range.length;
        if (next == newline && begin == next+1) ++next; // a layout engine may omit the separator
        if (begin != next) return @"行范围有空缺或重叠";
        if (begin == newline+1) separated = YES;
        if (begin < newline && end > newline+1) return @"显式换行未生效";
        next = end;
        NSString *part = [[s substringWithRange:NSMakeRange(begin,end-begin)] stringByTrimmingCharactersInSet:spaces];
        if ([part hasPrefix:@"”"] || [part hasPrefix:@"」"] || [part hasSuffix:@"“"] || [part hasSuffix:@"「"])
            ++t->quoteEdges;
        CGFloat up = 0, down = 0;
        double length = CTLineGetTypographicBounds(line, &up, &down, NULL);
        CGPoint origin = origins[i];
        if (!(isfinite(length) && length > 0 && isfinite(up) && up > 0 && isfinite(down) && down >= 0 &&
              isfinite(origin.x) && isfinite(origin.y) && (!i || origin.y < origins[i-1].y)))
            return @"基线或行尺寸异常";
        GlyphInfo backed[Limit] = {0};
        if (!coverage(line, s.length, backed)) return @"字形映射不可用";
        for (NSUInteger j=begin; j<end;) {
            NSRange cluster = [s rangeOfComposedCharacterSequenceAtIndex:j];
            if (cluster.location != j || !cluster.length || NSMaxRange(cluster) > end)
                return @"行边界切开组合字符";
            j = NSMaxRange(cluster);
            unichar ch = [s characterAtIndex:cluster.location];
            if (ch == ' ' || ch == '\n') continue;
            ++t->visible;
            for (NSUInteger k=cluster.location; k<j; ++k)
                if (backed[k].present) { ++t->glyphs; break; }
            CGFloat left = CTLineGetOffsetForStringIndex(line,cluster.location,NULL);
            CGFloat right = CTLineGetOffsetForStringIndex(line,j,NULL);
            if (!isfinite(left) || !isfinite(right) || right <= left) { t->unusual = YES; continue; }
            // Synthetic hit at the leading quarter. Never inspect or record a user's input.
            CFIndex hit = CTLineGetStringIndexForPosition(line,CGPointMake(left+(right-left)*.25,0));
            if (hit >= 0 && NSLocationInRange((NSUInteger)hit,cluster)) ++t->hits;
            CGRect rect = CGRectMake(Scale*(Pad+origin.x+left), Scale*(Pad+origin.y-down),
                                     Scale*(right-left), Scale*(up+down));
            BOOL colorful = NO;
            if (painted(pixels,w,h,flip,rect,&colorful)) {
                ++t->ink;
                if (ch == 0x201c || ch == 0x201d || ch == 0x300c || ch == 0x300d) ++t->quotes;
            }
            if (NSEqualRanges(cluster,face) || NSEqualRanges(cluster,worker)) {
                ++t->emoji;
                if (colorful) ++t->color;
                // A single NSString cluster can occupy several glyphs, even across runs.
                unsigned occupied = 0;
                BOOL missing = NO;
                for (NSUInteger k=cluster.location; k<j; ++k) {
                    occupied += backed[k].advances;
                    missing |= backed[k].missingAdvance;
                }
                if (occupied == 1 && !missing) ++t->single;
            }
        }
    }
    if (next != s.length || !separated || !t->visible) return @"显式换行或文本覆盖异常";
    return nil;
}

static NSString *measureText(int width, TextReadings *t, CheckAllowed allowed) {
    NSString *s = Check27TextSample();
    NSString *issue = @"系统字体不可用";
    const int w = Scale*(width+2*Pad), h = Scale*(Height+2*Pad);
    CTFramesetterRef setter = NULL;
    CTFrameRef frame = NULL;
    CGPathRef path = NULL;
    CGColorSpaceRef space = NULL;
    CGContextRef ctx = NULL;
    uint64_t start = tick(), cpu = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
    CTFontRef font = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem,18,CFSTR("zh-Hans"));
    if (!font || !allowed()) goto done;
    issue = @"排版器未创建";
    @autoreleasepool {
        NSDictionary *attrs = @{(__bridge NSString *)kCTFontAttributeName:(__bridge id)font};
        NSAttributedString *text = [[NSAttributedString alloc] initWithString:s attributes:attrs];
        if (text) setter = CTFramesetterCreateWithAttributedString((__bridge CFAttributedStringRef)text);
    }
    if (!setter || !allowed()) goto done;
    uint64_t setup = tick();
    issue = @"文本框未创建";
    path = CGPathCreateWithRect(CGRectMake(0,0,width,Height),NULL);
    if (path) frame = CTFramesetterCreateFrame(setter,CFRangeMake(0,0),path,NULL);
    uint64_t ready = tick();
    if (!frame || !allowed()) goto done;
    issue = @"位图不可用";
    space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (space) ctx = CGBitmapContextCreate(NULL,w,h,8,4*w,space,kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
    if (!ctx || !allowed()) goto done;
    CGContextClearRect(ctx,CGRectMake(0,0,w,h));
    CGContextSetRGBFillColor(ctx,0,0,0,1);
    CGContextFillRect(ctx,CGRectMake(0,0,1,1));
    CGContextScaleCTM(ctx,Scale,Scale);
    CGContextTranslateCTM(ctx,Pad,Pad);
    CGContextSetTextMatrix(ctx,CGAffineTransformIdentity);
    CTFrameDraw(frame,ctx);
    CGContextFlush(ctx);
    const uint8_t *pixels = CGBitmapContextGetData(ctx);
    t->setup = setup-start;
    t->layout = ready-setup;
    t->draw = tick()-ready;
    t->cpu = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)-cpu;
    if (pixels && allowed()) issue = inspectText(frame,s,w,h,pixels,t,allowed);
done:
    if (ctx) CGContextRelease(ctx);
    if (space) CGColorSpaceRelease(space);
    if (frame) CFRelease(frame);
    if (path) CGPathRelease(path);
    if (setter) CFRelease(setter);
    if (font) CFRelease(font);
    return issue;
}

NSString *Check27TextTest(CheckAllowed allowed, BOOL *passed) {
    if (!passed) return nil;
    *passed = NO;
    if (!allowed || NSThread.isMainThread) return nil;
    NSProcessInfo *process = NSProcessInfo.processInfo;
    double end = process.systemUptime+6.;
    __block BOOL stopped = NO;
    CheckAllowed gate = ^BOOL {
        if (!stopped && (!allowed() || process.thermalState >= NSProcessInfoThermalStateSerious ||
                         process.systemUptime >= end)) stopped = YES;
        return !stopped;
    };
    TextReadings t[3] = {0};
    unsigned clusters=0, ink=0, glyphs=0, hits=0, color=0, emoji=0;
    unsigned quotes=0, edges=0, single=0;
    BOOL unusual=NO;
    for (unsigned i=0; i<3; ++i) @autoreleasepool {
        if (!gate()) return nil;
        int width = i == 2 ? Wide : Small;
        NSString *error = measureText(width,&t[i],gate);
        if (!gate()) return nil;
        if (error) return [NSString stringWithFormat:@"混排未完成 · %d 点 · %@",width,error];
        clusters+=t[i].visible;
        ink+=t[i].ink;
        glyphs+=t[i].glyphs;
        hits+=t[i].hits;
        color+=t[i].color;
        emoji+=t[i].emoji;
        single+=t[i].single;
        quotes+=t[i].quotes;
        edges+=t[i].quoteEdges;
        unusual |= t[i].unusual;
    }
    BOOL wrap = t[0].rows > t[2].rows && t[0].rows == t[1].rows;
    *passed = !unusual && wrap && glyphs == clusters && ink == clusters && hits == clusters &&
        quotes == 12 && !edges && emoji == 6 && color == emoji && single == emoji;
    return [NSString stringWithFormat:
        @"混排%@ · 168 点 %u → %u 行，312 点 %u 行，显式换行保留\n"
         "三次共 %u 个可见字符簇，有字形 %u，含墨迹 %u，行内模拟命中 %u\n"
         "可见引号 %u/12，行首闭引或行末开引 %u 行。表情 %u/6，其中彩色 %u，仅一个有效字形占宽 %u/6\n"
         "本轮首次 · 准备 %.2f，排版 %.2f，离屏 %.2f，线程 CPU 合计 %.2f ms\n"
         "同宽复测 · 准备 %.2f，排版 %.2f，离屏 %.2f，线程 CPU 合计 %.2f ms\n"
         "需另查文字外观和实际触摸。计时不代表滚动速度。",
        *passed ? @"通过" : @"待确认", t[0].rows,t[1].rows,t[2].rows,clusters,glyphs,ink,hits,
        quotes,edges,emoji,color,single,t[0].setup/1e6,t[0].layout/1e6,t[0].draw/1e6,t[0].cpu/1e6,
        t[1].setup/1e6,t[1].layout/1e6,t[1].draw/1e6,t[1].cpu/1e6];
}
