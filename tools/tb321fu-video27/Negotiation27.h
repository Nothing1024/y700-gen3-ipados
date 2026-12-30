// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two fixed, silent 720p clips. Test default format negotiation and preroll
// independently. No asynchronous decode, temporal reordering or display.
#pragma once

#if TB_VIDEO_ASYNC || TB_VIDEO_COMPARE
#error "The synchronous negotiation comparison is its own workload"
#endif

struct NegotiatedStep {
    OSStatus submit, status;
    VTDecodeInfoFlags flags, callbackFlags;
    unsigned callbacks, image, timing, format, verified;
};

struct Negotiation {
    struct tb_hd_run verifier;
    struct NegotiatedStep steps[2];
    unsigned submitted;
    bool preroll;
    const char *skip;
#if TB_VIDEO_POOL_ORDER
    bool readPool, attempted;
    OSStatus poolStatus;
    unsigned poolKind;
#endif
#if TB_VIDEO_LAYOUT
    bool queriedHardware, layoutOverflow;
    OSStatus hardwareStatus;
    char layout[640];
#if TB_VIDEO_ATTRS
    char evidence[256];
#endif
#endif
};

#if TB_VIDEO_LAYOUT
static void layout_after(struct Negotiation *, VTDecompressionSessionRef, struct Gate *, uint64_t);
#endif

static bool negotiation_bad_flags(VTDecodeInfoFlags flags) {
#if TB_VIDEO_POOL_ORDER
    // Synchronous output only. Reject async, dropped, interrupted and unknown bits.
    return (flags & ~kVTDecodeInfo_ImageBufferModifiable) != 0;
#else
    return (flags & kVTDecodeInfo_FrameDropped) != 0;
#endif
}

static bool negotiation_time(CMTime t, unsigned index) {
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch && t.value >= 0 &&
        t.value <= INT64_MAX/30 && t.value * 30 == (int64_t)t.timescale * index;
}

// The public synchronous API delivers the callback before DecodeFrame
// returns. Track the submitted sample index even when the IDR has no image.
static void negotiation_output(void *context, void *source, OSStatus status,
                               VTDecodeInfoFlags flags, CVImageBufferRef image,
                               CMTime pts, CMTime duration) {
    struct Negotiation *n = context;
    struct tb_video_run *run = &n->verifier.common;
    const struct tb_video_api *a = run->a;
    if (!n->submitted || n->submitted > 2) { tb_video_fail(run, 10, 0); return; }
    const unsigned index = n->submitted - 1;
    struct NegotiatedStep *s = &n->steps[index];
    if (++s->callbacks != 1) { tb_video_fail(run, 10, 0); return; }
    s->status = status;
    s->callbackFlags = flags;
    s->image = image != NULL;
    s->timing = (source == s ? 1u : 0u) | (negotiation_time(pts, index) ? 2u : 0u) |
                (negotiation_time(duration, 1) ? 4u : 0u);
    if (status || negotiation_bad_flags(flags)) { tb_video_fail(run, 9, status); return; }
    if (s->timing != 7) { tb_video_fail(run, 10, 0); return; }
    if (n->preroll && index == 0) {
        if (image) tb_video_fail(run, 9, 0);
        return;
    }
    if (!image) { tb_video_fail(run, 9, 0); return; }
    s->format = a->CVPixelBufferGetPixelFormatType(image);
    if (s->format != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        a->CVPixelBufferGetWidth(image) != 1280 || a->CVPixelBufferGetHeight(image) != 720 ||
        a->CVPixelBufferGetPlaneCount(image) != 2) {
        tb_video_fail(run, 11, (int32_t)s->format);
        return;
    }
    CVReturn rc = a->CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) { tb_video_fail(run, 12, rc); return; }
    // tb_hd_pixels uses common.frames as an index into the reference CRC
    // array. Verified output is counted exclusively by the step flags.
    run->frames = index;
    const int ok = tb_hd_pixels(&n->verifier, image);
    rc = a->CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc || !ok) tb_video_fail(run, 13, rc);
    else if (ok < 0) tb_video_fail(run, 15, 0);
    else s->verified = 1;
}

static bool negotiation_stop(struct Negotiation *n, struct Gate *gate, uint64_t start);

