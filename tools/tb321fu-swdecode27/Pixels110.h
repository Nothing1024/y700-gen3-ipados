// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed HD pair. No drawing, caching, presentation or separate asset request.
#pragma once
#include <CoreFoundation/CoreFoundation.h>
#include <stdlib.h>
#if !TB_SWDECODE_SAMPLE420_133
#include <CoreGraphics/CoreGraphics.h>
#include "TbColor720.h"
#include "HDColorChecks.h"

enum { Row110 = W * 4, Bytes110 = H * Row110, Guard110 = 256, Strip110 = 60 };
_Static_assert(W == 1920 && H == 1080 && Frames == 30 && Active == 3110400 && Bytes110 == 8294400,
               "Expected two fixed HD clips");
_Static_assert(!(Strip110 % 2) && !(H % Strip110) && H / Strip110 == 18, "Expected 18 row groups");
_Static_assert(sizeof hdRGBA108 == 2 * sizeof hdRGBA108[0] &&
               sizeof hdRGBA108[0] == Frames * sizeof(uint32_t) &&
               sizeof hdPrefix108 == 2 * sizeof hdPrefix108[0] &&
               sizeof hdPrefix108[0] == (Frames+1) * sizeof(uint32_t), "Expected both RGBA tables");

#endif

// An unrepresentable or regressing clock invalidates the stream. Never invent
// a timestamp to complete a pair. A normal budget stop still gets a terminal.
static bool tick110(struct Result *r) {
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    if (!r->start || now < r->start || now < r->last_ns || now - r->start >= 40000000000ULL)
        return false;
    r->last_ns = now;
    return true;
}

static const char *gate110(const struct Gate *initial, uint64_t end, struct Result *r) {
    if (!tick110(r)) return "transport";
    if (r->last_ns / 1000000 >= end) return "timeout";
    const char *stop = check(initial, end);
    if (!tick110(r)) return "transport";
    // A snapshot itself can cross the original deadline.
    return r->last_ns / 1000000 >= end ? "timeout" : stop;
}

