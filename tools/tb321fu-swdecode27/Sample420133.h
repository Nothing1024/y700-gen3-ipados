// SPDX-License-Identifier: BSD-2-Clause-Patent
// A fixed, single-picture 420v delivery control. All storage is private to
// this sample. No layer, renderer, surface request or decoder session.
#pragma once
#include <CoreVideo/CoreVideo.h>
#include <CoreMedia/CoreMedia.h>

enum { Luma133 = W * H, Chroma133 = Luma133 / 2, Fence133 = 256,
       Bytes133 = Active + 3 * Fence133 };
_Static_assert(W == 1920 && H == 1080 && Frames == 30 &&
               Active == Luma133 + Chroma133 && W % 32 == 0 && H % 60 == 0,
               "Expected the fixed 1080p pair");

static bool guards133(const uint8_t *b) {
    for (unsigned i = 0; i < Fence133; ++i)
        if (b[i] != 0xa5 || b[Fence133+Luma133+i] != 0xa5 ||
            b[Bytes133-Fence133+i] != 0xa5) return false;
    return true;
}

static void release133(void *base, const void *data, size_t length, size_t count,
                       const void *planes[]) {
    (void)data; (void)length; (void)count; (void)planes;
#if CHECK27_SAMPLES135
    release135(base);
#else
    free(base);
#endif
}

static bool tag133(CVPixelBufferRef image, CFStringRef key, CFStringRef expected) {
    CVAttachmentMode mode = kCVAttachmentMode_ShouldNotPropagate;
    CFTypeRef value = CVBufferCopyAttachment(image, key, &mode);
    if (!value) return false;
    const bool ok = mode == kCVAttachmentMode_ShouldPropagate &&
                    CFGetTypeID(value) == CFStringGetTypeID() && CFEqual(value, expected);
    CFRelease(value);
    return ok;
}

static bool equal_time133(CMTime actual, CMTime expected) {
    return actual.flags == kCMTimeFlags_Valid && actual.epoch == 0 &&
           actual.timescale > 0 && CMTimeCompare(actual, expected) == 0;
}

