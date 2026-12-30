// SPDX-License-Identifier: BSD-2-Clause-Patent
// One synchronous 720p AVC IDR. After a qualifying failure only, observe
// metadata from its original pool and two independent public Core Video pools.
// No pool is assigned to a session. No lock, mapped contents, ID or address.
#pragma once

struct Layout62 {
    uint64_t begin, start;
    struct Negotiation *n;
    struct Gate *gate;
    const char *stop;
    char shared[24], pool[24], attrs[56], results[3][80];
};

static bool layout_room(struct Layout62 *l) {
    if (l->stop) return false;
    if (negotiation_stop(l->n, l->gate, l->start)) l->stop = l->n->skip;
    else if (tb_video_us(l->begin) >= 500000) l->stop = "budget";
    return !l->stop;
}

static bool layout_number(CFTypeRef value, unsigned *out) {
    int64_t n;
    if (!value || CFGetTypeID(value) != CFNumberGetTypeID() || CFNumberIsFloatType((CFNumberRef)value) ||
        !CFNumberGetValue((CFNumberRef)value, kCFNumberSInt64Type, &n) || n < 0 || n > UINT32_MAX) return false;
    *out = (unsigned)n;
    return true;
}

#if TB_VIDEO_ATTRS
// Read only the ten public keys used by the existing validator. Do not walk
// the dictionary, inspect nested property values or expose unknown formats.
static int layout_public_value(CFTypeRef value) {
    if (!value) return -1;
    if (CFGetTypeID(value) != CFNumberGetTypeID() || CFNumberIsFloatType((CFNumberRef)value)) return -2;
    unsigned n;
    return layout_number(value, &n) && n <= 16384 ? (int)n : -3;
}

static unsigned layout_format_bit(CFTypeRef value) {
    if (!value || CFGetTypeID(value) != CFNumberGetTypeID() ||
        CFNumberIsFloatType((CFNumberRef)value)) return 16;
    unsigned fmt;
    if (!layout_number(value, &fmt)) return 8;
    switch (fmt) {
        case kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange: return 1;
        case kCVPixelFormatType_420YpCbCr8BiPlanarFullRange: return 2;
        case kCVPixelFormatType_32BGRA: return 4;
        default: return 8;
    }
}

// Stable display priority when multiple fields fail. This never decides
// whether a dictionary may be used. It runs only after layout_attributes failed.
static const char *layout_reason(int count, const int v[8], unsigned shape, unsigned length,
                                 unsigned mask, unsigned surface) {
    if (count < 0) return "source";
    if (count < 3 || count > 64) return "count";
    if (shape == 2 && length != 1) return "format_list";
    if (v[0] != 1280) return "width";
    if (v[1] != 720) return "height";
    if (mask != 1) return "format";
    for (unsigned i = 2; i < 4; ++i)
        if (v[i] != -1 && (v[i] <= 0 || v[i] > (i == 2 ? 4096 : 16384) || (v[i] & (v[i]-1))))
            return i == 2 ? "row" : "plane";
    if (v[7] < -1 || v[7] > 32) return "bottom";
    if (v[4] != -1 && v[4]) return "left";
    if (v[5] != -1 && v[5]) return "top";
    if (v[6] != -1 && v[6]) return "right";
    return surface >= 2 ? "surface" : NULL;
}

