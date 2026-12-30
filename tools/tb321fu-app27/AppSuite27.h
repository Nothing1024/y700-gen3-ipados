// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional v5 controls, included only by TbApp27.m. All input is synthetic.
#pragma once
#import <CoreText/CoreText.h>
#include <math.h>
#include <sqlite3.h>
#if TB_APP_TEXT_STEPS
#include <stdatomic.h>
#endif
#if TB_APP_PCM
#include "AppPcm26.h"
#endif
#if TB_APP_RATE
#include "AppPcmRate26.h"
#endif
#if TB_APP_TEXT_TIMING || TB_APP_TEXT_PROFILE
#include "AppTextTiming26.h"
#endif
#if TB_APP_PLANAR
#include "AppPlanar43.h"
#endif
#if TB_APP_RESUME
#include "AppResume45.h"
#endif
#if TB_APP_ORIENTATION
#include "AppOrientation51.h"
#endif
#if TB_APP_JPEG420
#include "AppJpeg420102.h"
#endif
#if TB_APP_APNG
#include "AppAnimWorker114.h"
#endif
#if TB_APP_IMAGE_PAIR
#include "AppImage69.h"
#if TB_APP_HEIC_RGB
#include "AppRGB91.h"
#endif
#endif

struct AppSuite {
    const char *sql, *text, *pdf;
    unsigned rows, glyphs, missing, checked, errors;
    bool layout;
#if TB_APP_TEXT_STEPS
    _Atomic unsigned text_steps;
    uint64_t text_deadline;
#endif
#if TB_APP_TEXT_TIMING || TB_APP_TEXT_PROFILE
    struct TextTiming text_timing;
#endif
#if TB_APP_PCM
    struct AppPcm pcm;
#endif
#if TB_APP_RATE
    struct AppPcmRate rate;
#endif
#if TB_APP_PLANAR
    struct AppPlanar planar;
#endif
#if TB_APP_RESUME
    struct AppResume resume;
#endif
#if TB_APP_ORIENTATION
    struct AppOrientation orientation;
#endif
#if TB_APP_JPEG420
    uint64_t jpeg_queued;
    struct AppJpeg420102 jpeg420;
#endif
#if TB_APP_APNG
    uint64_t anim_queued;
    struct AppAnim114 apng;
#endif
#if TB_APP_IMAGE_PAIR
#if TB_APP_HEIC_RGB
    struct AppImage69 webp;
    uint64_t rgb_queued;
    struct AppRGB91 heic_rgb;
#else
    struct AppImage69 webp, heic;
#endif
#endif
};