static void negotiation_submit(struct Negotiation *n, VTDecompressionSessionRef session,
                               CMVideoFormatDescriptionRef format, const uint8_t *bytes, size_t size,
                               __unused struct Gate *gate, __unused uint64_t start) {
    struct tb_video_run *run = &n->verifier.common;
    const struct tb_video_api *a = run->a;
    const unsigned index = n->submitted;
    if (index >= 2) { tb_video_fail(run, 10, 0); return; }
    struct NegotiatedStep *s = &n->steps[index];
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    const CMSampleTimingInfo timing = {
        {1, 30, kCMTimeFlags_Valid, 0}, {index, 30, kCMTimeFlags_Valid, 0},
        {index, 30, kCMTimeFlags_Valid, 0}
    };
    OSStatus rc = a->CMBlockBufferCreateWithMemoryBlock(NULL, (void *)bytes, size, kCFAllocatorNull,
                                                         NULL, 0, size, 0, &block);
    if (rc || !block) tb_video_fail(run, 6, rc);
    if (!run->stage) {
        rc = a->CMSampleBufferCreateReady(NULL, block, format, 1, 1, &timing, 1, &size, &sample);
        if (rc || !sample) tb_video_fail(run, 7, rc);
    }
#if TB_VIDEO_POOL_ORDER
    if (!run->stage) (void)negotiation_stop(n, gate, start);
#endif
    if (!run->stage) {
        const VTDecodeFrameFlags options = n->preroll && !index ? kVTDecodeFrame_DoNotOutputFrame : 0;
        ++n->submitted;
        s->submit = a->VTDecompressionSessionDecodeFrame(session, sample, options, s, &s->flags);
        if (s->submit || negotiation_bad_flags(s->flags)) tb_video_fail(run, 8, s->submit);
        if (s->callbacks != 1) tb_video_fail(run, 10, 0);
    }
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
}

static bool negotiation_stop(struct Negotiation *n, struct Gate *gate, uint64_t start) {
    const char *reason = recheck(gate);
    if (!reason && tb_video_clock() - start >= 10000000000ull) reason = "deadline";
    if (!reason) return false;
    n->skip = reason;
#if TB_VIDEO_POOL_ORDER
    if (n->submitted) return true; // Keep the actual callback result even on a late return.
#endif
    tb_video_fail(&n->verifier.common, 16, 0);
    return true;
}

static void negotiate_session(struct Negotiation *n, const struct tb_hd_clip *clip,
                              bool fixed, struct Gate *gate, uint64_t start) {
    struct tb_video_run *run = &n->verifier.common;
    const struct tb_video_api *a = run->a;
    if (negotiation_stop(n, gate, start)) return;
    if (!clip || clip->codec != run->codec || clip->w != 1280 || clip->h != 720) {
        tb_video_fail(run, 3, 0); return;
    }
    n->verifier.clip = clip;
    tb_hd_init(&n->verifier);
    const unsigned count = clip->codec == 264 ? 2u : 3u;
    const uint8_t *params[3] = {0};
    size_t lengths[3] = {0};
    if (clip->offset[0] != 0 || clip->offset[count + TB_HD_COUNT] != clip->count) {
        tb_video_fail(run, 3, 0); return;
    }
    for (unsigned i = 0; i < count + 2; ++i) {
        const uint32_t first = clip->offset[i], end = clip->offset[i + 1];
        if (end <= first || end > clip->count || end - first <= (i < count ? 1u : 4u)) {
            tb_video_fail(run, 3, 0); return;
        }
        if (i < count) {
            params[i] = clip->data + first;
            lengths[i] = end - first;
        }
    }

    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef session = NULL;
    VTDecompressionOutputCallbackRecord observer = {negotiation_output, n};
    const int32_t type = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    CFNumberRef number = NULL;
    CFDictionaryRef attrs = NULL;
    OSStatus rc;
    if (count == 2 && a->CMVideoFormatDescriptionCreateFromH264ParameterSets)
        rc = a->CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, count, params, lengths, 4, &format);
    else if (count == 3 && a->CMVideoFormatDescriptionCreateFromHEVCParameterSets)
        rc = a->CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, count, params, lengths, 4, NULL, &format);
    else { tb_video_fail(run, 2, 0); return; }
    if (rc || !format) { tb_video_fail(run, 3, rc); goto out; }
    if (fixed) {
        number = CFNumberCreate(NULL, kCFNumberSInt32Type, &type);
        if (number) attrs = tb_video_key(*a->kCVPixelBufferPixelFormatTypeKey, number);
        if (!attrs) { tb_video_fail(run, 4, 0); goto out; }
    }
    if (negotiation_stop(n, gate, start)) goto out;
    rc = a->VTDecompressionSessionCreate(NULL, format, NULL, attrs, &observer, &session);
    if (rc || !session) { tb_video_fail(run, 5, rc); goto out; }
#if TB_VIDEO_POOL_ORDER
    // Same gates and session configuration in both arms. The only intervention
    // is to copy the pool property, check the object's type and release it.
    if (negotiation_stop(n, gate, start)) goto out;
#if !TB_VIDEO_LAYOUT
    if (n->readPool) {
        CFTypeRef value = NULL;
        n->attempted = true;
        n->poolStatus = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_PixelBufferPool, NULL, &value);
        if (!n->poolStatus && value)
            n->poolKind = CFGetTypeID(value) == CVPixelBufferPoolGetTypeID() ? 1u : 2u;
        if (value) CFRelease(value);
    }
#endif
#endif
    for (unsigned i = 0; i < 2 && !run->stage; ++i) {
        if (negotiation_stop(n, gate, start)) break;
        const unsigned first = clip->offset[count + i], end = clip->offset[count + i + 1];
        negotiation_submit(n, session, format, clip->data + first, end - first, gate, start);
#if TB_VIDEO_POOL_ORDER
        break; // One IDR per session. Never request hidden or deferred output.
#endif
    }
