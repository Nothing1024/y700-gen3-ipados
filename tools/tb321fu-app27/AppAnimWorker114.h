// SPDX-License-Identifier: BSD-2-Clause-Patent
// Read three full-canvas APNG frames. No animation, playback, file or UI work.
#pragma once
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ImageIO/ImageIO.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "AppAnimFixture114.h"

enum {
    App114Width = 32, App114Height = 16, App114Row = 4 * App114Width,
    App114Bytes = App114Row * App114Height, App114Guard = 32,
    App114Frames = 3, App114LimitNS = 100000000
};
_Static_assert(sizeof app114PNG == 530 && sizeof app114Matte == 8 &&
               sizeof app114Expected == App114Frames * 8 * 3 * 4 &&
               sizeof app114DelayUS == App114Frames * sizeof(unsigned), "unexpected APNG fixture");

typedef bool (^App114Allowed)(void);
struct AppAnim114 {
    const char *stage;
    unsigned frames, copy_errors, over_errors, elapsed_us;
    int delay_us[App114Frames];
    bool late;
};

static struct AppAnim114 app114_empty(const char *stage)
{
    return (struct AppAnim114){.stage = stage, .delay_us = {-1,-1,-1}, .late = !strcmp(stage, "budget")};
}

// Same absolute CLOCK_MONOTONIC domain as run_phase. Reject missing and unbounded deadlines.
static uint64_t app_anim114_deadline(uint64_t queued_ns, uint64_t cap_ns)
{
    if (!queued_ns || queued_ns >= UINT64_MAX - App114LimitNS ||
        cap_ns <= queued_ns || cap_ns == UINT64_MAX) return 0;
    return cap_ns - queued_ns < App114LimitNS ? cap_ns : queued_ns + App114LimitNS;
}

struct App114Clock {
    uint64_t last, until;
    const char *stop;
};

static bool app114_before(struct App114Clock *clock)
{
    if (clock->stop) return false;
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (now < clock->last || now >= clock->until) clock->stop = "budget";
    clock->last = now;
    return !clock->stop;
}

static bool app114_live(struct App114Clock *clock, App114Allowed allowed)
{
    if (!app114_before(clock)) return false;
    NSProcessInfo *info = NSProcessInfo.processInfo;
    NSProcessInfoThermalState heat = info.thermalState;
    if (!info || !allowed || (heat != NSProcessInfoThermalStateNominal &&
                               heat != NSProcessInfoThermalStateFair)) {
        clock->stop = "stopped";
        return false;
    }
    if (!app114_before(clock)) return false;
    bool permitted = allowed();
    if (!app114_before(clock)) return false;
    if (!permitted) clock->stop = "stopped";
    return permitted;
}

static void app114_release(CFTypeRef object, struct App114Clock *clock)
{
    if (!object) return;
    @try { CFRelease(object); }
    @catch (...) { clock->stop = "exception"; }
}

// Do not substitute a default or clamped interval. An unavailable value does
// not prevent an independent pixel measurement on the same frame.
static int app114_delay(CGImageSourceRef source, unsigned frame, struct App114Clock *clock)
{
    CFDictionaryRef props = CGImageSourceCopyPropertiesAtIndex(source, frame, NULL);
    if (!props) return -1;
    @try {
        CFDictionaryRef png = CFDictionaryGetValue(props, kCGImagePropertyPNGDictionary);
        if (!png || CFGetTypeID(png) != CFDictionaryGetTypeID()) return -1;
        CFNumberRef number = CFDictionaryGetValue(png, kCGImagePropertyAPNGUnclampedDelayTime);
        double seconds = 0.;
        if (!number || CFGetTypeID(number) != CFNumberGetTypeID() ||
            !CFNumberGetValue(number, kCFNumberDoubleType, &seconds) ||
            !isfinite(seconds) || seconds < 0. || seconds > 10.) return -1;
        return (int)(seconds * 1000000. + .5);
    } @finally {
        app114_release(props, clock);
    }
}

static bool app114_guards(const uint8_t *memory)
{
    for (unsigned i = 0; i < App114Guard; ++i)
        if (memory[i] != 0xc3 || memory[App114Guard + App114Bytes + i] != 0x3c) return false;
    return true;
}

