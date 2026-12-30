// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone, silent VideoToolbox decode test for iPadOS 27 and a Mac control.
// Reuse the board's synthetic streams and pixel validators without modifying
// either the shared 21H461 sources or the system's decoder registration.
#include <TargetConditionals.h>
#include <CoreVideo/CVPixelBufferIOSurface.h>
#include <CoreVideo/CVPixelBufferPool.h>
#include <dispatch/dispatch.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "Tb321fuVideoProbe.c"
#include "Tb321fuVideoHd.h"

#if TB_VIDEO_POOL_ORDER && (TB_VIDEO_COLORS || TB_VIDEO_NEGOTIATION || TB_VIDEO_ASYNC || TB_VIDEO_COMPARE)
#error "The output pool comparison is a separate synchronous workload"
#endif
#if TB_VIDEO_RASTER && !TB_VIDEO_POOL_ORDER
#error "Raster counters require the synchronous output pool comparison"
#endif
#if TB_VIDEO_LAYOUT && (!TB_VIDEO_POOL_ORDER || TB_VIDEO_RASTER)
#error "Layout uses the synchronous IDR verifier without raster counters"
#endif
#if TB_VIDEO_ATTRS && !TB_VIDEO_LAYOUT
#error "Public attribute evidence requires the layout probe"
#endif

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Run on-device or on the Mac control host"
#endif

enum Mode { Default, Hardware, Iris, Software, ModeCount };
static const char *const modes[] = {"default", "hardware", "iris", "software"};

// Only the on-device timed probe has a gate. A stop is sticky for this run.
struct Gate {
    const char *stop;
    const char *(*check)(struct Gate *);
    uint64_t until, observed;
    unsigned tick;
};

static const char *recheck(struct Gate *g) {
    if (!g) return NULL;
    if (!g->stop) g->stop = g->check(g);
    return g->stop;
}

#if TARGET_OS_IOS || defined(TB_VIDEO_TEST_GATE)
#include "../tb321fu-gpu27/Thermal27.h"
static bool snapshot(struct TbSample *sample, bool *cool) {
    uint32_t words[3][64];
    size_t size = sizeof words;
    if (sysctlbyname("kern.tb321fu.snapshot27", words, &size, NULL, 0) ||
        !tb_sample(words, size, sample)) return false;
    const uint32_t *p = words[0], *aux = words[1];
    *cool = (p[34] & 1) && p[35] && p[35] < 80000 && tb_cool(*sample) && sample->gpu > 0 &&
            !aux[50] && aux[52] == 100 && (!(p[34] & 4) || (p[37] && p[37] < 43000));
    return true;
}

static const char *temperature(struct Gate *g) {
    uint64_t now = tb_video_clock();
    if (now >= g->until) return "deadline";
    struct TbSample s;
    bool cool;
    if (!snapshot(&s, &cool) || s.t < g->tick || s.t > g->tick + 5) return "snapshot";
    if (s.t > g->tick) {
        g->tick = s.t;
        g->observed = now;
    }
    if (now - g->observed > 7000000000ull) return "snapshot";
    if (s.t >= 75) return "deadline";
    return cool ? NULL : "thermal";
}

// Wait for two advancing, CRC-checked snapshots instead of sleeping into the
// hottest part of boot. Leave time to return the report before the restart.
static void qualify(struct Gate *g) {
    const uint64_t limit = tb_video_clock() + 27000000000ull;
    struct TbSample prev = {0};
    while (tb_video_clock() < limit) {
        struct TbSample s;
        bool cool;
        if (snapshot(&s, &cool)) {
            if (s.t > 55 || s.t < prev.t) break;
            if (tb_fresh(prev, s) && s.t == prev.t + 5 && s.elapsed - prev.elapsed <= 7000 &&
                s.t >= 45 && (cool || s.t == 55)) {
                g->tick = s.t;
                g->observed = tb_video_clock();
                g->until = g->observed + (73 - s.t) * 1000000000ull;
                if (!cool) g->stop = "thermal";
                return;
            }
            prev = s;
        }
        usleep(250000);
    }
    g->stop = "snapshot";
}
#endif

struct Black {
    const char *gate, *pts, *duration, *image, *shared, *surface;
    OSStatus status, lock, unlock;
    unsigned width, height, format, us;
    bool attempted, locked;
};

enum { DeliveryWords = 24 };
struct Trace {
    VTDecompressionOutputCallbackRecord output;
    unsigned submitted, submit_errors, callback_errors;
    OSStatus submit_status, callback_status;
    VTDecodeInfoFlags submit_flags, callback_flags;
    bool callback_image, callback_seen;
    struct Black black;
    bool allow_black;
};

