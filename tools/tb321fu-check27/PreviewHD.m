// SPDX-License-Identifier: BSD-2-Clause-Patent
// One caller-selected, pinned silent clip on the foreground app's serial worker.
#import "PreviewHD.h"
#if CHECK27_PREVIEW_HD
#import <QuartzCore/QuartzCore.h>
#include <libavcodec/avcodec.h>
#include <mach/mach.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <zlib.h>
#if defined(__OPTIMIZE_SIZE__) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif

enum { W = 1920, H = 1080, PaddedRows = 1152, Frames = 30, Active = W * H * 3 / 2 };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[Frames + 1], crc[Frames], all;
};
#include "HDClips.h"
_Static_assert(sizeof clips / sizeof clips[0] == 2, "One fixed pair required");
_Static_assert(W == 6 * HDStillWidth && H == 6 * HDStillHeight, "Expected 6:1 reduction");

#if CHECK27_SAMPLES135
#define SAMPLES135_INTERNAL 1
#import "Samples135.h"
const uint32_t *reference135(BOOL hevc) { return clips[hevc ? 1 : 0].crc; }
#elif CHECK27_HD_PLAY
#include "TbColor720.h"
#include "HDColorChecks.h"
enum { Row108 = W * 4, Bytes108 = Row108 * H, Guard108 = 256, Strip108 = 60 };
_Static_assert(W == 1920 && H == 1080 && Frames == 30 && Bytes108 == 8294400 &&
               !(Strip108 % 2) && !(H % Strip108) && H / Strip108 >= 16, "Expected fixed HD strips");
_Static_assert(sizeof hdRGBA108 == 2 * sizeof hdRGBA108[0] &&
               sizeof hdRGBA108[0] == Frames * sizeof(uint32_t) &&
               sizeof hdPrefix108 == 2 * sizeof hdPrefix108[0] &&
               sizeof hdPrefix108[0] == (Frames + 1) * sizeof(uint32_t), "Expected both RGBA reference sets");
#endif

struct Result {
    const char *stage;
    unsigned frames, crc;
    int error;
    double tap, packet, opened, sent, first;
    uint64_t peak;
#if CHECK27_SAMPLES135
    SampleSink135 sink;
    SampleState135 samples;
#elif CHECK27_HD_PLAY
    HDPlaySink108 sink;
    unsigned handed, rgbaCRC;
    BOOL declined;
#endif
};

// The pure NV12 comparison in TbSwDecode27.c, without probe timing or transport.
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
    ++r->frames;
    return true;
}

static void sample(struct Result *r) {
    task_vm_info_data_t vm = {0};
    mach_msg_type_number_t n = TASK_VM_INFO_REV1_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &n) == KERN_SUCCESS &&
        n >= TASK_VM_INFO_REV1_COUNT && vm.phys_footprint > r->peak)
        r->peak = vm.phys_footprint;
}

#if CHECK27_HD_PLAY
// Validate backing-store spans before verify() reads any luma or chroma.
static BOOL planes108(const AVFrame *f) {
    if (f->format != AV_PIX_FMT_YUV420P || f->width != W || f->height != H) return NO;
    for (int p = 0; p < 3; ++p) {
        const int cols = p ? W/2 : W, rows = p ? H/2 : H;
        if (!f->data[p] || f->linesize[p] < cols || f->linesize[p] > 16384) return NO;
        const AVBufferRef *b = av_frame_get_plane_buffer(f, p);
        if (!b || !b->data || (uintptr_t)f->data[p] < (uintptr_t)b->data) return NO;
        const size_t offset = (uintptr_t)f->data[p] - (uintptr_t)b->data;
        const size_t span = (size_t)(rows - 1) * f->linesize[p] + cols;
        if (offset > b->size || span > b->size - offset) return NO;
    }
    return YES;
}