static bool ready133(CMSampleBufferRef sample, CVPixelBufferRef image,
                     CMVideoFormatDescriptionRef desc, unsigned n) {
    if (!sample || !image || !desc || n >= Frames ||
        !CMSampleBufferIsValid(sample) || !CMSampleBufferDataIsReady(sample) ||
        CMSampleBufferGetNumSamples(sample) != 1 ||
        CMSampleBufferGetImageBuffer(sample) != image ||
        CMSampleBufferGetFormatDescription(sample) != desc ||
        !equal_time133(CMSampleBufferGetPresentationTimeStamp(sample), CMTimeMake(n, 30)) ||
        !equal_time133(CMSampleBufferGetDuration(sample), CMTimeMake(1, 30)) ||
        !CMVideoFormatDescriptionMatchesImageBuffer(desc, image) ||
        CMFormatDescriptionGetMediaType(desc) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(desc) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
        return false;
    const CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(desc);
    return size.width == W && size.height == H &&
           tag133(image, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2) &&
           tag133(image, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2) &&
           tag133(image, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2);
}

// Only accept the two independently bounded regions we supplied. The
// generic base of a planar pixel buffer can be a descriptor, never Y.
static bool layout133(CVPixelBufferRef image, const uint8_t *b) {
    if (!image || !b || CFGetTypeID(image) != CVPixelBufferGetTypeID() ||
        CVPixelBufferGetPixelFormatType(image) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        !CVPixelBufferIsPlanar(image) || CVPixelBufferGetPlaneCount(image) != 2 ||
        CVPixelBufferGetWidth(image) != W || CVPixelBufferGetHeight(image) != H) return false;
    for (unsigned p = 0; p < 2; ++p) {
        const uint8_t *expected = b + (p ? 2*Fence133+Luma133 : Fence133);
        if (CVPixelBufferGetBaseAddressOfPlane(image, p) != expected ||
            CVPixelBufferGetBytesPerRowOfPlane(image, p) != W ||
            CVPixelBufferGetWidthOfPlane(image, p) != (W >> p) ||
            CVPixelBufferGetHeightOfPlane(image, p) != (H >> p)) return false;
    }
    return guards133(b);
}

static void copy_strip133(const AVFrame *f, unsigned top, uint8_t *y, uint8_t *uv) {
    for (unsigned j = top; j < top+60; ++j)
        memcpy(y+j*W, f->data[0]+j*f->linesize[0], W);
    for (unsigned j = top/2; j < top/2+30; ++j) {
        const uint8_t *u = f->data[1]+j*f->linesize[1];
        const uint8_t *v = f->data[2]+j*f->linesize[2];
        uint8_t *row = uv+j*W;
#if defined(__OPTIMIZE_SIZE__) && defined(__aarch64__) && defined(__ARM_NEON)
        for (unsigned x = 0; x < W/2; x += 16) {
            const uint8x16x2_t pair = {{vld1q_u8(u+x), vld1q_u8(v+x)}};
            vst2q_u8(row+2*x, pair);
        }
#else
        for (unsigned x = 0; x < W/2; ++x) {
            row[2*x] = u[x];
            row[2*x+1] = v[x];
        }
#endif
    }
}

// Hold the creation reference until the final guard check even if the sample
// is rejected. No borrowed row survives the read lock or the AVFrame.
#if CHECK27_SAMPLES135
// The foreground decoder has already checked all input backing spans, timing,
// color, frame identity and active NV12 bytes before calling this function.
static const char *sample420_133(AVFrame *f, BOOL hevc, unsigned n, uint32_t decodedCRC,
                                 CheckAllowed gate, SampleState135 *state, CMSampleBufferRef *held,
                                 const uint8_t **storage) {
#else
static const char *sample420_133(AVFrame *f, unsigned index, const struct Gate *initial,
                                 uint64_t end, struct Result *r) {
    const unsigned n = r->buf_frames;
#endif
    CVPixelBufferRef image = NULL, returned = NULL;
    CMVideoFormatDescriptionRef desc = NULL;
    CMSampleBufferRef sample = NULL;
    uint8_t *b = NULL;
    const char *stop = NULL;
    bool valid = false, locked = false;
    uLong crc = 0;
    unsigned total = 0;
    const CVPixelBufferLockFlags flags = kCVPixelBufferLock_ReadOnly;
    const CVAttachmentMode propagate = kCVAttachmentMode_ShouldPropagate;
    const CMSampleTimingInfo timing = {CMTimeMake(1, 30), CMTimeMake(n, 30), kCMTimeInvalid};
    size_t widths[2] = {W, W/2}, heights[2] = {H, H/2}, strides[2] = {W, W};
    void *planes[2];
#if CHECK27_SAMPLES135
#define SAMPLE_CHECK133() do { if (!gate()) { stop = "stop"; goto done; } } while (0)
    SAMPLE_CHECK133();
    if (n >= Frames || n != state->count || f->pts != n) goto done;
    b = allocate135(Bytes133);
    if (!b) { stop = "limit"; goto done; }
#else
#define SAMPLE_CHECK133() do { stop = gate110(initial, end, r); if (stop) goto done; } while (0)
    SAMPLE_CHECK133();
    if (index > 1 || n >= Frames || n+1 != r->frames || !input110(f, n) || f->pts != n) goto done;
    b = malloc(Bytes133);
    if (!b) goto done;
#endif
    memset(b, 0xa5, Fence133);
    memset(b+Fence133+Luma133, 0xa5, Fence133);
    memset(b+Bytes133-Fence133, 0xa5, Fence133);
    planes[0] = b+Fence133;
    planes[1] = b+2*Fence133+Luma133;
    for (unsigned top = 0; top < H; top += 60) {
        SAMPLE_CHECK133();
        copy_strip133(f, top, planes[0], planes[1]);
    }
    SAMPLE_CHECK133();
    // Disjoint planes with a guard in between. No contiguous descriptor.
    if (!guards133(b) ||
        CVPixelBufferCreateWithPlanarBytes(NULL, W, H, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
            NULL, 0, 2, planes, widths, heights, strides, release133, b, NULL, &image) ||
        !image) goto done;
    SAMPLE_CHECK133();
    CVBufferSetAttachment(image, kCVImageBufferYCbCrMatrixKey,
                          kCVImageBufferYCbCrMatrix_ITU_R_709_2, propagate);
    CVBufferSetAttachment(image, kCVImageBufferColorPrimariesKey,
                          kCVImageBufferColorPrimaries_ITU_R_709_2, propagate);
    CVBufferSetAttachment(image, kCVImageBufferTransferFunctionKey,
                          kCVImageBufferTransferFunction_ITU_R_709_2, propagate);
    SAMPLE_CHECK133();
    if (CMVideoFormatDescriptionCreateForImageBuffer(NULL, image, &desc) || !desc) goto done;
    SAMPLE_CHECK133();
    if (CMSampleBufferCreateReadyWithImageBuffer(NULL, image, desc, &timing, &sample)) goto done;
    SAMPLE_CHECK133();
    if (!ready133(sample, image, desc, n)) goto done;
#if CHECK27_SAMPLES135
    if (!CMTIME_IS_INVALID(CMSampleBufferGetDecodeTimeStamp(sample))) goto done;
#endif
    returned = CMSampleBufferGetImageBuffer(sample);
    SAMPLE_CHECK133();
    if (returned != image || CVPixelBufferLockBaseAddress(returned, flags)) goto done;
    locked = true;
    if (!layout133(returned, b)) goto done;
    // Verify both complete active planes AFTER the last write and wrapping.
    for (unsigned p = 0; p < 2; ++p) {
        SAMPLE_CHECK133();
        const uint8_t *src = CVPixelBufferGetBaseAddressOfPlane(returned, p);
        if (src != planes[p]) goto done;
        crc = crc32(crc, src, p ? Chroma133 : Luma133);
    }
    SAMPLE_CHECK133();
#if CHECK27_SAMPLES135
    if (crc != reference135(hevc)[n]) goto done;
    total = (unsigned)crc32_combine(state->crc, crc, Active);
    valid = total == decodedCRC;
#else
    if (crc != clips[index].crc[n]) goto done;
    total = (unsigned)crc32_combine(r->buf_crc, crc, Active);
    valid = total == r->crc;
#endif
#undef SAMPLE_CHECK133
done:
    if (locked && CVPixelBufferUnlockBaseAddress(returned, flags)) valid = false;
#if CHECK27_SAMPLES135
    if (valid && guards133(b)) {
        *held = sample; // Move the creation reference. Caller always releases it.
        *storage = b;
        sample = NULL;
    } else valid = false;
#endif
    if (sample) CFRelease(sample);
    if (desc) CFRelease(desc);
    if (b && !guards133(b)) valid = false;
    if (image) CVPixelBufferRelease(image);
#if CHECK27_SAMPLES135
    else if (b) release135(b);
    av_frame_unref(f);
    if (stop) return stop;
    if (!gate()) return "stop";
    if (!valid) return "sbuf";
    state->crc = total;
    ++state->count;
#else
    else free(b);
    av_frame_unref(f);
    if (stop) return stop;
    stop = gate110(initial, end, r);
    if (stop) return stop;
    if (!valid) return "sbuf";
    const unsigned us = (unsigned)((r->last_ns-r->start)/1000);
    if (us <= r->frame_end_us[n]) return "transport";
    r->buf_end_us[n] = us;
    r->buf_crc = total;
    ++r->buf_frames;
#endif
    return NULL;
}
