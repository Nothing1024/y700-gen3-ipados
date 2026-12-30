// SPDX-License-Identifier: BSD-2-Clause-Patent
// Replay the public VT return paths on self-generated buffers. No decoder
// registration, clock changes, real surface allocation or device access.
#define TB_VIDEO_NEGOTIATION 1
#define main tb_video_entry
#include "TbVideo27.c"
#undef main
#include <assert.h>

static VTDecompressionOutputCallbackRecord callback;
static unsigned submits, opens, closed, stops, limit;
static bool fixed, preroll;
static enum { FAILURE, NO_REPLY, DUPLICATE, WRONG_TIME, WRONG_FORMAT, NO_SESSION } fault;

static OSStatus create(CFAllocatorRef allocator, CMVideoFormatDescriptionRef format,
                       CFDictionaryRef spec, CFDictionaryRef attrs,
                       const VTDecompressionOutputCallbackRecord *out,
                       VTDecompressionSessionRef *session) {
    assert(!allocator && format && !spec && out && session);
    assert(fixed == (attrs != NULL));
    if (attrs) {
        assert(CFDictionaryGetCount(attrs) == 1);
        CFNumberRef pixel = CFDictionaryGetValue(attrs, kCVPixelBufferPixelFormatTypeKey);
        int formatCode = 0;
        assert(pixel && CFNumberGetValue(pixel, kCFNumberIntType, &formatCode));
        assert(formatCode == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    }
    ++opens;
    if (fault == NO_SESSION) return -12903;
    callback = *out;
    *session = (VTDecompressionSessionRef)CFRetain(kCFBooleanTrue);
    return 0;
}

static void invalidate(VTDecompressionSessionRef value) {
    assert((CFTypeRef)value == kCFBooleanTrue);
    ++closed;
}

static OSStatus submit(VTDecompressionSessionRef value, CMSampleBufferRef sample,
                       VTDecodeFrameFlags flags, void *source, VTDecodeInfoFlags *info) {
    assert((CFTypeRef)value == kCFBooleanTrue && sample && info && !*info);
    assert(submits < 2 && CMSampleBufferGetNumSamples(sample) == 1);
    const CMTime pts = CMSampleBufferGetPresentationTimeStamp(sample);
    const CMTime duration = CMSampleBufferGetDuration(sample);
    assert(negotiation_time(pts, submits) && negotiation_time(duration, 1));
    assert(flags == (preroll && submits == 0 ? kVTDecodeFrame_DoNotOutputFrame : 0));
    ++submits;
    if (fault == NO_REPLY) return 0;
    const OSStatus status = fault == FAILURE && !flags ? -12911 : 0;
    CVPixelBufferRef buf = NULL;
    if (fault == WRONG_FORMAT && !flags)
        assert(!CVPixelBufferCreate(NULL, 4, 4, kCVPixelFormatType_32BGRA, NULL, &buf));
    for (int i = 0; i < (fault == DUPLICATE ? 2 : 1); ++i)
        callback.decompressionOutputCallback(callback.decompressionOutputRefCon, source, status, 0,
                                             buf, fault == WRONG_TIME ? kCMTimeInvalid : pts, duration);
    if (buf) CVPixelBufferRelease(buf);
    return 0;
}

static const char *gate_check(struct Gate *g) {
    (void)g;
    return ++stops >= limit ? "thermal" : NULL;
}

int main(void) {
    struct tb_video_api api = {0};
    assert(!tb_video_open(&api));
    api.VTDecompressionSessionCreate = create;
    api.VTDecompressionSessionDecodeFrame = submit;
    api.VTDecompressionSessionInvalidate = invalidate;
    api.VTSessionCopyProperty = NULL;
    unsigned cases = 0;
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        if (tb_hd[k].h != 720) continue;
        for (unsigned mode = 0; mode < 4; ++mode) {
            fixed = mode & 1;
            preroll = mode >= 2;
            for (fault = FAILURE; fault <= NO_SESSION; ++fault) {
                for (limit = 1; limit <= 5; ++limit) {
                    submits = opens = closed = stops = 0;
                    struct Gate gate = {.tick=45, .check=gate_check};
                    struct Negotiation n = {.preroll=preroll};
                    struct tb_video_run *r = &n.verifier.common;
                    r->a = &api;
                    r->codec = tb_hd[k].codec;
                    negotiate_session(&n, &tb_hd[k], fixed, &gate, tb_video_clock());
                    assert(opens == (limit > 2) && closed == (opens && fault != NO_SESSION));
                    assert(n.submitted == submits && submits <= (preroll ? 2u : 1u));
                    assert(!n.steps[0].verified && !n.steps[1].verified);
                    if (limit <= 2) assert(r->stage == 16 && !submits);
                    else if (fault == NO_SESSION) assert(r->stage == 5 && r->status == -12903);
                    else if (limit == 3) assert(r->stage == 16 && !submits);
                    else if (fault == NO_REPLY || fault == WRONG_TIME || (preroll && fault == DUPLICATE))
                        assert(r->stage == 10 && submits == 1);
                    else if (preroll && limit == 4) assert(r->stage == 16 && submits == 1);
                    else if (fault == WRONG_FORMAT) assert(r->stage == 11);
                    else assert(r->stage == 9 && r->status == (fault == FAILURE ? -12911 : 0));
                    if (r->stage == 16) assert(!strcmp(n.skip, "thermal") && recheck(&gate) && stops == limit);
                    struct Report report = {0};
                    assert(negotiation_report(&report, &n, "auto", &gate));
                    assert(report.lines == 1 && report.size < 512);
                    ++cases;
                }
            }
        }
    }
    assert(cases == 240);
    return 0;
}