#if !CHECK27_SAMPLES135
static BOOL guards108(const uint8_t *base) {
    for (unsigned i = 0; i < Guard108; ++i)
        if (base[i] != 0xa5 || base[Guard108 + Bytes108 + i] != 0x5a) return NO;
    return YES;
}

static void release108(void *base, const void *pixels, size_t size) {
    (void)pixels;
    (void)size;
    free(base);
}

// One guarded allocation per image. The provider can outlive this call without
// referring to the codec, the worker stack, the gate or a reusable pixel pool.
static NSString *deliver108(AVFrame *frame, unsigned clip, struct Result *r, CheckAllowed gate) {
    const unsigned n = r->handed;
    if (n >= Frames || n+1 != r->frames || r->rgbaCRC != hdPrefix108[clip][n])
        return @"RGBA 序号或前缀不匹配";
    if (!gate()) return @"已停止";
    uint8_t *base = malloc(Bytes108 + 2 * Guard108);
    if (!base) return @"无法分配 RGBA 图像";
    uint8_t *pixels = base + Guard108;
    memset(base, 0xa5, Guard108);
    memset(pixels + Bytes108, 0x5a, Guard108);
    CGColorSpaceRef space = NULL;
    CGDataProviderRef provider = NULL;
    CGImageRef image = NULL;
    @try {
        for (unsigned y = 0; y < H; y += 2) {
            if (!(y % Strip108) && !gate()) return @"已停止";
            const uint8_t *a = frame->data[0] + y * frame->linesize[0];
            const uint8_t *u = frame->data[1] + (y/2) * frame->linesize[1];
            const uint8_t *v = frame->data[2] + (y/2) * frame->linesize[2];
            uint8_t *out = pixels + y * Row108;
            tb_color720_row_pair(a, a + frame->linesize[0], u, v, out, out + Row108, W);
        }
        av_frame_unref(frame);
        if (!gate()) return @"已停止";
        if (!guards108(base)) return @"RGBA 保护区异常";
        const uLong crc = crc32(0, pixels, Bytes108);
        const uLong total = crc32_combine(r->rgbaCRC, crc, Bytes108);
        if (crc != hdRGBA108[clip][n] || total != hdPrefix108[clip][n+1])
            return @"RGBA 逐帧或累计 CRC 不匹配";
        if (!gate()) return @"已停止";
        space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!space) return @"无法建立 sRGB 色彩空间";
        if (!gate()) return @"已停止";
        provider = CGDataProviderCreateWithData(base, pixels, Bytes108, release108);
        if (!provider) return @"无法建立图像数据源";
        if (!gate()) return @"已停止";
        const CGBitmapInfo layout = kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big;
        image = CGImageCreate(W, H, 8, 32, Row108, space, layout, provider, NULL,
                              false, kCGRenderingIntentDefault);
        if (!gate()) return @"已停止";
        if (!image || CGImageGetDataProvider(image) != provider ||
            CGImageGetWidth(image) != W || CGImageGetHeight(image) != H ||
            CGImageGetBitsPerComponent(image) != 8 || CGImageGetBitsPerPixel(image) != 32 ||
            CGImageGetBytesPerRow(image) != Row108 || CGImageGetBitmapInfo(image) != layout ||
            CGImageGetAlphaInfo(image) != kCGImageAlphaPremultipliedLast ||
            !CGImageGetColorSpace(image) || !CFEqual(CGImageGetColorSpace(image), space))
            return @"RGBA 图像布局不匹配";
        sample(r);
        if (!guards108(base)) return @"RGBA 保护区异常";
        if (!gate()) return @"已停止";
        BOOL accepted = r->sink(n, image);
        if (!gate()) return @"已停止";
        if (!guards108(base)) return @"RGBA 保护区异常";
        if (!accepted) { r->declined = YES; return @"交接已停止"; }
        ++r->handed;
        r->rgbaCRC = (unsigned)total;
        return nil;
    } @finally {
        if (image) CGImageRelease(image);
        if (provider) CGDataProviderRelease(provider);
        else free(base);
        if (space) CGColorSpaceRelease(space);
    }
}
#endif
#endif

