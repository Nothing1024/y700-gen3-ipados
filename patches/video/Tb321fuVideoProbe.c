// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed user space diagnostic. Fixed in-memory streams only, no renderer,
// audio, streams from applications, file input, networking, or user data.
#include "Tb321fuVideoProbe.h"
#include "Tb321fuVideoPixels.h"
#include "Tb321fuVideoSamples.h"
#include <CoreFoundation/CoreFoundation.h>
#include <VideoToolbox/VTDecompressionProperties.h>
#include <VideoToolbox/VTDecompressionSession.h>
#include <dlfcn.h>
#include <stdio.h>
#include <time.h>

// The pinned iOS 17 link SDK is minimal. Compile against Apple declarations
// and use the system's public frameworks if present. Unknowns are reported.
#define TB_VIDEO_API(X) \
    X(cm, CMBlockBufferCreateWithMemoryBlock) \
    X(cm, CMSampleBufferCreateReady) \
    X(cv, CVPixelBufferGetWidth) \
    X(cv, CVPixelBufferGetHeight) \
    X(cv, CVPixelBufferGetPixelFormatType) \
    X(cv, CVPixelBufferGetPlaneCount) \
    X(cv, CVPixelBufferGetWidthOfPlane) \
    X(cv, CVPixelBufferGetHeightOfPlane) \
    X(cv, CVPixelBufferLockBaseAddress) \
    X(cv, CVPixelBufferUnlockBaseAddress) \
    X(cv, CVPixelBufferGetBaseAddressOfPlane) \
    X(cv, CVPixelBufferGetBytesPerRowOfPlane) \
    X(cv, kCVPixelBufferPixelFormatTypeKey) \
    X(vt, VTDecompressionSessionCreate) \
    X(vt, VTDecompressionSessionDecodeFrame) \
    X(vt, VTDecompressionSessionInvalidate)
#define TB_VIDEO_OPTS(X) \
    X(cm, CMVideoFormatDescriptionCreateFromH264ParameterSets) \
    X(cm, CMVideoFormatDescriptionCreateFromHEVCParameterSets) \
    X(vt, VTSessionCopyProperty) \
    X(vt, kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) \
    X(vt, kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder)

struct tb_video_api {
    void *cm, *cv, *vt;
#define TB_VIDEO_FIELD(f, name) __typeof__(&name) name;
    TB_VIDEO_API(TB_VIDEO_FIELD)
    TB_VIDEO_OPTS(TB_VIDEO_FIELD)
#undef TB_VIDEO_FIELD
};

static int tb_video_open(struct tb_video_api *a) {
#define TB_VIDEO_FRAMEWORK(name) dlopen("/System/Library/Frameworks/" #name ".framework/" #name, RTLD_LOCAL | RTLD_LAZY)
    a->cm = TB_VIDEO_FRAMEWORK(CoreMedia);
    a->cv = TB_VIDEO_FRAMEWORK(CoreVideo);
    a->vt = TB_VIDEO_FRAMEWORK(VideoToolbox);
#undef TB_VIDEO_FRAMEWORK
    if (!a->cm || !a->cv || !a->vt) return 1;
#define TB_VIDEO_LOOKUP(f, name) a->name = (__typeof__(&name))dlsym(a->f, #name);
    TB_VIDEO_API(TB_VIDEO_LOOKUP)
    TB_VIDEO_OPTS(TB_VIDEO_LOOKUP)
#undef TB_VIDEO_LOOKUP
#define TB_VIDEO_NEED(f, name) if (!a->name) return 2;
    TB_VIDEO_API(TB_VIDEO_NEED)
#undef TB_VIDEO_NEED
    return *a->kCVPixelBufferPixelFormatTypeKey ? 0 : 2;
}
#undef TB_VIDEO_API
#undef TB_VIDEO_OPTS

struct tb_video_run {
    const struct tb_video_api *a;
    unsigned codec, stage, hw, frames, callbacks;
    int32_t status;
    uint32_t init_us, decode_us, maximum_us;
    struct tb_video_pixels pixels;
};

static uint64_t tb_video_clock(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
}

static uint32_t tb_video_us(uint64_t start) {
    const uint64_t ns = tb_video_clock() - start;
    return ns / 1000 >= UINT32_MAX ? UINT32_MAX : (uint32_t)((ns + 999) / 1000);
}

