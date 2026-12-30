// SPDX-License-Identifier: BSD-2-Clause-Patent
// One fixed in-memory JFIF image. Invoke once from an already bounded worker.
#pragma once
#import <Foundation/Foundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "AppJpegFixture102.h"

enum {
    App102W = 128, App102H = 64, App102Row = App102W * 4,
    App102Bytes = App102H * App102Row, App102Guard = 32,
    App102LimitNS = 100000000
};
_Static_assert(sizeof app102JPEG == 493 && sizeof app102Mean == 8 &&
               sizeof app102Residual == 64, "unexpected JPEG fixture");

typedef bool (^App102Allowed)(void);
struct AppJpeg420102 {
    const char *stage;
    unsigned checked, errors, peak_rgb, alpha_errors, elapsed_us;
    bool late;
};

// Both times use CLOCK_MONOTONIC as in run_phase. Zero forbids dispatch.
static uint64_t app_jpeg420_102_deadline(uint64_t queued_ns, uint64_t cap_ns)
{
    if (!queued_ns || cap_ns <= queued_ns || cap_ns == UINT64_MAX ||
        queued_ns >= UINT64_MAX - App102LimitNS) return 0;
    return cap_ns - queued_ns < App102LimitNS ? cap_ns : queued_ns + App102LimitNS;
}

struct App102Clock {
    uint64_t last, until;
    const char *stop;
};

static bool app102_before(struct App102Clock *clock)
{
    if (clock->stop) return false;
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (now < clock->last || now >= clock->until) clock->stop = "budget";
    clock->last = now;
    return !clock->stop;
}

// The owner supplies its existing snapshot/cancellation policy. No device
// reads in this component. Treat missing eligibility or unknown heat as stop.
static bool app102_live(struct App102Clock *clock, App102Allowed allowed)
{
    if (!app102_before(clock)) return false;
    NSProcessInfo *info = NSProcessInfo.processInfo;
    NSProcessInfoThermalState heat = info.thermalState;
    if (!info || !allowed || (heat != NSProcessInfoThermalStateNominal &&
                               heat != NSProcessInfoThermalStateFair)) {
        clock->stop = "stopped";
        return false;
    }
    if (!app102_before(clock)) return false;
    const bool active = allowed();
    if (!app102_before(clock)) return false;
    if (!active) clock->stop = "stopped";
    return active;
}

static void app102_release(CFTypeRef object, struct App102Clock *clock)
{
    if (!object) return;
    @try { CFRelease(object); }
    @catch (...) { clock->stop = "exception"; }
}

// sRGB RGBA8, one row at a time. Y is an 8x8 inverse DCT over two AC terms
// and one of eight means. JFIF Cb=113, Cr=137 give offsets +13,-1,-27.
static void app102_compare(const uint8_t *rgba, struct AppJpeg420102 *r,
                           struct App102Clock *clock, App102Allowed allowed)
{
    static const int bias[] = {13, -1, -27};
    for (unsigned y = 0; y < App102H; ++y) {
        if (!(y % 8) && !app102_live(clock, allowed)) return;
        for (unsigned x = 0; x < App102W; ++x, rgba += 4) {
            const int lum = app102Mean[(y / 32) * 4 + x / 32] +
                            app102Residual[(y % 8) * 8 + x % 8];
            unsigned peak = 0;
            for (unsigned c = 0; c < 3; ++c) {
                unsigned diff = (unsigned)abs((int)rgba[c] - lum - bias[c]);
                if (diff > peak) peak = diff;
            }
            if (peak > r->peak_rgb) r->peak_rgb = peak;
            const bool alpha = rgba[3] != 255;
            r->alpha_errors += alpha;
            r->errors += alpha || peak > 3;
            ++r->checked;
        }
    }
    r->stage = r->errors ? "pixels" : "ok";
}

