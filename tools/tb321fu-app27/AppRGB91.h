// SPDX-License-Identifier: BSD-2-Clause-Patent
// One synchronous, fixed-image RGB control. The owner enforces the same
// absolute deadline outside framework calls and discards late worker state.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "AppImageFixtures69.h"

_Static_assert(sizeof tb69HEIC == 432, "expected fixed HEIC fixture");

typedef bool (^AppRGB91Allowed)(void);
struct AppRGB91 {
    const char *stage;
    // Positions with max RGB difference > 0 and > 1, respectively. No alpha.
    unsigned checked, changed, errors, peak_rgb;
    unsigned create_us, copy_us, elapsed_us;
};

// Both arguments are absolute CLOCK_MONOTONIC nanoseconds, as in run_phase.
// Pass the already clamped suite cap. Zero means do not enqueue any work.
static uint64_t app_rgb91_deadline(uint64_t queued_ns, uint64_t cap_ns)
{
    const uint64_t span = 250000000ull;
    if (!queued_ns || cap_ns <= queued_ns || cap_ns == UINT64_MAX ||
        queued_ns >= UINT64_MAX - span) return 0;
    return cap_ns - queued_ns < span ? cap_ns : queued_ns + span;
}

struct AppRGB91Gate {
    uint64_t last, end;
    const char *stop;
};

static bool app91_stamp(struct AppRGB91Gate *g)
{
    uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (now < g->last || now >= g->end) g->stop = "budget";
    g->last = now;
    return !g->stop;
}

static bool app91_live(struct AppRGB91Gate *g, AppRGB91Allowed allowed)
{
    if (!app91_stamp(g)) return false;
    const bool active = allowed && allowed();
    if (!app91_stamp(g)) return false; // The eligibility check also costs time.
    if (!active) g->stop = "stopped";
    return active;
}

static unsigned app91_us(uint64_t start, uint64_t end)
{
    return (unsigned)((end - start + 999) / 1000);
}

// All objects here follow the Create/Copy rule. A failure during release
// must not skip the remaining objects or make a partial result publishable.
static void app91_release(CFTypeRef object, struct AppRGB91Gate *g)
{
    if (!object) return;
    @try { CFRelease(object); }
    @catch (...) { g->stop = "exception"; }
}

// Same single accepted provider interpretation as Check27Images.h.
static bool app91_rgbx(CGImageRef image, unsigned w, unsigned h)
{
    if (!image || CGImageIsMask(image) || CGImageGetDecode(image) ||
        CGImageGetWidth(image)!=w || CGImageGetHeight(image)!=h ||
        CGImageGetBitsPerComponent(image)!=8 || CGImageGetBitsPerPixel(image)!=32 ||
        CGImageGetBytesPerRow(image)!=w*4 ||
        CGImageGetBitmapInfo(image)!=(kCGImageByteOrderDefault|kCGImageAlphaNoneSkipLast))
        return false;
    CGColorSpaceRef space=CGImageGetColorSpace(image);
    CFStringRef name=space?CGColorSpaceGetName(space):NULL;
    return name && CFEqual(name,kCGColorSpaceSRGB) &&
           CGColorSpaceGetModel(space)==kCGColorSpaceModelRGB &&
           CGColorSpaceGetNumberOfComponents(space)==3;
}

// Draw only these eight uncompressed swatches. X varies while RGB repeats.
static bool app91_calibrate(struct AppRGB91Gate *g, AppRGB91Allowed allowed)
{
    static const uint8_t known[] = {
        197,13,91,0,  71,201,94,1,   3,83,139,127, 255,64,0,255,
        197,13,91,99, 71,201,94,230, 3,83,139,0,   255,64,0,63
    };
    enum { Guard = 16 };
    _Alignas(16) uint8_t storage[sizeof known + 2*Guard];
    uint8_t *rgba = storage + Guard;
    memset(storage, 0x5a, sizeof storage);
    CFDataRef data = NULL, copy = NULL;
    CGDataProviderRef provider = NULL;
    CGColorSpaceRef space = NULL;
    CGImageRef image = NULL;
    CGContextRef ctx = NULL;
    @try {
        if (!app91_live(g, allowed)) return false;
        data = CFDataCreateWithBytesNoCopy(NULL, known, sizeof known, kCFAllocatorNull);
        if (!data || !app91_live(g, allowed)) return false;
        provider = CGDataProviderCreateWithCFData(data);
        if (!provider || !app91_live(g, allowed)) return false;
        space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!space || !app91_live(g, allowed)) return false;
        image = CGImageCreate(8, 1, 8, 32, 32, space, kCGImageByteOrderDefault | kCGImageAlphaNoneSkipLast,
                              provider, NULL, false, kCGRenderingIntentDefault);
        if (!app91_live(g, allowed) || !app91_rgbx(image, 8, 1) || !app91_live(g, allowed)) return false;
        CGDataProviderRef source = CGImageGetDataProvider(image); // borrowed
        if (!source || !app91_live(g, allowed)) return false;
        copy = CGDataProviderCopyData(source);
        if (!copy || !app91_live(g, allowed) || CFDataGetLength(copy) != sizeof known) return false;
        const uint8_t *bytes = CFDataGetBytePtr(copy);
        if (!bytes || memcmp(bytes, known, sizeof known) || !app91_live(g, allowed)) return false;
        ctx = CGBitmapContextCreate(rgba, 8, 1, 8, 32, space,
                                    kCGImageAlphaPremultipliedLast | kCGImageByteOrder32Big);
        if (!ctx || !app91_live(g, allowed)) return false;
        CGContextSetBlendMode(ctx, kCGBlendModeCopy);
        CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
        if (!app91_live(g, allowed)) return false;
        CGContextDrawImage(ctx, CGRectMake(0, 0, 8, 1), image);
    } @finally {
        app91_release(ctx, g);
        app91_release(image, g);
        app91_release(space, g);
        app91_release(provider, g);
        app91_release(copy, g);
        app91_release(data, g);
    }
    if (!app91_live(g, allowed)) return false;
    for (unsigned i = 0; i < Guard; ++i)
        if (storage[i] != 0x5a || rgba[sizeof known+i] != 0x5a) return false;
    for (unsigned i = 0; i < sizeof known; i += 4)
        if (memcmp(known+i, rgba+i, 3) || rgba[i+3] != 255) return false;
    return true;
}

