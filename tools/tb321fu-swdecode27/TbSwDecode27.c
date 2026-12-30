// SPDX-License-Identifier: BSD-2-Clause-Patent
// A fixed, silent software decoder control. Only FFmpeg decodes the two clips.
#define _DARWIN_C_SOURCE
#include <TargetConditionals.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>
#if defined(__OPTIMIZE_SIZE__) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif
#include <libavcodec/avcodec.h>
#include <libavutil/log.h>

#if TB_SWDECODE_SAMPLE420_133
#if TB_SWDECODE_SAMPLE420_133 != 1 || TB_SWDECODE_PIXEL_PREP121 != 1
#error "420v samples require the preparation timing control"
#endif
__attribute__((used)) static const char sample420_marker[] = "TB321FU_SW_SAMPLE420_133";
#endif

#if TB_SWDECODE_PIXEL_PREP121
#if TB_SWDECODE_PIXEL_PREP121 != 1 || TB_SWDECODE_PIXEL_HEVC118 != 1
#error "Preparation timing requires HEVC-first pixel timing"
#endif
__attribute__((used)) static const char pxprep_marker[] = "TB321FU_SW_PIXEL_PREP_121";
#endif

#if TB_SWDECODE_PIXEL_HEVC118
#if TB_SWDECODE_PIXEL_HEVC118 != 1 || TB_SWDECODE_ASSET_PIXELS111 != 1 || \
    TB_SWDECODE_PIXEL_QOS112 != 1 || TB_SWDECODE_PIXEL_USER112 != 1 || TB_SWDECODE_PIXEL_MAP113 != 1 || \
    TB_SWDECODE_HEVC_FIRST
#error "HEVC-first pixel comparison requires the complete pxmove control"
#endif
__attribute__((used)) static const char pxhevc_marker[] = "TB321FU_SW_PIXEL_HEVC_118";
#endif

#if TB_SWDECODE_PIXEL_USER112 && (TB_SWDECODE_PIXEL_USER112 != 1 || TB_SWDECODE_PIXEL_QOS112 != 1)
#error "The user-initiated comparison requires the timing control"
#endif
#if TB_SWDECODE_PIXEL_MAP113 && (TB_SWDECODE_PIXEL_MAP113 != 1 || TB_SWDECODE_PIXEL_QOS112 != 1)
#error "The frame map requires the timing control"
#endif
#if TB_SWDECODE_PIXEL_QOS112
#include "PixelQos112.h"
#endif

#if TB_SWDECODE_PIXELS110
#if TB_SWDECODE_PIXELS110 != 1 || TB_SWDECODE_PARTS != 1 || TB_SWDECODE_HD != 1 || \
    TB_SWDECODE_NEON != 1 || TB_SWDECODE_PROGRESS != 1 || TB_SWDECODE_ALLOC != 1 || \
    TB_SWDECODE_FOOTPRINT != 1 || TB_SWDECODE_BASE_DISPATCH || TB_SWDECODE_HEVC_FIRST || \
    TB_SWDECODE_EARLY_ASSET != TB_SWDECODE_ASSET_PIXELS111 || TB_SWDECODE_LOCAL_URL || TB_SWDECODE_COST94 || \
    TB_SWDECODE_CORES95 || TB_SWDECODE_COLOR104 || TB_SWDECODE_SPANS106
#error "Full-frame pixels require the AVC-first HD parts control and the selected precheck"
#endif
#if TB_SWDECODE_ASSET_PIXELS111
#if TB_SWDECODE_ASSET_PIXELS111 != 1 || TB_SWDECODE_EARLY_ASSET != 1
#error "The asset-backed comparison requires exactly one early file check"
#endif
__attribute__((used)) static const char pxasset_marker[] = "TB321FU_SW_ASSET_PIXELS_111";
#endif
__attribute__((used)) static const char pixels_marker[] = "TB321FU_SW_PIXELS_110";
#elif TB_SWDECODE_ASSET_PIXELS111
#error "The asset-backed comparison requires all-frame image validation"
#endif
#if TB_SWDECODE_SPANS106
#if TB_SWDECODE_SPANS106 != 1 || TB_SWDECODE_COLOR104 != 1
#error "Color timing requires full-size first images"
#endif
__attribute__((used)) static const char spans_marker[] = "TB321FU_SW_SPANS_106";
#endif

#if TB_SWDECODE_COLOR104
#if TB_SWDECODE_COLOR104 != 1 || TB_SWDECODE_CORES95 != 1
#error "First-picture color requires the CPU checkpoint control"
#endif
__attribute__((used)) static const char color_marker[] = "TB321FU_SW_COLOR_104";
struct SWColor104 {
    const char *stage;
    unsigned crc, us;
    int kib;
#if TB_SWDECODE_SPANS106
    unsigned spans[7];
    unsigned thread_us;
#endif
};
#endif

#if TB_SWDECODE_CORES95
#if TB_SWDECODE_CORES95 != 1 || TB_SWDECODE_COST94 != 1
#error "Logical CPU observations require the v4 decode timing control"
#endif
#include <pthread.h>
#endif

#if TB_SWDECODE_COST94
#if TB_SWDECODE_COST94 != 1 || TB_SWDECODE_EARLY_ASSET != 1 || !TB_SWDECODE_HD || !TB_SWDECODE_PROGRESS
#error "Decode timing requires the original 1080p AVC-first early asset control"
#endif
#include "Cost94.h"
#endif