struct Decoder {
    struct tb_video_api api;
    __typeof__(&VTDecompressionSessionCreate) create;
    __typeof__(&VTDecompressionSessionDecodeFrame) decode;
    __typeof__(&VTDecompressionSessionCopyBlackPixelBuffer) black;
    __typeof__(&CVPixelBufferGetIOSurface) surface;
    CFStringRef sharedKey;
    struct Gate *gate;
#if TB_VIDEO_ASYNC
    __typeof__(&VTDecompressionSessionWaitForAsynchronousFrames) wait;
#endif
    struct Trace *trace;
    CFStringRef key;
    CFStringRef surfaceKey;
    enum Mode mode;
    bool compare;
};

// Apply a specification to this process's private dispatch table only. The
// two validators pass either a tb_video_run or its enclosing tb_hd_run.
_Static_assert(offsetof(struct tb_hd_run, common) == 0, "callback context");
_Static_assert(offsetof(struct Decoder, api) == 0, "decode API");

static const char *time_match(CMTime t, bool duration) {
    if (!CMTIME_IS_NUMERIC(t) || t.timescale <= 0) return "null";
    const bool match = duration ? t.timescale % 30 == 0 && t.value == t.timescale / 30 : t.value == 0;
    return !t.epoch && match ? "true" : "false";
}

// Ask for the session's own black buffer only after DecodeFrame (and any
// async wait) returns. Never re-enter VT from a callback or count this image.
static void probe_black(const struct Decoder *d, VTDecompressionSessionRef session) {
    struct Black *b = &d->trace->black;
    b->gate = recheck(d->gate);
    if (b->gate) return;
    if (!d->black) { b->gate = "unavailable"; return; }
    const uint64_t start = tb_video_clock();
    b->gate = "ready";
    b->attempted = true;
    CVPixelBufferRef image = NULL;
    b->status = d->black(session, &image);
    b->image = image ? "true" : "false";
    if (!b->status && image) {
        b->width = (unsigned)d->api.CVPixelBufferGetWidth(image);
        b->height = (unsigned)d->api.CVPixelBufferGetHeight(image);
        b->format = d->api.CVPixelBufferGetPixelFormatType(image);
        if (d->surface) b->surface = d->surface(image) ? "true" : "false";
        b->locked = true;
        b->lock = d->api.CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
        if (!b->lock)
            b->unlock = d->api.CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    }
    if (image) CFRelease(image);
    if (d->sharedKey && d->api.VTSessionCopyProperty && !recheck(d->gate)) {
        CFTypeRef value = NULL;
        if (!d->api.VTSessionCopyProperty(session, d->sharedKey, NULL, &value) && value &&
            CFGetTypeID(value) == CFBooleanGetTypeID())
            b->shared = CFBooleanGetValue((CFBooleanRef)value) ? "true" : "false";
        if (value) CFRelease(value);
    }
    b->us = tb_video_us(start);
}

// The readers own one frame at a time. Record the first error
// independently on both sides of DecodeFrame, or the first call if successful.
static void trace_output(void *context, void *source, OSStatus status, VTDecodeInfoFlags flags,
                         CVImageBufferRef image, CMTime pts, CMTime duration) {
    struct Trace *trace = context;
    const bool error = status || !image || (flags & kVTDecodeInfo_FrameDropped);
    if (!trace->callback_seen || (error && !trace->callback_errors)) {
        trace->callback_status = status;
        trace->callback_flags = flags;
        trace->callback_image = image != NULL;
        trace->black.pts = time_match(pts, false);
        trace->black.duration = time_match(duration, true);
    }
    trace->callback_seen = true;
    trace->callback_errors += error;
    trace->output.decompressionOutputCallback(trace->output.decompressionOutputRefCon, source,
                                             status, flags, image, pts, duration);
}

static OSStatus trace_submit(VTDecompressionSessionRef session, CMSampleBufferRef sample,
                             VTDecodeFrameFlags flags, void *source, VTDecodeInfoFlags *out) {
    const struct tb_video_run *run = source;
    const struct Decoder *d = (const struct Decoder *)run->a;
    struct Trace *trace = d->trace;
#if TB_VIDEO_ASYNC
    flags |= kVTDecodeFrame_EnableAsynchronousDecompression;
#endif
    const OSStatus status = d->decode(session, sample, flags, source, out);
    const VTDecodeInfoFlags info = out ? *out : 0;
    const bool error = status || (info & kVTDecodeInfo_FrameDropped);
    if (!trace->submitted || (error && !trace->submit_errors)) {
        trace->submit_status = status;
        trace->submit_flags = info;
    }
    ++trace->submitted;
    trace->submit_errors += error;
#if TB_VIDEO_ASYNC
    // Only a successful submission has a callback. Wait on the submitting
    // thread without holding any locks, while the sample, trace and both
    // callback contexts are still live. Keep DecodeFrame's own status in
    // trace even when the wait fails. The validators check counts on return.
    if (!status) {
        const OSStatus waited = d->wait(session);
        if (waited) return waited;
    }
#endif
    if (!error && trace->allow_black && trace->submitted == 1 && run->callbacks == 1 &&
        run->stage == 9 && !run->frames && trace->callback_status && !trace->callback_image)
        probe_black(d, session);
    return status;
}

