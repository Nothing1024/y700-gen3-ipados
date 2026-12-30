// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the two pinned fixtures are input. Local builds require both original silent MP4s.
#if CHECK27_PREVIEW
#import "Preview.h"
#if CHECK27_PREVIEW_METAL
#import "PreviewMetal.h"
#else
@class PreviewMetal;
#endif
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
#import <QuartzCore/QuartzCore.h>
#endif
#if CHECK27_PREVIEW_LOCAL
#import "TbFrameLocal27.h"
#include <math.h>
#endif
#if CHECK27_PREVIEW_FULL_RES
#include "TbColor720.h"
#include "Preview720Checks.h"
#else
#include "TbColor27.h"
#endif
#include <libavcodec/avcodec.h>
#include <libavutil/log.h>
#include <zlib.h>

enum { W = 1280, H = 720, Width = W / 2, Height = H / 2, Active = W * H * 3 / 2 };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[PreviewFrames + 1], crc[PreviewFrames], all;
};
#include "Fixtures.h"
_Static_assert(sizeof clips / sizeof clips[0] == PreviewClips, "Expected two fixtures");

#if CHECK27_PREVIEW_LOCAL
#if CHECK27_PREVIEW_MOTION
static void releasePackets(struct TbFrameLocal **packets) { free(*packets); }
#endif
// Check both files before delivering any image. Only the reader's packets go to FFmpeg.
static PreviewStatus readClips(struct TbFrameLocal *inputs, struct Clip *loaded, CheckAllowed allowed) {
    _Static_assert(sizeof inputs[0].offsets == sizeof clips[0].offsets, "Expected 30 access units");
    _Static_assert(PreviewClips == 2, "One checked pair only");
    bool ok = tb_frame_local_pair(inputs, ^bool{ return allowed(); });
    if (!allowed()) return PreviewStopped;
    if (!ok) return PreviewLocalError;
    for (unsigned i = 0; i < PreviewClips; ++i) {
        if (!allowed()) return PreviewStopped;
        struct TbFrameLocal *input = &inputs[i];
        const struct Clip *ref = &clips[i];
#if CHECK27_PREVIEW_REORDER
        if (input->samples != PreviewFrames || input->verified != (i ? 62636u : 64164u) ||
            input->payload != (i ? 61320u : 62960u) || input->length != ref->length ||
#elif CHECK27_PREVIEW_MOTION
        if (input->samples != PreviewFrames || input->verified != (i ? 101798u : 123661u) ||
            input->payload != (i ? 100782u : 122713u) || input->length != ref->length ||
#else
        if (input->samples != PreviewFrames || input->verified != (i ? 2735u : 3559u) ||
            input->payload != (i ? 1751u : 2636u) || input->length != ref->length ||
#endif
            input->length > sizeof input->data ||
            memcmp(input->offsets, ref->offsets, sizeof ref->offsets) ||
            memcmp(input->data, ref->data, ref->length)) return PreviewLocalError;
        loaded[i] = *ref;
        loaded[i].data = input->data;
        memcpy(loaded[i].offsets, input->offsets, sizeof input->offsets);
    }
    return PreviewOK;
}
#endif

// The probe's references use tightly packed NV12. Exclude all decoder padding.
static BOOL verifyFrame(const AVFrame *frame, const struct Clip *clip, unsigned n, uLong *total) {
    if (n >= PreviewFrames || frame->pts != n || frame->width != W || frame->height != H ||
        frame->format != AV_PIX_FMT_YUV420P || frame->decode_error_flags ||
        (frame->flags & AV_FRAME_FLAG_CORRUPT)) return NO;
    for (unsigned p = 0; p < 3; ++p) {
        if (!frame->data[p] || frame->linesize[p] < (p ? Width : W) ||
            frame->linesize[p] > 16384) return NO;
    }
    uLong crc = 0;
    if (frame->linesize[0] == W) {
        crc = crc32(0, frame->data[0], W * H);
    } else {
        for (int y = 0; y < H; ++y)
            crc = crc32(crc, frame->data[0] + y * frame->linesize[0], W);
    }
    uint8_t uv[W];
    for (int y = 0; y < Height; ++y) {
        const uint8_t *u = frame->data[1] + y * frame->linesize[1];
        const uint8_t *v = frame->data[2] + y * frame->linesize[2];
#if defined(__aarch64__) && defined(__ARM_NEON)
        _Static_assert(Width % 16 == 0, "Expected complete chroma vectors");
        for (int x = 0; x < Width; x += 16) {
            uint8x16x2_t pair = {{vld1q_u8(u+x), vld1q_u8(v+x)}};
            vst2q_u8(uv+2*x, pair);
        }
#else
        for (int x = 0; x < Width; ++x) {
            uv[2*x] = u[x];
            uv[2*x+1] = v[x];
        }
#endif
        crc = crc32(crc, uv, W);
    }
    if (crc != clip->crc[n]) return NO;
    *total = crc32_combine(*total, crc, Active);
    return n + 1 < PreviewFrames || *total == clip->all;
}

#if !CHECK27_PREVIEW_METAL
static void freePixels(void *info, const void *bytes, size_t size) {
    (void)info;
    (void)size;
    free((void *)bytes);
}
#endif

// Both variants use limited-range BT.709. Only full resolution keeps each individual luma.
static CGImageRef copyPreview(const AVFrame *frame, CGColorSpaceRef space, uLong *signature,
                              PreviewMetal *gpu, CheckAllowed allowed, PreviewStatus *failure) {
    *failure = PreviewImageError;
#if CHECK27_PREVIEW_METAL
    NSMutableData *imageBytes = [[NSMutableData alloc] initWithLength:PreviewBytes];
    if (!imageBytes || !gpu) return NULL;
    PreviewStatus converted = [gpu convert:imageBytes planes:frame->data strides:frame->linesize allowed:allowed];
    if (converted != PreviewOK) { *failure = converted; return NULL; }
    *signature = crc32(0, imageBytes.bytes, PreviewBytes);
    // The completed image owns its immutable contents after this handoff.
    CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)imageBytes);
    if (!provider) return NULL;
#else
    (void)gpu;
    (void)allowed;
    const size_t size = PreviewBytes;
    uint8_t *pixels = malloc(size);
    if (!pixels) return NULL;
#if CHECK27_PREVIEW_FULL_RES
    _Static_assert(H % 2 == 0, "Expected complete luma row pairs");
    for (int y = 0; y < H; y += 2) {
        const uint8_t *a = frame->data[0] + y * frame->linesize[0], *b = a + frame->linesize[0];
        const uint8_t *u = frame->data[1] + (y/2) * frame->linesize[1];
        const uint8_t *v = frame->data[2] + (y/2) * frame->linesize[2];
        uint8_t *dst = pixels + y * W * 4;
        tb_color720_row_pair(a, b, u, v, dst, dst + 4*W, W);
    }
    *signature = crc32(0, pixels, PreviewBytes);
#else
    (void)signature;
    for (int y = 0; y < Height; ++y) {
        const uint8_t *a = frame->data[0] + 2*y * frame->linesize[0], *b = a + frame->linesize[0];
        const uint8_t *u = frame->data[1] + y * frame->linesize[1];
        const uint8_t *v = frame->data[2] + y * frame->linesize[2];
        uint8_t *pixel = pixels + y * Width * 4;
        tb_color27_row(a, b, u, v, pixel, Width);
    }
#endif
    CGDataProviderRef provider = CGDataProviderCreateWithData(NULL, pixels, size, freePixels);
    if (!provider) { free(pixels); return NULL; }
#endif
    CGImageRef image = CGImageCreate(PreviewWidth, PreviewHeight, 8, 32, 4 * PreviewWidth, space,
        kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big, provider, NULL, false,
        kCGRenderingIntentDefault);
    CGDataProviderRelease(provider);
    return image;
}