#if TB_SWDECODE_EARLY_ASSET && TB_SWDECODE_LOCAL_URL
#error "Early asset and local URL are separate controls"
#endif
#if TB_SWDECODE_EARLY_ASSET || TB_SWDECODE_LOCAL_URL
#if !TB_SWDECODE_PARTS
#error "Local file controls require the first-packet phases"
#endif
#include "EarlyAsset85.h"
#endif
#if TB_SWDECODE_PARTS && (!TB_SWDECODE_FOOTPRINT || TB_SWDECODE_HEVC_FIRST || TB_SWDECODE_BASE_DISPATCH)
#error "First-packet phases require the standard AVC-first footprint mode"
#endif
#if TB_SWDECODE_HEVC_FIRST && (!TB_SWDECODE_FOOTPRINT || TB_SWDECODE_BASE_DISPATCH)
#error "HEVC first requires the normal NEON footprint configuration"
#endif
#if TB_SWDECODE_BASE_DISPATCH && !TB_SWDECODE_FOOTPRINT
#error "Baseline dispatch requires the memory progress stream"
#endif
#if TB_SWDECODE_ALLOC && !TB_SWDECODE_PROGRESS
#error "First allocation observation requires the progress stream"
#endif
#if TB_SWDECODE_HD && !TB_SWDECODE_NEON
#error "The 1080p control requires the NEON build"
#endif
#if TB_SWDECODE_NEON
#include <libavutil/cpu.h>
#if !defined(__aarch64__) || !defined(__ARM_NEON) || defined(__ARM_FEATURE_DOTPROD) || \
    defined(__ARM_FEATURE_MATMUL_INT8) || defined(__ARM_FEATURE_SVE) || defined(__ARM_FEATURE_SME) || \
    defined(__ARM_FEATURE_CRC32) || defined(__ARM_FEATURE_AES) || defined(__ARM_FEATURE_SHA3)
#error "The NEON control requires baseline AArch64 without optional extensions"
#endif
#if TARGET_OS_IOS && (!defined(__arm64e__) || !__has_feature(ptrauth_calls))
#error "The device control requires the arm64e ABI"
#endif
#if TB_SWDECODE_PIXELS110
#if TB_SWDECODE_PIXEL_HEVC118
#if TB_SWDECODE_SAMPLE420_133
#define SW_VERSION "14"
#elif TB_SWDECODE_PIXEL_PREP121
#define SW_VERSION "13"
#else
#define SW_VERSION "12"
#endif
#elif TB_SWDECODE_PIXEL_MAP113
#define SW_VERSION "11"
#elif TB_SWDECODE_PIXEL_QOS112
#define SW_VERSION "10"
#elif TB_SWDECODE_ASSET_PIXELS111
#define SW_VERSION "9"
#else
#define SW_VERSION "8"
#endif
#elif TB_SWDECODE_SPANS106
#define SW_VERSION "7"
#elif TB_SWDECODE_COLOR104
#define SW_VERSION "6"
#elif TB_SWDECODE_CORES95
#define SW_VERSION "5"
#elif TB_SWDECODE_COST94
#define SW_VERSION "4"
#elif TB_SWDECODE_HD
#define SW_VERSION "3"
#else
#define SW_VERSION "2"
#endif
#define SW_ENGINE "ffmpeg-9.0.2-neon"

static bool neon_only(void) {
    // Restrict FFmpeg to a subset of its reported flags, never add CPU capabilities.
    const int flags = av_get_cpu_flags(), baseline = AV_CPU_FLAG_ARMV8 | AV_CPU_FLAG_NEON;
    if (flags < 0 || (flags & baseline) != baseline ||
        !strstr(avcodec_configuration(), "--enable-neon")) return false;
#if TB_SWDECODE_BASE_DISPATCH
    // Keep the same NEON-enabled library and CPU prerequisite. Limit only
    // FFmpeg's runtime selection, not the instructions emitted by the compiler.
    av_force_cpu_flags(flags & AV_CPU_FLAG_ARMV8);
    return av_get_cpu_flags() == AV_CPU_FLAG_ARMV8;
#else
    av_force_cpu_flags(flags & baseline);
    return av_get_cpu_flags() == baseline;
#endif
}
#else
#define SW_VERSION "1"
#define SW_ENGINE "ffmpeg-9.0.2-software"
#endif

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include "../tb321fu-gpu27/Thermal27.h"
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Build only for iPadOS or the macOS control"
#endif

#if TB_SWDECODE_HD
enum { W = 1920, H = 1080, PaddedRows = 1152 };
#else
enum { W = 1280, H = 720, PaddedRows = 800 };
#endif
enum { Frames = 30, Active = W*H*3/2, BudgetMs = 1500 };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[Frames+1], crc[Frames], all;
};
#include "Fixtures.h"

struct Result {
    const char *stage;
    int error;
    unsigned frames, crc, us;
#if TB_SWDECODE_HD
    uint64_t start;
    unsigned frame_end_us[Frames];
#endif
#if TB_SWDECODE_PIXELS110
    uint64_t last_ns;
#if TB_SWDECODE_SAMPLE420_133
    unsigned buf_frames, buf_crc, buf_end_us[Frames];
#else
    unsigned rgb_frames, rgb_crc, rgb_end_us[Frames];
#endif
#if TB_SWDECODE_PIXEL_MAP113
    char frame_cores113[Frames];
#endif
#endif
#if TB_SWDECODE_COST94
    struct SWCost94 cost;
#endif
#if TB_SWDECODE_CORES95
    char cores[6];
#endif
#if TB_SWDECODE_COLOR104
    struct SWColor104 rgba;
#endif
};

