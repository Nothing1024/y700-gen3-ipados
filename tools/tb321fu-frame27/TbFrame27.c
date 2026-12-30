// SPDX-License-Identifier: BSD-2-Clause-Patent
// Decode the two pinned synthetic movies. Draw three frames per movie or all frames in v5.
#define _DARWIN_C_SOURCE
#include <TargetConditionals.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>
#include <libavcodec/avcodec.h>
#include <libavutil/log.h>

#include "TbFrameMetal27.h"
#if TB_FRAME_FULL_RES
#include "../tb321fu-check27/TbColor720.h"
#else
#include "../tb321fu-check27/TbColor27.h"
#endif
#include <stdlib.h>
#include <libavutil/cpu.h>
#if !defined(__aarch64__) || !defined(__ARM_NEON) || defined(__ARM_FEATURE_DOTPROD) || \
    defined(__ARM_FEATURE_MATMUL_INT8) || defined(__ARM_FEATURE_SVE) || defined(__ARM_FEATURE_SME) || \
    defined(__ARM_FEATURE_CRC32) || defined(__ARM_FEATURE_AES) || defined(__ARM_FEATURE_SHA3)
#error "The NEON control requires baseline AArch64 without optional extensions"
#endif
#if TARGET_OS_IOS && (!defined(__arm64e__) || !__has_feature(ptrauth_calls))
#error "The device control requires the arm64e ABI"
#endif

static bool neon_only(void) {
    // Restrict FFmpeg to a subset of its reported flags, never add CPU capabilities.
    const int flags = av_get_cpu_flags(), baseline = AV_CPU_FLAG_ARMV8 | AV_CPU_FLAG_NEON;
    if (flags < 0 || (flags & baseline) != baseline ||
        !strstr(avcodec_configuration(), "--enable-neon")) return false;
    av_force_cpu_flags(flags & baseline);
    return av_get_cpu_flags() == baseline;
}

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

enum { W = 1280, H = 720, Frames = 30, Active = W*H*3/2,
       Width = TbVideoWidth, Height = TbVideoHeight, RGBA = Width*Height*4,
       TargetBytes = Width*TbTargetHeight*4 };
#if TB_FRAME_YUV_GPU
#include "TbFrameNV1227.h"
_Static_assert(TbTargetHeight == 180 && Width == 1280 && TbNV12StripeBytes == Width*TbTargetHeight*3/2 &&
               TargetBytes >= TbNV12StripeBytes,
               "NV12 stripe must fit the second existing CPU buffer");
#endif
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[Frames+1], crc[Frames], all;
};
#include "Fixtures.h"
#if TB_FRAME_LOCAL
#if !TB_FRAME_SINGLE || !TB_FRAME_STRIPES || !TB_FRAME_FULL_RES || TB_FRAME_ROW_PAIR || TB_FRAME_YUV_GPU || TB_FRAME_NEON_PAIR || TB_FRAME_COLOR_PAIR
#error "Local MP4s require the 720p CPU single pass"
#endif
#include "TbFrameLocal27.h"
static struct TbFrameLocal localSources[2];
static unsigned localUs[2];
#if TB_FRAME_LOCAL_WAKE
static unsigned readerUs[2][8];
#if TB_FRAME_ASSET_PARTS
static unsigned assetUs[2][6];
#if TB_FRAME_VERIFIED_READ
static unsigned auditUs[2];
#endif
#endif
#endif
#endif

struct Draw {
    unsigned source, output, checked, mismatches;
#if TB_FRAME_STRIPES
    unsigned prefix[TbStripes];
#endif
};
struct Result {
    const char *stage;
    int error;
    unsigned frames, crc;
#if TB_FRAME_PACED
    unsigned drawn, source, output, phase[5], slots[Frames][2];
#if TB_FRAME_ROWS180
    unsigned first[5];
#if TB_FRAME_REORDER
    unsigned submitted, bFrames;
    bool eof;
#endif
#endif
#elif TB_FRAME_ALL
    int failure;
    unsigned packed, bytes, source, drawn, output, checked, mismatches;
#if TB_FRAME_YUV_GPU
    unsigned nv12_bytes;
#endif
    unsigned decode_us, draw_us, max_draw_us, slow;
#if TB_FRAME_PROFILE
    unsigned prep_us, submit_us, wait_us, verify_us, prefetch_us, prefetched, max_metal_us, slow_metal;
#if TB_FRAME_POLL
    struct TbFrameSleep sleep;
#if TB_FRAME_NOTIFY
    struct TbFrameNotify notice;
#endif
#endif
#endif
    struct Draw draws[Frames];
#else
    struct Draw draws[3];
#endif
};
struct Gate { unsigned t, cpu; int gpu; };
#if !TB_FRAME_PACED
static const unsigned selected[] = {0, 15, 29};
#endif
// Computed independently by reference.py using the pinned elementary streams.
#if TB_FRAME_ALL
#include "FrameRefs.h"
#else
static const unsigned expected[2][3] = {
    {0x447e51f5u, 0xc003e79du, 0x6b9c33e1u}, {0xcb888be5u, 0x8a32ed0au, 0x69388fc7u}
};
#endif
static struct Gate initial;
#if TB_FRAME_PACED
static uint8_t *rgba;
#else
static uint8_t *rgba, *readback;
#endif
static uint64_t workEnd;
static const char *stopped;
static uint64_t now_us(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000; }

#if TB_FRAME_DEFERRED && !TB_FRAME_PROGRESS
#error "Deferred drawing requires versioned progress"
#endif
#if TB_FRAME_EARLY_ASSET && (TB_FRAME_EARLY_ASSET != 1 || TB_FRAME_FIRST_STEP != 1)
#error "Early asset measurement requires first-frame steps"
#endif
#if TB_FRAME_FIRST_STEP && (TB_FRAME_FIRST_STEP != 1 || TB_FRAME_VERIFIED_READ != 1)
#error "First image steps require the v30 verified MP4 path"
#endif
#if TB_FRAME_VERIFIED_READ && (TB_FRAME_VERIFIED_READ != 1 || TB_FRAME_ASSET_PARTS != 1)
#error "Verified MP4 input requires the full v29 reader audit"
#endif
#if TB_FRAME_ASSET_PARTS && (TB_FRAME_ASSET_PARTS != 1 || TB_FRAME_THREE_STRIPES != 1)
#error "Asset timing requires the v28 three-stripe configuration"
#endif
#if TB_FRAME_COMPACT && !TB_FRAME_DEFERRED
#error "Row-based drawing requires deferred rendering"
#endif
#if TB_FRAME_ALL && !TB_FRAME_COMPACT
#error "All-frame drawing requires row storage"
#endif
#if TB_FRAME_PROFILE && !TB_FRAME_ALL
#error "Profiling requires all-frame drawing"
#endif
#if TB_FRAME_PAIR && !TB_FRAME_PROFILE
#error "Paired drawing requires profile timing"
#endif
// v13, v16 and v17 share the two-row CPU reference. Keep v15's original packing control.
#define TB_FRAME_PACK_PAIR (TB_FRAME_SINGLE && !TB_FRAME_ROW_PAIR)
#define TB_FRAME_COLOR_TEST (TB_FRAME_COLOR_PAIR || TB_FRAME_NEON_PAIR || TB_FRAME_ROW_PAIR)
#if TB_FRAME_COLOR_TEST && !TB_FRAME_NOTIFY
#error "The color comparison requires completion notifications"
#endif
#if TB_FRAME_ROW_PAIR && (!TB_FRAME_FULL_RES || !TB_FRAME_STRIPES || !TB_FRAME_SINGLE || TB_FRAME_COLOR_PAIR || TB_FRAME_NEON_PAIR)
#error "The adjacent-row comparison requires the v13 single pass at original size"
#endif
#if TB_FRAME_NEON_PAIR && (TB_FRAME_COLOR_PAIR || TB_FRAME_FULL_RES || TB_FRAME_STRIPES || TB_FRAME_SINGLE)
#error "The NEON comparison requires the 640x360 path without the v10 control"
#endif