static void app91_measure(struct AppRGB91 *r, struct AppRGB91Gate *g, AppRGB91Allowed allowed)
{
    // The fixed opaque BT.709 swatches from AppImage69.h, with alpha omitted.
    static const uint8_t rgb[8][3] = {
        {48,32,8}, {212,196,173}, {80,64,40}, {240,224,201},
        {151,135,111}, {60,44,20}, {182,166,142}, {114,98,75}
    };
    CFDataRef data = NULL, copy = NULL;
    CGImageSourceRef src = NULL;
    CGImageRef image = NULL;
    @try {
        r->stage = "source";
        if (!app91_live(g, allowed)) return;
        data = CFDataCreateWithBytesNoCopy(NULL, tb69HEIC, sizeof tb69HEIC, kCFAllocatorNull);
        if (!data || !app91_live(g, allowed)) return;
        src = CGImageSourceCreateWithData(data, NULL);
        if (!src || !app91_live(g, allowed)) return;
        r->stage = "container";
        CFStringRef type = CGImageSourceGetType(src);
        if (!type || !CFEqual(type, CFSTR("public.heic")) || CGImageSourceGetCount(src) != 1 ||
            CGImageSourceGetStatus(src) != kCGImageStatusComplete) return;

        r->stage = "decode";
        if (!app91_live(g, allowed)) return;
        uint64_t before = g->last;
        image = CGImageSourceCreateImageAtIndex(src, 0, NULL);
        if (!app91_stamp(g)) return;
        if (g->last == before) { g->stop = "budget"; return; }
        r->create_us = app91_us(before, g->last);
        if (!image || !app91_live(g, allowed) ||
            CGImageSourceGetStatusAtIndex(src, 0) != kCGImageStatusComplete) return;
        r->stage = "rgbLayout";
        if (!app91_live(g, allowed) || !app91_rgbx(image, 128, 64)) return;
        r->stage = "provider";
        if (!app91_live(g, allowed)) return;
        CGDataProviderRef provider = CGImageGetDataProvider(image); // borrowed
        if (!provider || !app91_live(g, allowed)) return;
        r->stage = "copy";
        before = g->last;
        copy = CGDataProviderCopyData(provider);
        if (!app91_stamp(g)) return;
        if (g->last == before) { g->stop = "budget"; return; }
        r->copy_us = app91_us(before, g->last);
        if (!copy || !app91_live(g, allowed) ||
            CGImageSourceGetStatusAtIndex(src, 0) != kCGImageStatusComplete) return;
        r->stage = "length";
        if (!app91_live(g, allowed) || CFDataGetLength(copy) != 32768) return;
        const uint8_t *pixels = CFDataGetBytePtr(copy);
        if (!pixels) return;
        for (unsigned y = 0; y < 64; ++y) {
            if (!(y % 8) && !app91_live(g, allowed)) return;
            for (unsigned x = 0; x < 128; ++x, pixels += 4) {
                const uint8_t *target = rgb[4*(y/32) + x/32];
                unsigned peak = 0;
                for (unsigned c = 0; c < 3; ++c) {
                    unsigned delta = (unsigned)abs((int)pixels[c] - target[c]);
                    if (delta > peak) peak = delta;
                }
                if (peak > r->peak_rgb) r->peak_rgb = peak;
                ++r->checked;
                r->changed += peak > 0;
                r->errors += peak > 1;
            }
        }
        r->stage = r->errors ? "rgbPixels" : "rgbOK";
    } @finally {
        app91_release(copy, g);
        app91_release(image, g);
        app91_release(src, g);
        app91_release(data, g);
    }
}

// No retry or asynchronous work. The owner reports skipped when not invoked.
static struct AppRGB91 app_rgb91(uint64_t queued_ns, uint64_t cap_ns, AppRGB91Allowed allowed)
{
    struct AppRGB91Gate g = {.last = queued_ns, .end = app_rgb91_deadline(queued_ns, cap_ns)};
    if (!g.end) return (struct AppRGB91){.stage = "budget"};
    struct AppRGB91 r = {.stage = "calibration"};
    @try {
        @autoreleasepool {
            if (app91_calibrate(&g, allowed)) app91_measure(&r, &g, allowed);
        }
        if (!app91_live(&g, allowed)) return (struct AppRGB91){.stage = g.stop};
    } @catch (...) {
        return (struct AppRGB91){.stage = "exception"};
    }
    if (g.last <= queued_ns) return (struct AppRGB91){.stage = "budget"};
    r.elapsed_us = app91_us(queued_ns, g.last);
    return r;
}