#if TB_SWDECODE_CORES95
// Instantaneous caller observation only. No residency, affinity or retry.
static void sample_core95(struct Result *r) {
    static const uint8_t points[] = {1, 4, 8, 16, 24, 30};
    _Static_assert(sizeof points == sizeof r->cores, "core observation count");
    for (unsigned i = 0; i < sizeof points; ++i) {
        if (r->frames != points[i]) continue;
        size_t cpu = SIZE_MAX;
        int rc = pthread_cpu_number_np(&cpu);
        r->cores[i] = !rc && cpu < 8 ? (char)('0' + cpu) : '?';
        return;
    }
}
#endif

// Same initial qualification and loopback checks as tb321fu-av27.
struct Gate { unsigned t, cpu; };
#if TB_SWDECODE_PROGRESS
#include "Progress27.h"
#endif
static uint64_t now_ms(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000000; }

#if TARGET_OS_IOS
static bool snapshot(struct Gate *g, struct TbSample *s, bool *cool) {
    uint32_t words[3][64];
    size_t size = sizeof words;
    if (sysctlbyname("kern.tb321fu.snapshot27", words, &size, NULL, 0) || !tb_sample(words, size, s))
        return false;
    const uint32_t *p = words[0], *aux = words[1];
    g->t = s->t;
    g->cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
    *cool = g->cpu && g->cpu < 80000 && tb_cool(*s) && s->gpu > 0 && !aux[50] && aux[52] == 100 &&
            (!(p[34] & 4) || (p[37] && p[37] < 43000));
    return true;
}

static const char *qualify(struct Gate *g) {
    struct TbSample prev = {0};
    const uint64_t until = now_ms() + 27000;
    while (now_ms() < until) {
#if TB_SWDECODE_PROGRESS
        if (!stream_accept()) return "transport";
#endif
        struct Gate next;
        struct TbSample sample;
        bool cool;
        if (snapshot(&next, &sample, &cool)) {
            if (sample.t > 55 || sample.t < prev.t) break;
            bool fresh = tb_fresh(prev, sample) && sample.t == prev.t + 5 &&
                         sample.elapsed - prev.elapsed <= 7000;
            prev = sample;
            if (fresh && sample.t >= 45 && (cool || sample.t == 55)) {
#if TB_SWDECODE_PROGRESS
                // Never start work for an absent reader. No extension to the sample window.
                if (stream_client < 0) {
                    if (sample.t == 55) return "transport";
                    usleep(250000);
                    continue;
                }
#endif
                *g = next;
                if (!cool) return "thermal";
                return NULL;
            }
        }
        usleep(250000);
    }
    return "snapshot";
}

static bool publish(const char *line, size_t size) {
#if TB_SWDECODE_PROGRESS
    return stream_send(line, size);
#else
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43280), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int listener = socket(AF_INET, SOCK_STREAM, 0), fd = -1;
    if (listener < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    if (!fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (const struct sockaddr *)&address, sizeof address) && !listen(listener, 1)) {
        struct pollfd pending = {.fd = listener, .events = POLLIN};
        if (poll(&pending, 1, 8000) == 1 && (pending.revents & POLLIN))
            fd = accept(listener, (struct sockaddr *)&peer, &length);
    }
    close(listener);
    if (fd < 0) return false;
    size_t sent = 0;
    if (length == sizeof peer && peer.sin_family == AF_INET && peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK)) {
        while (sent < size) {
            ssize_t n = send(fd, line + sent, size - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
            if (n <= 0) break;
            sent += (size_t)n;
        }
    }
    close(fd);
    return sent == size;
#endif
}
#endif

static const char *check(const struct Gate *initial, uint64_t end) {
    if (now_ms() >= end) return "timeout";
#if TARGET_OS_IOS
    struct Gate current;
    struct TbSample sample;
    bool cool;
    if (!snapshot(&current, &sample, &cool) || current.t < initial->t || current.t > initial->t + 5)
        return "snapshot";
    if (!cool) return "thermal";
#else
    (void)initial;
#endif
    return NULL;
}

#if TB_SWDECODE_COLOR104
#include "Color104.h"
#endif
#if TB_SWDECODE_PIXELS110
#include "Pixels110.h"
#if TB_SWDECODE_PIXEL_MAP113
#include "PixelMap113.h"
#endif
#endif

#if TB_SWDECODE_EARLY_ASSET || TB_SWDECODE_LOCAL_URL
struct AssetGate {
    const struct Gate *initial;
    uint64_t end;
    const char *stop;
};

static bool asset_allowed(void *context) {
    struct AssetGate *gate = context;
    if (!gate->stop) gate->stop = check(gate->initial, gate->end);
    return !gate->stop;
}

static const char *early_asset(const struct Gate *initial, uint64_t end) {
    // Share the original budget. Only this thread may read snapshots or
    // retain a pointer to the initial observation.
    struct AssetGate gate = { .initial = initial, .end = end };
#if TB_SWDECODE_PIXEL_PREP121
    const bool ok = tb_sw_early_asset121(asset_allowed, &gate, end * 1000000ULL, &prep121.asset);
#else
    const bool ok = tb_sw_early_asset85(asset_allowed, &gate, end * 1000000ULL);
#endif
    if (!asset_allowed(&gate)) return gate.stop;
#if TB_SWDECODE_LOCAL_URL
    return ok ? NULL : "url_error";
#else
    return ok ? NULL : "asset_error";
#endif
}
#endif