#if TB_FRAME_PROGRESS
#if TB_FRAME_COMPACT
#if TB_FRAME_DEADLINES
#if !TB_FRAME_PACED
#error "The deadline comparison requires v19 timing and local frame checks"
#endif
#if TB_FRAME_EARLY_ASSET
#define REPORT_VERSION "32"
#elif TB_FRAME_FIRST_STEP
#define REPORT_VERSION "31"
#elif TB_FRAME_VERIFIED_READ
#define REPORT_VERSION "30"
#elif TB_FRAME_ASSET_PARTS
#define REPORT_VERSION "29"
#elif TB_FRAME_THREE_STRIPES
#define REPORT_VERSION "28"
#elif TB_FRAME_LINEAR_UPLOAD
#define REPORT_VERSION "27"
#elif TB_FRAME_LINEAR_TARGET
#define REPORT_VERSION "26"
#elif TB_FRAME_REORDER
#define REPORT_VERSION "25"
#elif TB_FRAME_LOCAL_WAKE
#define REPORT_VERSION "24"
#elif TB_FRAME_LEAD
#define REPORT_VERSION "23"
#elif TB_FRAME_ROWS180
#define REPORT_VERSION "22"
#elif TB_FRAME_MOTION
#define REPORT_VERSION "21"
#else
#define REPORT_VERSION "20"
#endif
#elif TB_FRAME_PACED
#define REPORT_VERSION "19"
#elif TB_FRAME_LOCAL
#define REPORT_VERSION "18"
#elif TB_FRAME_NV12_PREFETCH
#define REPORT_VERSION "17"
#elif TB_FRAME_YUV_GPU
#define REPORT_VERSION "16"
#elif TB_FRAME_ROW_PAIR
#define REPORT_VERSION "15"
#elif TB_FRAME_SINGLE
#define REPORT_VERSION "13"
#elif TB_FRAME_STRIPES
#define REPORT_VERSION "12"
#elif TB_FRAME_FULL_RES
#define REPORT_VERSION "11"
#elif TB_FRAME_NEON_PAIR
#define REPORT_VERSION "14"
#elif TB_FRAME_COLOR_PAIR
#define REPORT_VERSION "10"
#elif TB_FRAME_NOTIFY
#define REPORT_VERSION "9"
#elif TB_FRAME_POLL
#define REPORT_VERSION "8"
#elif TB_FRAME_PAIR
#define REPORT_VERSION "7"
#elif TB_FRAME_PROFILE
#define REPORT_VERSION "6"
#elif TB_FRAME_ALL
#define REPORT_VERSION "5"
#else
#define REPORT_VERSION "4"
#endif
#include <mach/mach.h>
#include <malloc/malloc.h>
static unsigned footprint_kib(void) {
    task_vm_info_data_t vm = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_REV1_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) != KERN_SUCCESS ||
        count < TASK_VM_INFO_REV1_COUNT || vm.phys_footprint / 1024 > UINT32_MAX) return 0;
    return (unsigned)(vm.phys_footprint / 1024);
}
#elif TB_FRAME_DEFERRED
#define REPORT_VERSION "3"
#else
#define REPORT_VERSION "2"
#endif
static uint64_t epoch;
static size_t total;
static bool broken;
#if TARGET_OS_IOS
#include <errno.h>
static int listener = -1, client = -1;
static char pending[192];
static size_t queued;

static bool stream_open(void) {
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43281), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    listener = socket(AF_INET, SOCK_STREAM, 0);
    return listener >= 0 && !fcntl(listener, F_SETFL, O_NONBLOCK) &&
           !bind(listener, (const struct sockaddr *)&address, sizeof address) && !listen(listener, 1);
}

static bool send_all(const char *line, size_t size) {
    while (size) {
        ssize_t n = send(client, line, size, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (n <= 0) return false;
        line += n;
        size -= (size_t)n;
    }
    return true;
}

// Accept at most once during the regular sample poll. Do not delay qualification for a reader.
static bool pump(void) {
    if (client >= 0) return true;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    client = accept(listener, (struct sockaddr *)&peer, &length);
    if (client < 0) return errno == EAGAIN || errno == EWOULDBLOCK;
    close(listener);
    listener = -1;
    return length == sizeof peer && peer.sin_family == AF_INET &&
           peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK) && send_all(pending, queued);
}
#endif

static bool stream_write(const char *line, size_t size) {
    if (broken || size > 4096 - total) return false;
    total += size;
#if TARGET_OS_IOS
    if (client >= 0) return send_all(line, size);
    if (size > sizeof pending - queued) return false;
    memcpy(pending + queued, line, size);
    queued += size;
    return true;
#else
    return fwrite(line, 1, size, stdout) == size && !fflush(stdout);
#endif
}

bool tb_frame_progress(const char *stage) {
#if TB_FRAME_PAIR
    // Keep the combined report within 4096 bytes. No network publication
    // inside the timed drawing blocks, including the first command.
    static const char *const omit[] = {"find", "context", "open", "packet", "send", "receive",
        "verify", "pack", "packed", "frame2", "device", "library", "pipeline", "upload",
        "draw", "commit", "status", "readback"};
    for (unsigned i = 0; i < sizeof omit / sizeof omit[0]; ++i)
        if (!strcmp(stage, omit[i])) return true;
#endif
    char line[144];
    unsigned us = (unsigned)(now_us()-epoch);
    int n;
#if TB_FRAME_FIRST_STEP
    // Keep the original three qualification records and the full terminal
    // result. Use fixed ordinals after qualification, never a call counter.
    static const char steps[][11] = {
        "mp264", "mp265", "allocate", "metal", "target", "h264", "pace264-0",
        "p0", "s0", "pic", "raw", "drawn",
        "pace264-1", "pace264-5", "pace264-10", "pace264-15", "pace264-20", "pace264-25", "pace264-29",
        "hevc", "pace265-0", "pace265-1", "pace265-5", "pace265-10", "pace265-15", "pace265-20",
        "pace265-25", "pace265-29", "av264", "av265", "timers", "done"
    };
    for (unsigned i = 0; i < sizeof steps / sizeof steps[0]; ++i) {
        if (strcmp(stage, steps[i])) continue;
        n = snprintf(line, sizeof line, "{\"v\":" REPORT_VERSION ",\"s\":[%u,%u,%u]}\n",
                     i + 3, us, footprint_kib());
        goto emit;
    }
    if (strcmp(stage, "main") && strcmp(stage, "qualify") && strcmp(stage, "sample")) {
        n = -1;
        goto emit;
    }
#endif
    if (!strcmp(stage, "main"))
        n = snprintf(line, sizeof line, "{\"v\":" REPORT_VERSION ",\"step\":\"main\",\"p\":\"" PLATFORM "\",\"us\":%u}\n", us);
    else if (!strcmp(stage, "sample"))
        n = snprintf(line, sizeof line, "{\"v\":" REPORT_VERSION ",\"step\":\"sample\",\"us\":%u,"
                     "\"t\":%u,\"cpu_mc\":%u,\"gpu_mc\":%d}\n", us, initial.t, initial.cpu, initial.gpu);
    else
        n = snprintf(line, sizeof line, "{\"v\":" REPORT_VERSION ",\"step\":\"%s\",\"us\":%u}\n", stage, us);
#if TB_FRAME_COMPACT
    if (n >= 2 && (size_t)n < sizeof line) {
        size_t prefix = (size_t)n-2;
        int extra = snprintf(line + prefix, sizeof line - prefix, ",\"kb\":%u}\n", footprint_kib());
        n = extra > 0 ? (int)prefix + extra : -1;
    }
#endif
#if TB_FRAME_FIRST_STEP
emit:
#endif
    if (n > 0 && (size_t)n < sizeof line && stream_write(line, (size_t)n)) return true;
    broken = true;
    stopped = "transport";
    return false;
}
#else
#define REPORT_VERSION "1"
#define tb_frame_progress(stage) true
#endif

#if TARGET_OS_IOS
static uint64_t hardEnd;
static struct TbSample previous;

static bool snapshot(struct Gate *g, struct TbSample *s, bool *cool) {
    uint32_t words[3][64];
    size_t size = sizeof words;
    if (sysctlbyname("kern.tb321fu.snapshot27", words, &size, NULL, 0) || !tb_sample(words, size, s))
        return false;
    const uint32_t *p = words[0], *aux = words[1];
    g->t = s->t;
    g->cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
    g->gpu = s->gpu;
    *cool = g->cpu && g->cpu < 80000 && tb_cool(*s) && s->gpu > 0 && !aux[50] && aux[52] == 100 &&
            (!(p[34] & 4) || (p[37] && p[37] < 43000));
    return true;
}

static const char *qualify(void) {
    const uint64_t start = now_us();
    hardEnd = start + 38000000;
    alarm(38);
    while (now_us() < start + 27500000 && now_us() < hardEnd) {
#if TB_FRAME_PROGRESS
        if (!pump()) { broken = true; return "transport"; }
#endif
        struct Gate current;
        struct TbSample sample;
        bool cool;
        if (snapshot(&current, &sample, &cool)) {
            // Reserve a full five-second sample interval and another second before t=70.
            const unsigned age = sample.t*1000 > sample.elapsed ? sample.t*1000 : sample.elapsed;
            uint64_t now = now_us();
            uint64_t cap = now + (age < 64000 ? (64000-age)*1000ull : 0);
            if (cap < hardEnd) {
                hardEnd = cap;
                unsigned remaining = (unsigned)((cap-now)/1000000);
                if (!remaining) return "snapshot";
                alarm(remaining);
            }
            if (sample.t > 55 || sample.t < previous.t) break;
            bool fresh = tb_fresh(previous, sample) && sample.t == previous.t + 5 &&
                         sample.elapsed - previous.elapsed <= 7000;
            previous = sample;
            if (fresh && sample.t >= 45 && (cool || sample.t == 55)) {
                initial = current;
                return cool ? NULL : "thermal";
            }
        }
        usleep(250000);
    }
    return "snapshot";
}

