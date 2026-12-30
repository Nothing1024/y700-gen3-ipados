// SPDX-License-Identifier: BSD-2-Clause-Patent
// The framework and both pinned IDRs are real. Faults are local C substitutions.
#include <VideoToolbox/VideoToolbox.h>
#include <CoreVideo/CVPixelBufferPool.h>
#include <assert.h>
#include <time.h>

enum Case { Real, LookupError, EmptyPool, WrongType, ErrorWithObject,
            BadCallback, NoImage, Dropped, WrongTime, BadCRC, NoSession, BadSubmit };
static enum Case fault;
static unsigned limit, checks, created, invalidated, submitted, lookups, hardware;
static bool readPool;
static VTDecompressionSessionRef live;
static CFTypeRef retained;
static VTDecompressionOutputCallbackRecord callback;
static OSStatus lookup(VTSessionRef session, CFStringRef key, CFAllocatorRef alloc, void *out) {
    assert(session == live && live && !submitted && readPool && !lookups && !retained);
    assert(!alloc && key == kVTDecompressionPropertyKey_PixelBufferPool && out && !*(CFTypeRef *)out);
    ++lookups;
    if (fault == LookupError) return -12900;
    if (fault == EmptyPool) return 0;
    if (fault == WrongType) *(CFTypeRef *)out = CFRetain(kCFBooleanFalse);
    else assert(!VTSessionCopyProperty(session, key, alloc, out));
    retained = *(CFTypeRef *)out;
    assert(retained);
    return fault == ErrorWithObject ? -467 : 0;
}
static void releaseTest(CFTypeRef item) {
    if (item == retained) { assert(!submitted); retained = NULL; }
    CFRelease(item);
}
static OSStatus after(VTSessionRef session, CFStringRef key, CFAllocatorRef alloc, void *out) {
    assert(live && session == live && submitted == 1 && !retained && !hardware);
    assert(key == kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder);
    ++hardware;
    return VTSessionCopyProperty(session, key, alloc, out);
}

#define TB_VIDEO_POOL_ORDER 1
#define CFRelease releaseTest
#define VTSessionCopyProperty lookup
#define main unused_video_entry
#include "TbVideo27.c"
#undef main
#undef CFRelease

static const struct tb_hd_clip *movie;

static OSStatus create(CFAllocatorRef allocator, CMVideoFormatDescriptionRef fmt,
                       CFDictionaryRef spec, CFDictionaryRef attrs,
                       const VTDecompressionOutputCallbackRecord *out, VTDecompressionSessionRef *s) {
    assert(!live && !created && !allocator && fmt && !spec && out && s && !*s);
    assert(attrs && CFDictionaryGetCount(attrs) == 1);
    CFNumberRef number = CFDictionaryGetValue(attrs, kCVPixelBufferPixelFormatTypeKey);
    int32_t format = 0;
    assert(number && CFNumberGetValue(number, kCFNumberSInt32Type, &format));
    assert(format == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    ++created;
    if (fault == NoSession) return -12903;
    callback = *out;
    assert(!VTDecompressionSessionCreate(allocator, fmt, spec, attrs, out, s) && *s);
    live = *s;
    return 0;
}

static void closeSession(VTDecompressionSessionRef s) {
    assert(live && s == live && !retained && !invalidated);
    VTDecompressionSessionInvalidate(s);
    live = NULL;
    ++invalidated;
}

static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef sample, VTDecodeFrameFlags flags,
                       void *source, VTDecodeInfoFlags *info) {
    assert(s == live && !retained && lookups == readPool && !submitted && !hardware && !flags && !*info);
    assert(CMSampleBufferGetNumSamples(sample) == 1 && source);
    assert(negotiation_time(CMSampleBufferGetPresentationTimeStamp(sample), 0));
    assert(negotiation_time(CMSampleBufferGetDecodeTimeStamp(sample), 0));
    assert(negotiation_time(CMSampleBufferGetDuration(sample), 1));
    const unsigned j = movie->codec == 264 ? 2 : 3;
    CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
    char *data = NULL;
    size_t size = 0;
    assert(block && !CMBlockBufferGetDataPointer(block, 0, NULL, &size, &data));
    assert(size == movie->offset[j+1] - movie->offset[j]);
    assert(!memcmp(data, movie->data + movie->offset[j], size));
    ++submitted;
    if (fault == BadSubmit) return -490;
    if (fault >= BadCallback && fault <= WrongTime) {
        callback.decompressionOutputCallback(callback.decompressionOutputRefCon, source,
            fault == BadCallback ? -12911 : 0, fault == Dropped ? kVTDecodeInfo_FrameDropped : 0,
            NULL, fault == WrongTime ? kCMTimeInvalid : kCMTimeZero, CMTimeMake(1,30));
        return 0;
    }
    return VTDecompressionSessionDecodeFrame(s, sample, flags, source, info);
}