static bool verify(const struct Clip *clip, const AVFrame *frame, struct Result *r) {
    if (r->frames >= Frames || frame->pts != r->frames) { r->stage = "order"; return false; }
    if (frame->format != AV_PIX_FMT_YUV420P || frame->width != W || frame->height != H ||
        frame->decode_error_flags || (frame->flags & AV_FRAME_FLAG_CORRUPT)) {
        r->stage = "layout"; return false;
    }
    for (unsigned p = 0; p < 3; ++p) {
        if (!frame->data[p] || frame->linesize[p] < (p ? W/2 : W) || frame->linesize[p] > 16384) {
            r->stage = "layout"; return false;
        }
    }
    uLong crc = 0;
    // Match the existing NV12 references, excluding any allocation padding.
    if (frame->linesize[0] == W) crc = crc32(0, frame->data[0], W*H);
    else for (unsigned y = 0; y < H; ++y)
        crc = crc32(crc, frame->data[0] + y*frame->linesize[0], W);
    uint8_t uv[W];
    for (unsigned y = 0; y < H/2; ++y) {
        const uint8_t *u = frame->data[1] + y*frame->linesize[1];
        const uint8_t *v = frame->data[2] + y*frame->linesize[2];
#if defined(__OPTIMIZE_SIZE__) && defined(__aarch64__) && defined(__ARM_NEON)
        _Static_assert(W % 32 == 0, "Expected complete HD chroma vectors");
        for (unsigned x = 0; x < W/2; x += 16) {
            const uint8x16x2_t pair = {{vld1q_u8(u+x), vld1q_u8(v+x)}};
            vst2q_u8(uv+2*x, pair);
        }
#else
        for (unsigned x = 0; x < W/2; ++x) {
            uv[x*2] = u[x];
            uv[x*2+1] = v[x];
        }
#endif
        crc = crc32(crc, uv, W);
    }
    if (crc != clip->crc[r->frames]) { r->stage = "crc"; return false; }
    r->crc = (unsigned)crc32_combine(r->crc, crc, Active);
#if TB_SWDECODE_HD
#if TB_SWDECODE_PIXELS110
    if (!tick110(r)) { r->stage = "transport"; return false; }
    const unsigned us = (unsigned)((r->last_ns - r->start) / 1000);
#if TB_SWDECODE_SAMPLE420_133
    if (!us || (r->frames && us <= r->buf_end_us[r->frames-1])) {
#else
    if (!us || (r->frames && us <= r->rgb_end_us[r->frames-1])) {
#endif
        r->stage = "transport"; return false;
    }
    r->frame_end_us[r->frames] = us;
#elif TB_SWDECODE_COST94
    // Preserve the timestamp immediately after CRC acceptance. Use the very
    // same endpoint for the verification cost and the 16-frame prefix.
    r->cost.verifiedAt = wall94();
    r->frame_end_us[r->frames] = (unsigned)((r->cost.verifiedAt - r->start) / 1000);
#else
    r->frame_end_us[r->frames] = (unsigned)((clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) - r->start) / 1000);
#endif
#endif
    ++r->frames;
    return true;
}

#if TB_SWDECODE_ALLOC
struct FirstAllocation {
    struct Gate gate;
    bool seen, ready, lost;
#if TB_SWDECODE_PARTS
    unsigned parts;
#endif
};

static int observe_buffer(AVCodecContext *ctx, AVFrame *frame, int flags) {
    struct FirstAllocation *first = ctx->opaque;
    if (first->seen) return avcodec_default_get_buffer2(ctx, frame, flags);
    first->seen = true;
    first->lost = !step("buffer", &first->gate, SW_FIRST_CODEC, NULL);
    int rc = avcodec_default_get_buffer2(ctx, frame, flags);
    first->ready = rc >= 0;
    if (!first->lost)
        first->lost = !step(first->ready ? "ready" : "denied", &first->gate, SW_FIRST_CODEC, NULL);
    return rc;
}

#if TB_SWDECODE_PARTS
// This executable owns the sole, single-threaded decoder. These two log
// templates are specific to the pinned FFmpeg build and our fixed IDR. Do
// not format, copy or forward any library message or variadic argument.
static AVCodecContext *observed_decoder;
static void observe_part(void *source, int level, const char *format, va_list args) {
    (void)args;
    if (!observed_decoder || source != observed_decoder || level != AV_LOG_DEBUG || !format) return;
    struct FirstAllocation *first = observed_decoder->opaque;
    if (!first->ready || first->lost) return;
    const char *stage;
    if (first->parts == 0 && !strncmp(format, "slice:", 6)) stage = "slice";
    else if (first->parts == 1 && !strcmp(format, "no mmco here\n")) stage = "mark";
    else return;
    ++first->parts;
    first->lost = !step(stage, &first->gate, SW_FIRST_CODEC, NULL);
}
#endif

// This decoder has one thread and invokes get_buffer2 synchronously during send.
// Restore both fields before any exit, including failure of a progress write.
static bool observe_send(AVCodecContext *ctx, const AVPacket *packet,
                         const struct Gate *initial, struct Result *r) {
    struct FirstAllocation first = { .gate = *initial };
    void *saved = ctx->opaque;
    int (*get_buffer)(AVCodecContext *, AVFrame *, int) = ctx->get_buffer2;
    ctx->opaque = &first;
    ctx->get_buffer2 = observe_buffer;
#if TB_SWDECODE_PARTS
    const int saved_debug = ctx->debug;
    ctx->debug |= FF_DEBUG_PICT_INFO | FF_DEBUG_MMCO;
    observed_decoder = ctx;
    av_log_set_callback(observe_part);
#endif
#if TB_SWDECODE_COST94
    r->error = send94(ctx, packet, &r->cost);
#else
    r->error = avcodec_send_packet(ctx, packet);
#endif
#if TB_SWDECODE_PARTS
    av_log_set_callback(av_log_default_callback);
    observed_decoder = NULL;
    ctx->debug = saved_debug;
    // A successful send without both known first-packet milestones leaves
    // the observation incomplete. Never invent progress or a decoder error.
    if (r->error >= 0 && first.parts != 2) first.lost = true;
#endif
    ctx->get_buffer2 = get_buffer;
    ctx->opaque = saved;
    if (r->error >= 0 && !first.ready) r->error = AVERROR_INVALIDDATA;
    return !first.lost && step(r->error < 0 ? "reject" : "sent", initial, SW_FIRST_CODEC, r);
}
#endif