#if CHECK27_PREVIEW_REORDER
_Static_assert(sizeof reorderPTS / sizeof *reorderPTS == PreviewFrames &&
               sizeof reorderDTS / sizeof *reorderDTS == PreviewFrames, "Expected 30 packet timestamps");

// These two pinned streams return exactly one picture per send after startup.
// The final P picture is delivered by the drain, which has no packet DTS.
static bool validPicture(const AVCodecContext *ctx, const AVFrame *picture, unsigned n) {
    enum AVPictureType type = !n ? AV_PICTURE_TYPE_I :
        (n < PreviewFrames - 1 && (n & 1)) ? AV_PICTURE_TYPE_B : AV_PICTURE_TYPE_P;
    return n < PreviewFrames && ctx->has_b_frames == 1 && picture->pts == n && picture->duration == 1 &&
        picture->pkt_dts == (n == PreviewFrames - 1 ? AV_NOPTS_VALUE : (int64_t)n) &&
        picture->pict_type == type && !!(picture->flags & AV_FRAME_FLAG_KEY) == !n &&
        !(picture->flags & (AV_FRAME_FLAG_DISCARD | AV_FRAME_FLAG_INTERLACED));
}
#endif

static PreviewStatus play(unsigned index, const struct Clip *clip, CGColorSpaceRef space,
                          CheckAllowed allowed, PreviewSink sink, PreviewMetal *gpu) {
    const AVCodec *codec = avcodec_find_decoder(index ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
    if (!codec || strcmp(codec->name, index ? "hevc" : "h264")) return PreviewDecoderError;
    AVCodecContext *ctx = avcodec_alloc_context3(codec);
    AVPacket *packet = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    PreviewStatus status = PreviewDecoderError;
    unsigned n = 0;
    uLong total = 0;
#if CHECK27_PREVIEW_FULL_RES
    uLong rgbaTotal = 0;
#endif
    if (!ctx || !packet || !frame) goto done;
    ctx->thread_count = 1;
    ctx->thread_type = 0;
    ctx->max_pixels = W * 800;
#if CHECK27_PREVIEW_REORDER
    ctx->pkt_timebase = (AVRational){1, 30};
#endif
    if (avcodec_open2(ctx, codec, NULL) < 0) goto done;
    for (unsigned i = 0; i <= PreviewFrames; ++i) {
        if (!allowed()) { status = PreviewStopped; goto done; }
        if (i < PreviewFrames) {
            unsigned begin = clip->offsets[i], end = clip->offsets[i + 1];
            if (end <= begin || end > clip->length || av_new_packet(packet, (int)(end - begin)) < 0)
                goto done;
            memcpy(packet->data, clip->data + begin, end - begin);
#if CHECK27_PREVIEW_REORDER
            // AVAssetReader's one-frame edit offset was checked before loading.
            packet->pts = reorderPTS[i];
            packet->dts = reorderDTS[i];
            packet->duration = 1;
            packet->time_base = ctx->pkt_timebase;
#else
            packet->pts = packet->dts = i;
#endif
        }
        int rc = avcodec_send_packet(ctx, i < PreviewFrames ? packet : NULL);
        av_packet_unref(packet);
        if (rc < 0) goto done;
        for (;;) {
            if (!allowed()) { status = PreviewStopped; goto done; }
            rc = avcodec_receive_frame(ctx, frame);
            if (rc == (i < PreviewFrames ? AVERROR(EAGAIN) : AVERROR_EOF)) {
#if CHECK27_PREVIEW_REORDER
                if (n != i) { status = PreviewFrameError; goto done; }
#endif
                break;
            }
            if (rc < 0) goto done;
#if CHECK27_PREVIEW_REORDER
            if (n + 1 != i || !validPicture(ctx, frame, n)) { status = PreviewFrameError; goto done; }
#endif
            if (!verifyFrame(frame, clip, n, &total)) { status = PreviewFrameError; goto done; }
#if CHECK27_PREVIEW_REORDER
            if (total != previewNVPrefix[index][n+1]) { status = PreviewFrameError; goto done; }
#endif
            if (!allowed()) { status = PreviewStopped; goto done; }
            uLong signature = 0;
            PreviewStatus failure;
            CGImageRef image;
            // Release temporary backing-store references before waiting for the UI.
            @autoreleasepool {
                image = copyPreview(frame, space, &signature, gpu, allowed, &failure);
            }
            av_frame_unref(frame);
            if (!image) { status = failure; goto done; }
#if CHECK27_PREVIEW_FULL_RES
            rgbaTotal = crc32_combine(rgbaTotal, signature, PreviewBytes);
            if (signature != previewCRC[index][n] || rgbaTotal != previewPrefix[index][n+1]) {
                CGImageRelease(image);
                status = PreviewFrameError;
                goto done;
            }
#endif
            BOOL shown = allowed() && sink(index, n, image);
            CGImageRelease(image);
            if (!shown) { status = PreviewStopped; goto done; }
            ++n;
        }
    }
    status = n == PreviewFrames ? PreviewOK : PreviewFrameError;
done:
    av_packet_free(&packet);
    av_frame_free(&frame);
    avcodec_free_context(&ctx);
    return status;
}

PreviewStatus RunPreview(CheckAllowed allowed, PreviewSink sink) {
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
    return RunPreviewUntil(CACurrentMediaTime() + PreviewSeconds, allowed, sink);
}

PreviewStatus RunPreviewUntil(double deadline, CheckAllowed allowed, PreviewSink sink) {
#endif
#if CHECK27_PREVIEW_LOCAL
    if (NSThread.isMainThread || !allowed || !sink || !isfinite(deadline)) return PreviewStopped;
    deadline = fmin(deadline, CACurrentMediaTime() + PreviewSeconds);
    CheckAllowed upstream = allowed;
    __block BOOL stopped = NO;
    allowed = ^BOOL{
        if (!stopped && (!upstream() || CACurrentMediaTime() >= deadline ||
                         NSProcessInfo.processInfo.thermalState >= NSProcessInfoThermalStateSerious))
            stopped = YES;
        return !stopped;
    };
#if CHECK27_PREVIEW_MOTION
    // Each source borrows its packet storage until play() returns. Keep the
    // two 128 KiB arrays off the worker stack and release them on every exit.
    if (!allowed()) return PreviewStopped;
    struct TbFrameLocal *inputs __attribute__((cleanup(releasePackets))) = calloc(PreviewClips, sizeof *inputs);
    if (!inputs) return PreviewLocalError;
#else
    struct TbFrameLocal inputs[PreviewClips];
#endif
    struct Clip sources[PreviewClips];
    PreviewStatus read = readClips(inputs, sources, allowed);
    if (read != PreviewOK) return read;
#else
    const struct Clip *sources = clips;
#endif
    if (!allowed()) return PreviewStopped;
    PreviewMetal *gpu = nil;
#if CHECK27_PREVIEW_METAL
    gpu = [PreviewMetal new];
    if (!gpu) return PreviewMetalUnavailable;
    PreviewStatus prepared;
    @autoreleasepool {
        prepared = [gpu prepareUntil:deadline allowed:allowed];
    }
    if (prepared != PreviewOK) return prepared;
#endif
    av_log_set_level(AV_LOG_QUIET);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!space) return PreviewImageError;
    PreviewStatus status = PreviewOK;
    for (unsigned i = 0; i < PreviewClips && status == PreviewOK; ++i)
        status = allowed() ? play(i, &sources[i], space, allowed, sink, gpu) : PreviewStopped;
    CGColorSpaceRelease(space);
#if CHECK27_PREVIEW_LOCAL
    if (status == PreviewOK && !allowed()) return PreviewStopped;
#endif
    return status;
}
#endif