static void tb_video_fail(struct tb_video_run *run, unsigned stage, int32_t status) {
    if (run->stage == 0) {
        run->stage = stage;
        run->status = status;
    }
}

static void tb_video_output(void *ctx, void *frame_ref, OSStatus status,
                            VTDecodeInfoFlags flags, CVImageBufferRef image,
                            CMTime pts, CMTime duration) {
    (void)duration;
    struct tb_video_run *run = ctx;
    const struct tb_video_api *a = run->a;
    run->callbacks++;
    if (run->stage) return;
    if (status || (flags & kVTDecodeInfo_FrameDropped) || !image) {
        tb_video_fail(run, 9, status);
        return;
    }
    if (run->frames >= TB_VIDEO_FRAMES || frame_ref != run ||
        !CMTIME_IS_NUMERIC(pts) || pts.timescale <= 0 || pts.epoch != 0 ||
        pts.value < 0 || pts.value > INT64_MAX / 30 ||
        pts.value * 30 != (int64_t)pts.timescale * run->frames) {
        tb_video_fail(run, 10, 0);
        return;
    }
    if (a->CVPixelBufferGetPixelFormatType(image) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        a->CVPixelBufferGetWidth(image) != TB_VIDEO_W ||
        a->CVPixelBufferGetHeight(image) != TB_VIDEO_H ||
        a->CVPixelBufferGetPlaneCount(image) != 2 ||
        a->CVPixelBufferGetWidthOfPlane(image, 0) != TB_VIDEO_W ||
        a->CVPixelBufferGetWidthOfPlane(image, 1) != TB_VIDEO_W/2 ||
        a->CVPixelBufferGetHeightOfPlane(image, 0) != TB_VIDEO_H ||
        a->CVPixelBufferGetHeightOfPlane(image, 1) != TB_VIDEO_H/2) {
        tb_video_fail(run, 11, (int32_t)a->CVPixelBufferGetPixelFormatType(image));
        return;
    }
    CVReturn rc = a->CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) {
        tb_video_fail(run, 12, rc);
        return;
    }
    const int ok = tb_video_pixels_read(&run->pixels, run->frames,
            a->CVPixelBufferGetBaseAddressOfPlane(image, 0), a->CVPixelBufferGetBytesPerRowOfPlane(image, 0),
            a->CVPixelBufferGetBaseAddressOfPlane(image, 1), a->CVPixelBufferGetBytesPerRowOfPlane(image, 1));
    rc = a->CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (!ok || rc) {
        tb_video_fail(run, 13, rc);
        return;
    }
    run->frames++;
}

static void tb_video_submit(struct tb_video_run *run, VTDecompressionSessionRef session,
                            CMVideoFormatDescriptionRef format, const uint8_t *bytes, size_t size) {
    const struct tb_video_api *a = run->a;
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    const unsigned frame = run->frames;
    const CMSampleTimingInfo timing = {
        {1, 30, kCMTimeFlags_Valid, 0}, {frame, 30, kCMTimeFlags_Valid, 0},
        {frame, 30, kCMTimeFlags_Valid, 0}
    };
    // The immutable test data are static and outlive every session.
    OSStatus rc = a->CMBlockBufferCreateWithMemoryBlock(NULL, (void *)bytes, size, kCFAllocatorNull,
                                                         NULL, 0, size, 0, &block);
    if (rc || !block) tb_video_fail(run, 6, rc);
    if (!run->stage) {
        rc = a->CMSampleBufferCreateReady(NULL, block, format, 1, 1, &timing, 1, &size, &sample);
        if (rc || !sample) tb_video_fail(run, 7, rc);
    }
    if (!run->stage) {
        VTDecodeInfoFlags flags = 0;
        const uint64_t start = tb_video_clock();
        // Zero flags request synchronous output, without temporal reordering.
        rc = a->VTDecompressionSessionDecodeFrame(session, sample, 0, run, &flags);
        const uint32_t us = tb_video_us(start);
        if (us > run->maximum_us) run->maximum_us = us;
        if (UINT32_MAX - run->decode_us < us) tb_video_fail(run, 14, 0);
        else run->decode_us += us;
        if (rc || (flags & kVTDecodeInfo_FrameDropped)) tb_video_fail(run, 8, rc);
        if (run->callbacks != frame + 1 || run->frames != frame + 1) tb_video_fail(run, 10, 0);
    }
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
}

