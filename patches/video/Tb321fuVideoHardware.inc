// SPDX-License-Identifier: BSD-2-Clause-Patent
// Separate hardware availability, per-session selection, and actual pictures.
// 0 = default specification, 1 = require hardware, 2 = explicitly disable it.
struct tb_hw_run {
    struct tb_video_run submitted;
    struct tb_hd_run verified;
    CVImageBufferRef held;
    CMTime pts, duration;
    unsigned mode, support, property_type;
    int32_t creation, property;
};

static void tb_hw_hold(void *ctx, void *source, OSStatus status, VTDecodeInfoFlags flags,
                       CVImageBufferRef image, CMTime pts, CMTime duration) {
    struct tb_hw_run *hw = ctx;
    struct tb_video_run *r = &hw->submitted;
    r->callbacks++;
    if (r->stage) return;
    if (status || (flags & kVTDecodeInfo_FrameDropped) || !image) {
        tb_video_fail(r, 9, status);
        return;
    }
    if (source != r || hw->held || r->frames >= TB_HD_COUNT) {
        tb_video_fail(r, 10, 0);
        return;
    }
    hw->held = (CVImageBufferRef)CFRetain(image);
    hw->pts = pts;
    hw->duration = duration;
    if (!hw->held) tb_video_fail(r, 10, 0);
    else r->frames++;
}

static void tb_hw_check(struct tb_hw_run *hw) {
    struct tb_video_run *r = &hw->submitted;
    struct tb_video_run *v = &hw->verified.common;
    if (!r->stage) {
        tb_hd_output(&hw->verified, v, 0, 0, hw->held, hw->pts, hw->duration);
        if (v->stage) tb_video_fail(r, v->stage, v->status);
        if (v->frames != r->frames || v->callbacks != r->callbacks) tb_video_fail(r, 10, 0);
    }
    if (hw->held) CFRelease(hw->held);
    hw->held = NULL;
}

static void tb_hw_query(struct tb_hw_run *hw, VTDecompressionSessionRef session) {
    const struct tb_video_api *a = hw->submitted.a;
    if (!a->VTSessionCopyProperty || !a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder ||
        !*a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder) return;
    CFTypeRef value = NULL;
    hw->property = a->VTSessionCopyProperty(session,
        *a->kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, NULL, &value);
    hw->property_type = !value ? 1u : CFGetTypeID(value) == CFBooleanGetTypeID() ? 2u : 3u;
    if (!hw->property && hw->property_type == 2)
        hw->submitted.hw = CFBooleanGetValue((CFBooleanRef)value) ? 2u : 1u;
    if (value) CFRelease(value);
}