// Check visible spans against the actual backing stores before verify() reads
// any Y, U or V byte. These streams are one IDR followed by 29 progressive P's.
static bool input110(const AVFrame *f, unsigned n) {
    if (!f || n >= Frames || f->width != W || f->height != H || f->format != AV_PIX_FMT_YUV420P ||
        f->decode_error_flags || (f->flags & (AV_FRAME_FLAG_CORRUPT | AV_FRAME_FLAG_DISCARD |
                                             AV_FRAME_FLAG_INTERLACED)) ||
        !!(f->flags & AV_FRAME_FLAG_KEY) != !n ||
        f->pict_type != (n ? AV_PICTURE_TYPE_P : AV_PICTURE_TYPE_I) ||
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

#if TB_SWDECODE_SAMPLE420_133
#include "Sample420133.h"
#else
static bool guards110(const uint8_t *base) {
    for (unsigned i = 0; i < Guard110; ++i)
        if (base[i] != 0xa5 || base[Guard110 + Bytes110 + i] != 0x5a) return false;
    return true;
}

static void release110(void *base, const void *pixels, size_t size) {
    (void)pixels;
    (void)size;
    free(base);
}

// Called after NV12 verification and any frame milestone. Always unrefs the
// input, even if the gate closes or a Core Graphics allocation fails.
static const char *pixels110(AVFrame *frame, unsigned index, const struct Gate *initial,
                             uint64_t end, struct Result *r) {
    const unsigned n = r->rgb_frames;
    const char *stop = NULL;
    uint8_t *base = NULL;
    CGColorSpaceRef space = NULL;
    CGDataProviderRef provider = NULL;
    CGImageRef image = NULL;
    bool valid = false;
    unsigned total = 0;
#define PIXEL_CHECK110() do { if ((stop = gate110(initial, end, r))) goto done; } while (0)
    PIXEL_CHECK110();
    if (index > 1 || n >= Frames || n+1 != r->frames || r->rgb_crc != hdPrefix108[index][n])
        goto done;
    base = malloc(Bytes110 + 2 * Guard110);
    if (!base) goto done;
    uint8_t *pixels = base + Guard110;
    memset(base, 0xa5, Guard110);
    memset(pixels + Bytes110, 0x5a, Guard110);
    for (unsigned y = 0; y < H; y += 2) {
        if (!(y % Strip110)) PIXEL_CHECK110();
        const uint8_t *a = frame->data[0] + y * frame->linesize[0];
        const uint8_t *u = frame->data[1] + (y/2) * frame->linesize[1];
        const uint8_t *v = frame->data[2] + (y/2) * frame->linesize[2];
        uint8_t *out = pixels + y * Row110;
        tb_color720_row_pair(a, a + frame->linesize[0], u, v, out, out + Row110, W);
    }
    PIXEL_CHECK110();
    if (!guards110(base)) goto done;
    const uLong crc = crc32(0, pixels, Bytes110);
    total = (unsigned)crc32_combine(r->rgb_crc, crc, Bytes110);
    if (crc != hdRGBA108[index][n] || total != hdPrefix108[index][n+1]) goto done;
    PIXEL_CHECK110();
    space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!space) goto done;
    PIXEL_CHECK110();
    provider = CGDataProviderCreateWithData(base, pixels, Bytes110, release110);
    if (!provider) goto done;
    PIXEL_CHECK110();
    const CGBitmapInfo layout = kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big;
    image = CGImageCreate(W, H, 8, 32, Row110, space, layout, provider, NULL,
                          false, kCGRenderingIntentDefault);
    PIXEL_CHECK110();
    if (!image || CGImageGetDataProvider(image) != provider ||
        CGImageGetWidth(image) != W || CGImageGetHeight(image) != H ||
        CGImageGetBitsPerComponent(image) != 8 || CGImageGetBitsPerPixel(image) != 32 ||
        CGImageGetBytesPerRow(image) != Row110 || CGImageGetBitmapInfo(image) != layout ||
        CGImageGetAlphaInfo(image) != kCGImageAlphaPremultipliedLast ||
        !CGImageGetColorSpace(image) || !CFEqual(CGImageGetColorSpace(image), space)) goto done;
    valid = true;
#undef PIXEL_CHECK110
done:
    if (image) CGImageRelease(image);
    // Retain the provider through this check, or retain direct ownership on failure.
    if (base && !guards110(base)) valid = false;
    if (provider) CGDataProviderRelease(provider);
    else free(base);
    if (space) CGColorSpaceRelease(space);
    av_frame_unref(frame);
    if (stop) return stop;
    stop = gate110(initial, end, r);
    if (stop) return stop;
    if (!valid) return "rgba";
    const unsigned us = (unsigned)((r->last_ns - r->start) / 1000);
    if (us <= r->frame_end_us[n]) return "transport";
    r->rgb_end_us[n] = us;
    r->rgb_crc = total;
    ++r->rgb_frames;
    return NULL;
}

#endif

static void digits110(char *out, unsigned value) {
    for (unsigned j = 5; j > 0; --j) {
        out[j-1] = "0123456789abcdefghijklmnopqrstuvwxyz"[value % 36];
        value /= 36;
    }
}

static int emit_pixels110(char *line, size_t capacity, unsigned index, const struct Result *r) {
#if TB_SWDECODE_SAMPLE420_133
    if (index > 1 || r->frames > Frames || r->buf_frames > r->frames ||
        r->frames - r->buf_frames > 1 || (!r->buf_frames && r->buf_crc) ||
        r->us >= 40000000u) return -1;
    const char *s = r->stage ? r->stage : "skipped";
    const bool sbuf = !strcmp(s, "sbuf"), partial = r->frames != r->buf_frames;
    if ((sbuf && (!partial || r->error)) ||
        (partial && !sbuf && strcmp(s, "timeout") && strcmp(s, "snapshot") && strcmp(s, "thermal")))
        return -1;
    char ends[Frames*5 + 1], buf[Frames*5 + 1];
    unsigned previous = 0;
    uLong expected = 0;
    for (unsigned n = 0; n < r->frames; ++n) {
        const unsigned yuv = r->frame_end_us[n];
        if (yuv <= previous || yuv > r->us) return -1;
        digits110(ends + n*5, yuv);
        expected = crc32_combine(expected, clips[index].crc[n], Active);
        if (n+1 == r->buf_frames && expected != r->buf_crc) return -1;
        if (n < r->buf_frames) {
            previous = r->buf_end_us[n];
            if (previous <= yuv || previous > r->us) return -1;
            digits110(buf + n*5, previous);
        }
    }
    if (expected != r->crc) return -1;
    ends[5*r->frames] = buf[5*r->buf_frames] = '\0';
    return snprintf(line, capacity, ",\"ends36\":\"%s\",\"buf36\":\"%s\",\"buf_crc32\":%u",
                    ends, buf, r->buf_crc);
#else
    if (index > 1 || r->frames > Frames || r->rgb_frames > r->frames ||
        r->frames - r->rgb_frames > 1 || r->rgb_crc != hdPrefix108[index][r->rgb_frames] ||
        r->us >= 40000000u) return -1;
    const char *s = r->stage ? r->stage : "skipped";
    const bool rgba = !strcmp(s, "rgba"), partial = r->frames != r->rgb_frames;
    if ((rgba && (!partial || r->error)) ||
        (partial && !rgba && strcmp(s, "timeout") && strcmp(s, "snapshot") && strcmp(s, "thermal")))
        return -1;
    char ends[Frames*5 + 1], rgb[Frames*5 + 1];
    unsigned previous = 0;
    uLong expected = 0;
    for (unsigned n = 0; n < r->frames; ++n) {
        const unsigned yuv = r->frame_end_us[n];
        if (yuv <= previous || yuv > r->us) return -1;
        digits110(ends + n*5, yuv);
        expected = crc32_combine(expected, clips[index].crc[n], Active);
        if (n < r->rgb_frames) {
            previous = r->rgb_end_us[n];
            if (previous <= yuv || previous > r->us) return -1;
            digits110(rgb + n*5, previous);
        }
    }
    if (expected != r->crc) return -1;
    ends[5*r->frames] = rgb[5*r->rgb_frames] = '\0';
    return snprintf(line, capacity, ",\"ends36\":\"%s\",\"rgb36\":\"%s\",\"rgb_crc32\":%u",
                    ends, rgb, r->rgb_crc);
#endif
}