#if TB_VIDEO_POOL_ORDER
    if (!n->submitted || negotiation_stop(n, gate, start)) goto out;
#endif
#if TB_VIDEO_LAYOUT
    // No optional queries after an unrelated API error or access denial.
    if (n->steps[0].submit || (n->steps[0].status && n->steps[0].status != -12911) ||
        (run->status && run->status != -12911)) goto out;
#endif
    if (!n->skip && a->VTSessionCopyProperty &&
        a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder &&
        *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) {
        CFTypeRef value = NULL;
        rc = a->VTSessionCopyProperty(session, *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                      NULL, &value);
#if TB_VIDEO_LAYOUT
        n->queriedHardware = true;
        n->hardwareStatus = rc;
#endif
        if (!rc && value && CFGetTypeID(value) == CFBooleanGetTypeID())
            run->hw = CFBooleanGetValue((CFBooleanRef)value) ? 2u : 1u;
        if (value) CFRelease(value);
    }
#if TB_VIDEO_LAYOUT
    layout_after(n, session, gate, start);
#endif
out:
    if (session) { a->VTDecompressionSessionInvalidate(session); CFRelease(session); }
    if (attrs) CFRelease(attrs);
    if (number) CFRelease(number);
    if (format) CFRelease(format);
}

static int negotiation_step_json(char *dst, size_t size, const struct NegotiatedStep *s) {
    return snprintf(dst, size, "[%d,%u,%u,%d,%u,%u,%u,%u,%u]", (int)s->submit, (unsigned)s->flags,
                    s->callbacks, (int)s->status, (unsigned)s->callbackFlags, s->image, s->timing,
                    s->format, s->verified);
}

#if TB_VIDEO_LAYOUT
#include "Layout62.h"
#elif TB_VIDEO_POOL_ORDER
#include "PoolOrder46.h"
#else
static bool negotiation_report(struct Report *report, const struct Negotiation *n, const char *mode,
                                const struct Gate *gate) {
    char steps[2][128] = {{0}}, host[96] = "null";
    if (n->submitted > 2 || report->size >= sizeof report->data) return false;
    for (unsigned i = 0; i < n->submitted; ++i) {
        int count = negotiation_step_json(steps[i], sizeof steps[i], &n->steps[i]);
        if (count <= 0 || (size_t)count >= sizeof steps[i]) return false;
    }
#if TARGET_OS_IOS
    uint32_t words[DeliveryWords];
    if (read_delivery(words)) {
        // Per-boot totals, not attributable to the current client alone.
        int count = snprintf(host, sizeof host, "[%u,%u,%u,%u,%u,%u,%u,%u]",
                             words[0], words[1], words[2], words[3], words[4], words[5], words[7], words[8]);
        if (count <= 0 || (size_t)count >= sizeof host) return false;
    }
#endif
    const struct tb_video_run *run = &n->verifier.common;
    const size_t room = sizeof report->data - report->size;
    int length = snprintf(report->data + report->size, room,
        "{\"probe\":\"negotiation\",\"platform\":\"" PLATFORM "\",\"mode\":\"%s\",\"codec\":%u,"
        "\"t\":%u,\"hardware\":%s,\"stage\":%u,\"status\":%d,\"skip\":%s%s%s,"
        "\"steps\":[%s%s%s],\"host\":%s}\n",
        mode, run->codec, gate ? gate->tick : 0, run->hw == 2 ? "true" : run->hw == 1 ? "false" : "null",
        run->stage, run->status, n->skip ? "\"" : "", n->skip ? n->skip : "null", n->skip ? "\"" : "",
        steps[0], n->submitted == 2 ? "," : "", steps[1], host);
    if (length <= 0 || (size_t)length >= room) return false;
    report->size += (size_t)length;
    ++report->lines;
    return true;
}

static bool negotiate_clips(struct Report *report, struct Gate *gate) {
    static const char *const names[] = {"auto", "420v", "auto-preroll", "420v-preroll"};
    const uint64_t start = tb_video_clock();
    struct tb_video_api api = {0};
    const int error = recheck(gate) ? 16 : tb_video_open(&api);
    bool ok = true;
    for (unsigned mode = 0; mode < 4; ++mode) {
        for (unsigned codec = 264; codec <= 265; ++codec) {
            struct Negotiation n = {.preroll = mode >= 2};
            struct tb_video_run *run = &n.verifier.common;
            run->a = &api;
            run->codec = codec;
            const struct tb_hd_clip *clip = NULL;
            for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
                if (tb_hd[k].h == 720 && tb_hd[k].codec == codec) clip = &tb_hd[k];
            }
            if (error && error != 16) tb_video_fail(run, (unsigned)error, 0);
            else negotiate_session(&n, clip, (mode & 1u) != 0, gate, start);
            if (!negotiation_report(report, &n, names[mode], gate)) return false;
            if (run->stage || n.submitted != 2 || !n.steps[1].verified ||
                (!n.preroll && !n.steps[0].verified)) ok = false;
        }
    }
    return ok;
}
#endif