static OSStatus select_decoder(CFAllocatorRef allocator, CMVideoFormatDescriptionRef format,
                               CFDictionaryRef ignored, CFDictionaryRef output,
                               const VTDecompressionOutputCallbackRecord *callback,
                               VTDecompressionSessionRef *session) {
    (void)ignored;
    const struct tb_video_run *run = callback->decompressionOutputRefCon;
    const struct Decoder *d = (const struct Decoder *)run->a;
    CFDictionaryRef spec = NULL;
    if (d->mode != Default) {
        CFTypeRef value = d->mode == Software ? kCFBooleanFalse : kCFBooleanTrue;
        if (d->mode == Iris) {
            value = run->codec == 264 ? CFSTR("paravirtualized:com.unixnu.videodecoder.iris.avc")
                                      : CFSTR("paravirtualized:com.unixnu.videodecoder.iris.hevc");
        }
        spec = tb_video_key(d->key, value);
        if (!spec) return kVTAllocationFailedErr;
    }
    // In the control pair, request only 420v in both modes. Omitting the
    // surface key doesn't constrain how a remote decoder shares its output.
    CFMutableDictionaryRef attrs = NULL;
    CFDictionaryRef properties = NULL;
    if (!d->compare) {
        attrs = CFDictionaryCreateMutableCopy(NULL, 0, output);
        properties = CFDictionaryCreate(NULL, NULL, NULL, 0,
            &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    }
    OSStatus status = kVTAllocationFailedErr;
    if (d->compare || (attrs && properties)) {
        if (properties) CFDictionarySetValue(attrs, d->surfaceKey, properties);
        d->trace->output = *callback;
        VTDecompressionOutputCallbackRecord observed = {trace_output, d->trace};
        status = d->create(allocator, format, spec, d->compare ? output : attrs, &observed, session);
    }
    if (properties) CFRelease(properties);
    if (attrs) CFRelease(attrs);
    if (spec) CFRelease(spec);
    return status;
}

static int prepare(struct Decoder *d) {
    int error = tb_video_open(&d->api);
    if (error) return error;
    if (!d->compare) {
        CFStringRef const *surface = dlsym(d->api.cv, "kCVPixelBufferIOSurfacePropertiesKey");
        if (!surface || !*surface) return 2;
        d->surfaceKey = *surface;
    }
    const char *name = NULL;
    if (d->mode == Hardware) name = "kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder";
    if (d->mode == Software) name = "kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder";
    if (d->mode == Iris) name = "kVTVideoDecoderSpecification_DecoderID";
    if (name) {
        CFStringRef const *key = dlsym(d->api.vt, name);
        if (!key || !*key) return 2;  // A missing key must not silently become a default run.
        d->key = *key;
    }
    d->create = d->api.VTDecompressionSessionCreate;
    d->decode = d->api.VTDecompressionSessionDecodeFrame;
    if (d->gate && (d->mode == Default || d->compare)) {
        d->black = dlsym(d->api.vt, "VTDecompressionSessionCopyBlackPixelBuffer");
        d->surface = dlsym(d->api.cv, "CVPixelBufferGetIOSurface");
        CFStringRef const *key = dlsym(d->api.vt, "kVTDecompressionPropertyKey_PixelBufferPoolIsShared");
        if (key) d->sharedKey = *key;
    }
#if TB_VIDEO_ASYNC
    d->wait = dlsym(d->api.vt, "VTDecompressionSessionWaitForAsynchronousFrames");
    if (!d->wait) return 2;
#endif
    d->api.VTDecompressionSessionCreate = select_decoder;
    d->api.VTDecompressionSessionDecodeFrame = trace_submit;
    return 0;
}

static bool verified(enum Mode mode, const struct tb_video_run *r, unsigned expected) {
    if (r->stage || r->status || r->callbacks != expected || r->frames != expected) return false;
    // UsingHardwareAcceleratedVideoDecoder is tri-state in the board probe.
    // Zero means that VideoToolbox returned no usable CFBoolean.
    return mode == Default || r->hw == (mode == Software ? 1u : 2u);
}

struct Report {
    char data[4096];
    size_t size;
    unsigned lines;
#if TB_VIDEO_RASTER
    char baseline[96], raster[96]; // eight decimal uint32 values and delimiters
#endif
};

static const char *json_status(char out[12], bool present, int32_t value) {
    if (!present) return "null";
    snprintf(out, 12, "%d", value);
    return out;
}

static int format_black(char *line, size_t size, const struct Black *b) {
    char status[12], lock[12], unlock[12];
    return snprintf(line, size,
        ",\"black\":{\"gate\":\"%s\",\"pts\":%s,\"duration\":%s,\"status\":%s,"
        "\"image\":%s,\"surface\":%s,\"shared\":%s,\"width\":%u,\"height\":%u,"
        "\"format\":%u,\"lock\":%s,\"unlock\":%s,\"us\":%u}",
        b->gate, b->pts, b->duration, json_status(status, b->attempted, b->status),
        b->image ? b->image : "null", b->surface ? b->surface : "null",
        b->shared ? b->shared : "null", b->width, b->height, b->format,
        json_status(lock, b->locked, b->lock), json_status(unlock, b->locked && !b->lock, b->unlock), b->us);
}

static bool read_delivery(uint32_t words[DeliveryWords]) {
    size_t size = DeliveryWords * sizeof *words;
    return sysctlbyname("kern.tb321fu.vtdelivery27", words, &size, NULL, 0) == 0 &&
           size == DeliveryWords * sizeof *words;
}

static int append_delivery(char *line, size_t size, const char *name, const uint32_t *words) {
    int n = snprintf(line, size, ",\"%s\":%s", name, words ? "[" : "null");
    if (n <= 0 || (size_t)n >= size) return -1;
    if (!words) return n;
    for (unsigned i = 0; i < DeliveryWords; ++i) {
        int used = snprintf(line + n, size - n, "%u%c", words[i], i+1 == DeliveryWords ? ']' : ',');
        if (used <= 0 || (size_t)used >= size - n) return -1;
        n += used;
    }
    return n;
}

static bool run_clip(struct Decoder *d, int error, unsigned codec,
                     const struct tb_hd_clip *clip, uint64_t started, struct Report *report) {
    struct Trace trace = {.allow_black = report && d->gate && !clip && (d->mode == Default || d->compare)};
    uint32_t baseline[DeliveryWords];
    const bool first = d->compare && report && report->lines == 0;
    const bool before = first && read_delivery(baseline);
    d->trace = &trace;
    struct tb_hd_run hd = {.common = {.a = &d->api, .codec = codec,
                                     .pixels = {.hash = 2166136261u}}, .clip = clip};
    struct tb_video_run *r = &hd.common;
    const unsigned count = clip ? TB_HD_COUNT : TB_VIDEO_FRAMES;
    if (clip) tb_hd_init(&hd);
    const char *skip = recheck(d->gate);
    if (skip) tb_video_fail(r, 16, 0);
    else if (error) tb_video_fail(r, (unsigned)error, 0);
    else if (tb_video_clock() - started > 20000000000ull) tb_video_fail(r, 16, 0);
    else if (clip) tb_hd_decode(&hd, started);
    else tb_video_decode(r);
    d->trace = NULL;
    uint32_t words[DeliveryWords] = {0};
    bool delivery = read_delivery(words);

    const uint32_t actual = clip ? ~hd.running : r->pixels.hash;
    const uint32_t expected = clip ? clip->all_crc : codec == 264 ? TB_VIDEO_HASH_264 : TB_VIDEO_HASH_265;
    const bool ok = verified(d->mode, r, count) && actual == expected;
    char line[1408];
    int n = snprintf(line, sizeof line, "{\"platform\":\"%s\",\"mode\":\"%s\",\"codec\":%u,\"width\":%u,\"height\":%u,"
           "\"frames\":%u,\"callbacks\":%u,\"expected\":%u,\"stage\":%u,\"status\":%d,"
           "\"hardware\":%s,\"%s\":%u,\"reference\":%u,\"init_us\":%u,\"decode_and_check_us\":%u,"
           "\"max_frame_us\":%u,\"ok\":%s",
           PLATFORM, modes[d->mode], codec, clip ? clip->w : TB_VIDEO_W, clip ? clip->h : TB_VIDEO_H,
           r->frames, r->callbacks, count, r->stage, r->status,
           r->hw == 2 ? "true" : r->hw == 1 ? "false" : "null",
           clip ? "crc32" : "fnv1a32", actual, expected, r->init_us, r->decode_us, r->maximum_us,
           ok ? "true" : "false");
    if (n <= 0 || (size_t)n >= sizeof line) return false;
    if (d->compare) {
        static const char tag[] = ",\"probe\":\"software\"";
        if (!report || report->lines >= 4 || sizeof line - n < sizeof tag) return false;
        memcpy(line + n, tag, sizeof tag - 1);
        n += sizeof tag - 1;
        if (first) {
            int used = append_delivery(line + n, sizeof line - n, "baseline", before ? baseline : NULL);
            if (used < 0) return false;
            n += used;
        }
    }
    if (skip) {
        int used = snprintf(line + n, sizeof line - n, ",\"skip\":\"%s\"", skip);
        if (used <= 0 || (size_t)used >= sizeof line - n) return false;
        n += used;
    }
    if (delivery || d->compare) {
        int used = snprintf(line + n, sizeof line - n,
            ",\"trace\":{\"submitted\":%u,\"submit_errors\":%u,\"submit_status\":%d,"
            "\"submit_flags\":%u,\"callback_errors\":%u,\"callback_status\":%d,"
            "\"callback_flags\":%u,\"callback_image\":%s}",
            trace.submitted, trace.submit_errors, trace.submit_status, trace.submit_flags,
            trace.callback_errors, trace.callback_status, trace.callback_flags,
            !trace.callback_seen ? "null" : trace.callback_image ? "true" : "false");
        if (used <= 0 || (size_t)used >= sizeof line - n) return false;
        n += used;
        if (delivery) {
            used = append_delivery(line + n, sizeof line - n, "delivery", words);
            if (used < 0) return false;
            n += used;
        }
        if (trace.black.gate) {
            used = format_black(line + n, sizeof line - n, &trace.black);
            if (used <= 0 || (size_t)used >= sizeof line - n) return false;
            // Preserve all four primary measurements even at UINT32_MAX.
            // A subsequent short record without optional black fits in 900 B.
            if (!d->compare || report->size + n + used + 2 + (3 - report->lines) * 900 <= sizeof report->data)
                n += used;
        }
    }
    if (sizeof line - n < 2) return false;
    line[n++] = '}';
    line[n++] = '\n';
    if (report) {
        if ((size_t)n > sizeof report->data - report->size) return false;
        memcpy(report->data + report->size, line, (size_t)n);
        report->size += (size_t)n;
        ++report->lines;
        return ok;
    }
    return fwrite(line, 1, (size_t)n, stdout) == (size_t)n && fflush(stdout) == 0 && ok;
}

#if !TB_VIDEO_COMPARE
// Append a complete optional field without disturbing the original four
// lines. The kernel fixture is committed first, before any extra VT work.
static bool append_field(struct Report *report, const char *field) {
    size_t n = strlen(field);
    if (report->lines != 4 || report->size < 2 || report->size > sizeof report->data ||
        memcmp(report->data + report->size - 2, "}\n", 2) || n > sizeof report->data - report->size)
        return false;
    memcpy(report->data + report->size - 2, field, n);
    report->size += n;
    memcpy(report->data + report->size - 2, "}\n", 2);
    return true;
}

struct PoolAPI {
    struct tb_video_api api;
    __typeof__(&CMVideoFormatDescriptionCreate) format;
    __typeof__(&VTDecompressionSessionCopyBlackPixelBuffer) black;
    __typeof__(&CVPixelBufferGetIOSurface) surface;
    __typeof__(&CVPixelBufferPoolGetTypeID) pool_type;
    __typeof__(&CVPixelBufferPoolGetPixelBufferAttributes) attributes;
    __typeof__(&CVPixelBufferPoolCreatePixelBuffer) allocate;
    CFStringRef const *pool_key, *shared_key, *surface_key;
};

static bool open_pool_api(struct PoolAPI *p) {
    struct tb_video_api *a = &p->api;
    if (tb_video_open(a) || !a->VTSessionCopyProperty || !a->CMVideoFormatDescriptionCreateFromH264ParameterSets)
        return false;
    p->format = dlsym(a->cm, "CMVideoFormatDescriptionCreate");
    p->black = dlsym(a->vt, "VTDecompressionSessionCopyBlackPixelBuffer");
    p->surface = dlsym(a->cv, "CVPixelBufferGetIOSurface");
    p->pool_type = dlsym(a->cv, "CVPixelBufferPoolGetTypeID");
    p->attributes = dlsym(a->cv, "CVPixelBufferPoolGetPixelBufferAttributes");
    p->allocate = dlsym(a->cv, "CVPixelBufferPoolCreatePixelBuffer");
    p->pool_key = dlsym(a->vt, "kVTDecompressionPropertyKey_PixelBufferPool");
    p->shared_key = dlsym(a->vt, "kVTDecompressionPropertyKey_PixelBufferPoolIsShared");
    p->surface_key = dlsym(a->cv, "kCVPixelBufferIOSurfacePropertiesKey");
    return p->format && p->black && p->surface && p->pool_type && p->attributes && p->allocate &&
        p->pool_key && *p->pool_key && p->shared_key && *p->shared_key && p->surface_key && *p->surface_key;
}

// Describe metadata only. Never read the contents of an uninitialized pool buffer.
static unsigned pool_image(const struct PoolAPI *p, CVPixelBufferRef image, OSType type) {
    if (!image) return 0;
    if (p->api.CVPixelBufferGetWidth(image) != TB_VIDEO_W || p->api.CVPixelBufferGetHeight(image) != TB_VIDEO_H ||
        p->api.CVPixelBufferGetPixelFormatType(image) != type) return 1;
    return p->surface(image) ? 3 : 2;
}

struct PoolRun {
    struct Gate gate;
    const char *stop;
    char rows[3][144];
};

static const char *pool_trial(const struct PoolAPI *p, struct Gate *gate, unsigned index, char row[144]) {
    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef s = NULL;
    CVPixelBufferRef black = NULL, buffer = NULL;
    CFTypeRef shared = NULL, pool = NULL;
    const char *sharing = "null", *key = "null";
    const OSType type = index == 2 ? kCVPixelFormatType_32BGRA : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange;
    const char *stop = recheck(gate);
    if (stop) return stop;
    CFNumberRef number = CFNumberCreate(NULL, kCFNumberSInt32Type, &type);
    CFDictionaryRef attrs = number ? tb_video_key(*p->api.kCVPixelBufferPixelFormatTypeKey, number) : NULL;
    if (number) CFRelease(number);
    if (!attrs) return "unavailable";
    OSStatus fmt, create = 0, copy = 0, share = 0, get = 0, alloc = 0;
    bool made = false, active = false, can_allocate = false;
    if (index == 0) {
        fmt = p->format(NULL, kCMVideoCodecType_JPEG, TB_VIDEO_W, TB_VIDEO_H, NULL, &format);
    } else {
        const uint8_t *params[] = {tb_video_264_0, tb_video_264_1};
        const size_t lengths[] = {sizeof tb_video_264_0, sizeof tb_video_264_1};
        fmt = p->api.CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, 2, params, lengths, 4, &format);
    }
    made = !fmt && format;
    if (made) create = p->api.VTDecompressionSessionCreate(NULL, format, NULL, attrs, NULL, &s);
    active = made && !create && s;
    if (active && !(stop = recheck(gate))) {
        // This fresh session has never seen a compressed sample.
        copy = p->black(s, &black);
        if (!(stop = recheck(gate))) {
            share = p->api.VTSessionCopyProperty(s, *p->shared_key, NULL, &shared);
            if (!share && shared && CFGetTypeID(shared) == CFBooleanGetTypeID())
                sharing = CFBooleanGetValue((CFBooleanRef)shared) ? "true" : "false";
            get = p->api.VTSessionCopyProperty(s, *p->pool_key, NULL, &pool);
            can_allocate = !get && pool && CFGetTypeID(pool) == p->pool_type();
            if (can_allocate && !(stop = recheck(gate))) {
                CVPixelBufferPoolRef target = (CVPixelBufferPoolRef)pool;
                CFDictionaryRef a = p->attributes(target);
                if (a) key = CFDictionaryContainsKey(a, *p->surface_key) ? "true" : "false";
                alloc = p->allocate(NULL, target, &buffer);
            }
        }
    }
    if (!stop) {
        char a[12], b[12], c[12], d[12], e[12];
        int n = snprintf(row, 144, "[%d,%s,%s,%u,%s,%s,%s,%s,%s,%u]", fmt,
            json_status(a, made, create), json_status(b, active, copy),
            copy ? 0 : pool_image(p, black, type), json_status(c, active, share), sharing,
            json_status(d, active, get), key, json_status(e, can_allocate, alloc),
            alloc ? 0 : pool_image(p, buffer, type));
        if (n <= 0 || n >= 144) { row[0] = 0; stop = "unavailable"; }
    }
    if (buffer) CFRelease(buffer);
    if (pool) CFRelease(pool);
    if (shared) CFRelease(shared);
    if (black) CFRelease(black);
    if (s) { p->api.VTDecompressionSessionInvalidate(s); CFRelease(s); }
    if (format) CFRelease(format);
    CFRelease(attrs);
    return stop;
}