static bool layout_explain(struct Negotiation *n, CFDictionaryRef source) {
    int count = -1, v[8] = {-1,-1,-1,-1,-1,-1,-1,-1};
    unsigned shape = 0, length = 0, mask = 0, surface = 0;
    if (source && CFGetTypeID(source) == CFDictionaryGetTypeID()) {
        CFIndex entries = CFDictionaryGetCount(source);
        count = entries > 64 ? 65 : (int)entries;
    }
    if (count >= 0 && count <= 64) {
        const CFStringRef keys[] = {kCVPixelBufferWidthKey, kCVPixelBufferHeightKey,
            kCVPixelBufferBytesPerRowAlignmentKey, kCVPixelBufferPlaneAlignmentKey,
            kCVPixelBufferExtendedPixelsLeftKey, kCVPixelBufferExtendedPixelsTopKey,
            kCVPixelBufferExtendedPixelsRightKey, kCVPixelBufferExtendedPixelsBottomKey};
        for (unsigned i = 0; i < 8; ++i)
            v[i] = layout_public_value(CFDictionaryGetValue(source, keys[i]));
        CFTypeRef fmt = CFDictionaryGetValue(source, kCVPixelBufferPixelFormatTypeKey);
        if (fmt && CFGetTypeID(fmt) == CFArrayGetTypeID()) {
            CFIndex items = CFArrayGetCount((CFArrayRef)fmt);
            shape = 2;
            length = items > 16 ? 17 : (unsigned)items;
            if (length <= 16)
                for (unsigned i = 0; i < length; ++i)
                    mask |= layout_format_bit(CFArrayGetValueAtIndex((CFArrayRef)fmt, i));
        } else if (fmt) {
            unsigned bit = layout_format_bit(fmt);
            if (bit == 16) shape = 3;
            else { shape = 1; length = 1; mask = bit; }
        }
        CFTypeRef s = CFDictionaryGetValue(source, kCVPixelBufferIOSurfacePropertiesKey);
        if (s) surface = CFGetTypeID(s) != CFDictionaryGetTypeID() ? 3 :
                         CFDictionaryGetCount((CFDictionaryRef)s) ? 2 : 1;
    }
    const char *reason = layout_reason(count, v, shape, length, mask, surface);
    if (!reason) return false;
    int used = snprintf(n->evidence, sizeof n->evidence,
        "{\"reason\":\"%s\",\"count\":%d,\"size\":[%d,%d],\"align\":[%d,%d],"
        "\"extended\":[%d,%d,%d,%d],\"format\":[%u,%u,%u],\"surface\":%u}",
        reason, count, v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], shape, length, mask, surface);
    return used > 0 && (size_t)used < sizeof n->evidence;
}
#endif

// Copy only checked public values. Never forward the original dictionary or
// unknown keys. A singleton OSType array is used by resolved Core Video attrs.
static CFMutableDictionaryRef layout_attributes(struct Layout62 *l, CFDictionaryRef source) {
    unsigned w, h, fmt, shape = 1, align[3] = {0};
    if (!source || CFGetTypeID(source) != CFDictionaryGetTypeID()) return NULL;
    CFIndex count = CFDictionaryGetCount(source);
    if (count < 3 || count > 64) return NULL;
    const CFStringRef keys[] = {kCVPixelBufferWidthKey, kCVPixelBufferHeightKey, kCVPixelBufferPixelFormatTypeKey,
        kCVPixelBufferBytesPerRowAlignmentKey, kCVPixelBufferPlaneAlignmentKey, kCVPixelBufferExtendedPixelsBottomKey};
    CFTypeRef values[6];
    unsigned copied = 0;
    for (unsigned i = 0; i < 6; ++i) {
        values[i] = CFDictionaryGetValue(source, keys[i]);
        copied += values[i] != NULL;
    }
    CFTypeRef pixel = values[2];
    if (pixel && CFGetTypeID(pixel) == CFArrayGetTypeID()) {
        if (CFArrayGetCount((CFArrayRef)pixel) != 1) return NULL;
        pixel = CFArrayGetValueAtIndex((CFArrayRef)pixel, 0);
        shape = 2;
    }
    if (!layout_number(values[0], &w) || w != 1280 || !layout_number(values[1], &h) || h != 720 ||
        !layout_number(pixel, &fmt) || fmt != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) return NULL;
    for (unsigned i = 0; i < 3; ++i) {
        if (!values[i+3]) continue;
        if (!layout_number(values[i+3], &align[i])) return NULL;
        if (i < 2 && (!align[i] || (align[i] & (align[i]-1)))) return NULL;
    }
    if (align[0] > 4096 || align[1] > 16384 || align[2] > 32) return NULL;
    const CFStringRef sides[] = {kCVPixelBufferExtendedPixelsLeftKey, kCVPixelBufferExtendedPixelsTopKey,
                                  kCVPixelBufferExtendedPixelsRightKey};
    for (unsigned i = 0; i < 3; ++i) {
        CFTypeRef side = CFDictionaryGetValue(source, sides[i]);
        unsigned n;
        if (side && (!layout_number(side, &n) || n)) return NULL;
    }
    CFTypeRef surface = CFDictionaryGetValue(source, kCVPixelBufferIOSurfacePropertiesKey);
    if (surface && (CFGetTypeID(surface) != CFDictionaryGetTypeID() ||
                    CFDictionaryGetCount((CFDictionaryRef)surface))) return NULL;
    CFMutableDictionaryRef clean = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks,
                                                              &kCFTypeDictionaryValueCallBacks);
    if (!clean) { l->stop = "resource"; return NULL; }
    for (unsigned i = 0; i < 6; ++i)
        if (values[i]) CFDictionarySetValue(clean, keys[i], values[i]);
    snprintf(l->attrs, sizeof l->attrs, "[%u,%u,%u,%u,%u,%u]", shape, align[0], align[1], align[2],
             !!surface, (unsigned)count - copied - !!surface);
    return clean;
}