static uint8_t channel(int value) {
    if (value <= 0) return 0;
    int c = (value + 128) / 256;
    return c > 255 ? 255 : (uint8_t)c;
}

// Only frame zero. Box average 6x6 luma and 3x3 chroma, then limited-range BT.709.
// The independent first-picture CRC covers the immutable RGBA bytes actually returned.
static NSData *thumbnail(const AVFrame *f, BOOL hevc, CheckAllowed gate) {
    uint8_t *bytes = malloc(HDStillBytes);
    if (!bytes) return nil;
    uint8_t *p = bytes;
    for (int y = 0; y < HDStillHeight; ++y) {
        if (!(y % 30) && !gate()) { free(bytes); return nil; }
        for (int x = 0; x < HDStillWidth; ++x, p += 4) {
            int l = 0, u = 0, v = 0;
            for (int i = 0; i < 6; ++i) {
                const uint8_t *row = f->data[0] + (6*y+i)*f->linesize[0] + 6*x;
                for (int j = 0; j < 6; ++j) l += row[j];
            }
            for (int i = 0; i < 3; ++i) {
                const uint8_t *a = f->data[1] + (3*y+i)*f->linesize[1] + 3*x;
                const uint8_t *b = f->data[2] + (3*y+i)*f->linesize[2] + 3*x;
                for (int j = 0; j < 3; ++j) { u += a[j]; v += b[j]; }
            }
            int c = 298 * ((l+18)/36 - 16), d = (u+4)/9 - 128, e = (v+4)/9 - 128;
            p[0] = channel(c + 459*e);
            p[1] = channel(c - 55*d - 136*e);
            p[2] = channel(c + 541*d);
            p[3] = 255;
        }
    }
    NSData *result = [[NSData alloc] initWithBytesNoCopy:bytes length:HDStillBytes freeWhenDone:YES];
    unsigned expected = hevc ? 4178257236u : 3136768712u;
    return result.length == HDStillBytes && crc32(0, result.bytes, HDStillBytes) == expected ? result : nil;
}

static BOOL pinned(const struct Clip *clip, BOOL hevc) {
    if (clip->data != (hevc ? data1 : data0) || clip->length != (hevc ? sizeof data1 : sizeof data0) ||
        clip->offsets[0] || clip->offsets[Frames] != clip->length ||
        clip->length != (hevc ? 91649u : 115302u) ||
        clip->all != (hevc ? 1998682425u : 3258786674u) ||
        crc32(0, clip->data, clip->length) != (hevc ? 729754343u : 2938449028u)) return NO;
    for (unsigned n = 0; n < Frames; ++n) {
        unsigned start = clip->offsets[n], end = clip->offsets[n+1];
        if (end <= start || end > clip->length || end-start < 5 || end-start >= 16384 ||
            memcmp(clip->data+start, "\0\0\0\1", 4)) return NO;
    }
    return YES;
}

static BOOL announce(NSString *phase, PreviewHDProgress progress, CheckAllowed gate) {
    if (!gate()) return NO;
    if (progress) progress(phase);
    return gate();
}