static void app102_measure(struct AppJpeg420102 *r, struct App102Clock *clock, App102Allowed allowed)
{
    CFDataRef data = NULL;
    CGImageSourceRef source = NULL;
    CGImageRef image = NULL;
    CGColorSpaceRef color = NULL;
    CGContextRef ctx = NULL;
    uint8_t *memory = NULL;
    @try {
        r->stage = "source";
        if (!app102_live(clock, allowed)) return;
        data = CFDataCreateWithBytesNoCopy(NULL, app102JPEG, sizeof app102JPEG, kCFAllocatorNull);
        if (!data || !app102_live(clock, allowed)) return;
        source = CGImageSourceCreateWithData(data, NULL);
        if (!source || !app102_live(clock, allowed)) return;
        r->stage = "type";
        CFStringRef type = CGImageSourceGetType(source);
        if (!type || !CFEqual(type, CFSTR("public.jpeg")) || !app102_live(clock, allowed)) return;
        r->stage = "count";
        if (CGImageSourceGetCount(source) != 1 || !app102_live(clock, allowed) ||
            CGImageSourceGetStatus(source) != kCGImageStatusComplete || !app102_live(clock, allowed)) return;
        r->stage = "decode";
        image = CGImageSourceCreateImageAtIndex(source, 0, NULL);
        if (!image || !app102_live(clock, allowed) ||
            CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete ||
            !app102_live(clock, allowed)) return;
        r->stage = "layout";
        if (CGImageGetWidth(image) != App102W || CGImageGetHeight(image) != App102H ||
            !app102_live(clock, allowed)) return;
        r->stage = "memory";
        memory = malloc(App102Bytes + 2 * App102Guard);
        if (!memory) return;
        memset(memory, 0xc3, App102Guard);
        memset(memory + App102Guard + App102Bytes, 0x3c, App102Guard);
        for (unsigned y = 0; y < App102H; ++y)
            for (unsigned x = 0; x < App102W; ++x)
                memset(memory + App102Guard + y * App102Row + 4 * x, ((x ^ y) & 1) ? 0x5a : 0xa5, 4);
        if (!app102_live(clock, allowed)) return;
        r->stage = "context";
        color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!color || !app102_live(clock, allowed)) return;
        ctx = CGBitmapContextCreate(memory + App102Guard, App102W, App102H, 8, App102Row, color,
                                    kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
        if (!ctx || !app102_live(clock, allowed)) return;
        CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
        CGContextSetBlendMode(ctx, kCGBlendModeCopy);
        if (!app102_live(clock, allowed)) return;
        r->stage = "render";
        CGContextDrawImage(ctx, CGRectMake(0, 0, App102W, App102H), image);
        app102_release(ctx, clock);
        ctx = NULL;
        if (!app102_live(clock, allowed) ||
            CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete) return;
        app102_compare(memory + App102Guard, r, clock, allowed);
    } @finally {
        app102_release(ctx, clock);
        if (memory) {
            for (unsigned i = 0; i < App102Guard; ++i)
                if (memory[i] != 0xc3 || memory[App102Guard + App102Bytes + i] != 0x3c)
                    *r = (struct AppJpeg420102){.stage = "guard"};
            free(memory);
        }
        app102_release(color, clock);
        app102_release(image, clock);
        app102_release(source, clock);
        app102_release(data, clock);
    }
}

// The absolute deadline includes queueing, thermal checks, drawing and cleanup.
// Synchronous ImageIO calls may return late. The caller owns the hard wait.
static struct AppJpeg420102 app_jpeg420_102(uint64_t queued_ns, uint64_t cap_ns, App102Allowed allowed)
{
    const struct AppJpeg420102 late = {.stage = "budget", .late = true};
    struct App102Clock clock = {.last = queued_ns, .until = app_jpeg420_102_deadline(queued_ns, cap_ns)};
    if (!clock.until) return late;
    struct AppJpeg420102 r = {0};
    @try {
        @autoreleasepool { app102_measure(&r, &clock, allowed); }
        if (!app102_live(&clock, allowed)) {
            if (!strcmp(clock.stop, "budget")) return late;
            return (struct AppJpeg420102){.stage = clock.stop};
        }
    } @catch (...) {
        return (struct AppJpeg420102){.stage = "exception"};
    }
    if (clock.last <= queued_ns) return late;
    r.elapsed_us = (unsigned)((clock.last - queued_ns + 999) / 1000);
    return r;
}