static void run_pools(void *ctx) {
    struct PoolRun *run = ctx;
    struct PoolAPI p = {0};
    if (!open_pool_api(&p)) { run->stop = "unavailable"; return; }
    for (unsigned i = 0; i < 3 && !run->stop; ++i)
        run->stop = pool_trial(&p, &run->gate, i, run->rows[i]);
}

static void fixture_and_pools(struct Report *report, struct Gate *gate, uint64_t started) {
    uint32_t f[8] = {0};
    size_t size = sizeof f;
    if (sysctlbyname("kern.tb321fu.vtfixture27", f, &size, NULL, 0) || size != sizeof f) return;
    char field[576];
    int n = snprintf(field, sizeof field, ",\"fixture\":[%u,%u,%u,%u,%u,%u,%u,%u]",
                     f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7]);
    if (n <= 0 || (size_t)n >= sizeof field || !append_field(report, field)) return;

    // This process runs only one timed report. The worker never references
    // the report or the caller's stack, even if VT stalls past the deadline.
    static struct PoolRun run;
    run.gate = *gate;
    uint64_t now = tb_video_clock(), end = started + 20000000000ull;
    if (run.gate.until < end) end = run.gate.until;
    if (now + 1000000000ull < end) end = now + 1000000000ull;
    run.gate.until = end;
    const char *stop = gate->stop;
    if (!stop) stop = end <= now + 100000000ull ? "deadline" : recheck(&run.gate);
    bool finished = false;
    if (!stop) {
        dispatch_group_t group = dispatch_group_create();
        if (!group) stop = "unavailable";
        else {
            dispatch_time_t limit = dispatch_time(DISPATCH_TIME_NOW, (int64_t)(end - now));
            dispatch_group_async_f(group, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), &run, run_pools);
            finished = !dispatch_group_wait(group, limit);
            dispatch_release(group);
            stop = finished ? run.stop : "timeout";
        }
    }
    const char *a = finished ? run.rows[0] : "", *b = finished ? run.rows[1] : "", *c = finished ? run.rows[2] : "";
    n = snprintf(field, sizeof field, ",\"pool\":{\"jpeg420v\":%s,\"avc420v\":%s,\"avcBGRA\":%s,\"stop\":%s%s%s}",
                 *a ? a : "null", *b ? b : "null", *c ? c : "null",
                 stop ? "\"" : "", stop ? stop : "null", stop ? "\"" : "");
    if (n > 0 && (size_t)n < sizeof field) (void)append_field(report, field);
}
#endif