static NSString *decodeHD(BOOL hevc, struct Result *r, CheckAllowed gate,
                          PreviewHDProgress progress, NSData **still) {
    if (!announce(@"正在核对内置 1080p 码流与 30 个包边界", progress, gate)) return @"已停止";
    const struct Clip *clip = &clips[hevc ? 1 : 0];
    if (!pinned(clip, hevc)) return @"内置码流或包边界不匹配";
    r->packet = CACurrentMediaTime();
    if (!announce(hevc ? @"正在打开 HEVC 软件解码器" : @"正在打开 H.264 软件解码器",
                  progress, gate)) return @"已停止";
    if (strcmp(av_version_info(), "9.0.2") || strcmp(avcodec_license(), "LGPL version 2.1 or later"))
        return @"解码库版本不匹配";
    const AVCodec *codec = avcodec_find_decoder(hevc ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
    if (!codec || strcmp(codec->name, hevc ? "hevc" : "h264")) return @"没有匹配的软件解码器";
    AVCodecContext *ctx = avcodec_alloc_context3(codec);
    AVPacket *packet = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    @try {
        if (!ctx || !packet || !frame) return @"无法分配解码对象";
        ctx->thread_count = 1;
        ctx->thread_type = 0;
        ctx->max_pixels = W * PaddedRows;
        if (!gate()) return @"已停止";
        r->error = avcodec_open2(ctx, codec, NULL);
        if (r->error < 0) return @"打开软件解码器失败";
        r->opened = CACurrentMediaTime();
        sample(r);
        if (!announce(@"正在送入第一个压缩包", progress, gate)) return @"已停止";
        for (unsigned i = 0; i <= Frames; ++i) {
            if (!gate()) return @"已停止";
            if (i < Frames) {
                unsigned begin = clip->offsets[i], end = clip->offsets[i+1];
                r->error = av_new_packet(packet, (int)(end-begin));
                if (r->error < 0) return @"压缩包分配失败";
                memcpy(packet->data, clip->data + begin, end-begin);
                packet->pts = packet->dts = i;
            } else if (!announce(@"正在排空解码器并核对结尾", progress, gate)) return @"已停止";
            if (!gate()) return @"已停止";
            r->error = avcodec_send_packet(ctx, i == Frames ? NULL : packet);
            if (!i && !r->error) r->sent = CACurrentMediaTime();
            av_packet_unref(packet);
            if (r->error < 0) return i == Frames ? @"请求排空失败" : @"送包失败";
            sample(r);
            for (;;) {
                if (!gate()) return @"已停止";
                int rc = avcodec_receive_frame(ctx, frame);
                if (!gate()) return @"已停止";
                if (i < Frames && rc == AVERROR(EAGAIN)) break;
                if (i == Frames && rc == AVERROR_EOF) break;
                if (rc < 0) { r->error = rc; return i == Frames ? @"未收到流结束" : @"收图失败"; }
                if (r->frames >= Frames || r->frames > i) return @"收到多余图像";
                if ((frame->flags & (AV_FRAME_FLAG_DISCARD | AV_FRAME_FLAG_INTERLACED)) ||
                    !!(frame->flags & AV_FRAME_FLAG_KEY) != !r->frames ||
                    frame->pict_type != (r->frames ? AV_PICTURE_TYPE_P : AV_PICTURE_TYPE_I))
                    return @"帧型不匹配";
                if (frame->color_range != AVCOL_RANGE_MPEG || frame->colorspace != AVCOL_SPC_BT709 ||
                    frame->color_primaries != AVCOL_PRI_BT709 || frame->color_trc != AVCOL_TRC_BT709)
                    return @"色彩标记不匹配";
#if CHECK27_HD_PLAY
                if (r->sink && !planes108(frame)) return @"图像平面范围异常";
#endif
                if (!verify(clip, frame, r)) {
                    if (!strcmp(r->stage, "order")) return @"图像顺序错误";
                    if (!strcmp(r->stage, "layout")) return @"像素布局或解码状态异常";
                    return @"逐帧像素 CRC 不匹配";
                }
                if (!gate()) return @"已停止";
                if (r->frames == 1) {
                    r->first = CACurrentMediaTime();
                    if (!announce(@"首张像素核验通过，正在生成缩略图", progress, gate)) return @"已停止";
                    *still = thumbnail(frame, hevc, gate);
                    if (!*still) return @"首图缩略图核验失败";
                }
#if CHECK27_SAMPLES135
                if (r->frames == Frames && r->crc != clip->all) return @"累计像素 CRC 不匹配";
                @autoreleasepool {
                    NSString *problem = supply135(frame, hevc, r->frames - 1, r->crc, gate,
                                                  r->sink, &r->samples);
                    if (problem) return problem;
                }
#else
#if CHECK27_HD_PLAY
                if (r->sink) {
                    if (r->frames == Frames && r->crc != clip->all) return @"累计像素 CRC 不匹配";
                    @autoreleasepool {
                        NSString *problem = deliver108(frame, hevc ? 1 : 0, r, gate);
                        if (problem) return problem;
                    }
                } else
#endif
                av_frame_unref(frame);
#endif
                if (r->frames == 10 || r->frames == 20) {
                    if (!announce(r->frames == 10 ? @"已核验 10 / 30 张" : @"已核验 20 / 30 张",
                                  progress, gate)) return @"已停止";
                }
            }
        }
        if (r->frames != Frames || r->crc != clip->all || !*still) return @"图像数量或累计 CRC 不匹配";
#if CHECK27_SAMPLES135
        if (r->samples.count != Frames || r->samples.crc != clip->all)
            return @"420v 样本数量或累计 CRC 不匹配";
#elif CHECK27_HD_PLAY
        if (r->sink && (r->handed != Frames || r->rgbaCRC != hdPrefix108[hevc ? 1 : 0][Frames]))
            return @"RGBA 交接数量或累计 CRC 不匹配";
#endif
        return nil;
    } @finally {
        sample(r);
        av_packet_free(&packet);
        av_frame_free(&frame);
        avcodec_free_context(&ctx);
    }
}

static NSString *ms(double point, double origin) {
    return point >= origin && point > 0 ? [NSString stringWithFormat:@"%.1f", (point-origin)*1000] : @"—";
}

#if CHECK27_SAMPLES135
static PreviewHDStatus runHD(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, NSString **detail, NSData **rgba, SampleSink135 sink) {
#elif CHECK27_HD_PLAY
static PreviewHDStatus runHD(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, NSString **detail, NSData **rgba, HDPlaySink108 sink) {
#else
PreviewHDStatus RunPreviewHDUntil(BOOL hevc, double deadline, CheckAllowed allowed,
                                 PreviewHDProgress progress, NSString **detail, NSData **rgba) {
#endif
    if (rgba) *rgba = nil;
    if (!detail || !rgba || !allowed) {
        if (detail) *detail = @"缺少运行参数";
        return PreviewHDFailed;
    }
    double start = CACurrentMediaTime();
    if (!isfinite(deadline) || deadline <= start || deadline > start + HDSeconds) {
        *detail = @"截止时间无效或已过期";
        return PreviewHDStopped;
    }
    __block NSString *stopped = nil;
    CheckAllowed gate = ^BOOL {
        if (stopped) return NO;
        if (CACurrentMediaTime() >= deadline) stopped = @"超过 6 秒";
        else if (NSProcessInfo.processInfo.thermalState >= NSProcessInfoThermalStateSerious)
            stopped = @"温度状态过高";
        else if (!allowed()) stopped = @"已取消或不在前台";
        if (CACurrentMediaTime() >= deadline) stopped = @"超过 6 秒";
        return !stopped;
    };
    struct Result r = { .tap = deadline - HDSeconds };
#if CHECK27_HD_PLAY
    r.sink = sink;
#endif
    uint64_t cpu = clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID);
    sample(&r);
    NSData *still = nil;
    NSString *error = decodeHD(hevc, &r, gate, progress, &still);
    uint64_t endCPU = clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID);
    double done = CACurrentMediaTime();
    NSString *processor = cpu && endCPU >= cpu
        ? [NSString stringWithFormat:@"%.1f ms", (endCPU-cpu)/1000000.] : @"未取得";
    NSString *memory = r.peak ? [NSString stringWithFormat:@"%llu KiB", (unsigned long long)(r.peak/1024)] : @"未取得";
    NSString *code = r.error < 0 ? [NSString stringWithFormat:@" (%d)",r.error] : @"";
    NSString *summary = [NSString stringWithFormat:
        @"%@ · %u/30 · %@%@\n点按后 ms  包核对 %@  打开 %@  送包 %@  首张 %@  结束 %@\n进程 CPU %@ · 足迹采样峰值 %@",
        hevc ? @"HEVC" : @"H.264", r.frames, error ?: [NSString stringWithFormat:@"已排空 · CRC32 %08X", r.crc],
        code, ms(r.packet,r.tap), ms(r.opened,r.tap), ms(r.sent,r.tap), ms(r.first,r.tap), ms(done,r.tap),
        processor, memory];
    if (!gate()) {
        *detail = [NSString stringWithFormat:@"%@ · 已核验 %u/30，结果未采信", stopped, r.frames];
        return PreviewHDStopped;
    }
#if CHECK27_SAMPLES135
    if (r.samples.declined) {
        *detail = [NSString stringWithFormat:@"交接中止 · 420v 已核验 %u/30，结果未采信", r.samples.count];
        return PreviewHDStopped;
    }
    summary = [summary stringByAppendingFormat:@"\n420v 样本核验 %u/30", r.samples.count];
    if (r.samples.count) summary = [summary stringByAppendingFormat:@" · 累计 CRC32 %08X", r.samples.crc];
    if (!gate()) {
        *detail = [NSString stringWithFormat:@"%@ · 结果未采信", stopped];
        return PreviewHDStopped;
    }
#elif CHECK27_HD_PLAY
    if (r.sink) {
        if (r.declined) {
            *detail = [NSString stringWithFormat:@"交接已停止 · 已确认 %u/30，结果未采信", r.handed];
            return PreviewHDStopped;
        }
        summary = [summary stringByAppendingFormat:@"\nRGBA 交接 %u/30", r.handed];
        if (r.handed) summary = [summary stringByAppendingFormat:@" · 累计 CRC32 %08X", r.rgbaCRC];
        if (!gate()) {
            *detail = [NSString stringWithFormat:@"%@ · 结果未采信", stopped];
            return PreviewHDStopped;
        }
    }
#endif
    *detail = summary;
    if (error) return PreviewHDFailed;
    *rgba = still;
    return PreviewHDOK;
}

#if CHECK27_SAMPLES135
PreviewHDStatus RunSamples135(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, SampleSink135 sink, NSString **detail) {
    if (!detail || !sink || !allowed || NSThread.isMainThread) {
        if (detail) *detail = @"需要串行工作线程和完整交接参数";
        return PreviewHDFailed;
    }
    @try {
        NSData *still = nil;
        return runHD(hevc, deadline, allowed, progress, detail, &still, sink);
    } @catch (NSException *exception) {
        (void)exception;
        *detail = @"解码或样本交接异常，结果未采信";
        return PreviewHDFailed;
    }
}
#elif CHECK27_HD_PLAY
PreviewHDStatus RunPreviewHDUntil(BOOL hevc, double deadline, CheckAllowed allowed,
                                 PreviewHDProgress progress, NSString **detail, NSData **rgba) {
    return runHD(hevc, deadline, allowed, progress, detail, rgba, nil);
}

PreviewHDStatus RunHDPlay108(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, HDPlaySink108 sink, NSString **detail) {
    if (!detail || !sink || !allowed || NSThread.isMainThread) {
        if (detail) *detail = @"需要串行工作线程和完整交接参数";
        return PreviewHDFailed;
    }
    @try {
        NSData *still = nil;
        return runHD(hevc, deadline, allowed, progress, detail, &still, sink);
    } @catch (NSException *exception) {
        (void)exception;
        *detail = @"解码或图像交接异常，结果未采信";
        return PreviewHDFailed;
    }
}
#endif
#endif