static unsigned layout_metadata(CVPixelBufferRef b, unsigned sizes[3]) {
    if (!b) return 0;
    if (CFGetTypeID(b) != CVPixelBufferGetTypeID() ||
        CVPixelBufferGetPixelFormatType(b) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetWidth(b) != 1280 || CVPixelBufferGetHeight(b) != 720 ||
        !CVPixelBufferIsPlanar(b) || CVPixelBufferGetPlaneCount(b) != 2) return 1;
    size_t rows[2], bottom;
    for (unsigned i = 0; i < 2; ++i) {
        rows[i] = CVPixelBufferGetBytesPerRowOfPlane(b, i);
        if (CVPixelBufferGetWidthOfPlane(b, i) != (1280u >> i) ||
            CVPixelBufferGetHeightOfPlane(b, i) != (720u >> i) ||
            rows[i] < 1280 || rows[i] > 16384) return 1;
    }
    CVPixelBufferGetExtendedPixels(b, NULL, NULL, NULL, &bottom);
    if (bottom > 16384) return 1;
    sizes[0] = (unsigned)rows[0];
    sizes[1] = (unsigned)rows[1];
    sizes[2] = (unsigned)bottom;
    return CVPixelBufferGetIOSurface(b) ? 3 : 2;
}

// Each observation commits atomically after the last gate. If a call returns
// late, discard that observation. Never retry a failure or record a partial image.
static void layout_one(struct Layout62 *l, unsigned i, CVPixelBufferPoolRef original, CFDictionaryRef attrs) {
    if (!layout_room(l)) return;
    CVPixelBufferPoolRef pool = original;
    CVPixelBufferRef buffer = NULL;
    CVReturn create = 0, allocate = 0;
    unsigned kind = 0, sizes[3] = {0};
    bool attempted = false;
    if (!original) {
        create = CVPixelBufferPoolCreate(NULL, NULL, attrs, &pool);
        if (!layout_room(l)) goto done;
    }
    if (!create && pool && CFGetTypeID(pool) == CVPixelBufferPoolGetTypeID()) {
        attempted = true;
        allocate = CVPixelBufferPoolCreatePixelBuffer(NULL, pool, &buffer);
        if (!layout_room(l)) goto done;
        if (!allocate) kind = layout_metadata(buffer, sizes);
    }
    if (layout_room(l)) {
        char a[12], b[12];
        snprintf(l->results[i], sizeof l->results[i], "[%s,%s,%u,%u,%u,%u]",
                 json_status(a, !original, create), json_status(b, attempted, allocate),
                 kind, sizes[0], sizes[1], sizes[2]);
        // Only known allocation failures are measurements that can be followed
        // by the next independent control. A denial or unknown error ends work.
        CVReturn rc = create ? create : allocate;
        if ((rc && rc != kCVReturnAllocationFailed && rc != kCVReturnPoolAllocationFailed) ||
            (!rc && kind < 2)) l->stop = "error";
    }
done:
    if (buffer) CFRelease(buffer);
    if (pool && !original) CFRelease(pool);
}