static bool app114_draw(struct AppAnim114 *r, struct App114Clock *clock, App114Allowed allowed,
                        CGImageSourceRef source, CGImageRef image, CGColorSpaceRef color,
                        uint8_t *memory, bool over, unsigned *errors)
{
    // Reinitialize every pixel. Normal blending never uses the copy result.
    uint8_t *pixels = memory + App114Guard;
    for (unsigned y = 0; y < App114Height; ++y)
        for (unsigned x = 0; x < App114Width; ++x) {
            uint8_t *p = pixels + y * App114Row + x * 4;
            if (over) memcpy(p, app114Matte + 4 * (((x / 4) ^ (y / 4)) & 1), 4);
            else memset(p, ((x ^ y) & 1) ? 0xa5 : 0x5a, 4);
        }
    if (!app114_live(clock, allowed)) return false;
    r->stage = "context";
    CGContextRef ctx = CGBitmapContextCreate(pixels, App114Width, App114Height, 8, App114Row, color,
                                              kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!ctx) return false;
    @try {
        if (!app114_live(clock, allowed)) return false;
        CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
        CGContextSetBlendMode(ctx, over ? kCGBlendModeNormal : kCGBlendModeCopy);
        if (!app114_live(clock, allowed)) return false;
        r->stage = "render";
        CGContextDrawImage(ctx, CGRectMake(0, 0, App114Width, App114Height), image);
    } @finally {
        app114_release(ctx, clock);
    }
    if (!app114_guards(memory)) { clock->stop = "guard"; return false; }
    if (!app114_live(clock, allowed) ||
        CGImageSourceGetStatusAtIndex(source, r->frames) != kCGImageStatusComplete ||
        !app114_live(clock, allowed)) return false;
    // Each 8x8 tile has three four-byte references: Copy, then Normal on
    // each of the two opaque backgrounds. Compare all four components exactly.
    for (unsigned y = 0; y < App114Height; ++y)
        for (unsigned x = 0; x < App114Width; ++x) {
            unsigned tile = (y / 8) * 4 + x / 8;
            unsigned variant = over ? 1 + (((x / 4) ^ (y / 4)) & 1) : 0;
            size_t index = ((r->frames * 8 + tile) * 3 + variant) * 4;
            *errors += memcmp(pixels + y * App114Row + x * 4, app114Expected + index, 4) != 0;
        }
    return app114_live(clock, allowed);
}

static const char *app114_result(const struct AppAnim114 *r)
{
    if (r->copy_errors || r->over_errors) return "pixels";
    for (unsigned i = 0; i < App114Frames; ++i)
        if (r->delay_us[i] < 0) return "timing_missing";
    for (unsigned i = 0; i < App114Frames; ++i)
        if (abs(r->delay_us[i] - (int)app114DelayUS[i]) > 500) return "timing";
    return "ok";
}

static void app114_measure(struct AppAnim114 *r, struct App114Clock *clock, App114Allowed allowed)
{
    CFDataRef data = NULL;
    CGImageSourceRef source = NULL;
    CGColorSpaceRef color = NULL;
    uint8_t *memory = NULL;
    @try {
        if (!app114_live(clock, allowed)) return;
        data = CFDataCreateWithBytesNoCopy(NULL, app114PNG, sizeof app114PNG, kCFAllocatorNull);
        if (!data || !app114_live(clock, allowed)) return;
        source = CGImageSourceCreateWithData(data, NULL);
        if (!source || !app114_live(clock, allowed)) return;
        r->stage = "type";
        CFStringRef type = CGImageSourceGetType(source);
        if (!type || !CFEqual(type, CFSTR("public.png")) || !app114_live(clock, allowed)) return;
        r->stage = "count";
        if (CGImageSourceGetCount(source) != App114Frames || !app114_live(clock, allowed) ||
            CGImageSourceGetStatus(source) != kCGImageStatusComplete || !app114_live(clock, allowed)) return;
        r->stage = "color";
        color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!color || !app114_live(clock, allowed)) return;
        r->stage = "memory";
        memory = malloc(App114Bytes + 2 * App114Guard);
        if (!memory) return;
        memset(memory, 0xc3, App114Guard);
        memset(memory + App114Guard + App114Bytes, 0x3c, App114Guard);
        while (r->frames < App114Frames) {
            if (!app114_live(clock, allowed)) return;
            int delay = app114_delay(source, r->frames, clock);
            if (!app114_live(clock, allowed)) return;
            r->stage = "decode";
            CGImageRef image = CGImageSourceCreateImageAtIndex(source, r->frames, NULL);
            if (!image) return;
            unsigned copy = 0, over = 0;
            @try {
                if (!app114_live(clock, allowed) ||
                    CGImageSourceGetStatusAtIndex(source, r->frames) != kCGImageStatusComplete ||
                    !app114_live(clock, allowed)) return;
                r->stage = "layout";
                if (CGImageGetWidth(image) != App114Width || CGImageGetHeight(image) != App114Height ||
                    !app114_live(clock, allowed)) return;
                if (!app114_draw(r, clock, allowed, source, image, color, memory, false, &copy) ||
                    !app114_draw(r, clock, allowed, source, image, color, memory, true, &over)) return;
            } @finally {
                app114_release(image, clock);
            }
            if (!app114_live(clock, allowed)) return;
            // Publish only complete pairs, even after earlier pixel mismatches.
            r->delay_us[r->frames] = delay;
            r->copy_errors += copy;
            r->over_errors += over;
            ++r->frames;
        }
        r->stage = app114_result(r);
    } @finally {
        if (memory) {
            if (!app114_guards(memory)) clock->stop = "guard";
            free(memory);
        }
        app114_release(color, clock);
        app114_release(source, clock);
        app114_release(data, clock);
    }
}

static struct AppAnim114 app_anim114(uint64_t queued_ns, uint64_t cap_ns, App114Allowed allowed)
{
    struct App114Clock clock = {.last = queued_ns, .until = app_anim114_deadline(queued_ns, cap_ns)};
    if (!clock.until) return app114_empty("budget");
    struct AppAnim114 r = app114_empty("source");
    @try {
        @autoreleasepool { app114_measure(&r, &clock, allowed); }
        if (!app114_live(&clock, allowed)) return app114_empty(clock.stop);
    } @catch (...) {
        return app114_empty("exception");
    }
    if (clock.last <= queued_ns) return app114_empty("budget");
    r.elapsed_us = (unsigned)((clock.last - queued_ns + 999) / 1000);
    return r;
}