// Debug bundle only. The listener has no protocol for commands, file names,
// or media. Its only output is the report from the in-memory fixtures.
static bool publish_once(const struct Report *report) {
#if TB_VIDEO_LAYOUT
    if (report->lines != 1 || !report->size || report->size >= sizeof report->data) return false;
#elif TB_VIDEO_COLORS
    if (report->lines != 6) return false;
#elif TB_VIDEO_NEGOTIATION || TB_VIDEO_POOL_ORDER
    if (report->lines != 8) return false;
#else
    if (report->lines != 4) return false;
#endif
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43272), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) return false;
    int client = -1;
    struct sockaddr_in peer = {0};
    socklen_t peer_len = sizeof peer;
    if (fcntl(sock, F_SETFL, O_NONBLOCK) == 0 &&
        bind(sock, (struct sockaddr *)&address, sizeof address) == 0 && listen(sock, 1) == 0) {
        struct pollfd pending = {.fd = sock, .events = POLLIN};
        if (poll(&pending, 1, 22000) == 1 && (pending.revents & POLLIN))
            client = accept(sock, (struct sockaddr *)&peer, &peer_len);
    }
    close(sock);
    if (client < 0) return false;
    if (peer_len != sizeof peer || peer.sin_family != AF_INET || peer.sin_addr.s_addr != htonl(INADDR_LOOPBACK)) {
        close(client);
        return false;
    }
    size_t sent = 0;
    while (sent < report->size) {
        ssize_t n = send(client, report->data + sent, report->size - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (n <= 0) break;
        sent += (size_t)n;
    }
    close(client);
    return sent == report->size;
}