static const char *decode(unsigned index, const struct Gate *initial, uint64_t end, struct Result *r) {
#if TB_SWDECODE_PROGRESS
    if (!step("open", initial, 264+index, NULL)) return "transport";
#endif
    const struct Clip *clip = &clips[index];
    const AVCodec *codec = avcodec_find_decoder(index ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
    AVCodecContext *ctx = codec ? avcodec_alloc_context3(codec) : NULL;
    AVPacket *packet = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    const char *stop = NULL;
    r->stage = "alloc";
    if (!ctx || !frame || !packet) goto done;
    if (strcmp(codec->name, index ? "hevc" : "h264")) { r->stage = "decoder"; goto done; }
    ctx->thread_count = 1;
    ctx->thread_type = 0;
    // Decoder allocation may include padded rows. verify() accepts visible pixels only.
    ctx->max_pixels = W*PaddedRows;
#if TB_SWDECODE_PIXELS110
    stop = gate110(initial, end, r);
    if (stop) { r->stage = stop; goto done; }
#endif
    r->stage = "open";
    r->error = avcodec_open2(ctx, codec, NULL);
    if (r->error < 0) goto done;
    for (unsigned i = 0; i <= Frames; ++i) {
#if TB_SWDECODE_PIXELS110
        stop = gate110(initial, end, r);
#elif TB_SWDECODE_HD
        stop = check(initial, end);
#else
        if (i % 5 == 0) stop = check(initial, end);
        else if (now_ms() >= end) stop = "timeout";
#endif
        if (stop) { r->stage = stop; goto done; }
        if (i < Frames) {
            const unsigned begin = clip->offsets[i], next = clip->offsets[i+1];
            r->stage = "packet";
            if (next <= begin || next > clip->length) goto done;
            r->error = av_new_packet(packet, (int)(next - begin));
            if (r->error < 0) goto done;
            memcpy(packet->data, clip->data + begin, next - begin);
            packet->pts = packet->dts = i;
        }
#if TB_SWDECODE_PIXELS110
        if (!tick110(r)) { stop = "transport"; goto done; }
        if (r->last_ns / 1000000 >= end) { r->stage = stop = "timeout"; goto done; }
#elif TB_SWDECODE_COST94
        // The snapshot and packet preparation may cross the original limit.
        // This also guards the final NULL packet. No new progress on refusal.
        if (now_ms() >= end) { r->stage = stop = "timeout"; goto done; }
#endif
#if TB_SWDECODE_PROGRESS
        if (!i && !step("send", initial, 264+index, r)) { stop = "transport"; goto done; }
#endif
#if TB_SWDECODE_PIXELS110
        // The initial send marker opens a synchronous allocation sequence.
        // If its write used the last instant, close the prefix without
        // inventing a buffer callback, a rejection or a packet submission.
        if (!i && (!tick110(r) || r->last_ns / 1000000 >= end)) { stop = "transport"; goto done; }
#endif
        r->stage = "send";
#if TB_SWDECODE_ALLOC
        if (index == SW_FIRST_CODEC - 264 && !i) {
            if (!observe_send(ctx, packet, initial, r)) stop = "transport";
        } else
#endif
#if TB_SWDECODE_COST94
            r->error = send94(ctx, i == Frames ? NULL : packet, &r->cost);
#else
            r->error = avcodec_send_packet(ctx, i == Frames ? NULL : packet);
#endif
        av_packet_unref(packet);
#if TB_SWDECODE_ALLOC
        if (stop) goto done;
#endif
        if (r->error < 0) goto done;
#if TB_SWDECODE_PROGRESS
        if (!i && !step("receive", initial, 264+index, r)) { stop = "transport"; goto done; }
#endif
        for (;;) {
#if TB_SWDECODE_PIXELS110
            stop = gate110(initial, end, r);
            if (stop) { r->stage = stop; goto done; }
#endif
#if TB_SWDECODE_COST94
            uint64_t from = wall94();
#endif
            int rc = avcodec_receive_frame(ctx, frame);
#if TB_SWDECODE_COST94
            add94(&r->cost, &r->cost.total.receive, from, wall94());
#endif
            if (i < Frames && rc == AVERROR(EAGAIN)) break;
            if (i == Frames && rc == AVERROR_EOF) break;
            if (rc < 0) { r->stage = "receive"; r->error = rc; goto done; }
#if TB_SWDECODE_PIXELS110
            stop = gate110(initial, end, r);
            if (stop) { r->stage = stop; goto done; }
            if (r->frames >= Frames || r->frames > i || frame->pts != r->frames) {
                r->stage = "order"; goto done;
            }
            if (!input110(frame, r->frames)) { r->stage = "layout"; goto done; }
            if (!verify(clip, frame, r)) {
                if (!strcmp(r->stage, "transport")) stop = r->stage;
                goto done;
            }
            // All four progress points still refer to the verified NV12 prefix,
            // even if conversion or the first gate of that conversion fails.
            if ((r->frames == 1 || r->frames % 10 == 0) &&
                !step("frame", initial, 264+index, r)) { stop = "transport"; goto done; }
#if TB_SWDECODE_SAMPLE420_133
            const char *failure = sample420_133(frame, index, initial, end, r);
#else
            const char *failure = pixels110(frame, index, initial, end, r);
#endif
            if (failure) {
                r->stage = failure;
#if TB_SWDECODE_SAMPLE420_133
                if (strcmp(failure, "sbuf")) stop = failure;
#else
                if (strcmp(failure, "rgba")) stop = failure;
#endif
                goto done;
            }
#if TB_SWDECODE_PIXEL_MAP113
            if (!sample113(r)) { stop = "transport"; goto done; }
#endif
#else
#if TB_SWDECODE_COST94
            from = wall94();
            bool valid = verify(clip, frame, r);
            add94(&r->cost, &r->cost.total.verify, from, valid ? r->cost.verifiedAt : wall94());
            if (!valid) goto done;
            if (r->frames == SWPrefix94) {
                r->cost.prefix = r->cost.total;
                r->cost.prefix.thread = thread_delta94(r->cost.threadStart, thread94(),
                                                       r->cost.verifiedAt - r->start);
            }
#if TB_SWDECODE_CORES95
            sample_core95(r);
#endif
#else
            if (!verify(clip, frame, r)) goto done;
#endif
#if TB_SWDECODE_COLOR104
            if (r->frames == 1) {
                // The first marker still means the YUV frame passed. Color work
                // stays outside verify and uses the same frame before release.
                if (!step("frame", initial, 264+index, r)) { stop = "transport"; goto done; }
                r->rgba = color104(frame, index, initial, end);
                const char *stage = r->rgba.stage;
                if (!stage) { stop = "transport"; goto done; }
                if (strcmp(stage, "ok")) {
                    if (!strcmp(stage, "thermal") || !strcmp(stage, "snapshot") || !strcmp(stage, "timeout"))
                        r->stage = stop = stage;
                    else
                        r->stage = "rgba";
                    goto done;
                }
                av_frame_unref(frame);
                continue;
            }
#endif
            av_frame_unref(frame);
#if TB_SWDECODE_PROGRESS
            if ((r->frames == 1 || r->frames % 10 == 0) &&
                !step("frame", initial, 264+index, r)) { stop = "transport"; goto done; }
#endif
#endif
        }
    }
#if TB_SWDECODE_PIXELS110
    stop = gate110(initial, end, r);
    if (stop) { r->stage = stop; goto done; }
#if TB_SWDECODE_SAMPLE420_133
    if (r->buf_frames != r->frames || r->buf_crc != r->crc) {
#else
    if (r->rgb_frames != r->frames || r->rgb_crc != hdPrefix108[index][r->rgb_frames]) {
#endif
        stop = "transport"; goto done;
    }
#endif
    r->stage = r->frames == Frames && r->crc == clip->all ? "ok" : "count";
done:
    av_packet_free(&packet);
    av_frame_free(&frame);
    avcodec_free_context(&ctx);
    return stop;
}

#if TB_SWDECODE_SPANS106
// A base-36 digit string of length five covers all microseconds within
// the process alarm. Keep the same line limit, including on failure.
static int emit_spans106(char *line, size_t capacity, const struct Result *r) {
    if (r->frames > Frames || (r->rgba.stage != NULL) != (r->frames != 0)) return -1;
    char ends[Frames*5 + 1];
    for (unsigned i = 0; i < r->frames; ++i) {
        unsigned value = r->frame_end_us[i];
        if (!value || value >= 40000000u) return -1;
        for (unsigned j = 5; j > 0; --j) {
            ends[i*5 + j-1] = "0123456789abcdefghijklmnopqrstuvwxyz"[value % 36];
            value /= 36;
        }
    }
    ends[r->frames*5] = '\0';
    if (!r->frames)
        return snprintf(line, capacity, ",\"ends36\":\"\",\"rgba\":null");
    const struct SWColor104 *c = &r->rgba;
    if (strcmp(c->stage, "ok"))
        return snprintf(line, capacity, ",\"ends36\":\"%s\",\"rgba\":[\"%s\",%u,%u,%d,null]",
                        ends, c->stage, c->crc, c->us, c->kib);
    const unsigned *u = c->spans;
    uint64_t sum = 0;
    for (unsigned i = 0; i < 7; ++i) sum += u[i];
    if (!c->us || c->us >= 40000000u || sum > c->us || c->us - sum > 6) return -1;
    char thread[12] = "null";
    if (c->thread_us != UINT32_MAX) {
        if (c->thread_us > c->us) return -1;
        const int n = snprintf(thread, sizeof thread, "%u", c->thread_us);
        if (n <= 0 || (size_t)n >= sizeof thread) return -1;
    }
    return snprintf(line, capacity, ",\"ends36\":\"%s\",\"rgba\":[\"%s\",%u,%u,%d,"
                    "[%u,%u,%u,%u,%u,%u,%u,%s]]", ends, c->stage, c->crc, c->us, c->kib,
                    u[0], u[1], u[2], u[3], u[4], u[5], u[6], thread);
}
#endif

#if TB_SWDECODE_COST94
static bool report(struct Gate initial, const char *status, const struct Result *results, uint64_t prep) {
#elif TB_SWDECODE_PIXEL_QOS112
static bool report(struct Gate initial, const char *status, const struct Result *results,
                   const struct SWRun112 *run) {
#else
static bool report(struct Gate initial, const char *status, const struct Result *results) {
#endif
#if TB_SWDECODE_PARTS
    char line[SWFinalBytes];
#else
    char line[1536];
#endif
    int n = snprintf(line, sizeof line,
        "{\"platform\":\"" PLATFORM "\",\"version\":" SW_VERSION ",\"engine\":\"" SW_ENGINE "\","
        "\"t\":%u,\"cpu_mc\":%u,\"status\":\"%s\",\"ok\":%s,\"clips\":[",
        initial.t, initial.cpu, status, !strcmp(status, "ok") ? "true" : "false");
    if (n <= 0 || (size_t)n >= sizeof line) return false;
    size_t used = (size_t)n;
    for (unsigned i = 0; i < 2; ++i) {
        const struct Result *r = &results[i];
        n = snprintf(line + used, sizeof line - used,
            "{\"codec\":%u,\"stage\":\"%s\",\"error\":%d,\"frames\":%u,"
            "\"checked\":%u,\"crc32\":%u,\"elapsed_us\":%u",
            264+i, r->stage ? r->stage : "skipped", r->error, r->frames,
            r->frames*Active, r->crc, r->us);
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
#if TB_SWDECODE_PIXELS110
        n = emit_pixels110(line + used, sizeof line - used, i, r);
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
#elif TB_SWDECODE_SPANS106
        n = emit_spans106(line + used, sizeof line - used, r);
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
#elif TB_SWDECODE_COLOR104
        // Lossless microseconds. 7 hex digits cover the entire 40 s process
        // alarm. Keep all 60 timestamps and the 1200-byte final line limit.
        if (r->frames > Frames || (r->rgba.stage != NULL) != (r->frames != 0)) return false;
        n = snprintf(line + used, sizeof line - used, ",\"frame_end_hex\":\"");
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
        for (unsigned j = 0; j < r->frames; ++j) {
            if (!r->frame_end_us[j] || r->frame_end_us[j] >= 40000000u) return false;
            n = snprintf(line + used, sizeof line - used, "%07x", r->frame_end_us[j]);
            if (n != 7 || (size_t)n >= sizeof line - used) return false;
            used += (size_t)n;
        }
        if (!r->frames)
            n = snprintf(line + used, sizeof line - used, "\",\"rgba\":null");
        else
            n = snprintf(line + used, sizeof line - used, "\",\"rgba\":[\"%s\",%u,%u,%d]",
                         r->rgba.stage, r->rgba.crc, r->rgba.us, r->rgba.kib);
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
#elif TB_SWDECODE_HD
        n = snprintf(line + used, sizeof line - used, ",\"frame_end_us\":[");
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
        if (r->frames > Frames) return false;
        for (unsigned j = 0; j < r->frames; ++j) {
            n = snprintf(line + used, sizeof line - used, "%s%u", j ? "," : "", r->frame_end_us[j]);
            if (n <= 0 || (size_t)n >= sizeof line - used) return false;
            used += (size_t)n;
        }
        if (used + 1 >= sizeof line) return false;
        line[used++] = ']';
#endif
#if TB_SWDECODE_COST94
        char total[SWCostChars94], prefix[SWCostChars94];
        if (!format94(total, r->stage ? &r->cost.total : NULL) ||
            !format94(prefix, r->frames >= SWPrefix94 ? &r->cost.prefix : NULL)) return false;
        n = snprintf(line + used, sizeof line - used, ",\"cost_us\":%s,\"prefix16_us\":%s}%s",
                     total, prefix, i ? "]" : ",");
#elif TB_SWDECODE_PIXEL_QOS112
        n = snprintf(line + used, sizeof line - used, "}%s", i ? "]" : ",");
#else
        n = snprintf(line + used, sizeof line - used, "}%s", i ? "]}\n" : ",");
#endif
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
    }
#if TB_SWDECODE_PIXEL_QOS112
#if TB_SWDECODE_PIXEL_MAP113
    n = emit113(line + used, sizeof line - used, run, results);
#else
    n = emit112(line + used, sizeof line - used, run);
#endif
    if (n <= 0 || (size_t)n >= sizeof line - used) return false;
    used += (size_t)n;
#elif TB_SWDECODE_COST94
#if TB_SWDECODE_CORES95
    char cores[] = "............";
    _Static_assert(sizeof cores == 2 * sizeof results[0].cores + 1, "two fixed clips");
    for (unsigned i = 0; i < 2; ++i) {
        for (unsigned j = 0; j < sizeof results[i].cores; ++j) {
            char value = results[i].cores[j];
            if (value) cores[i * sizeof results[i].cores + j] = value;
        }
    }
    if (prep == UINT64_MAX)
        n = snprintf(line + used, sizeof line - used, ",\"prep_us\":null,\"cores\":\"%s\"}\n", cores);
    else
        n = snprintf(line + used, sizeof line - used, ",\"prep_us\":%u,\"cores\":\"%s\"}\n",
                     (unsigned)(prep / 1000), cores);
#else
    if (prep == UINT64_MAX) n = snprintf(line + used, sizeof line - used, ",\"prep_us\":null}\n");
    else n = snprintf(line + used, sizeof line - used, ",\"prep_us\":%u}\n", (unsigned)(prep / 1000));
#endif
    if (n <= 0 || (size_t)n >= sizeof line - used) return false;
    used += (size_t)n;
#endif
#if TARGET_OS_IOS
    return publish(line, used);
#else
#if TB_SWDECODE_PROGRESS
    return stream_send(line, used);
#else
    return fwrite(line, 1, used, stdout) == used;
#endif
#endif
}

int main(int argc, char **argv) {
    struct Gate initial = {0};
    struct Result results[2] = {0};
    const char *status = NULL;
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(40);
#if TB_SWDECODE_PROGRESS
    if (!stream_open()) return 1;
#endif
    status = qualify(&initial);
#if TB_SWDECODE_PROGRESS
    if (stream_client < 0 || (status && !strcmp(status, "transport"))) { stream_close(); return 1; }
#endif
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(5);
#if TB_SWDECODE_PROGRESS
    if (!stream_open()) return 1;
#endif
#endif
    const uint64_t end = now_ms() + BudgetMs;
#if TB_SWDECODE_PARTS && TARGET_OS_IOS
    if (!status) {
        const uint64_t stop = stream_start_ns + 40000000000ULL;
        work_until_ns = end * 1000000ULL;
        if (work_until_ns > stop) work_until_ns = stop;
    }
#endif
#if TB_SWDECODE_PROGRESS
    if (!status && !step("gate", &initial, 0, NULL)) { stream_close(); return 1; }
#endif
    av_log_set_level(AV_LOG_QUIET);
    if (!status && (strcmp(av_version_info(), "9.0.2") ||
                    strcmp(avcodec_license(), "LGPL version 2.1 or later"))) status = "library";
#if TB_SWDECODE_NEON
    if (!status && !neon_only()) status = "library";
#endif
#if TB_SWDECODE_COST94
    uint64_t prep = UINT64_MAX;
    if (!status) {
        uint64_t before = wall94();
        status = early_asset(&initial, end);
        uint64_t after = wall94();
        if (after < before || after - before >= 40000000000ULL) { stream_close(); return 1; }
        prep = after - before;
    }
#elif TB_SWDECODE_EARLY_ASSET || TB_SWDECODE_LOCAL_URL
    // This optional file check does not feed the decoder. Both clips
    // continue to use the original Annex B inputs, timestamps and CRCs.
#if TB_SWDECODE_PIXEL_PREP121
    if (!status) {
        prep121.start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        status = early_asset(&initial, end);
        prep121.finish = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    }
#else
    if (!status) status = early_asset(&initial, end);
#endif
#endif
#if TB_SWDECODE_PIXEL_QOS112
    struct SWRun112 run __attribute__((cleanup(unwind112))) = empty112();
    if (!status && !enter112(&run)) status = "qos_error";
#endif
    // Only execution order changes. Keep the report indexed by codec so
    // the CRC tables, timestamp arrays and the original fixture IDs agree.
    for (unsigned pass = 0; !status && pass < 2; ++pass) {
#if TB_SWDECODE_HEVC_FIRST || TB_SWDECODE_PIXEL_HEVC118
        const unsigned i = 1 - pass;
#else
        const unsigned i = pass;
#endif
        status = check(&initial, end);
        if (status) break;
        uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#if TB_SWDECODE_PIXELS110
#if TB_SWDECODE_PIXEL_HEVC118
#if TB_SWDECODE_PIXEL_PREP121
        if (!pass && start < prep121.finish) { stream_close(); return 1; }
#endif
        if (!start || start < stream_start_ns || (pass && start < results[1].last_ns)) {
#else
        if (!start || start < stream_start_ns || (i && start < results[0].last_ns)) {
#endif
            stream_close(); return 1;
        }
        if (start / 1000000 >= end) { status = "timeout"; break; }
#endif
#if TB_SWDECODE_HD
        results[i].start = start;
#endif
#if TB_SWDECODE_COST94
        struct SWCost94 *cost = &results[i].cost;
        cost->last = start;
        cost->threadStart = thread94();
#endif
#if TB_SWDECODE_PIXEL_QOS112
        begin_clip112(&run.clip[i]);
#endif
        status = decode(i, &initial, end, &results[i]);
#if TB_SWDECODE_PIXEL_QOS112
        end_clip112(&run.clip[i]);
#endif
#if TB_SWDECODE_PIXELS110
        if (!tick110(&results[i])) { stream_close(); return 1; }
        results[i].us = (unsigned)((results[i].last_ns - start) / 1000);
#if TB_SWDECODE_PIXEL_QOS112
        if (run.clip[i].cpu_us >= 0 && (unsigned)run.clip[i].cpu_us > results[i].us)
            run.clip[i].cpu_us = -1;
#endif
        // A halt can be followed by a long decoder teardown. Only timeout
        // may report elapsed time beyond the common work window.
        if (status && (!strcmp(status, "thermal") || !strcmp(status, "snapshot")) &&
            results[i].last_ns / 1000000 >= end)
            status = results[i].stage = "timeout";
#elif TB_SWDECODE_COST94
        uint64_t cpu = thread94();
        uint64_t finish = wall94();
        if (cost->invalid || finish < cost->last || finish - start >= 40000000000ULL) {
            stream_close();
            return 1;
        }
        results[i].us = (unsigned)((finish - start) / 1000);
        cost->total.thread = thread_delta94(cost->threadStart, cpu, finish - start);
        if (results[i].frames >= SWPrefix94 && cost->prefix.thread != UINT64_MAX &&
            cost->total.thread < cost->prefix.thread) cost->total.thread = UINT64_MAX;
#else
        results[i].us = (unsigned)((clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) - start) / 1000);
#endif
#if TB_SWDECODE_PROGRESS
        if ((status && !strcmp(status, "transport")) || !step("done", &initial, 264+i, &results[i])) {
            stream_close();
            return 1;
        }
#endif
        if (!status && now_ms() >= end) status = "timeout";
    }
#if TB_SWDECODE_PIXEL_QOS112
    if (!finish112(&run)) { stream_close(); return 1; }
    if (!results[0].stage && !results[1].stage) run = empty112();
    if (!status && now_ms() >= end) status = "timeout";
#endif
    if (!status) status = !strcmp(results[0].stage, "ok") && !strcmp(results[1].stage, "ok") ? "ok" : "decode";
#if TB_SWDECODE_PARTS && TARGET_OS_IOS
    work_until_ns = 0;
#endif
#if TB_SWDECODE_COST94
    const bool sent = report(initial, status, results, prep);
#elif TB_SWDECODE_PIXEL_QOS112
    const bool sent = report(initial, status, results, &run);
#else
    const bool sent = report(initial, status, results);
#endif
#if TB_SWDECODE_PROGRESS
    stream_close();
#endif
    return sent && !strcmp(status, "ok") ? 0 : 1;
}
