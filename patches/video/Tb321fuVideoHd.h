// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional 30-picture 720p/1080p runs. This file is included after the
// small-stream helpers, in the isolated HD variant only.
#pragma once
#include "Tb321fuVideoClips.h"
#include <string.h>

struct tb_hd_run {
    struct tb_video_run common;
    const struct tb_hd_clip *clip;
    uint32_t frame_us[TB_HD_COUNT];
    uint32_t crc_table[8][256];
    uint32_t running, callback_us;
};

static void tb_hd_init(struct tb_hd_run *hd) {
    for (uint32_t n = 0; n < 256; ++n) {
        uint32_t v = n;
        for (unsigned i = 0; i < 8; ++i)
            v = (v >> 1) ^ (0xedb88320u & (0u - (v & 1u)));
        hd->crc_table[0][n] = v;
    }
    for (unsigned j = 1; j < 8; ++j) {
        for (unsigned n = 0; n < 256; ++n) {
            const uint32_t v = hd->crc_table[j-1][n];
            hd->crc_table[j][n] = (v >> 8) ^ hd->crc_table[0][v & 255];
        }
    }
    hd->running = UINT32_MAX;
}

// Eight bytes per iteration, using unaligned-safe loads. Both supported
// widths are multiples of eight. Host and target are little-endian arm64.
static inline uint32_t tb_hd_crc4(const uint32_t t[8][256], uint32_t v) {
    return t[7][v & 255] ^ t[6][(v >> 8) & 255] ^ t[5][(v >> 16) & 255] ^ t[4][v >> 24];
}

// Compute a frame CRC and a continuous clip CRC without reading row padding.
// The only data come from the sample buffer created from the pinned stream.
static int tb_hd_pixels(struct tb_hd_run *hd, CVImageBufferRef image) {
    const struct tb_video_api *a = hd->common.a;
    uint32_t frame = UINT32_MAX, all = hd->running;
    for (unsigned p = 0; p < 2; ++p) {
        const size_t width = hd->clip->w, height = hd->clip->h >> p;
        const uint8_t *plane = a->CVPixelBufferGetBaseAddressOfPlane(image, p);
        const size_t stride = a->CVPixelBufferGetBytesPerRowOfPlane(image, p);
        if (!plane || stride < width || stride > 16384 ||
            a->CVPixelBufferGetWidthOfPlane(image,p) != (width >> p) ||
            a->CVPixelBufferGetHeightOfPlane(image,p) != height) return 0;
        for (size_t row = 0; row < height; ++row) {
            const uint8_t *src = plane + stride * row;
            const uint32_t (*t)[256] = hd->crc_table;
            for (size_t i = 0; i < width; i += 8) {
                uint32_t a32, b32;
                memcpy(&a32, src+i, 4);
                memcpy(&b32, src+i+4, 4);
                const uint32_t high = t[3][b32 & 255] ^ t[2][(b32 >> 8) & 255] ^
                                      t[1][(b32 >> 16) & 255] ^ t[0][b32 >> 24];
                frame = high ^ tb_hd_crc4(t, frame ^ a32);
                all = high ^ tb_hd_crc4(t, all ^ a32);
            }
        }
    }
    hd->running = all;
    return (~frame == hd->clip->frame_crc[hd->common.frames]) ? 1 : -1;
}

static void tb_hd_output(void *ctx, void *frame_ref, OSStatus status,
                         VTDecodeInfoFlags flags, CVImageBufferRef image,
                         CMTime pts, CMTime duration) {
    (void)duration;
    struct tb_hd_run *hd = ctx;
    struct tb_video_run *run = &hd->common;
    const struct tb_video_api *a = run->a;
    run->callbacks++;
    if (run->stage) return;
    if (status || (flags & kVTDecodeInfo_FrameDropped) || !image) {
        tb_video_fail(run, 9, status);
        return;
    }
    if (run->frames >= TB_HD_COUNT || frame_ref != run || !CMTIME_IS_NUMERIC(pts) ||
        pts.timescale <= 0 || pts.epoch || pts.value < 0 || pts.value > INT64_MAX/30 ||
        pts.value*30 != (int64_t)pts.timescale*run->frames) {
        tb_video_fail(run, 10, 0);
        return;
    }
    if (a->CVPixelBufferGetPixelFormatType(image) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        a->CVPixelBufferGetWidth(image) != hd->clip->w ||
        a->CVPixelBufferGetHeight(image) != hd->clip->h ||
        a->CVPixelBufferGetPlaneCount(image) != 2) {
        tb_video_fail(run, 11, (int32_t)a->CVPixelBufferGetPixelFormatType(image));
        return;
    }
    const uint64_t start = tb_video_clock();
    CVReturn rc = a->CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) {
        tb_video_fail(run, 12, rc);
        return;
    }
    const int ok = tb_hd_pixels(hd, image);
    rc = a->CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    const uint32_t us = tb_video_us(start);
    if (UINT32_MAX - hd->callback_us < us) tb_video_fail(run, 14, 0);
    else hd->callback_us += us;
    if (rc || !ok) tb_video_fail(run, 13, rc);
    else if (ok < 0) tb_video_fail(run, 15, 0);
    else run->frames++;
}

