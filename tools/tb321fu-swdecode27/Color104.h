// SPDX-License-Identifier: BSD-2-Clause-Patent
// After the normal first-picture verification and its progress marker.
// One local, immutable RGBA image. No display or retained diagnostic state.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <stdlib.h>
#include "../tb321fu-check27/TbColor720.h"

enum { SWRow104 = W * 4, SWBytes104 = SWRow104 * H, SWGuard104 = 256 };
_Static_assert(W == 1920 && H == 1080 && Frames == 30 && SWBytes104 == 8294400,
               "Fixed HD pair only");

static bool sw_input104(const AVFrame *f, unsigned index) {
    if (!f || index > 1 || f->width != W || f->height != H || f->format != AV_PIX_FMT_YUV420P ||
        f->pts != 0 || f->pict_type != AV_PICTURE_TYPE_I || f->decode_error_flags ||
        !(f->flags & AV_FRAME_FLAG_KEY) ||
        (f->flags & (AV_FRAME_FLAG_CORRUPT | AV_FRAME_FLAG_INTERLACED | AV_FRAME_FLAG_DISCARD)) ||
        f->color_range != AVCOL_RANGE_MPEG || f->colorspace != AVCOL_SPC_BT709 ||
        f->color_primaries != AVCOL_PRI_BT709 || f->color_trc != AVCOL_TRC_BT709) return false;
    for (int p = 0; p < 3; ++p) {
        const int cols = p ? W/2 : W, rows = p ? H/2 : H;
        if (!f->data[p] || f->linesize[p] < cols || f->linesize[p] > 16384) return false;
        const AVBufferRef *b = av_frame_get_plane_buffer(f, p);
        if (!b || !b->data || (uintptr_t)f->data[p] < (uintptr_t)b->data) return false;
        const size_t offset = (uintptr_t)f->data[p] - (uintptr_t)b->data;
        const size_t span = (size_t)(rows - 1) * f->linesize[p] + cols;
        if (offset > b->size || span > b->size - offset) return false;
    }
    return true;
}

static bool sw_guard104(const uint8_t *base) {
    for (unsigned i = 0; i < SWGuard104; ++i)
        if (base[i] != 0xa5 || base[SWGuard104 + SWBytes104 + i] != 0x5a) return false;
    return true;
}

static void sw_release104(void *base, const void *data, size_t size) {
    (void)data;
    (void)size;
    free(base);
}

// A snapshot obtained by check() can itself cross the original millisecond deadline.
#if TB_SWDECODE_SPANS106
#if TB_SWDECODE_SPANS106 != 1
#error "Expected TB_SWDECODE_SPANS106=1"
#endif
enum SWSpan106 {
    SWCheck106, SWAlloc106, SWPaint106, SWCRC106, SWCreate106, SWFoot106, SWRelease106, SWCount106
};
struct SWClock106 { uint64_t last, ns[SWCount106]; };

// Charge work since the previous check to its caller's category. The second
// timestamp is also the original check for a snapshot crossing the deadline.
static const char *sw_stop106(const struct Gate *initial, uint64_t end, struct SWClock106 *clock,
                               enum SWSpan106 work) {
    const uint64_t before = wall94();
    const char *stop = check(initial, end);
    if (stop) return stop;
    const uint64_t after = wall94();
    if (!clock->last || before < clock->last || after < before || after == UINT64_MAX ||
        after / 1000000 >= end) return "timeout";
    clock->ns[work] += before - clock->last;
    clock->ns[SWCheck106] += after - before;
    clock->last = after;
    return NULL;
}
#else
static const char *sw_stop104(const struct Gate *initial, uint64_t end) {
    const char *stop = check(initial, end);
    if (stop) return stop;
    return wall94() / 1000000 >= end ? "timeout" : NULL;
}
#endif