static const char *gateCheck(struct Gate *gate) {
    (void)gate;
    assert(!retained);
    return ++checks == limit ? "thermal" : NULL;
}

int main(void) {
    alarm(24);
    struct tb_video_api api = {0};
    assert(!tb_video_open(&api));
    api.VTDecompressionSessionCreate = create;
    api.VTDecompressionSessionDecodeFrame = decode;
    api.VTDecompressionSessionInvalidate = closeSession;
    api.VTSessionCopyProperty = after;
    unsigned cases = 0;
    for (unsigned k = 0; k < TB_HD_CLIPS; ++k) {
        if (tb_hd[k].h != 720) continue;
        struct tb_hd_clip fixture = tb_hd[k]; // single-bit fault in the reference only
        movie = &fixture;
        for (unsigned arm = 0; arm < 2; ++arm) {
            readPool = arm;
            for (fault = Real; fault <= BadSubmit; ++fault) {
                if (!readPool && fault >= LookupError && fault <= ErrorWithObject) continue;
                for (limit = 0; limit <= (fault == Real ? 6u : 0u); ++limit) {
                    checks = created = invalidated = submitted = lookups = hardware = 0;
                    struct Gate gate = {.check = gateCheck};
                    struct Negotiation n = {.readPool = readPool};
                    struct tb_video_run *r = &n.verifier.common;
                    r->a = &api;
                    r->codec = movie->codec;
                    if (fault == BadCRC) fixture.frame_crc[0] ^= 1;
                    negotiate_session(&n, movie, true, &gate, tb_video_clock());
                    if (fault == BadCRC) fixture.frame_crc[0] ^= 1;
                    assert(!live && !retained && invalidated == (created && fault != NoSession));
                    assert(lookups == (readPool && fault != NoSession && (!limit || limit >= 4)));
                    assert(lookups == n.attempted && submitted == n.submitted);
                    assert(submitted == (fault != NoSession && (!limit || limit >= 6)));
                    assert(hardware == (submitted && !limit));
                    if (limit) assert(n.skip && !strcmp(n.skip, "thermal") && checks == limit);
                    else assert(!n.skip);
                    if (limit && limit < 6) assert(r->stage == 16);
                    else if (fault == NoSession) assert(r->stage == 5 && r->status == -12903);
                    else if (fault == BadSubmit) assert(r->stage == 8 && r->status == -490);
                    else if (fault == BadCRC) assert(r->stage == 15 && n.steps->image && !n.steps->verified);
                    else if (fault == WrongTime) assert(r->stage == 10);
                    else if (fault >= BadCallback && fault <= Dropped) assert(r->stage == 9 && !n.steps->image);
                    else assert(!r->stage && n.steps->verified && n.steps->image);
                    struct Report report = {0};
                    assert(order_report(&report, &n, readPool ? "read1" : "none1", NULL, 1));
                    assert(report.lines == 1 && report.size < 512);
                    assert(fwrite(report.data, 1, report.size, stdout) == report.size);
                    ++cases;
                }
            }
        }
    }
    assert(cases == 64);
    return 0;
}
