// SPDX-License-Identifier: BSD-2-Clause-Patent
// One pinned JPEG and two 720p IDRs. The same process tests both image APIs.
// No decoder routing changes, external references, playback or audio.
#pragma once
#if TB_VIDEO_ASYNC || TB_VIDEO_COMPARE || TB_VIDEO_NEGOTIATION
#error "The synchronous color tests run alone"
#endif
#include <VideoToolbox/VideoToolbox.h>
#include "SourceColors27.h"

struct ColorRun {
    struct ColorCheck pixels;
    unsigned codec, stage, hardware;
    OSType wanted, actual;
    OSStatus status, property, submit, callback;
    VTDecodeInfoFlags input_flags, output_flags;
    unsigned calls, timing, image;
    bool submitted;
};

static void color_callback(void *context, void *source, OSStatus status, VTDecodeInfoFlags flags,
                           CVImageBufferRef image, CMTime pts, CMTime duration) {
    struct ColorRun *r = context;
    if (++r->calls != 1) return;
    r->callback = status;
    r->output_flags = flags;
    r->timing = (source == r ? 1u : 0u) |
        (CMTIME_IS_NUMERIC(pts) && pts.timescale > 0 && !pts.epoch && !pts.value ? 2u : 0u) |
        (CMTIME_IS_NUMERIC(duration) && duration.timescale > 0 && !duration.epoch &&
         CMTimeCompare(duration, CMTimeMake(1, 30)) == 0 ? 4u : 0u);
    r->image = image != NULL;
    if (status || flags & kVTDecodeInfo_FrameDropped || r->timing != 7 || !image ||
        CFGetTypeID(image) != CVPixelBufferGetTypeID()) return;
    r->actual = CVPixelBufferGetPixelFormatType(image);
    if (r->actual == r->wanted) color_pixels(image, r->wanted, r->codec, &r->pixels);
}

static void color_verdict(struct ColorRun *r) {
    if (r->submitted) {
        if (r->submit || r->input_flags & kVTDecodeInfo_FrameDropped) {
            r->stage = 6; r->status = r->submit; return;
        }
        if (r->calls != 1) { r->stage = 7; return; }
        if (r->callback || r->output_flags & kVTDecodeInfo_FrameDropped) {
            r->stage = 8; r->status = r->callback; return;
        }
        if (!r->image || r->timing != 7) { r->stage = 9; return; }
    }
    const struct ColorCheck *p = &r->pixels;
    if (p->lock) { r->stage = 11; r->status = p->lock; }
    else if (p->unlock) { r->stage = 12; r->status = p->unlock; }
    else if (!p->layout || p->checked != 48) r->stage = 10;
    else if (p->peak601 > 5 && p->peak709 > 5) r->stage = 13;
}

static OSStatus color_format(unsigned codec, CMVideoFormatDescriptionRef *format,
                             const uint8_t **data, size_t *length) {
    if (!codec) {
        *data = color_jpeg;
        *length = sizeof color_jpeg;
        return CMVideoFormatDescriptionCreate(NULL, kCMVideoCodecType_JPEG, 320, 192, NULL, format);
    }
    const struct tb_hd_clip *clip = NULL;
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k)
        if (tb_hd[k].codec == codec && tb_hd[k].w == 1280 && tb_hd[k].h == 720) clip = &tb_hd[k];
    const size_t count = codec == 264 ? 2 : 3;
    if (!clip || clip->offset[0] || clip->offset[count + TB_HD_COUNT] != clip->count)
        return kCMFormatDescriptionError_InvalidParameter;
    const uint8_t *params[3] = {0};
    size_t lengths[3] = {0};
    for (size_t i = 0; i <= count; ++i) {
        const unsigned a = clip->offset[i], b = clip->offset[i+1];
        if (b <= a || b > clip->count || b - a <= (i == count ? 4u : 1u))
            return kCMFormatDescriptionError_InvalidParameter;
        if (i < count) {
            params[i] = clip->data + a;
            lengths[i] = b - a;
        } else {
            *data = clip->data + a;
            *length = b - a;
        }
    }
    if (count == 2)
        return CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, count, params, lengths, 4, format);
    return CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, count, params, lengths, 4, NULL, format);
}

static const char *color_stop(struct Gate *gate, uint64_t start) {
    const char *s = recheck(gate);
    if (s) return s;
    return ((gate && gate->tick > 60) || tb_video_us(start) >= 6000000) ? "deadline" : NULL;
}