static void layout_measure(struct Layout62 *l, VTDecompressionSessionRef session) {
    if (!l->n->queriedHardware || l->n->hardwareStatus) { l->stop = "error"; return; }
    if (!layout_room(l)) return;
    CFTypeRef shared = NULL, pool = NULL;
    CFMutableDictionaryRef controls = NULL, requested = NULL;
    CFDictionaryRef empty = NULL;
    OSStatus rc = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_PixelBufferPoolIsShared, NULL, &shared);
    if (!layout_room(l)) goto done;
    unsigned kind = rc || !shared ? 0 : CFGetTypeID(shared) != CFBooleanGetTypeID() ? 3 :
                    CFBooleanGetValue((CFBooleanRef)shared) ? 2 : 1;
    snprintf(l->shared, sizeof l->shared, "[%d,%u]", (int)rc, kind);
    if (!kind || kind == 3) { l->stop = "error"; goto done; }
    if (!layout_room(l)) goto done;
    rc = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_PixelBufferPool, NULL, &pool);
    if (!layout_room(l)) goto done;
    kind = rc || !pool ? 0 : CFGetTypeID(pool) == CVPixelBufferPoolGetTypeID() ? 1 : 2;
    snprintf(l->pool, sizeof l->pool, "[%d,%u]", (int)rc, kind);
    if (kind != 1) { l->stop = "error"; goto done; }
    if (!layout_room(l)) goto done;
    CFDictionaryRef source = CVPixelBufferPoolGetPixelBufferAttributes((CVPixelBufferPoolRef)pool);
    if (!layout_room(l)) goto done;
    controls = layout_attributes(l, source);
    if (!layout_room(l)) { l->attrs[0] = 0; goto done; }
#if TB_VIDEO_ATTRS
    if (!controls) {
        bool valid = layout_explain(l->n, source);
        if (!layout_room(l)) { l->n->evidence[0] = 0; goto done; }
        if (!valid) l->n->layoutOverflow = true;
    }
#endif
    if (!controls) { l->stop = "attributes"; goto done; }
    layout_one(l, 0, (CVPixelBufferPoolRef)pool, NULL);
    if (!layout_room(l)) goto done;
    empty = CFDictionaryCreate(NULL, NULL, NULL, 0, &kCFTypeDictionaryKeyCallBacks,
                               &kCFTypeDictionaryValueCallBacks);
    requested = CFDictionaryCreateMutableCopy(NULL, 0, controls);
    if (!empty || !requested) { l->stop = "resource"; goto done; }
    CFDictionarySetValue(requested, kCVPixelBufferIOSurfacePropertiesKey, empty);
    layout_one(l, 1, NULL, requested);
    if (!layout_room(l)) goto done;
    layout_one(l, 2, NULL, controls);
done:
    if (requested) CFRelease(requested);
    if (empty) CFRelease(empty);
    if (controls) CFRelease(controls);
    if (pool) CFRelease(pool);
    if (shared) CFRelease(shared);
}