static CFDictionaryRef tb_video_key(CFStringRef key, CFTypeRef value) {
    const void *keys[] = {key};
    const void *values[] = {value};
    return CFDictionaryCreate(NULL, keys, values, 1, &kCFTypeDictionaryKeyCallBacks,
                              &kCFTypeDictionaryValueCallBacks);
}

static void tb_video_decode(struct tb_video_run *run) {
    const struct tb_video_api *a = run->a;
    const uint64_t start = tb_video_clock();
    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef session = NULL;
    VTDecompressionOutputCallbackRecord out = {tb_video_output, run};
    const int32_t type = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    CFNumberRef number = NULL;
    CFDictionaryRef attr = NULL, spec = NULL;
    OSStatus rc = 0;
    if (run->codec == 264 && a->CMVideoFormatDescriptionCreateFromH264ParameterSets) {
        const uint8_t *sps[] = {tb_video_264_0, tb_video_264_1};
        const size_t lens[] = {sizeof tb_video_264_0, sizeof tb_video_264_1};
        rc = a->CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, 2, sps, lens, 4, &format);
    } else if (run->codec == 265 && a->CMVideoFormatDescriptionCreateFromHEVCParameterSets) {
        const uint8_t *vps[] = {tb_video_265_0, tb_video_265_1, tb_video_265_2};
        const size_t lens[] = {sizeof tb_video_265_0, sizeof tb_video_265_1, sizeof tb_video_265_2};
        rc = a->CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, 3, vps, lens, 4, NULL, &format);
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
        *a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder) {
        spec = tb_video_key(*a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder,
                            kCFBooleanTrue);
    }
    rc = a->VTDecompressionSessionCreate(NULL, format, spec, attr, &out, &session);
    run->init_us = tb_video_us(start);
    if (rc || !session) {
        tb_video_fail(run, 5, rc);
        goto cleanup;
    }
#define TB_VIDEO_FRAME(x) if (!run->stage) tb_video_submit(run, session, format, x, sizeof x)
    if (run->codec == 264) {
        TB_VIDEO_FRAME(tb_video_264_2);
        TB_VIDEO_FRAME(tb_video_264_3);
        TB_VIDEO_FRAME(tb_video_264_4);
    } else {
        TB_VIDEO_FRAME(tb_video_265_3);
        TB_VIDEO_FRAME(tb_video_265_4);
        TB_VIDEO_FRAME(tb_video_265_5);
    }
#undef TB_VIDEO_FRAME
    if (a->VTSessionCopyProperty && a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder &&
        *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) {
        CFTypeRef value = NULL;
        rc = a->VTSessionCopyProperty(session, *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                      NULL, &value);
        if (!rc && value && CFGetTypeID(value) == CFBooleanGetTypeID())
            run->hw = CFBooleanGetValue((CFBooleanRef)value) ? 2u : 1u;
        if (value) CFRelease(value);
    }
    if (run->frames != TB_VIDEO_FRAMES ||
        run->pixels.samples != TB_VIDEO_W * TB_VIDEO_H * 3 / 2 * TB_VIDEO_FRAMES ||
        run->pixels.max_abs > 3 ||
        run->pixels.hash != (run->codec == 264 ? TB_VIDEO_HASH_264 : TB_VIDEO_HASH_265))
        tb_video_fail(run, 15, 0);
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

void tb_video_probe(void (*emit)(void *ctx, const char *line), void *ctx) {
    if (!emit) return;
    struct tb_video_api api = {0};
    const int stage = tb_video_open(&api);
    for (unsigned codec = 264; codec <= 265; codec++) {
        struct tb_video_run run = {
            .a = &api, .codec = codec, .stage = (unsigned)stage, .pixels = {.hash = 2166136261u}
        };
        if (!stage) tb_video_decode(&run);
        char line[116];
        const int n = snprintf(line, sizeof line, "M2A_TVD %u %u %d %u %u %u %u %u %u %u %u",
            codec, run.stage, run.status, run.hw, run.frames, run.pixels.samples, run.pixels.max_abs,
            run.pixels.hash, run.init_us, run.decode_us, run.maximum_us);
        if (n > 0 && (size_t)n < sizeof line) emit(ctx, line);
    }
    if (api.vt) dlclose(api.vt);
    if (api.cv) dlclose(api.cv);
    if (api.cm) dlclose(api.cm);
}