static bool publish(const char *line, size_t size) {
#if TB_FRAME_PROGRESS
    return client >= 0 && stream_write(line, size);
#else
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43281), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int listener = socket(AF_INET, SOCK_STREAM, 0), fd = -1;
    if (listener < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    if (!fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (const struct sockaddr *)&address, sizeof address) && !listen(listener, 1)) {
        struct pollfd pending = {.fd = listener, .events = POLLIN};
        uint64_t now = now_us();
        int wait = now < hardEnd ? (int)((hardEnd-now)/1000) : 0;
        if (wait > 5000) wait = 5000;
        if (wait && poll(&pending, 1, wait) == 1 && (pending.revents & POLLIN))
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

bool tb_frame_allowed(void) {
    if (stopped) return false;
    if (now_us() >= workEnd) stopped = "timeout";
#if TARGET_OS_IOS
    struct Gate current;
    struct TbSample sample;
    bool cool;
    if (!stopped) {
        if (!snapshot(&current, &sample, &cool) || sample.t < previous.t ||
            sample.t > previous.t + 5 || sample.t > 60 ||
            (sample.t > previous.t && (!tb_fresh(previous, sample) ||
                                        sample.elapsed - previous.elapsed > 7000)))
            stopped = "snapshot";
        else if (!cool) stopped = "thermal";
        else previous = sample;
    }
#endif
    return !stopped;
}

#if TB_FRAME_PACED
#include "TbFramePaced27.h"
#else
// The same limited-range BT.709 conversion as the separate Check27 foreground preview.
static void convert_row(const AVFrame *frame, unsigned y, uint8_t *p) {
#if TB_FRAME_FULL_RES
    _Static_assert(Width == W && Height == H, "Expected the full source image");
    const uint8_t *luma = frame->data[0] + y*frame->linesize[0];
    const uint8_t *u = frame->data[1] + (y/2)*frame->linesize[1];
    const uint8_t *v = frame->data[2] + (y/2)*frame->linesize[2];
    tb_color720_row(luma, u, v, p, Width);
#else
    const uint8_t *a = frame->data[0] + 2*y*frame->linesize[0], *b = a + frame->linesize[0];
    const uint8_t *u = frame->data[1] + y*frame->linesize[1];
    const uint8_t *v = frame->data[2] + y*frame->linesize[2];
    tb_color27_row(a, b, u, v, p, Width);
#endif
}

#if !TB_FRAME_STRIPES
static bool compare_pixels(struct Draw *draw, const uint8_t *pixels) {
    draw->output = (unsigned)crc32(0, pixels, RGBA);
#if TB_FRAME_PAIR && !TB_FRAME_POLL
    // The v5 control always runs the original complete byte-counting loop.
    if (pixels == readback || memcmp(pixels, rgba, RGBA))
#elif TB_FRAME_PROFILE
    // Equality covers the entire image. For any difference, count all bad bytes.
    if (memcmp(pixels, rgba, RGBA))
#endif
        for (unsigned j = 0; j < RGBA; ++j) draw->mismatches += pixels[j] != rgba[j];
    draw->checked = RGBA;
    if (draw->mismatches || draw->output != draw->source) { stopped = "readback"; return false; }
    return true;
}
#endif

#if !TB_FRAME_PROFILE
static bool draw_pixels(struct Draw *draw) {
    memset(readback, 0, RGBA);
    if (!tb_frame_metal_draw(rgba, Width*4, readback, RGBA)) {
        if (!stopped) stopped = "metal";
        return false;
    }
    return compare_pixels(draw, readback);
}
#endif

#if TB_FRAME_PROGRESS
static bool mark_frame(const char *const names[3], unsigned pick) {
#if TB_FRAME_ALL
    // Keep the existing wire budget. Only the three checkpoints publish progress.
    for (unsigned j = 0; j < 3; ++j)
        if (pick == selected[j]) return tb_frame_progress(names[j]);
    return true;
#else
    return tb_frame_progress(names[pick]);
#endif
}
#endif

#if TB_FRAME_DEFERRED
// No file backing. These start empty and can only be filled by the current decode.
#if TB_FRAME_COMPACT
enum { Row = 4*Width };
static uint8_t *rows;
#if TB_FRAME_FULL_RES
// The largest of the 60 pinned images needs 6980 bytes. This buffer
// is shared by all images and independent of the USB report limit.
struct Packed { size_t size; uint8_t bytes[8192]; };
#else
struct Packed { size_t size; uint8_t bytes[4096]; };
#endif

#if TB_FRAME_COLOR_TEST
// Reuse the RLE workspace. Four extra rows take 10 KiB at 360p or 20 KiB at 720p.
enum { WorkRows = 6 };
_Static_assert(Height % WorkRows == 0, "Color stripes must cover every row");
static uint64_t color_ns[2][5];

#if TB_FRAME_ROW_PAIR
_Static_assert(Width == W && Height == H && WorkRows % 2 == 0, "Expected whole pairs of full rows");
static void convert_row_pair(const AVFrame *frame, unsigned y, uint8_t *p) {
    const uint8_t *a = frame->data[0] + y*frame->linesize[0];
    const uint8_t *u = frame->data[1] + (y/2)*frame->linesize[1];
    const uint8_t *v = frame->data[2] + (y/2)*frame->linesize[2];
    tb_color720_row_pair(a, a + frame->linesize[0], u, v, p, p + Row, Width);
}
#elif TB_FRAME_NEON_PAIR
// Previous TbColor27.h 32-bit NEON loop. Only v14 builds this control.
_Static_assert(Width == 640 && Height == 360 && Width % 8 == 0, "Expected whole 8-pixel blocks");
static inline uint8x8_t control_pack(int32x4_t lo, int32x4_t hi) {
    return vqmovn_u16(vqrshrun_high_n_s32(vqrshrun_n_s32(lo, 8), hi, 8));
}
static void control_row(const AVFrame *frame, unsigned row, uint8_t *p) {
    const uint8_t *a = frame->data[0] + 2*row*frame->linesize[0], *b = a + frame->linesize[0];
    const uint8_t *u = frame->data[1] + row*frame->linesize[1];
    const uint8_t *v = frame->data[2] + row*frame->linesize[2];
    for (unsigned x = 0; x < Width; x += 8, p += 32) {
        uint16x8_t sum = vpadalq_u8(vpaddlq_u8(vld1q_u8(a+2*x)), vld1q_u8(b+2*x));
        int16x8_t y = vsubq_s16(vreinterpretq_s16_u16(vrshrq_n_u16(sum, 2)), vdupq_n_s16(16));
        int16x8_t d = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(u+x), vdup_n_u8(128)));
        int16x8_t e = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(v+x), vdup_n_u8(128)));
        int32x4_t lo = vmull_n_s16(vget_low_s16(y), 298), hi = vmull_high_n_s16(y, 298);
        int32x4_t gl = vmlsl_n_s16(lo, vget_low_s16(d), 55), gh = vmlsl_high_n_s16(hi, d, 55);
        uint8x8x4_t rgba;
        rgba.val[0] = control_pack(vmlal_n_s16(lo, vget_low_s16(e), 459), vmlal_high_n_s16(hi, e, 459));
        rgba.val[1] = control_pack(vmlsl_n_s16(gl, vget_low_s16(e), 136), vmlsl_high_n_s16(gh, e, 136));
        rgba.val[2] = control_pack(vmlal_n_s16(lo, vget_low_s16(d), 541), vmlal_high_n_s16(hi, d, 541));
        rgba.val[3] = vdup_n_u8(255);
        vst4_u8(p, rgba);
    }
}
#else
// Keep the original C loop here solely as a control. It uses the same -O2 as the NEON path.
static uint8_t control_channel(int value) {
    return value <= 0 ? 0 : value >= 255*256 ? 255 : (uint8_t)((value+128)/256);
}
static void control_row(const AVFrame *frame, unsigned y, uint8_t *p) {
    const uint8_t *a = frame->data[0] + 2*y*frame->linesize[0], *b = a + frame->linesize[0];
    const uint8_t *u = frame->data[1] + y*frame->linesize[1];
    const uint8_t *v = frame->data[2] + y*frame->linesize[2];
    for (unsigned x = 0; x < Width; ++x, p += 4) {
        int luma = (a[2*x] + a[2*x+1] + b[2*x] + b[2*x+1] + 2) / 4;
        int c = 298 * (luma - 16), d = u[x] - 128, e = v[x] - 128;
        p[0] = control_channel(c + 459*e);
        p[1] = control_channel(c - 55*d - 136*e);
        p[2] = control_channel(c + 541*d);
        p[3] = 255;
    }
}
#endif

// Run both complete sweeps on the same verified AVFrame after the normal RLE pass.
// Keep the CRC outside each timed stripe. Only commit a fully verified pair.
static bool color_pair(unsigned index, unsigned pick, const AVFrame *frame) {
    const unsigned first = (index ^ pick) & 1;
    const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    uint64_t time[2] = {0};
    for (unsigned pass = 0; pass < 2; ++pass) {
        if (!tb_frame_allowed()) return false;
        unsigned neon = first ^ pass; // 1 selects the candidate. In v14 and v15 both loops use NEON.
        uLong crc = 0;
        for (unsigned y = 0; y < Height; y += WorkRows) {
            uint64_t begin = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#if TB_FRAME_ROW_PAIR
            if (neon) {
                for (unsigned j = 0; j < WorkRows; j += 2) convert_row_pair(frame, y+j, rows+j*Row);
            } else {
                for (unsigned j = 0; j < WorkRows; ++j) convert_row(frame, y+j, rows+j*Row);
            }
#else
            if (neon) {
                for (unsigned j = 0; j < WorkRows; ++j) convert_row(frame, y+j, rows+j*Row);
            } else {
                for (unsigned j = 0; j < WorkRows; ++j) control_row(frame, y+j, rows+j*Row);
            }
#endif
            uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            if (!begin || end <= begin) { stopped = "timeout"; return false; }
            time[neon] += end - begin;
            crc = crc32(crc, rows, WorkRows*Row);
        }
        if (crc != expected[index][pick]) { stopped = "convert"; return false; }
        if (time[neon] < 1000) { stopped = "timeout"; return false; }
    }
    if (!tb_frame_allowed()) return false;
    uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    if (!start || end < start || end-start < time[0]+time[1]) { stopped = "timeout"; return false; }
    color_ns[index][2*first] += time[0];
    color_ns[index][2*first+1] += time[1];
    color_ns[index][4] += end-start;
    return true;
}
#elif TB_FRAME_PACK_PAIR
enum { WorkRows = 3 };
#else
enum { WorkRows = 2 };
#endif

// Each group starts with the number of identical rows. Each run is a
// little-endian 16-bit pixel count followed by exactly one RGBA value.
static void put16(uint8_t *p, unsigned n) { p[0] = (uint8_t)n; p[1] = (uint8_t)(n >> 8); }
static unsigned get16(const uint8_t *p) { return p[0] | (unsigned)p[1] << 8; }