static void suite_sql(struct AppSuite *s)
{
    static const char *const values[] = {"中文 A27", "本地 🟢"};
    sqlite3 *db = NULL;
    sqlite3_stmt *statement = NULL;
    s->sql = "open";
    if (sqlite3_open_v2(":memory:", &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE |
                        SQLITE_OPEN_MEMORY | SQLITE_OPEN_PRIVATECACHE, NULL) != SQLITE_OK) goto done;
    s->sql = "schema";
    if (sqlite3_exec(db, "PRAGMA temp_store=MEMORY; CREATE TABLE sample(id INTEGER PRIMARY KEY,"
                       " label TEXT NOT NULL); BEGIN", NULL, NULL, NULL) != SQLITE_OK) goto done;
    s->sql = "insert";
    if (sqlite3_prepare_v2(db, "INSERT INTO sample VALUES(?,?)", -1, &statement, NULL) != SQLITE_OK)
        goto done;
    for (int i = 0; i < 2; ++i) {
        if (sqlite3_bind_int(statement, 1, i + 1) != SQLITE_OK ||
            sqlite3_bind_text(statement, 2, values[i], -1, SQLITE_STATIC) != SQLITE_OK ||
            sqlite3_step(statement) != SQLITE_DONE || sqlite3_reset(statement) != SQLITE_OK) goto done;
    }
    sqlite3_finalize(statement);
    statement = NULL;
    s->sql = "transaction";
    if (sqlite3_get_autocommit(db) ||
        sqlite3_exec(db, "COMMIT; BEGIN; UPDATE sample SET label='discard'", NULL, NULL, NULL)
            != SQLITE_OK || sqlite3_changes(db) != 2 || sqlite3_get_autocommit(db)) goto done;
    // A change count alone does not prove the new values were visible before rollback.
    if (sqlite3_prepare_v2(db, "SELECT id FROM sample WHERE label='discard' ORDER BY id", -1,
                           &statement, NULL) != SQLITE_OK) goto done;
    for (int i = 0; i < 2; ++i) {
        if (sqlite3_step(statement) != SQLITE_ROW || sqlite3_column_int64(statement, 0) != i + 1)
            goto done;
    }
    if (sqlite3_step(statement) != SQLITE_DONE) goto done;
    sqlite3_finalize(statement);
    statement = NULL;
    if (sqlite3_exec(db, "ROLLBACK", NULL, NULL, NULL) != SQLITE_OK ||
        !sqlite3_get_autocommit(db)) goto done;
    s->sql = "verify";
    if (sqlite3_prepare_v2(db, "SELECT id,label FROM sample ORDER BY id", -1, &statement, NULL)
        != SQLITE_OK) goto done;
    for (int i = 0; i < 2; ++i) {
        if (sqlite3_step(statement) != SQLITE_ROW || sqlite3_column_int64(statement, 0) != i + 1 ||
            sqlite3_column_type(statement, 1) != SQLITE_TEXT) goto done;
        const unsigned char *text = sqlite3_column_text(statement, 1);
        size_t n = strlen(values[i]);
        if (!text || sqlite3_column_bytes(statement, 1) != (int)n || memcmp(text, values[i], n)) goto done;
        ++s->rows;
    }
    if (sqlite3_step(statement) == SQLITE_DONE) s->sql = "ok";
done:
    sqlite3_finalize(statement);
    if (db && sqlite3_close(db) != SQLITE_OK && !strcmp(s->sql, "ok")) s->sql = "close";
}

#if TB_APP_TEXT_STEPS
enum { TextFont = 1, TextAttributes = 2, TextLine = 4, TextGlyphs = 8, TextRelease = 16 };
// Do not publish progress entered after expiry. When timing is enabled the next bit also
// publishes the completed interval immediately preceding it.
static bool text_enter(struct AppSuite *s, unsigned bit)
{
#if TB_APP_TEXT_TIMING || TB_APP_TEXT_PROFILE
    if (!text_timing_mark(&s->text_timing, bit, s->text_deadline)) return false;
#else
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) > s->text_deadline) return false;
#endif
    atomic_fetch_or_explicit(&s->text_steps, bit, memory_order_release);
    return true;
}
#define TEXT_LIFETIME __attribute__((objc_precise_lifetime))
#else
#define text_enter(s, bit) true
#define TEXT_LIFETIME
#endif

static void suite_text(struct AppSuite *s)
{
    // Six single-unit characters with no intended ligatures. Let the system
    // select the fallback locally. No font names or glyph IDs leave this call.
    enum { Units = 6, Limit = 32 };
    s->text = "font";
    if (!text_enter(s, TextFont)) return;
    CTFontRef font = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, 18, CFSTR("zh-Hans"));
    if (!font) { (void)text_enter(s, TextRelease); return; }
    if (!text_enter(s, TextAttributes)) { CFRelease(font); return; }
    TEXT_LIFETIME NSDictionary *attrs = @{(__bridge NSString *)kCTFontAttributeName: (__bridge id)font};
    TEXT_LIFETIME NSAttributedString *string = [[NSAttributedString alloc] initWithString:@"A中B文27" attributes:attrs];
#if !TB_APP_TEXT_STEPS
    CFRelease(font);