static struct SWColor104 color104(const AVFrame *frame, unsigned index,
                                   const struct Gate *initial, uint64_t end) {
    struct SWColor104 r = {.stage = "input", .kib = -1};
    if (!initial) return r;
    const uint64_t start = wall94();
    const char *stop = NULL;
    uint8_t *base = NULL;
    CGColorSpaceRef space = NULL;
    CGDataProviderRef provider = NULL;
    CGImageRef image = NULL;
    int footprint = -1, unused = -1;
#if TB_SWDECODE_SPANS106
    _Static_assert(sizeof r.spans == SWCount106 * sizeof(unsigned), "Missing color timing slots");
    struct SWClock106 clock = {.last = start};
    const uint64_t begin_cpu = thread94();
#define SW_CHECK104(work) do { if ((stop = sw_stop106(initial, end, &clock, work))) goto done; } while (0)
#else
#define SW_CHECK104(work) do { if ((stop = sw_stop104(initial, end))) goto done; } while (0)
#endif
    // Include entry and input validation in allocation. All checks are separate.
    SW_CHECK104(SWAlloc106);
    if (!sw_input104(frame, index)) goto done;
    SW_CHECK104(SWAlloc106);
    r.stage = "alloc";
    base = malloc(SWBytes104 + 2 * SWGuard104);
    if (!base) goto done;
    uint8_t *pixels = base + SWGuard104;
    memset(base, 0xa5, SWGuard104);
    memset(pixels + SWBytes104, 0x5a, SWGuard104);
    for (unsigned y = 0; y < H; y += 2) {
        if (y % 180 == 0) SW_CHECK104(y ? SWPaint106 : SWAlloc106);
        const uint8_t *a = frame->data[0] + y * frame->linesize[0];
        const uint8_t *u = frame->data[1] + (y/2) * frame->linesize[1];
        const uint8_t *v = frame->data[2] + (y/2) * frame->linesize[2];
        uint8_t *out = pixels + y * SWRow104;
        tb_color720_row_pair(a, a + frame->linesize[0], u, v, out, out + SWRow104, W);
    }
    SW_CHECK104(SWPaint106);
    if (!sw_guard104(base)) goto done;
    r.stage = "pixels";
    r.crc = (unsigned)crc32(0, pixels, SWBytes104);
    SW_CHECK104(SWCRC106);
    if (r.crc != (index ? 0x39f46defu : 0x96f3bfd6u)) goto done;
    r.stage = "image";
    space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    SW_CHECK104(SWCreate106);
    if (!space) goto done;
    // On success the provider owns the guarded allocation. Its callback
    // needs no stack pointer, even if another reference delays release.
    provider = CGDataProviderCreateWithData(base, pixels, SWBytes104, sw_release104);
    SW_CHECK104(SWCreate106);
    if (!provider) goto done;
    const CGBitmapInfo layout = kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big;
    image = CGImageCreate(W, H, 8, 32, SWRow104, space, layout, provider, NULL,
                          false, kCGRenderingIntentDefault);
    SW_CHECK104(SWCreate106);
    if (!image || CGImageGetDataProvider(image) != provider ||
        CGImageGetWidth(image) != W || CGImageGetHeight(image) != H ||
        CGImageGetBitsPerComponent(image) != 8 || CGImageGetBitsPerPixel(image) != 32 ||
        CGImageGetBytesPerRow(image) != SWRow104 || CGImageGetBitmapInfo(image) != layout ||
        CGImageGetAlphaInfo(image) != kCGImageAlphaPremultipliedLast ||
        !CGImageGetColorSpace(image) || !CFEqual(CGImageGetColorSpace(image), space)) goto done;
    SW_CHECK104(SWCreate106);
    self_kib(&footprint, &unused);
    SW_CHECK104(SWFoot106);
    r.kib = footprint > 0 ? footprint : -1;
    r.stage = "ok";
#undef SW_CHECK104
done:
    if (image) CGImageRelease(image);
    // Our provider reference is still live, or we still own base directly.
    if (base && !sw_guard104(base)) r = (struct SWColor104){.stage = "guard", .kib = -1};
    if (provider) CGDataProviderRelease(provider);
    else free(base);
    if (space) CGColorSpaceRelease(space);
#if TB_SWDECODE_SPANS106
    const char *after = sw_stop106(initial, end, &clock, SWRelease106);
    const uint64_t end_cpu = thread94();
#else
    const char *after = sw_stop104(initial, end);
#endif
    const uint64_t finish = wall94();
    if (!stop) stop = after;
#if TB_SWDECODE_SPANS106
    if (!stop && (finish < clock.last || finish == UINT64_MAX)) stop = "timeout";
#endif
    if (!stop && (finish < start || finish / 1000000 >= end || finish - start >= 40000000000ULL ||
                  (finish - start < 1000 && !strcmp(r.stage, "ok")))) stop = "timeout";
    if (stop) return (struct SWColor104){.stage = stop, .kib = -1};
    r.us = (unsigned)((finish - start) / 1000);
#if TB_SWDECODE_SPANS106
    if (!strcmp(r.stage, "ok")) {
        // Include the tail in release. These seven disjoint intervals partition
        // finish - start exactly before rounding, leaving at most 6 us after it.
        clock.ns[SWRelease106] += finish - clock.last;
        for (unsigned i = 0; i < SWCount106; ++i) r.spans[i] = (unsigned)(clock.ns[i] / 1000);
        const uint64_t cpu = thread_delta94(begin_cpu, end_cpu, finish - start);
        r.thread_us = cpu == UINT64_MAX ? UINT32_MAX : (unsigned)(cpu / 1000);
    }
#endif
    return r;
}