static bool pack_rows(const AVFrame *frame, struct Packed *p, struct Draw *draw) {
    uLong crc = 0;
    size_t group = 0;
    unsigned repeat = 0;
    p->size = 0;
    for (unsigned y = 0; y < Height; ++y) {
#if TB_FRAME_PACK_PAIR
        // Keep the preceding row alive while converting the next two. Odd
        // rows were already written, but still pass through every check below.
        uint8_t *current = rows + (y % WorkRows)*Row;
        const uint8_t *previous = rows + ((y + WorkRows - 1) % WorkRows)*Row;
        if (!(y & 1)) {
            if (y + 1 == Height) convert_row(frame, y, current);
            else {
                const uint8_t *a = frame->data[0] + y*frame->linesize[0];
                const uint8_t *u = frame->data[1] + (y/2)*frame->linesize[1];
                const uint8_t *v = frame->data[2] + (y/2)*frame->linesize[2];
                uint8_t *next = rows + ((y + 1) % WorkRows)*Row;
                tb_color720_row_pair(a, a + frame->linesize[0], u, v, current, next, Width);
            }
        }
#else
        uint8_t *current = rows + (y & 1)*Row;
        const uint8_t *previous = rows + ((y & 1) ^ 1)*Row;
        convert_row(frame, y, current);
#endif
        crc = crc32(crc, current, Row);
#if TB_FRAME_STRIPES
        if ((y+1) % TbTargetHeight == 0) draw->prefix[y / TbTargetHeight] = (unsigned)crc;
#endif
        if (y && !memcmp(previous, current, Row)) {
            put16(p->bytes + group, ++repeat);
            continue;
        }
        if (sizeof p->bytes - p->size < 2) return false;
        group = p->size;
        repeat = 1;
        put16(p->bytes + group, repeat);
        p->size += 2;
        for (unsigned x = 0; x < Width;) {
            if (sizeof p->bytes - p->size < 6) return false;
            const uint8_t *color = current + 4*x;
            unsigned begin = x++;
            while (x < Width && !memcmp(color, current + 4*x, 4)) ++x;
            put16(p->bytes + p->size, x-begin);
            memcpy(p->bytes + p->size + 2, color, 4);
            p->size += 6;
        }
    }
    draw->source = (unsigned)crc;
    return true;
}

// Validate the complete stream even when expanding only a range. A group
// of identical rows may span any number of stripe boundaries.
static bool unpack_range(const struct Packed *p, uint8_t *out, unsigned first, unsigned count) {
    if (p->size > sizeof p->bytes || !count || first >= Height || count > Height-first) return false;
    size_t pos = 0;
    for (unsigned y = 0; y < Height;) {
        if (p->size - pos < 2) return false;
        unsigned repeat = get16(p->bytes + pos);
        if (!repeat || repeat > Height-y) return false;
        pos += 2;
        unsigned start = y > first ? y : first;
        unsigned end = y+repeat < first+count ? y+repeat : first+count;
        uint8_t *row = start < end ? out + Row*(start-first) : NULL;
        for (unsigned x = 0; x < Width;) {
            if (p->size - pos < 6) return false;
            unsigned run = get16(p->bytes + pos);
            if (!run || run > Width-x) return false;
            if (row) for (unsigned i = 0; i < run; ++i) memcpy(row + 4*(x+i), p->bytes + pos + 2, 4);
            pos += 6;
            x += run;
        }
        for (unsigned i = start+1; i < end; ++i) memcpy(row + (i-start)*Row, row, Row);
        y += repeat;
    }
    return pos == p->size;
}
#if !TB_FRAME_STRIPES
static bool unpack_rows(const struct Packed *p, uint8_t *out) {
    return unpack_range(p, out, 0, Height);
}
#endif
#else
struct Packed { uLongf size; Bytef bytes[65536]; };
#endif
#if TB_FRAME_ALL
// Use one bounded scratch record and store only the encoded bytes in order.
static struct Packed scratch;
static uint8_t arena[FrameBytes];

static bool span(unsigned index, unsigned pick, size_t *begin, size_t *length) {
    size_t a = packedOffsets[index][pick], b = packedOffsets[index][pick+1];
    *begin = (index ? packedOffsets[0][Frames] : 0) + a;
    *length = b-a;
    return a < b && *begin <= sizeof arena && *length <= sizeof arena - *begin &&
           *length <= sizeof scratch.bytes;
}
#else
static struct Packed saved[2][3];
#endif

static bool draw_allowed(unsigned index, unsigned pick) {
#if TB_FRAME_PAIR
    (void)index;
    (void)pick;
    return tb_frame_allowed();
#else
    static const char *const marks[2][3] = {
        {"rgba264-0", "rgba264-15", "rgba264-29"}, {"rgba265-0", "rgba265-15", "rgba265-29"}
    };
    return mark_frame(marks[index], pick) && tb_frame_allowed();
#endif
}

#if !TB_FRAME_STRIPES
// CPU-only. A speculative failure belongs to the next frame and must not
// interrupt verification of the command already in flight.
static bool unpack_image(unsigned index, unsigned pick, uint8_t *dest) {
#if TB_FRAME_ALL
    size_t begin;
    if (!span(index, pick, &begin, &scratch.size)) return false;
    memcpy(scratch.bytes, arena + begin, scratch.size);
    const struct Packed *p = &scratch;
#else
    const struct Packed *p = &saved[index][pick];
#endif
    memset(dest, 0, RGBA);
#if TB_FRAME_COMPACT
    bool restored = unpack_rows(p, dest);
#else
    uLongf length = RGBA;
    uLong input = p->size;
    bool restored = input && input <= sizeof p->bytes &&
        uncompress2(dest, &length, p->bytes, &input) == Z_OK && input == p->size && length == RGBA;
#endif
    return restored && crc32(0, dest, RGBA) == expected[index][pick];
}
#endif

#if TB_FRAME_PROFILE
#if !TB_FRAME_POLL
bool tb_frame_prefetch(unsigned index, unsigned frame, uint8_t *dest) {
    return index < 2 && frame > 0 && frame < Frames && dest == readback && dest != rgba &&
           unpack_image(index, frame, dest);
}
#endif
#else
static bool restore(unsigned index, unsigned pick, struct Draw *draw) {
    if (!draw_allowed(index, pick)) return false;
    if (draw->source != expected[index][pick] || !unpack_image(index, pick, rgba)) {
        stopped = "unpack";
        return false;
    }
    return draw_pixels(draw);
}
#endif
#endif

static bool render(unsigned index, unsigned pick, const AVFrame *frame, struct Draw *draw) {
#if TB_FRAME_PROGRESS
    static const char *const marks[2][3] = {
        {"h264-0", "h264-15", "h264-29"}, {"hevc-0", "hevc-15", "hevc-29"}
    };
    if (!mark_frame(marks[index], pick)) return false;
#endif
    if (!tb_frame_allowed()) return false;
#if TB_FRAME_COMPACT
    bool first = !index && !pick;
    if ((first && !tb_frame_progress("pack")) || !tb_frame_allowed()) return false;
#if TB_FRAME_ALL
    struct Packed *p = &scratch;
#else
    struct Packed *p = &saved[index][pick];
#endif
    if (!pack_rows(frame, p, draw)) { stopped = "pack"; return false; }
    if (draw->source != expected[index][pick]) { stopped = "convert"; return false; }
#if TB_FRAME_ALL
    size_t begin, length;
    if (!span(index, pick, &begin, &length) || p->size != length) { stopped = "pack"; return false; }
    memcpy(arena + begin, p->bytes, length);
#if TB_FRAME_YUV_GPU
    // Store the original decoded samples independently. Never derive the GPU
    // input by reversing, or uploading, the CPU colour reference.
    if (!tb_nv12_save(index, pick, frame)) { stopped = "pack"; return false; }
#endif
#endif
    return !first || tb_frame_progress("packed");
#else
    for (unsigned y = 0; y < Height; ++y) convert_row(frame, y, rgba + y*Width*4);
    draw->source = (unsigned)crc32(0, rgba, RGBA);
    if (draw->source != expected[index][pick]) { stopped = "convert"; return false; }
#if TB_FRAME_DEFERRED
    if ((!index && !pick && !tb_frame_progress("pack")) || !tb_frame_allowed()) return false;
    struct Packed *p = &saved[index][pick];
    p->size = sizeof p->bytes;
    if (compress2(p->bytes, &p->size, rgba, RGBA, Z_BEST_SPEED) != Z_OK ||
        !p->size || p->size > sizeof p->bytes) {
        stopped = "pack";
        return false;
    }
    return true;
#else
    return draw_pixels(draw);
#endif
#endif
}
#endif // !TB_FRAME_PACED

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
        for (unsigned x = 0; x < W/2; ++x) {
            uv[x*2] = u[x];
            uv[x*2+1] = v[x];
        }
        crc = crc32(crc, uv, W);
    }
    if (crc != clip->crc[r->frames]) { r->stage = "crc"; return false; }
    r->crc = (unsigned)crc32_combine(r->crc, crc, Active);
    ++r->frames;
    return true;
}

#if TB_FRAME_LOCAL
#if TB_FRAME_ASSET_PARTS
// The outer marks have already passed the common duration and ordering checks.
// Use the same endpoints so integer rounding cannot lose a microsecond.
static bool asset_parts(unsigned index, const struct TbFrameLocal *input) {
    unsigned parts[6];
    for (unsigned i = 0; i < 2; ++i) {
        uint64_t start = input->readMarks[i + 1], end = input->readMarks[i + 2];
        uint64_t a = input->assetMarks[2*i], b = input->assetMarks[2*i + 1];
        if (a < start || b < a || b > end) return false;
        parts[3*i] = (unsigned)(a - start);
        parts[3*i + 1] = (unsigned)(b - a);
        parts[3*i + 2] = (unsigned)(end - b);
    }
    memcpy(assetUs[index], parts, sizeof parts);
    return true;
}
#endif