static void tb_hw_decode(struct tb_hw_run *hw, uint64_t started) {
    struct tb_video_run *r = &hw->submitted;
    const struct tb_video_api *a = r->a;
    const struct tb_hd_clip *clip = hw->verified.clip;
    const unsigned n = clip->codec == 264 ? 2u : 3u;
    const unsigned pictures = clip->w == 320 ? 3u : TB_HD_COUNT;
    if (!((clip->w == 320 && clip->h == 192) || (clip->w == 1920 && clip->h == 1080)) ||
        !(clip->codec == 264 || clip->codec == 265) || clip->offset[0] ||
        clip->offset[n+pictures] != clip->count) {
        tb_video_fail(r, 3, 0);
        return;
    }
    const uint8_t *params[3] = {0};
    size_t sizes[3] = {0};
    for (unsigned i = 0; i < n+pictures; ++i) {
        const uint32_t first = clip->offset[i], end = clip->offset[i+1];
        if (end <= first || end > clip->count || end - first <= (i < n ? 1u : 4u)) {
            tb_video_fail(r, 3, 0);
            return;
        }
        if (i < n) {
            params[i] = clip->data + first;
            sizes[i] = end - first;
        }
    }
    __typeof__(&VTIsHardwareDecodeSupported) supported =
        (__typeof__(&VTIsHardwareDecodeSupported))dlsym(a->vt, "VTIsHardwareDecodeSupported");
    __typeof__(&kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder) require =
        (__typeof__(&kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder))
        dlsym(a->vt, "kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder");
    if (!supported || (hw->mode == 1 && (!require || !*require)) ||
        (hw->mode == 2 && (!a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder ||
                           !*a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder))) {
        tb_video_fail(r, 2, 0);
        return;
    }
    hw->support = !!supported(n == 2 ? kCMVideoCodecType_H264 : kCMVideoCodecType_HEVC);
    const uint64_t start = tb_video_clock();
    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef session = NULL;
    VTDecompressionOutputCallbackRecord out = {tb_hw_hold, hw};
    const int32_t type = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    CFNumberRef number = NULL;
    CFDictionaryRef attr = NULL, spec = NULL;
    OSStatus rc;
    if (n == 2 && a->CMVideoFormatDescriptionCreateFromH264ParameterSets) {
        rc = a->CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, n, params, sizes, 4, &format);
    } else if (n == 3 && a->CMVideoFormatDescriptionCreateFromHEVCParameterSets) {
        rc = a->CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, n, params, sizes, 4, NULL, &format);
    } else {
        tb_video_fail(r, 2, 0);
        return;
    }
    if (rc || !format) {
        tb_video_fail(r, 3, rc);
        goto cleanup;
    }
    number = CFNumberCreate(NULL, kCFNumberSInt32Type, &type);
    if (number) attr = tb_video_key(*a->kCVPixelBufferPixelFormatTypeKey, number);
    if (hw->mode == 1) spec = tb_video_key(*require, kCFBooleanTrue);
    if (hw->mode == 2) spec = tb_video_key(*a->kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder,
                                            kCFBooleanFalse);
    if (!attr || (hw->mode && !spec)) {
        tb_video_fail(r, 4, 0);
        goto cleanup;
    }
    hw->creation = a->VTDecompressionSessionCreate(NULL, format, spec, attr, &out, &session);
    r->init_us = tb_video_us(start);
    if (hw->creation || !session) {
        tb_video_fail(r, 5, hw->creation);
        goto cleanup;
    }
    for (unsigned i = 0; i < pictures && !r->stage; ++i) {
        if (tb_video_clock() - started > 20000000000ull || tb_video_clock() - start > 6000000000ull) {
            tb_video_fail(r, 16, 0);
            break;
        }
        const uint32_t first = clip->offset[n+i], end = clip->offset[n+i+1];
        tb_video_submit(r, session, format, clip->data + first, end - first);
        // The synchronous call timer has stopped. Verify the retained image,
        // including format and PTS, before accepting the next input.
        tb_hw_check(hw);
    }
    tb_hw_query(hw, session);
    if (hw->verified.common.frames != pictures || ~hw->verified.running != clip->all_crc)
        tb_video_fail(r, 15, 0);
cleanup:
    if (session) {
        a->VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    if (hw->held) CFRelease(hw->held);
    if (spec) CFRelease(spec);
    if (attr) CFRelease(attr);
    if (number) CFRelease(number);
    if (format) CFRelease(format);
}

static void tb_video_hd(const struct tb_video_api *api, int error,
                        void (*emit)(void *, const char *), void *ctx) {
    const uint64_t started = tb_video_clock();
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        for (unsigned mode = 0; mode < 3; ++mode) {
            struct tb_hw_run hw = {.mode = mode, .support = 2,
                .submitted = {.a=api, .codec=tb_hd[k].codec},
                .verified = {.common = {.a=api, .codec=tb_hd[k].codec}, .clip=&tb_hd[k]}};
            struct tb_video_run *r = &hw.submitted;
            tb_hd_init(&hw.verified);
            if (error) tb_video_fail(r, (unsigned)error, 0);
            else if (tb_video_clock() - started > 20000000000ull) tb_video_fail(r, 16, 0);
            else tb_hw_decode(&hw, started);
            char line[116];
            int n = snprintf(line, sizeof line, "M2A_TVH %u %u %u %u %u %d %d %u %d %u %u %u %u %u %u",
                             r->codec, tb_hd[k].w, mode, hw.support, r->stage, hw.creation, r->status,
                             hw.property_type, hw.property, r->hw, hw.verified.common.frames,
                             ~hw.verified.running, r->init_us, r->decode_us, hw.verified.callback_us);
            if (n > 0 && (size_t)n < sizeof line) emit(ctx, line);
        }
    }
}
