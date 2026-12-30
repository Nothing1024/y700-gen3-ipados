// SPDX-License-Identifier: BSD-2-Clause-Patent
// One immutable image per invocation. Use from an already bounded worker only.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "AppImageFixtures69.h"

enum AppImage69Kind { App69WebP = 1, App69HEIC = 2 };
struct AppImage69 {
    const char *stage;
    unsigned checked, changed, errors, peak_rgb, alpha_errors;
    unsigned elapsed_us;
    bool late;
#if TB_APP_IMAGE_EAGER
    unsigned fill_rgb, fill_alpha, fill_rgba, create_us;
#endif
};
enum { App69Guard = 16, App69Max = 128 * 64 * 4 };
_Static_assert(sizeof tb69WebP == 120 && sizeof tb69HEIC == 432, "unexpected fixture");

#if TB_APP_IMAGE_EAGER
static uint8_t app71_fill(unsigned x, unsigned y)
{
    return ((x ^ y) & 1) ? 0x5a : 0xa5;
}
#endif

// WebP RGBA after exact premultiplication. HEIC reference from the BT.709
// limited-range equations for full-resolution Y and constant Cb=116, Cr=136.
static void app69_check_pixels(enum AppImage69Kind kind, const uint8_t *rgba,
                               struct AppImage69 *result)
{
    static const uint8_t webp[8][4] = {
        {3,129,255,255}, {122,64,34,170}, {80,12,65,85}, {0,0,0,0},
        {88,152,8,170}, {72,12,201,255}, {3,69,37,85}, {255,204,27,255}
    };
    static const uint8_t heic[8][4] = {
        {48,32,8,255}, {212,196,173,255}, {80,64,40,255}, {240,224,201,255},
        {151,135,111,255}, {60,44,20,255}, {182,166,142,255}, {114,98,75,255}
    };
    const unsigned tile = kind == App69WebP ? 8 : 32;
    const unsigned tolerance = kind == App69WebP ? 0 : 1;
    for (unsigned y = 0; y < tile*2; ++y) {
        for (unsigned x = 0; x < tile*4; ++x, rgba+=4) {
            const unsigned index = (y/tile)*4 + x/tile;
            const uint8_t *expected = kind == App69WebP ? webp[index] : heic[index];
            unsigned peak = 0;
            for (unsigned c = 0; c < 3; ++c) {
                unsigned gap = (unsigned)abs((int)rgba[c] - expected[c]);
                if (gap > peak) peak = gap;
            }
            if (peak > result->peak_rgb) result->peak_rgb = peak;
            const bool alpha = rgba[3] != expected[3];
            result->alpha_errors += alpha;
            result->changed += alpha || peak;
            result->errors += alpha || peak > tolerance;
            ++result->checked;
#if TB_APP_IMAGE_EAGER
            if (kind == App69HEIC) {
                // Equality to the initial value is an observation, not proof of a missing write.
                const uint8_t v = app71_fill(x, y);
                const bool rgb = rgba[0] == v && rgba[1] == v && rgba[2] == v;
                result->fill_rgb += rgb;
                result->fill_alpha += rgba[3] == v;
                result->fill_rgba += rgb && rgba[3] == v;
            }
#endif
        }
    }
}

// The caller owns the hard deadline. A synchronous ImageIO call can return late.
// Check the monotonic deadline between calls and discard late success.
static struct AppImage69 app_image69(enum AppImage69Kind kind, uint64_t deadline_ns)
{
    struct AppImage69 r = {.stage = "skipped"};
    if (kind != App69WebP && kind != App69HEIC) return r;
    const uint64_t begin = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (begin >= deadline_ns) { r.late = true; return r; }
    const bool webp = kind == App69WebP;
    const size_t w = webp ? 32 : 128, h = webp ? 16 : 64, bytes = w*h*4;
    const uint8_t *fixture = webp ? tb69WebP : tb69HEIC;
    const CFIndex length = webp ? sizeof tb69WebP : sizeof tb69HEIC;
    CFDataRef data = NULL;
    CGImageSourceRef source = NULL;
    CGImageRef image = NULL;
    CGColorSpaceRef color = NULL;
    CGContextRef ctx = NULL;
    uint8_t *memory = NULL;
    bool guards = true;