static void color_decode(struct ColorRun *r, bool software, struct Gate *gate, uint64_t start,
                         const char **stop) {
    CMVideoFormatDescriptionRef format = NULL;
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    VTDecompressionSessionRef session = NULL;
    CFNumberRef number = NULL;
    CFDictionaryRef attrs = NULL, spec = NULL;
    CFTypeRef hw = NULL;
    VTDecompressionOutputCallbackRecord observer = {color_callback, r};
    const CMSampleTimingInfo ti = {CMTimeMake(1, 30), kCMTimeZero, kCMTimeZero};
    const uint8_t *bytes = NULL;
    size_t size = 0;
    r->status = color_format(r->codec, &format, &bytes, &size);
    if (r->status || !format || !bytes || !size) { r->stage = 2; goto out; }
    r->status = CMBlockBufferCreateWithMemoryBlock(NULL, (void *)bytes, size, kCFAllocatorNull,
                                                    NULL, 0, size, 0, &block);
    if (r->status || !block) { r->stage = 3; goto out; }
    r->status = CMSampleBufferCreateReady(NULL, block, format, 1, 1, &ti, 1, &size, &sample);
    if (r->status || !sample) { r->stage = 3; goto out; }
    number = CFNumberCreate(NULL, kCFNumberSInt32Type, &r->wanted);
    if (number) attrs = tb_video_key(kCVPixelBufferPixelFormatTypeKey, number);
    if (software) spec = tb_video_key(kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder,
                                     kCFBooleanFalse);
    if (!attrs || (software && !spec)) { r->stage = 4; goto out; }
    if ((*stop = color_stop(gate, start))) { r->stage = 16; goto out; }
    r->status = VTDecompressionSessionCreate(NULL, format, spec, attrs, &observer, &session);
    if (r->status || !session) { r->stage = 5; goto out; }
    if ((*stop = color_stop(gate, start))) { r->stage = 16; goto out; }
    // No asynchronous or temporal processing flags. Consume any pixels
    // while the callback owns them. No image buffer is retained.
    r->submitted = true;
    r->submit = VTDecompressionSessionDecodeFrame(session, sample, 0, r, &r->input_flags);
    r->property = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                        NULL, &hw);
    if (!r->property && hw && CFGetTypeID(hw) == CFBooleanGetTypeID())
        r->hardware = CFBooleanGetValue((CFBooleanRef)hw) ? 2u : 1u;
out:
    if (session) { VTDecompressionSessionInvalidate(session); CFRelease(session); }
    if (hw) CFRelease(hw);
    if (attrs) CFRelease(attrs);
    if (spec) CFRelease(spec);
    if (number) CFRelease(number);
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
    if (format) CFRelease(format);
    if (r->submitted) color_verdict(r);
}

static bool color_report(struct Report *report, const struct ColorRun *r, const char *mode,
                         const struct Gate *gate, const char *skip, unsigned us) {
    if (report->size >= sizeof report->data) return false;
    char submission[40] = "null", property[12], host[96] = "null";
    if (r->submitted) {
        int n = snprintf(submission, sizeof submission, "[%d,%u]", r->submit, r->input_flags);
        if (n <= 0 || (size_t)n >= sizeof submission) return false;
    }
#if TARGET_OS_IOS
    uint32_t words[DeliveryWords];
    if (read_delivery(words)) {
        int n = snprintf(host, sizeof host, "[%u,%u,%u,%u,%u,%u,%u,%u]",
                         words[0], words[1], words[2], words[3], words[4], words[5], words[7], words[8]);
        if (n <= 0 || (size_t)n >= sizeof host) return false;
    }
#endif
    const struct ColorCheck *p = &r->pixels;
    const size_t room = sizeof report->data - report->size;
    int n = snprintf(report->data + report->size, room,
        "{\"probe\":\"colors\",\"platform\":\"" PLATFORM "\",\"mode\":\"%s\",\"codec\":%u,"
        "\"t\":%u,\"skip\":%s%s%s,\"us\":%u,\"stage\":%u,\"status\":%d,"
        "\"hw_status\":%s,\"hardware\":%s,\"submit\":%s,"
        "\"output\":[%u,%d,%u,%u,%u,%u],\"pixels\":[%u,%d,%d,%u,%u,%u],\"host\":%s}\n",
        mode, r->codec, gate ? gate->tick : 0, skip ? "\"" : "", skip ? skip : "null", skip ? "\"" : "",
        us, r->stage, r->status, json_status(property, r->submitted, r->property),
        r->hardware == 2 ? "true" : r->hardware == 1 ? "false" : "null", submission,
        r->calls, r->callback, r->output_flags, r->timing, r->image, r->actual, (unsigned)p->layout,
        p->lock, p->unlock, p->checked, p->peak601, p->peak709, host);
    if (n <= 0 || (size_t)n >= room) return false;
    report->size += (size_t)n;
    ++report->lines;
    return true;
}

static bool color_clips(struct Report *report, struct Gate *gate) {
    static const char *const names[] = {
        "imageio", "software-bgra", "auto-bgra", "auto-420v", "auto-bgra", "auto-bgra"
    };
    const uint64_t start = tb_video_clock();
    const char *stop = NULL;
    bool ok = true;
    for (unsigned i = 0; i < 6; ++i) {
        struct ColorRun r = {.codec = i < 4 ? 0 : 260 + i,
            .wanted = i == 3 ? kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange : kCVPixelFormatType_32BGRA};
        if (!stop) stop = color_stop(gate, start);
        if (stop) r.stage = 16;
        else if (!i) {
            color_imageio(&r.pixels);
            color_verdict(&r);
        } else color_decode(&r, i == 1, gate, start, &stop);
        if (!stop) stop = color_stop(gate, start);
        const unsigned us = tb_video_us(start);
        if (!stop && us >= 6000000) stop = "deadline";
        if (!color_report(report, &r, names[i], gate, stop, us)) return false;
        if (r.stage || stop) ok = false;
    }
    return ok;
}