#endif
    s->text = "line";
    CTLineRef line = string && text_enter(s, TextLine) ?
        CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)string) : NULL;
    if (!line) goto done;
    s->text = "runs";
    if (!text_enter(s, TextGlyphs)) goto done;
    CFArrayRef runs = CTLineGetGlyphRuns(line);
    CFIndex count = CTLineGetGlyphCount(line);
    if (!runs || count < 1 || count > Limit || CFArrayGetCount(runs) > Limit) goto done;
    CFRange range = CTLineGetStringRange(line);
    CGFloat ascent = 0, descent = 0;
    double width = CTLineGetTypographicBounds(line, &ascent, &descent, NULL);
    bool layout = range.location == 0 && range.length == Units && count == Units &&
        isfinite(width) && width > 0 && isfinite(ascent) && ascent > 0 && isfinite(descent) && descent >= 0;
    unsigned checked = 0, missing = 0;
    for (CFIndex i = 0; i < CFArrayGetCount(runs); ++i) {
        CTRunRef run = CFArrayGetValueAtIndex(runs, i);
        CFIndex n = CTRunGetGlyphCount(run);
        if (n < 1 || n > count - checked) goto done;
        // CoreText can choose a different font for each run, including CJK fallback.
        CFDictionaryRef attributes = CTRunGetAttributes(run);
        CTFontRef face = attributes ? CFDictionaryGetValue(attributes, kCTFontAttributeName) : NULL;
        if (!face || CFGetTypeID(face) != CTFontGetTypeID()) goto done;
        CFIndex glyphCount = CTFontGetGlyphCount(face);
        if (glyphCount <= 0) goto done;
        CFRange span = CTRunGetStringRange(run);
        if (span.location != checked || span.length != n) layout = false;
        CGGlyph glyphs[Limit] = {0};
        CFIndex indices[Limit];
        CGSize advances[Limit] = {0};
        for (CFIndex k = 0; k < n; ++k) indices[k] = kCFNotFound;
        CTRunGetGlyphs(run, CFRangeMake(0, n), glyphs);
        CTRunGetStringIndices(run, CFRangeMake(0, n), indices);
        CTRunGetAdvances(run, CFRangeMake(0, n), advances);
        for (CFIndex k = 0; k < n; ++k) {
            if (!glyphs[k]) ++missing;
            if (glyphs[k] >= glyphCount || indices[k] != checked ||
                !isfinite(advances[k].width) || advances[k].width <= 0)
                layout = false;
            ++checked;
        }
    }
    if (count == checked) {
        // For this fixed LTR line, test the leading quarter of each caret interval.
        // A glyph advance need not equal that interval across fallback runs.
        for (CFIndex i = 0; layout && i < Units; ++i) {
            CGFloat left = CTLineGetOffsetForStringIndex(line, i, NULL);
            CGFloat right = CTLineGetOffsetForStringIndex(line, i + 1, NULL);
            if (!isfinite(left) || !isfinite(right) || left < 0 || right <= left ||
                CTLineGetStringIndexForPosition(line, CGPointMake(left + (right - left) * .25, 0)) != i)
                layout = false;
        }
        s->glyphs = checked;
        s->missing = missing;
        s->layout = layout;
        s->text = missing ? "missing" : layout ? "ok" : "layout";
    }
done:
    (void)text_enter(s, TextRelease);
    if (line) CFRelease(line);
#if TB_APP_TEXT_STEPS
    CFRelease(font);
#endif
}
#undef TEXT_LIFETIME
#undef text_enter