    r.stage = "source";
#if TB_APP_IMAGE_EAGER
    CFDictionaryRef options = NULL;
    if (!webp) {
        const void *keys[] = { kCGImageSourceShouldCache, kCGImageSourceShouldCacheImmediately };
        const void *values[] = { kCFBooleanTrue, kCFBooleanTrue };
        options = CFDictionaryCreate(NULL, keys, values, 2,
                                     &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
        if (!options || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    }
#endif
    data = CFDataCreateWithBytesNoCopy(NULL, fixture, length, kCFAllocatorNull);
    if (!data || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    source = CGImageSourceCreateWithData(data, NULL);
    if (!source || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    r.stage = "type";
    CFStringRef type = CGImageSourceGetType(source);
    if (!type || !CFEqual(type, webp ? CFSTR("org.webmproject.webp") : CFSTR("public.heic")) ||
        clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    r.stage = "count";
    if (CGImageSourceGetCount(source) != 1 || CGImageSourceGetStatus(source) != kCGImageStatusComplete ||
        clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;

    r.stage = "decode";
#if TB_APP_IMAGE_EAGER
    if (!webp) {
        const uint64_t before = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (before < begin || before >= deadline_ns) { r.late = true; goto done; }
        image = CGImageSourceCreateImageAtIndex(source, 0, options);
        const uint64_t after = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (after <= before || after >= deadline_ns) { r.late = true; goto done; }
        const uint64_t us = (after-before)/1000 + ((after-before)%1000 != 0);
        r.create_us = (unsigned)(us > UINT32_MAX ? UINT32_MAX : us);
        if (!image || CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete) goto done;
    } else
#endif
    image = CGImageSourceCreateImageAtIndex(source, 0, NULL);
    if (!image || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    r.stage = "layout";
    if (CGImageGetWidth(image) != w || CGImageGetHeight(image) != h || bytes > App69Max ||
        clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    r.stage = "memory";
    memory = malloc(bytes + 2 * App69Guard);
    if (!memory) goto done;
    memset(memory, 0xa5, bytes + 2 * App69Guard);
    r.stage = "context";
    color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!color || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    ctx = CGBitmapContextCreate(memory + App69Guard, w, h, 8, w*4, color,
                                kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!ctx || clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
    CGContextSetBlendMode(ctx, kCGBlendModeCopy);
#if TB_APP_IMAGE_EAGER
    if (!webp) {
        for (unsigned y = 0; y < h; ++y)
            for (unsigned x = 0; x < w; ++x)
                memset(memory + App69Guard + (y*w+x)*4, app71_fill(x, y), 4);
    }
#endif
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    r.stage = "render";
    CGContextDrawImage(ctx, CGRectMake(0, 0, w, h), image);
    CGContextRelease(ctx);
    ctx = NULL;
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns ||
        CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete) goto done;
    r.stage = "pixels";
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline_ns) goto done;
    app69_check_pixels(kind, memory + App69Guard, &r);
    if (!r.errors) r.stage = "ok";
done:
    if (ctx) CGContextRelease(ctx);
    if (memory) {
        for (unsigned i = 0; i < App69Guard; ++i)
            guards &= memory[i] == 0xa5 && memory[i + App69Guard + bytes] == 0xa5;
        if (!guards) r.stage = "guard";
        free(memory);
    }
    if (color) CGColorSpaceRelease(color);
    if (image) CGImageRelease(image);
    if (source) CFRelease(source);
    if (data) CFRelease(data);
#if TB_APP_IMAGE_EAGER
    if (options) CFRelease(options);
#endif
    uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC);
#if TB_APP_IMAGE_EAGER
    if (!webp && (r.late || end <= begin || end >= deadline_ns))
        return (struct AppImage69){.stage = "budget", .late = true};
#endif
    r.late = end <= begin || end >= deadline_ns;
    if (r.late && !strcmp(r.stage, "ok")) r.stage = "finish";
    if (end > begin) {
        uint64_t us = (end-begin)/1000 + ((end-begin)%1000 != 0);
        r.elapsed_us = (unsigned)(us > UINT32_MAX ? UINT32_MAX : us);
    }
    return r;
}

static bool append_image69(char *buffer, size_t size, const char *name, const struct AppImage69 *r)
{
    const size_t used = strlen(buffer);
    if (used >= size) return false;
#if TB_APP_IMAGE_EAGER
    const struct AppImage69 budget = {.stage = "budget", .late = true};
    if (r->late) r = &budget;
#endif
    int n = snprintf(buffer + used, size - used,
        ",\"%s\":{\"stage\":\"%s\",\"checked\":%u,\"changed\":%u,\"errors\":%u,"
        "\"peak_rgb\":%u,\"alpha_errors\":%u,\"elapsed_us\":%u,\"late\":%s}",
        name, r->stage ? r->stage : "skipped", r->checked, r->changed, r->errors,
        r->peak_rgb, r->alpha_errors, r->elapsed_us, r->late ? "true" : "false");
#if TB_APP_IMAGE_EAGER
    if (n > 0 && (size_t)n < size - used && !strcmp(name, "heic")) {
        size_t end = used + (size_t)n - 1;
        n = snprintf(buffer + end, size - end,
            ",\"fill_rgb\":%u,\"fill_alpha\":%u,\"fill_rgba\":%u,\"create_us\":%u}",
            r->fill_rgb, r->fill_alpha, r->fill_rgba, r->create_us);
        return n > 0 && (size_t)n < size - end;
    }
#endif
    return n > 0 && (size_t)n < size - used;
}