static bool timed_clips(struct Report *report, struct Gate *gate) {
    const uint64_t started = tb_video_clock();
    bool ok = true;
#if TB_VIDEO_COMPARE
    const enum Mode order[] = {Software, Default};
    for (unsigned i = 0; i < 2; ++i) {
        struct Decoder d = {.mode = order[i], .gate = gate, .compare = true};
        int error = recheck(gate) ? 16 : prepare(&d);
        for (unsigned codec = 264; codec <= 265; ++codec)
            ok &= run_clip(&d, error, codec, NULL, started, report);
    }
#else
    struct Decoder automatic = {.mode = Default, .gate = gate};
    int error = recheck(gate) ? 16 : prepare(&automatic);
    for (unsigned codec = 264; codec <= 265; ++codec)
        ok &= run_clip(&automatic, error, codec, NULL, started, report);
    struct Decoder hardware = {.mode = Hardware, .gate = gate};
    error = recheck(gate) ? 16 : prepare(&hardware);
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        const struct tb_hd_clip *clip = &tb_hd[k];
        if (clip->h == 720)
            ok &= run_clip(&hardware, error, clip->codec, clip, started, report);
    }
    if (gate) fixture_and_pools(report, gate, started);
#endif
    return ok;
}

#if TB_VIDEO_COLORS
#include "ColorClient27.h"
#elif TB_VIDEO_NEGOTIATION || TB_VIDEO_POOL_ORDER
#include "Negotiation27.h"
#endif