static void layout_after(struct Negotiation *n, VTDecompressionSessionRef session, struct Gate *gate, uint64_t start) {
    const struct tb_video_run *r = &n->verifier.common;
    const struct NegotiatedStep *s = n->steps;
    if (r->codec != 264 || n->skip || r->stage != 9 || r->status != -12911 || n->submitted != 1 ||
        s->submit || negotiation_bad_flags(s->flags) || s->callbacks != 1 || s->status != -12911 ||
        negotiation_bad_flags(s->callbackFlags) || s->image || s->timing != 7 || s->format || s->verified) return;
    struct Layout62 l = {.begin = tb_video_clock(), .start = start, .n = n, .gate = gate};
    layout_measure(&l, session);
    (void)layout_room(&l);
    unsigned us = tb_video_us(l.begin);
    if (!l.stop && us >= 500000) l.stop = "budget";
    char hw[12];
    int used = snprintf(n->layout, sizeof n->layout,
        "{\"stop\":%s%s%s,\"us\":%u,\"hw_status\":%s,\"shared\":%s,\"pool\":%s,\"attrs\":%s,"
        "\"a\":%s,\"b\":%s,\"c\":%s}",
        l.stop ? "\"" : "", l.stop ? l.stop : "null", l.stop ? "\"" : "", us,
        json_status(hw, n->queriedHardware, n->hardwareStatus),
        *l.shared ? l.shared : "null", *l.pool ? l.pool : "null", *l.attrs ? l.attrs : "null",
        *l.results[0] ? l.results[0] : "null", *l.results[1] ? l.results[1] : "null",
        *l.results[2] ? l.results[2] : "null");
#if TB_VIDEO_ATTRS
    if (n->layoutOverflow) return;
#endif
    n->layoutOverflow = used <= 0 || (size_t)used >= sizeof n->layout;
}

static bool layout_report(struct Report *out, const struct Negotiation *n, const struct Gate *gate, unsigned us) {
    const struct tb_video_run *r = &n->verifier.common;
    char step[128] = "";
    if (out->size || out->lines || n->layoutOverflow || n->submitted > 1) return false;
    if (n->submitted) {
        int len = negotiation_step_json(step, sizeof step, n->steps);
        if (len <= 0 || (size_t)len >= sizeof step) return false;
    }
#if TB_VIDEO_ATTRS
#define LAYOUT_HEADER "{\"version\":2,\"probe\":\"layout\",\"platform\":\""
#define LAYOUT_STEPS "\"steps\":[%s],\"layout\":%s,\"evidence\":%s}\n"
#define LAYOUT_EXTRA , (*n->evidence ? n->evidence : "null")
#else
#define LAYOUT_HEADER "{\"version\":1,\"probe\":\"layout\",\"platform\":\""
#define LAYOUT_STEPS "\"steps\":[%s],\"layout\":%s}\n"
#define LAYOUT_EXTRA
#endif
    int len = snprintf(out->data, sizeof out->data,
        LAYOUT_HEADER PLATFORM "\",\"mode\":\"none1\",\"codec\":264,"
        "\"t\":%u,\"us\":%u,\"query\":null,\"hardware\":%s,\"stage\":%u,\"status\":%d,\"skip\":%s%s%s,"
        LAYOUT_STEPS,
        gate ? gate->tick : 0, us, r->hw == 2 ? "true" : r->hw == 1 ? "false" : "null", r->stage, r->status,
        n->skip ? "\"" : "", n->skip ? n->skip : "null", n->skip ? "\"" : "", step,
        *n->layout ? n->layout : "null" LAYOUT_EXTRA);
#undef LAYOUT_HEADER
#undef LAYOUT_STEPS
#undef LAYOUT_EXTRA
    if (len <= 0 || (size_t)len >= sizeof out->data) return false;
    out->size = (size_t)len;
    out->lines = 1;
    return !n->skip && !r->stage && n->submitted && n->steps[0].verified;
}

static bool negotiate_clips(struct Report *report, struct Gate *gate) {
    const uint64_t start = tb_video_clock();
    struct tb_video_api api = {0};
    struct Negotiation n = {0};
    struct tb_video_run *r = &n.verifier.common;
    r->a = &api;
    r->codec = 264;
    const struct tb_hd_clip *clip = NULL;
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k)
        if (tb_hd[k].h == 720 && tb_hd[k].codec == 264) clip = &tb_hd[k];
    if (!negotiation_stop(&n, gate, start)) {
        int error = tb_video_open(&api);
        if (error) tb_video_fail(r, (unsigned)error, 0);
        else negotiate_session(&n, clip, true, gate, start);
    }
    if (!n.skip) n.skip = recheck(gate);
    unsigned us = tb_video_us(start);
    if (!n.skip && us >= 10000000) n.skip = "deadline";
    return layout_report(report, &n, gate, us);
}