static bool load_local(unsigned index, struct Result *r, bool audit) {
    const struct Clip *clip = &clips[index];
    // Collect the real compressed track first. The pinned stream only serves
    // as a reference. An absent or incomplete file must never fall back to it.
#if TB_FRAME_VERIFIED_READ
    // Only the audit runs after playback. Its temporary input never
    // competes for storage with a draw in flight.
    uint64_t start = now_us();
    const struct TbFrameLocal *played = &localSources[index];
    struct TbFrameLocal *input = audit ? calloc(1, sizeof *input) : &localSources[index];
    bool ok = input && (audit ? tb_frame_local(index, input, tb_frame_allowed)
                             : tb_frame_verified_read(index, input, tb_frame_allowed));
    if (ok && audit)
        ok = input->length == played->length && input->length <= sizeof input->data &&
             !memcmp(input->offsets, played->offsets, sizeof input->offsets) &&
             !memcmp(input->data, played->data, played->length);
#else
    (void)audit;
    struct TbFrameLocal *input = &localSources[index];
    uint64_t start = now_us();
    bool ok = tb_frame_local(index, input, tb_frame_allowed);
#endif
#if TB_FRAME_REORDER
    ok = ok && input->verified == (index ? 62636u : 64164u) && input->payload == (index ? 61320u : 62960u);
#elif TB_FRAME_MOTION
    ok = ok && input->verified == (index ? 101798u : 123661u) && input->payload == (index ? 100782u : 122713u);
#else
    ok = ok && input->verified == (index ? 2735u : 3559u) && input->payload == (index ? 1751u : 2636u);
#endif
    ok = ok && input->samples == Frames && input->length == clip->length &&
         input->length <= sizeof input->data &&
         !memcmp(input->offsets, clip->offsets, sizeof clip->offsets) &&
         !memcmp(input->data, clip->data, clip->length);
    uint64_t finish = now_us();
#if TB_FRAME_VERIFIED_READ
    (audit ? auditUs : localUs)[index] = (unsigned)(finish - start);
#else
    localUs[index] = (unsigned)(finish - start);
#endif
#if TB_FRAME_LOCAL_WAKE
    // The same raw clock brackets the seven marks. Never publish a partial
    // set, an inverted interval or a timing for a rejected track.
#if TB_FRAME_VERIFIED_READ
    if (ok && audit) {
#else
    if (ok) {
#endif
        uint64_t prior = start;
        unsigned parts[8];
        for (unsigned k = 0; k < 8; ++k) {
            uint64_t next = k < 7 ? input->readMarks[k] : finish;
            if (next < prior || next > finish || finish - start > UINT32_MAX) {
                ok = false;
                break;
            }
            parts[k] = (unsigned)(next - prior);
            prior = next;
        }
#if TB_FRAME_ASSET_PARTS
        if (ok) ok = asset_parts(index, input);
#endif
        if (ok) memcpy(readerUs[index], parts, sizeof parts);
    }
#endif
#if TB_FRAME_VERIFIED_READ
    if (audit) {
        free(input);
        if (tb_frame_allowed() && !ok) stopped = "audit";
        return !stopped;
    }
#endif
    if (!tb_frame_allowed() || !ok) {
        r->stage = stopped ? stopped : "demux";
        if (!stopped) stopped = "decode";
        return false;
    }
    return true;
}
#endif

#if TB_FRAME_REORDER
#include "TbFrameReorder27.h"
#endif

static void decode(unsigned index, struct Result *r) {
    const struct Clip *clip = &clips[index];
#if TB_FRAME_LOCAL
#if !TB_FRAME_PACED
    if (!load_local(index, r, false)) return;
#endif
    const struct TbFrameLocal *input = &localSources[index];
    const uint8_t *data = input->data;
    const unsigned *offsets = input->offsets;
#else
    const uint8_t *data = clip->data;
    const unsigned *offsets = clip->offsets;
#endif
#if TB_FRAME_DEFERRED
    if (!index && !tb_frame_progress("find")) return;
#endif
    const AVCodec *codec = avcodec_find_decoder(index ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
#if TB_FRAME_DEFERRED
    if (!index && !tb_frame_progress("context")) return;
#endif
    AVCodecContext *ctx = codec ? avcodec_alloc_context3(codec) : NULL;
    AVPacket *packet = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    r->stage = "alloc";
    if (!ctx || !frame || !packet) goto done;
    if (strcmp(codec->name, index ? "hevc" : "h264")) { r->stage = "decoder"; goto done; }
    ctx->thread_count = 1;
    ctx->thread_type = 0;
    ctx->max_pixels = W*800;
#if TB_FRAME_REORDER
    ctx->pkt_timebase = (AVRational){1, 30};
#endif
    r->stage = "open";
#if TB_FRAME_DEFERRED
    if (!index && !tb_frame_progress("open")) goto done;
#endif
    r->error = avcodec_open2(ctx, codec, NULL);
    if (r->error < 0) goto done;
#if TB_FRAME_REORDER
    // The clock advances by displayed picture. Packets 0 and 1 produce the
    // first image, the terminal drain produces the last, with one live frame.
    for (unsigned i = 0; i < Frames; ++i) {
        if (!pace_begin(index, i)) { r->stage = stopped; goto done; }
        if (!tb_reorder_next(clip, data, offsets, ctx, packet, frame, r, i)) goto done;
        const char *failure = pace_draw(index, i, frame, r);
        if (failure) { r->stage = stopped = failure; goto done; }
#if TB_FRAME_FIRST_STEP
        if (!index && !i && !tb_frame_progress("drawn")) goto done;
#endif
        if (!tb_reorder_finish(ctx, frame, r, i)) goto done;
    }
    if (r->submitted != 31 || r->bFrames != 14 || !r->eof) { r->stage = "order"; goto done; }
#else
    for (unsigned i = 0; i <= Frames; ++i) {
        if (!tb_frame_allowed()) { r->stage = stopped; goto done; }
        if (i < Frames) {
#if TB_FRAME_PACED
            if (!pace_begin(index, i)) { r->stage = stopped; goto done; }
#endif
            const unsigned begin = offsets[i], next = offsets[i+1];
            r->stage = "packet";
#if TB_FRAME_DEFERRED
            if (!index && !i && !tb_frame_progress("packet")) goto done;
#endif
            if (next <= begin || next > clip->length) goto done;
            r->error = av_new_packet(packet, (int)(next - begin));
            if (r->error < 0) goto done;
            memcpy(packet->data, data + begin, next - begin);
            packet->pts = packet->dts = i;
        }
        r->stage = "send";
#if TB_FRAME_DEFERRED
        if (!index && !i && !tb_frame_progress("send")) goto done;
#endif
        r->error = avcodec_send_packet(ctx, i == Frames ? NULL : packet);
        av_packet_unref(packet);
        if (r->error < 0) goto done;
#if TB_FRAME_DEFERRED
        if (!index && !i && !tb_frame_progress("receive")) goto done;
#endif
        for (;;) {
            int rc = avcodec_receive_frame(ctx, frame);
#if TB_FRAME_PACED
            // Both pinned clips deliver exactly one frame for each packet.
            // Fail on buffering or reordering, including output at drain.
            if (i < Frames && rc == AVERROR(EAGAIN) && r->frames != i + 1) {
                r->stage = "count"; goto done;
            }
            if (rc >= 0 && (i == Frames || r->frames != i)) {
                r->stage = "order"; goto done;
            }
#endif
            if (i < Frames && rc == AVERROR(EAGAIN)) break;
            if (i == Frames && rc == AVERROR_EOF) break;
            if (rc < 0) { r->stage = "receive"; r->error = rc; goto done; }
#if TB_FRAME_DEFERRED
            if (!index && !r->frames && !tb_frame_progress("verify")) goto done;
#endif
#if TB_FRAME_COMPACT
            if (!index && r->frames == 1 && !tb_frame_progress("frame2")) goto done;
#endif
            if (!verify(clip, frame, r)) goto done;
#if TB_FRAME_PACED
            const char *failure = pace_draw(index, i, frame, r);
            if (failure) { r->stage = stopped = failure; goto done; }
#elif TB_FRAME_ALL
            unsigned pick = r->frames-1;
            struct Draw *draw = &r->draws[pick];
            r->failure = (int)pick;
            if (!render(index, pick, frame, draw)) { r->stage = stopped; goto done; }
            unsigned source = (unsigned)crc32_combine(r->source, draw->source, RGBA);
            if (source != rgbPrefix[index][pick+1]) { r->stage = stopped = "convert"; goto done; }
#if TB_FRAME_COLOR_TEST
            if (!color_pair(index, pick, frame)) { r->stage = stopped; goto done; }
#endif
            r->source = source;
            r->bytes += (unsigned)scratch.size;
            ++r->packed;
#if TB_FRAME_YUV_GPU
            r->nv12_bytes = tb_nv12_bytes(index);
#endif
            r->failure = -1;
#else
            for (unsigned pick = 0; pick < 3; ++pick) {
                if (r->frames != selected[pick]+1) continue;
                if (!render(index, pick, frame, &r->draws[pick])) {
                    r->stage = stopped;
                    goto done;
                }
            }
#endif
            av_frame_unref(frame);
        }
    }
#endif
    r->stage = r->frames == Frames && r->crc == clip->all ? "ok" : "count";
done:
    av_packet_free(&packet);
    av_frame_free(&frame);
    avcodec_free_context(&ctx);
#if TB_FRAME_ALL && !TB_FRAME_PACED
    if (r->frames < Frames && (!strcmp(r->stage, "crc") || !strcmp(r->stage, "layout") ||
        !strcmp(r->stage, "order") || !strcmp(r->stage, "packet") || !strcmp(r->stage, "send") ||
        !strcmp(r->stage, "receive"))) r->failure = (int)r->frames;
#endif
    if (!stopped && strcmp(r->stage, "ok")) stopped = "decode";
#if TB_FRAME_DEFERRED && !TB_FRAME_PACED
    if (!stopped) r->stage = "prepared";
#endif
}

#if !TB_FRAME_PACED
#if TB_FRAME_ALL
#if TB_FRAME_STRIPES
#if TB_FRAME_NV12_PREFETCH
_Static_assert(TargetBytes >= 2 * TbNV12StripeBytes, "Two NV12 stripes must fit the CPU workspace");

static uint8_t *nv12_slot(unsigned stripe) {
    return readback + (stripe & 1u) * TbNV12StripeBytes;
}

bool tb_frame_next_nv12(unsigned index, unsigned frame, unsigned next, uint8_t *dest) {
    return next > 0 && next < TbStripes && readback && dest == nv12_slot(next) &&
           tb_nv12_stripe(index, frame, next, dest, TbNV12StripeBytes);
}
#endif

// All four commands share the original frame deadline. Do not count any
// command timings for a failed frame. Its checked bytes still record how
// far verification progressed before the first failed stripe.
static bool draw_stripes(unsigned index, unsigned pick, bool control, struct Draw *draw,
                         uint64_t before, struct TbFramePass *total, unsigned *prep, unsigned *verify) {
    size_t begin;
    if (!draw_allowed(index, pick)) return false;
    if (draw->source != expected[index][pick] || draw->prefix[TbStripes-1] != draw->source ||
        !span(index, pick, &begin, &scratch.size)) {
        stopped = "unpack";
        return false;
    }
    memcpy(scratch.bytes, arena + begin, scratch.size);
    const uint64_t limit = before+1000000 < workEnd ? before+1000000 : workEnd;
    uint64_t start = before;
    unsigned source = 0;
#if TB_FRAME_NV12_PREFETCH
    // A failed speculative read is attributed to its own stripe, after
    // checking the pending stripe. It must never cause a retry or an upload.
    bool attempted = false, valid = false;
#endif
    for (unsigned s = 0; s < TbStripes; ++s) {
        if (!tb_frame_allowed()) return false;
        if (!unpack_range(&scratch, rgba, s*TbTargetHeight, TbTargetHeight) ||
            (source = (unsigned)crc32(source, rgba, TargetBytes)) != draw->prefix[s]) {
            stopped = "unpack";
            return false;
        }
        struct TbFramePass part = {.index = index, .spare = readback, .deadline_us = limit,
                                   .use_notify = !control};
#if TB_FRAME_YUV_GPU
        // Keep the CPU reference intact until the GPU output is verified.
#if TB_FRAME_NV12_PREFETCH
        uint8_t *input = nv12_slot(s);
        if (s + 1 < TbStripes) {
            part.frame = pick;
            part.next = s + 1;
            part.ahead = nv12_slot(part.next);
        }
        const bool restored = attempted ? valid : tb_nv12_stripe(index, pick, s, input, TbNV12StripeBytes);
        if (!restored) {
#else
        if (!tb_nv12_stripe(index, pick, s, readback, TargetBytes)) {
#endif
            stopped = "unpack";
            return false;
        }
        part.spare = rgba;
#endif
        *prep += (unsigned)(now_us()-start);
#if TB_FRAME_NV12_PREFETCH
        if (!tb_frame_metal_profile(input, Width, &part) || !part.pixels) {
#elif TB_FRAME_YUV_GPU
        if (!tb_frame_metal_profile(readback, Width, &part) || !part.pixels) {
#else
        if (!tb_frame_metal_profile(rgba, Row, &part) || !part.pixels) {
#endif
            if (!stopped) stopped = "metal";
            return false;
        }
        const uint64_t checking = now_us();
        if (checking >= limit) { stopped = "timeout"; return false; }
        // Consume the borrowed view before issuing the next upload.
        const uint8_t *pixels = part.pixels;
        draw->output = (unsigned)crc32(draw->output, pixels, TargetBytes);
        draw->checked += TargetBytes;
        if (memcmp(pixels, rgba, TargetBytes)) {
            for (unsigned i = 0; i < TargetBytes; ++i) draw->mismatches += pixels[i] != rgba[i];
        }
        if (draw->mismatches || draw->output != source) { stopped = "readback"; return false; }
#if TB_FRAME_NV12_PREFETCH
        attempted = part.attempted;
        valid = part.valid;
        total->prefetch_us += part.prefetch_us;
        total->prefetched += attempted && valid;
#endif
        total->submit_us += part.submit_us;
        total->wait_us += part.wait_us;
        total->sleep.total_us += part.sleep.total_us;
        total->sleep.calls += part.sleep.calls;
        total->sleep.over_5ms += part.sleep.over_5ms;
        if (part.sleep.max_us > total->sleep.max_us) total->sleep.max_us = part.sleep.max_us;
        total->notice.total_us += part.notice.total_us;
        total->notice.calls += part.notice.calls;
        total->notice.timeouts += part.notice.timeouts;
        total->notice.immediate += part.notice.immediate;
        total->notice.fallback += part.notice.fallback;
        if (part.notice.max_us > total->notice.max_us) total->notice.max_us = part.notice.max_us;
        start = now_us();
        *verify += (unsigned)(start-checking);
    }
    return true;
}
#endif
#if TB_FRAME_PAIR
#if !TB_FRAME_SINGLE
static struct Result baseline[2];
static bool paired;
#endif
static void draw_movie(unsigned index, struct Result *r, unsigned first, unsigned limit, bool control) {
#if !TB_FRAME_POLL
    const bool copy = control;
#endif
#else
static void draw_movie(unsigned index, struct Result *r) {
    const unsigned first = 0, limit = Frames;
#endif
    uint64_t start = now_us();
#if TB_FRAME_PROFILE && !TB_FRAME_STRIPES
    bool cached = false, valid = false;
#endif
    for (unsigned j = first; j < limit; ++j) {
        struct Draw *draw = &r->draws[j];
        uint64_t before = now_us();
#if TB_FRAME_STRIPES
        struct TbFramePass pass = {0};
        unsigned prep = 0, verify = 0;
        bool ok = draw_stripes(index, j, control, draw, before, &pass, &prep, &verify);
        const uint64_t checking = now_us();
#elif TB_FRAME_PROFILE
        if (!draw_allowed(index, j)) { r->failure = (int)j; break; }
        if (draw->source != expected[index][j] || !(cached ? valid : unpack_image(index, j, rgba))) {
            r->failure = (int)j;
            stopped = "unpack";
            break;
        }
        if (cached) {
            // The previous result has already been verified. No GPU resource
            // aliases the two CPU images, which now exchange roles.
            uint8_t *swap = rgba;
            rgba = readback;
            readback = swap;
        }
        struct TbFramePass pass = {.index = index, .next = j+1 < limit ? j+1 : 0, .spare = readback};
#if TB_FRAME_POLL
#if TB_FRAME_NOTIFY
        pass.deadline_us = workEnd;
        pass.use_notify = !control;
#else
        pass.fixed_poll = control;
#endif
        pass.next = 0;
#elif TB_FRAME_PAIR
        pass.copy = copy;
        if (copy) {
            pass.next = 0;
            memset(readback, 0, RGBA);
        }
#endif
        const uint64_t prepared = now_us();
        if (!tb_frame_metal_profile(rgba, Width*4, &pass) || !pass.pixels) {
            if (!stopped) stopped = "metal";
            r->failure = (int)j;
            break;
        }
        // Consume the borrowed read-only view before the next submission.
        const uint64_t checking = now_us();
#if TB_FRAME_PAIR && !TB_FRAME_POLL
        if (copy) {
            memcpy(readback, pass.pixels, RGBA);
            pass.pixels = readback;
        }
#endif
        bool ok = compare_pixels(draw, pass.pixels);
#else
        bool ok = restore(index, j, draw);
#endif
        r->checked += draw->checked;
        r->mismatches += draw->mismatches;
        if (!ok) { r->failure = (int)j; break; }
        unsigned output = (unsigned)crc32_combine(r->output, draw->output, RGBA);
        if (output != rgbPrefix[index][j+1]) {
            r->failure = (int)j;
            stopped = "readback";
            break;
        }
        r->output = output;
        ++r->drawn;
        const uint64_t finished = now_us();
        unsigned elapsed = (unsigned)(finished-before);
#if TB_FRAME_PROFILE
#if TB_FRAME_STRIPES
        r->prep_us += prep;
        r->verify_us += verify;
#else
        r->prep_us += (unsigned)(prepared-before);
#endif
        r->submit_us += pass.submit_us;
        r->wait_us += pass.wait_us;
        r->verify_us += (unsigned)(finished-checking);
#if TB_FRAME_POLL
        r->sleep.total_us += pass.sleep.total_us;
        r->sleep.calls += pass.sleep.calls;
        r->sleep.over_5ms += pass.sleep.over_5ms;
        if (r->sleep.max_us < pass.sleep.max_us) r->sleep.max_us = pass.sleep.max_us;
#if TB_FRAME_NOTIFY
        r->notice.total_us += pass.notice.total_us;
        r->notice.calls += pass.notice.calls;
        r->notice.timeouts += pass.notice.timeouts;
        r->notice.immediate += pass.notice.immediate;
        r->notice.fallback += pass.notice.fallback;
        if (r->notice.max_us < pass.notice.max_us) r->notice.max_us = pass.notice.max_us;
#endif
#endif
        r->prefetch_us += pass.prefetch_us;
#if TB_FRAME_NV12_PREFETCH
        r->prefetched += pass.prefetched;
#elif !TB_FRAME_STRIPES
        r->prefetched += cached;
#endif
        unsigned metal = pass.submit_us + pass.wait_us;
        if (metal > r->max_metal_us) r->max_metal_us = metal;
        r->slow_metal += metal > 33333;
#if !TB_FRAME_STRIPES
        cached = pass.attempted;
        valid = pass.valid;
#endif
#endif
        if (elapsed > r->max_draw_us) r->max_draw_us = elapsed;
        r->slow += elapsed > 33333;
    }
    r->draw_us += (unsigned)(now_us()-start);
}

#if TB_FRAME_SINGLE
// The application path consumes each frame exactly once. Publish the
// zero-based frame number before drawing so an incomplete transfer is
// distinguishable from a fully verified last frame.
static void draw_single(struct Result *results) {
    static const unsigned start[] = {0, 5, 10, 15, 20, 25, 29, Frames};
    static const char *const marks[2][7] = {
        {"notify264-0", "notify264-5", "notify264-10", "notify264-15",
         "notify264-20", "notify264-25", "notify264-29"},
        {"notify265-0", "notify265-5", "notify265-10", "notify265-15",
         "notify265-20", "notify265-25", "notify265-29"}
    };
    for (unsigned i = 0; i < 2 && !stopped; ++i) {
        struct Result *r = &results[i];
        for (unsigned k = 0; k+1 < sizeof start / sizeof start[0] && !stopped; ++k) {
            if (!tb_frame_progress(marks[i][k])) return;
            draw_movie(i, r, start[k], start[k+1], false);
        }
        r->stage = stopped ? stopped : "ok";
    }
}
#elif TB_FRAME_PAIR
// Each path consumes the same tightly packed bytes in order. Interleave
// 15-frame blocks ABBA then BAAB with the same queue and allocations.
static void draw_pair(struct Result *results) {
    static const struct Block {
        const char *name;
        unsigned index, first;
        bool control;
    } plan[] = {
#if TB_FRAME_NOTIFY
        {"adaptive264-0", 0, 0, true}, {"notify264-0", 0, 0, false},
        {"notify264-15", 0, 15, false}, {"adaptive264-15", 0, 15, true},
        {"notify265-0", 1, 0, false}, {"adaptive265-0", 1, 0, true},
        {"adaptive265-15", 1, 15, true}, {"notify265-15", 1, 15, false},
#elif TB_FRAME_POLL
        {"fixed264-0", 0, 0, true}, {"adaptive264-0", 0, 0, false},
        {"adaptive264-15", 0, 15, false}, {"fixed264-15", 0, 15, true},
        {"adaptive265-0", 1, 0, false}, {"fixed265-0", 1, 0, true},
        {"fixed265-15", 1, 15, true}, {"adaptive265-15", 1, 15, false},
#else
        {"copy264-0", 0, 0, true}, {"direct264-0", 0, 0, false},
        {"direct264-15", 0, 15, false}, {"copy264-15", 0, 15, true},
        {"direct265-0", 1, 0, false}, {"copy265-0", 1, 0, true},
        {"copy265-15", 1, 15, true}, {"direct265-15", 1, 15, false},
#endif
    };
    memcpy(baseline, results, sizeof baseline);
    paired = true;
    for (unsigned k = 0; k < sizeof plan / sizeof plan[0] && !stopped; ++k) {
        const struct Block *block = &plan[k];
        struct Result *r = &(block->control ? baseline : results)[block->index];
        if (!tb_frame_progress(block->name)) break;
        draw_movie(block->index, r, block->first, block->first+15, block->control);
        r->stage = stopped ? stopped : (r->drawn == Frames ? "ok" : "partial");
    }
}
#endif
#endif

#endif // !TB_FRAME_PACED

static bool report(const char *status, unsigned elapsed, const struct Result *results) {
    char line[4096];
    size_t used = 0;
#define APPEND(...) do { \
    int n = snprintf(line + used, sizeof line - used, __VA_ARGS__); \
    if (n <= 0 || (size_t)n >= sizeof line - used) return false; \
    used += (size_t)n; \
} while (0)
    APPEND("{\"platform\":\"" PLATFORM "\",\"version\":" REPORT_VERSION ",\"ok\":%s,\"t\":%u,"
           "\"cpu_mc\":%u,\"gpu_mc\":%d,\"status\":\"%s\",\"stage\":\"%s\",\"elapsed_us\":%u,\"clips\":[",
           !strcmp(status,"ok") ? "true" : "false", initial.t, initial.cpu, initial.gpu, status,
           tb_frame_metal_stage(), elapsed);
#if TB_FRAME_PACED
    const struct Result *rows = results;
#elif TB_FRAME_SINGLE
    const unsigned group = 0;
    const struct Result *rows = results;
#elif TB_FRAME_PAIR
    for (unsigned group = 0; group < 2; ++group) {
        if (group) APPEND("],\"baseline\":[");
        const struct Result *rows = paired && group ? baseline : results;
#else
    const struct Result *rows = results;
#endif
    for (unsigned i = 0; i < 2; ++i) {
        const struct Result *r = &rows[i];
#if TB_FRAME_PACED
        APPEND("%s{\"codec\":%u,\"stage\":\"%s\",\"error\":%d,\"frames\":%u,\"crc32\":%u,"
               "\"drawn\":%u,\"source_crc32\":%u,\"output_crc32\":%u,\"checked\":%u,"
               "\"commands\":%u,\"phase_us\":[%u,%u,%u,%u,%u],\"slots\":[",
               i ? "," : "", 264 + i, r->stage ? r->stage : "skipped", r->error, r->frames, r->crc,
               r->drawn, r->source, r->output, r->drawn * RGBA, r->drawn * TbStripes,
               r->phase[0], r->phase[1], r->phase[2], r->phase[3], r->phase[4]);
        for (unsigned j = 0; j < r->drawn; ++j)
            APPEND("%s[%u,%u]", j ? "," : "", r->slots[j][0], r->slots[j][1]);
#if TB_FRAME_ROWS180
        APPEND("],\"first_us\":[%u,%u,%u,%u,%u", r->first[0], r->first[1],
               r->first[2], r->first[3], r->first[4]);
#endif
#if TB_FRAME_REORDER
        APPEND("],\"submitted\":%u,\"b_frames\":%u,\"eof\":%s}",
               r->submitted, r->bFrames, r->eof ? "true" : "false");
#else
        APPEND("]}");
#endif
#elif TB_FRAME_ALL
        APPEND("%s{\"codec\":%u,\"stage\":\"%s\",\"error\":%d,\"frames\":%u,\"crc32\":%u,"
               "\"packed\":%u,\"packed_bytes\":%u,\"source_crc32\":%u,\"drawn\":%u,"
               "\"readback_crc32\":%u,\"checked\":%u,\"mismatches\":%u,\"failed_frame\":%d,"
               "\"decode_us\":%u,\"draw_us\":%u,\"max_draw_us\":%u,\"slow_frames\":%u",
               i ? "," : "", 264+i, r->stage ? r->stage : "skipped", r->error, r->frames, r->crc,
               r->packed, r->bytes, r->source, r->drawn, r->output, r->checked, r->mismatches,
               r->failure, r->decode_us, r->draw_us, r->max_draw_us, r->slow);
#if TB_FRAME_PROFILE
        APPEND(",\"prep_us\":%u,\"submit_us\":%u,\"wait_us\":%u,\"verify_us\":%u,"
               "\"prefetch_us\":%u,\"prefetched\":%u,\"max_metal_us\":%u,\"slow_metal_frames\":%u",
               r->prep_us, r->submit_us, r->wait_us, r->verify_us, r->prefetch_us, r->prefetched,
               r->max_metal_us, r->slow_metal);
#if TB_FRAME_POLL
#if TB_FRAME_NOTIFY
        if (!group) {
            APPEND(",\"notify_us\":%u,\"notify_calls\":%u,\"max_notify_us\":%u,"
                   "\"notify_timeouts\":%u,\"notify_immediate\":%u,\"notify_fallback\":%u",
                   r->notice.total_us, r->notice.calls, r->notice.max_us,
                   r->notice.timeouts, r->notice.immediate, r->notice.fallback);
        } else
#endif
        APPEND(",\"sleep_us\":%u,\"sleep_calls\":%u,\"max_sleep_us\":%u,\"sleep_over_5ms\":%u",
               r->sleep.total_us, r->sleep.calls, r->sleep.max_us, r->sleep.over_5ms);
#endif
#endif
        APPEND("}");
#else
        APPEND("%s{\"codec\":%u,\"stage\":\"%s\",\"error\":%d,\"frames\":%u,\"crc32\":%u,\"draws\":[",
               i ? "," : "", 264+i, r->stage ? r->stage : "skipped", r->error, r->frames, r->crc);
        for (unsigned j = 0; j < 3; ++j) {
            const struct Draw *d = &r->draws[j];
            APPEND("%s{\"frame\":%u,\"source_crc32\":%u,\"readback_crc32\":%u,"
                   "\"checked\":%u,\"mismatches\":%u}", j ? "," : "", selected[j],
                   d->source, d->output, d->checked, d->mismatches);
        }
        APPEND("]}");
#endif
    }
#if TB_FRAME_PAIR && !TB_FRAME_SINGLE
    }
#endif
#if TB_FRAME_COLOR_TEST
#if TB_FRAME_ROW_PAIR
    APPEND("],\"row_pair\":true,\"color_us\":[");
#elif TB_FRAME_NEON_PAIR
    APPEND("],\"neon_pair\":true,\"color_us\":[");
#else
    APPEND("],\"color_us\":[");
#endif
    for (unsigned i = 0; i < 2; ++i) {
        APPEND("%s[", i ? "," : "");
        for (unsigned j = 0; j < 5; ++j)
            APPEND("%s%u", j ? "," : "", (unsigned)(color_ns[i][j]/1000));
        APPEND("]");
    }
#endif
#if TB_FRAME_LOCAL
#if TB_FRAME_PACED
    APPEND("],\"stripes\":%u,\"base_us\":%u,\"local\":[", TbStripes, baseUs);
#else
    APPEND("],\"local\":[");
#endif
    for (unsigned i = 0; i < 2; ++i) {
        const struct TbFrameLocal *s = &localSources[i];
        APPEND("%s[%u,%u,%u,%u,%u]", i ? "," : "", s->verified, s->samples,
               s->payload, s->length, localUs[i]);
    }
#elif TB_FRAME_NV12_PREFETCH
    APPEND("],\"nv12_prefetch\":true,\"yuv_gpu\":true,\"nv12_bytes\":[%u,%u",
           results[0].nv12_bytes, results[1].nv12_bytes);
#elif TB_FRAME_YUV_GPU
    APPEND("],\"yuv_gpu\":true,\"nv12_bytes\":[%u,%u", results[0].nv12_bytes, results[1].nv12_bytes);
#endif
#if TB_FRAME_LOCAL_WAKE
#if TB_FRAME_VERIFIED_READ
    APPEND("],\"audit_us\":[%u,%u", auditUs[0], auditUs[1]);
#endif
#if TB_FRAME_EARLY_ASSET
    APPEND("],\"early_asset_us\":%u,\"reader_us\":[", localSources[0].earlyAssetUs);
#else
    APPEND("],\"reader_us\":[");
#endif
    for (unsigned i = 0; i < 2; ++i) {
        const unsigned *v = readerUs[i];
        APPEND("%s[%u,%u,%u,%u,%u,%u,%u,%u]", i ? "," : "",
               v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7]);
    }
#if TB_FRAME_ASSET_PARTS
    APPEND("],\"asset_us\":[");
    for (unsigned i = 0; i < 2; ++i) {
        const unsigned *v = assetUs[i];
        APPEND("%s[%u,%u,%u,%u,%u,%u]", i ? "," : "",
               v[0], v[1], v[2], v[3], v[4], v[5]);
    }
#endif
#endif
#if TB_FRAME_LEAD
    APPEND("],\"switch_us\":[%u,%u", switchUs[0], switchUs[1]);
#endif
#if TB_FRAME_DEADLINES
    APPEND("],\"timer_us\":[%u,%u,%u,%u,%u,%u,%u,%u],\"pairs_us\":[",
           timerUs[0], timerUs[1], timerUs[2], timerUs[3],
           timerUs[4], timerUs[5], timerUs[6], timerUs[7]);
    for (unsigned i = 0; i < pairCount; ++i)
        APPEND("%s[%u,%u,%u]", i ? "," : "", pairsUs[i][0], pairsUs[i][1], pairsUs[i][2]);
#endif
    APPEND("]}\n");
#undef APPEND
#if TARGET_OS_IOS
    return publish(line, used);
#elif TB_FRAME_PROGRESS
    return stream_write(line, used);
#else
    return fwrite(line, 1, used, stdout) == used;
#endif
}

int main(int argc, char **argv) {
    struct Result results[2] = {0};
#if TB_FRAME_ALL && !TB_FRAME_PACED
    results[0].failure = results[1].failure = -1;
#endif
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(8);
#endif
#if TB_FRAME_PROGRESS
    epoch = now_us();
#if TARGET_OS_IOS
    alarm(38);
    if (!stream_open()) return 1;
#endif
    if (!tb_frame_progress("main") || !tb_frame_progress("qualify")) return 1;
#endif
#if TARGET_OS_IOS
    stopped = qualify();
#if TB_FRAME_PROGRESS
    if (broken || !pump() || client < 0) return 1;
#endif
#endif
    if (!tb_frame_progress("sample")) return 1;
    if (stopped) {
        report(stopped, 0, results);
        return 1;
    }
    uint64_t start = now_us();
    workEnd = start + 6000000;
#if TARGET_OS_IOS
    if (workEnd + 1000000 > hardEnd) workEnd = hardEnd > 1000000 ? hardEnd-1000000 : 0;
#endif
    if (tb_frame_allowed()) {
        av_log_set_level(AV_LOG_QUIET);
        if (strcmp(av_version_info(), "9.0.2") || strcmp(avcodec_license(), "LGPL version 2.1 or later") ||
            !neon_only()) stopped = "library";
    }
#if TB_FRAME_PACED
    for (unsigned i = 0; i < 2 && tb_frame_allowed(); ++i) {
        if (!tb_frame_progress(i ? "mp265" : "mp264") || !load_local(i, &results[i], false)) break;
    }
    if (tb_frame_allowed() && tb_frame_progress("allocate")) {
        (void)malloc_zone_pressure_relief(NULL, 0);
        if (tb_frame_allowed()) {
#if !TB_FRAME_LINEAR_UPLOAD
            rgba = malloc(TargetBytes);
            if (!rgba) stopped = "alloc";
#endif
        }
    }
#else
    if (tb_frame_allowed() && tb_frame_progress("allocate")) {
#if TB_FRAME_COMPACT
        rows = malloc(WorkRows*Row);
        if (!rows) stopped = "alloc";
#else
        rgba = malloc(RGBA);
        if (!rgba) stopped = "alloc";
#endif
    }
#if TB_FRAME_DEFERRED
    for (unsigned i = 0; i < 2 && tb_frame_allowed(); ++i) {
        if (!tb_frame_progress(i ? "hevc" : "h264")) break;
#if TB_FRAME_ALL
        uint64_t decode_start = now_us();
#endif
        decode(i, &results[i]);
#if TB_FRAME_ALL
        results[i].decode_us = (unsigned)(now_us()-decode_start);
#endif
#if TB_FRAME_COMPACT
        if (!i && tb_frame_allowed()) (void)malloc_zone_pressure_relief(NULL, 0);
#endif
    }
#if TB_FRAME_COMPACT
    free(rows);
    rows = NULL;
#endif
    if (!stopped && tb_frame_progress("closed") && tb_frame_allowed()) {
#if TB_FRAME_COMPACT
        (void)malloc_zone_pressure_relief(NULL, 0);
        if (tb_frame_allowed()) {
            rgba = malloc(TargetBytes);
            if (!rgba) stopped = "alloc";
        }
#endif
    }
#endif
    if (!stopped) {
        readback = malloc(TargetBytes);
        if (!rgba || !readback) stopped = "alloc";
    }
#endif
    if (tb_frame_allowed() && tb_frame_progress("metal")) {
        if (!tb_frame_metal_start() && !stopped) stopped = "metal";
#if TB_FRAME_LINEAR_UPLOAD
        if (!stopped && !(rgba = tb_frame_metal_input())) stopped = "metal";
#endif
#if TB_FRAME_PACED
        for (unsigned i = 0; i < 2 && tb_frame_allowed(); ++i) {
            if (!tb_frame_progress(i ? "hevc" : "h264")) break;
            decode(i, &results[i]);
            if (!i && tb_frame_allowed()) (void)malloc_zone_pressure_relief(NULL, 0);
        }
#elif TB_FRAME_SINGLE
        if (!stopped) draw_single(results);
#elif TB_FRAME_PAIR
        if (!stopped) draw_pair(results);
#elif TB_FRAME_DEFERRED
        for (unsigned i = 0; i < 2 && !stopped; ++i) {
#if TB_FRAME_ALL
            draw_movie(i, &results[i]);
#else
            for (unsigned j = 0; j < 3; ++j) {
                if (!restore(i, j, &results[i].draws[j])) break;
            }
#endif
            results[i].stage = stopped ? stopped : "ok";
        }
#else
        for (unsigned i = 0; i < 2 && tb_frame_allowed(); ++i) {
            if (!tb_frame_progress(i ? "hevc" : "h264")) break;
            decode(i, &results[i]);
        }
#endif
#if TB_FRAME_PROGRESS && !TB_FRAME_DEADLINES
        if (!stopped) tb_frame_progress("done");
#endif
#if TB_FRAME_LINEAR_UPLOAD
        rgba = NULL;
#endif
        tb_frame_metal_stop();
#if TB_FRAME_VERIFIED_READ
        // The two full AVAssetReader runs remain mandatory and measured.
        // Clip success alone never authorizes a passing result.
        for (unsigned i = 0; i < 2 && tb_frame_allowed(); ++i) {
            if (!tb_frame_progress(i ? "av265" : "av264") || !load_local(i, &results[i], true)) break;
        }
#endif
#if TB_FRAME_DEADLINES
        if (!stopped) pace_controls();
#endif
    }
#if TB_FRAME_PACED
    if (paceBase) baseUs = (unsigned)(paceBase - start);
#else
    free(readback);
#endif
    free(rgba);
    const uint64_t finish = now_us();
    if (!stopped && finish >= workEnd) stopped = "timeout";
    return report(stopped ? stopped : "ok", (unsigned)(finish-start), results) && !stopped ? 0 : 1;
}