static void suite_pdf(struct AppSuite *s)
{
    const CGRect box = CGRectMake(0, 0, W, H);
    uint8_t rgba[Bytes] = {0};
    s->pdf = "create";
    CFMutableDataRef data = CFDataCreateMutable(NULL, 0);
    CGDataConsumerRef consumer = data ? CGDataConsumerCreateWithCFData(data) : NULL;
    CGContextRef pdf = consumer ? CGPDFContextCreate(consumer, &box, NULL) : NULL;
    CGColorSpaceRef color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGDataProviderRef provider = NULL;
    CGPDFDocumentRef doc = NULL;
    CGContextRef bitmap = NULL;
    if (!pdf || !color) goto done;
    CGPDFContextBeginPage(pdf, NULL);
    CGContextSetFillColorSpace(pdf, color);
    static const CGFloat colors[4][4] = {{1,0,0,1}, {0,1,0,1}, {0,0,1,1}, {1,1,0,1}};
    for (unsigned i = 0; i < 4; ++i) {
        CGContextSetFillColor(pdf, colors[i]);
        CGContextFillRect(pdf, CGRectMake((i % 2)*W/2, (i / 2)*H/2, W/2, H/2));
    }
    CGPDFContextEndPage(pdf);
    CGPDFContextClose(pdf);
    CGContextRelease(pdf);
    pdf = NULL;
    s->pdf = "parse";
    if (CFDataGetLength(data) < 8 || CFDataGetLength(data) > 65536 ||
        memcmp(CFDataGetBytePtr(data), "%PDF-", 5)) goto done;
    provider = CGDataProviderCreateWithCFData(data);
    doc = provider ? CGPDFDocumentCreateWithProvider(provider) : NULL;
    if (!doc) goto done;
    s->pdf = "page";
    if (CGPDFDocumentGetNumberOfPages(doc) != 1) goto done;
    CGPDFPageRef page = CGPDFDocumentGetPage(doc, 1);
    if (!page || CGPDFPageGetRotationAngle(page) ||
        !CGRectEqualToRect(CGPDFPageGetBoxRect(page, kCGPDFMediaBox), box)) goto done;
    s->pdf = "bitmap";
    bitmap = CGBitmapContextCreate(rgba, W, H, 8, W * 4, color,
                                   kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!bitmap) goto done;
    CGContextSetShouldAntialias(bitmap, false);
    CGContextDrawPDFPage(bitmap, page);
    CGContextFlush(bitmap);
    s->checked = Bytes;
    s->errors = check_pixels(rgba);
    s->pdf = s->errors ? "pixels" : "ok";
done:
    if (bitmap) CGContextRelease(bitmap);
    if (doc) CGPDFDocumentRelease(doc);
    if (provider) CGDataProviderRelease(provider);
    if (pdf) CGContextRelease(pdf);
    if (consumer) CGDataConsumerRelease(consumer);
    if (data) CFRelease(data);
    if (color) CGColorSpaceRelease(color);
}

#if TB_APP_PHASES
#include "AppPhases26.h"
#else
static struct AppSuite run_suite(uint64_t deadline)
{
    struct AppSuite result = {.sql = "budget", .text = "budget", .pdf = "budget"};
    static void (*const checks[])(struct AppSuite *) = {suite_sql, suite_text, suite_pdf};
    for (unsigned i = 0; i < sizeof checks / sizeof *checks; ++i) {
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (now >= deadline) break;
        dispatch_time_t until = dispatch_time(DISPATCH_TIME_NOW, (int64_t)(deadline - now));
        dispatch_semaphore_t finished = dispatch_semaphore_create(0);
        // Only publish completed observations. A delayed framework owns its
        // own storage and cannot overwrite the report or start another test.
        __block struct AppSuite work = result;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
            @autoreleasepool {
                if (clock_gettime_nsec_np(CLOCK_MONOTONIC) < deadline) checks[i](&work);
            }
            dispatch_semaphore_signal(finished);
        });
        if (dispatch_semaphore_wait(finished, until) || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline)
            break;
        result = work;
    }
    return result;
}
#endif

static bool suite_ok(const struct AppSuite *s)
{
    return !strcmp(s->sql, "ok") && !strcmp(s->text, "ok") && !strcmp(s->pdf, "ok");
}

static bool suite_fields(char *buffer, size_t size, const struct AppSuite *s)
{
    int n = snprintf(buffer, size,
        ",\"suite\":{\"ok\":%s,\"sqlite\":{\"status\":\"%s\",\"rows\":%u},"
        "\"text\":{\"status\":\"%s\",\"glyphs\":%u,\"missing\":%u,\"layout\":%s},"
        "\"pdf\":{\"status\":\"%s\",\"checked\":%u,\"errors\":%u}}",
        boolean(suite_ok(s)), s->sql, s->rows, s->text, s->glyphs, s->missing, boolean(s->layout),
        s->pdf, s->checked, s->errors);
    return n > 0 && (size_t)n < size;
}