static int timed_probe(void) {
    alarm(80);
    struct Gate *gate = NULL;
#if TARGET_OS_IOS
    struct Gate timed = {.check = temperature};
    qualify(&timed);
    gate = &timed;
#else
    unsigned delay = 35;
    while (delay) delay = sleep(delay);
#endif
    struct Report report = {0};
#if TB_VIDEO_COLORS
    (void)timed_clips;
    bool ok = color_clips(&report, gate);
#elif TB_VIDEO_NEGOTIATION || TB_VIDEO_POOL_ORDER
    (void)timed_clips;
    bool ok = negotiate_clips(&report, gate);
#else
    bool ok = timed_clips(&report, gate);
#endif
    return publish_once(&report) && ok ? 0 : 1;
}

int main(int argc, char **argv) {
#if TB_VIDEO_POOL_ORDER && TARGET_OS_OSX
    (void)timed_probe; // The standalone Mac control only writes its report to stdout.
#else
    if (argc == 2 && !strcmp(argv[1], "--timed-probe")) return timed_probe();
#endif
#if TB_VIDEO_COLORS
#if TARGET_OS_OSX
    if (argc == 2 && !strcmp(argv[1], "--host-colors")) {
        alarm(12);
        struct Report report = {0};
        bool ok = color_clips(&report, NULL);
        return report.lines == 6 && fwrite(report.data, 1, report.size, stdout) == report.size && ok ? 0 : 1;
    }
#endif
    return 2;
#elif TB_VIDEO_NEGOTIATION || TB_VIDEO_POOL_ORDER
#if TARGET_OS_OSX
#if TB_VIDEO_LAYOUT
    if (argc == 2 && !strcmp(argv[1], "--host-layout")) {
#elif TB_VIDEO_POOL_ORDER
    if (argc == 2 && !strcmp(argv[1], "--host-pool-order")) {
#else
    if (argc == 2 && !strcmp(argv[1], "--host-negotiation")) {
#endif
        alarm(18);
        struct Report report = {0};
        bool ok = negotiate_clips(&report, NULL);
        const unsigned expected =
#if TB_VIDEO_LAYOUT
            1;
#else
            8;
#endif
        return report.lines == expected && fwrite(report.data, 1, report.size, stdout) == report.size && ok ? 0 : 1;
    }
#endif
    return 2;
#endif
    (void)tb_video_hd; // Use the individual HD decoder above, with JSON instead of M2A log lines.
    enum Mode mode = Default;
    const char *height = argc > 2 ? argv[2] : "192";
    const char *codec = argc > 3 ? argv[3] : "both";
    if (argc > 1) {
        while (mode < ModeCount && strcmp(modes[mode], argv[1])) ++mode;
    }
    if (argc > 4 || mode == ModeCount ||
        (strcmp(height, "192") && strcmp(height, "720") && strcmp(height, "1080") && strcmp(height, "all")) ||
        (strcmp(codec, "264") && strcmp(codec, "265") && strcmp(codec, "both"))) {
        fputs("usage: tb321fu-video27 --timed-probe | [default|hardware|iris|software [192|720|1080|all [264|265|both]]]\n",
              stderr);
        return 2;
    }
    const unsigned h = !strcmp(height, "all") ? 0 : (unsigned)atoi(height);
    const unsigned c = !strcmp(codec, "both") ? 0 : (unsigned)atoi(codec);
    const uint64_t started = tb_video_clock();
    struct Decoder d = {.mode = mode};
    const int error = prepare(&d);
    bool ok = true;
    if (!h || h == TB_VIDEO_H) {
        for (unsigned k = 264; k <= 265; ++k)
            if (!c || c == k) ok &= run_clip(&d, error, k, NULL, started, NULL);
    }
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        const struct tb_hd_clip *clip = &tb_hd[k];
        if ((!h || h == clip->h) && (!c || c == clip->codec))
            ok &= run_clip(&d, error, clip->codec, clip, started, NULL);
    }
    // Sessions, sample buffers and pixel buffers have been released. Keep
    // media frameworks mapped until process exit for asynchronous finalizers.
    return ok ? 0 : 1;
}