static void tb_hd_decode(struct tb_hd_run *hd, uint64_t started) {
    struct tb_video_run *run = &hd->common;
    const struct tb_video_api *a = run->a;
    const struct tb_hd_clip *clip = hd->clip;
    const uint64_t start = tb_video_clock();
    const unsigned n = clip->codec == 264 ? 2u : 3u;
    if (!((clip->w == 1280 && clip->h == 720) || (clip->w == 1920 && clip->h == 1080)) ||
        !(clip->codec == 264 || clip->codec == 265) || clip->offset[0] != 0 ||
        clip->offset[n+TB_HD_COUNT] != clip->count) {
        tb_video_fail(run, 3, 0);
        return;
    }
    const uint8_t *params[3] = {0};
    size_t lengths[3] = {0};
    for (unsigned i = 0; i < n+TB_HD_COUNT; ++i) {
        const uint32_t first = clip->offset[i], end = clip->offset[i+1];
        if (end <= first || end > clip->count || end-first <= (i < n ? 1u : 4u)) {
            tb_video_fail(run, 3, 0);
            return;
        }
        if (i < n) {
            params[i] = clip->data + first;
            lengths[i] = end - first;
        }
    }
    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef session = NULL;
    VTDecompressionOutputCallbackRecord out = {tb_hd_output, hd};
    const int32_t type = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    CFNumberRef number = NULL;
    CFDictionaryRef attr = NULL, spec = NULL;
    OSStatus rc;
    if (n == 2 && a->CMVideoFormatDescriptionCreateFromH264ParameterSets) {
        rc = a->CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, n, params, lengths, 4, &format);
    } else if (n == 3 && a->CMVideoFormatDescriptionCreateFromHEVCParameterSets) {
        rc = a->CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, n, params, lengths, 4, NULL, &format);
    } else {
        tb_video_fail(run, 2, 0);
        return;
    }
    if (rc || !format) {
        tb_video_fail(run, 3, rc);
        goto cleanup;
    }
    number = CFNumberCreate(NULL, kCFNumberSInt32Type, &type);
    if (number) attr = tb_video_key(*a->kCVPixelBufferPixelFormatTypeKey, number);
    if (!attr) {
        tb_video_fail(run, 4, 0);
        goto cleanup;
    }
    if (a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder &&
        *a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder)
        spec = tb_video_key(*a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder,
                            kCFBooleanTrue);
    rc = a->VTDecompressionSessionCreate(NULL, format, spec, attr, &out, &session);
    run->init_us = tb_video_us(start);
    if (rc || !session) {
        tb_video_fail(run, 5, rc);
        goto cleanup;
    }
    for (unsigned i = 0; i < TB_HD_COUNT && !run->stage; ++i) {
        // Do not start further frames after the time budget. No busy waiting.
        if (tb_video_clock() - started > 20000000000ull || tb_video_clock() - start > 6000000000ull) {
            tb_video_fail(run, 16, 0);
            break;
        }
        const uint32_t first = clip->offset[n+i], end = clip->offset[n+i+1];
        const uint32_t before = run->decode_us;
        tb_video_submit(run, session, format, clip->data+first, end-first);
        hd->frame_us[i] = run->decode_us - before;
    }
    if (a->VTSessionCopyProperty && a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder &&
        *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) {
        CFTypeRef value = NULL;
        rc = a->VTSessionCopyProperty(session, *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                      NULL, &value);
        if (!rc && value && CFGetTypeID(value) == CFBooleanGetTypeID())
            run->hw = CFBooleanGetValue((CFBooleanRef)value) ? 2u : 1u;
        if (value) CFRelease(value);
    }
    if (run->frames != TB_HD_COUNT || ~hd->running != clip->all_crc) tb_video_fail(run, 15, 0);
cleanup:
    if (session) {
        a->VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    if (spec) CFRelease(spec);
    if (attr) CFRelease(attr);
    if (number) CFRelease(number);
    if (format) CFRelease(format);
}

static void tb_video_hd(const struct tb_video_api *api, int error,
                        void (*emit)(void *, const char *), void *ctx) {
    const uint64_t started = tb_video_clock();
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        struct tb_hd_run hd = {.clip = &tb_hd[k], .common = {.a=api, .codec=tb_hd[k].codec}};
        struct tb_video_run *run = &hd.common;
        tb_hd_init(&hd);
        if (error) tb_video_fail(run, (unsigned)error, 0);
        else if (tb_video_clock() - started > 20000000000ull) tb_video_fail(run, 16, 0);
        else tb_hd_decode(&hd, started);
        for (unsigned i = 1; i < TB_HD_COUNT; ++i) {
            const uint32_t v = hd.frame_us[i];
            unsigned j = i;
            while (j && hd.frame_us[j-1] > v) {
                hd.frame_us[j] = hd.frame_us[j-1];
                --j;
            }
            hd.frame_us[j] = v;
        }
        char line[116];
        int len = snprintf(line, sizeof line, "M2A_TVP %u %u %u %d %u %u %u %u %u %u %u %u %u",
                           run->codec, hd.clip->w, run->stage, run->status, run->hw, run->frames,
                           ~hd.running, run->init_us, run->decode_us, hd.callback_us,
                           hd.frame_us[14], hd.frame_us[28], run->maximum_us);
        if (len > 0 && (size_t)len < sizeof line) emit(ctx, line);
    }
}
