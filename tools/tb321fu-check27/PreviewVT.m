// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two pinned, silent, non-reordered Annex B fixtures. No playback or external input.
#if CHECK27_PREVIEW
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#include <zlib.h>

enum { W = 1280, H = 720, VTFrames = 30, Active = W * H * 3 / 2,
       NV12 = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[VTFrames + 1], crc[VTFrames], all;
};
#if CHECK27_PREVIEW_REORDER
// Keep the synchronous system check on the original IDR + 29 P streams.
#include "PreviewVTFixtures.h"
#else
#include "Fixtures.h"
#endif
_Static_assert(sizeof clips / sizeof clips[0] == 2, "Expected two pinned fixtures");

typedef struct {
    unsigned submitted, callbacks, images, drops, timing, layout, checked;
    unsigned matrix709, matrix601, other, untagged;
    uint32_t crc;
    BOOL wantStill, still601, assumed709;
    uint8_t *still;
#if CHECK27_PREVIEW_VT_POOL
    BOOL missingIDR;
#endif
} VTCounts;

typedef struct {
    unsigned calls, pictures;
    OSStatus error;
    VTDecodeInfoFlags flags;
    CMTime pts, duration;
    CVImageBufferRef image;
} VTOutput;

// The output block captures only this object. Seal it at synchronous return,
// detach its single retained image and ignore any stale callback thereafter.
@interface PreviewVTReceipt : NSObject {
@public
    BOOL closed;
    VTOutput output;
}
@end
@implementation PreviewVTReceipt
- (void)dealloc { if (output.image) CVPixelBufferRelease(output.image); }
@end

typedef struct { const uint8_t *bytes; size_t size; BOOL notSync; } Slice;

// Packet zero includes the parameter sets. Every packet has exactly one picture.
static BOOL split(const struct Clip *clip, BOOL hevc, const uint8_t **sets, size_t *sizes, Slice *slices) {
    static const uint8_t prefix[] = {0,0,0,1};
    const unsigned params = hevc ? 3 : 2;
    if (clip->offsets[0] || clip->offsets[VTFrames] != clip->length ||
        clip->length != (hevc ? sizeof data1 : sizeof data0)) return NO;
    for (unsigned n = 0; n < VTFrames; ++n) {
        unsigned pos = clip->offsets[n], end = clip->offsets[n+1];
        if (end > clip->length || pos >= end) return NO;
        for (unsigned i = n ? params : 0; i <= params; ++i) {
            if (end - pos < 5 || memcmp(clip->data + pos, prefix, 4)) return NO;
            pos += 4;
            unsigned start = pos;
            while (end - pos >= 4 && memcmp(clip->data + pos, prefix, 4)) ++pos;
            if (end - pos < 4) pos = end;
            if (pos - start < (hevc ? 3u : 2u) || (clip->data[start] & 0x80)) return NO;
            unsigned type = hevc ? (clip->data[start] >> 1) & 63 : clip->data[start] & 31;
            if (i < params) {
                if (type != (hevc ? 32 : 7) + i) return NO;
                sets[i] = clip->data + start;
                sizes[i] = pos - start;
            } else {
                if (type != (n ? 1u : hevc ? 20u : 5u) || pos != end) return NO;
                // Only these pinned IDR + 29 P assets use type 1 for every P.
                // The separate reordered preview never supplies this stream.
                slices[n] = (Slice){clip->data + start, pos - start, type == 1};
            }
        }
    }
    return YES;
}

#if CHECK27_PREVIEW_RENDERER
CMSampleBufferRef Check27CopyRendererIDR(BOOL hevc, uint32_t *expected) {
    const struct Clip *clip = &clips[hevc ? 1 : 0];
    const uint8_t *sets[3] = {0};
    size_t sizes[3] = {0};
    Slice slices[VTFrames] = {0};
    if (!expected || !split(clip, hevc, sets, sizes, slices)) return NULL;
    CMVideoFormatDescriptionRef format = NULL;
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    OSStatus rc = hevc ?
        CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, 3, sets, sizes, 4, NULL, &format) :
        CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, 2, sets, sizes, 4, &format);
    if (!rc && format) {
        CMVideoDimensions dimensions = CMVideoFormatDescriptionGetDimensions(format);
        const size_t size = 4 + slices[0].size;
        uint32_t length = CFSwapInt32HostToBig((uint32_t)slices[0].size);
        CMSampleTimingInfo timing = {CMTimeMake(1, 30), kCMTimeZero, kCMTimeZero};
        if (dimensions.width == W && dimensions.height == H) {
            rc = CMBlockBufferCreateWithMemoryBlock(NULL, NULL, size, NULL, NULL, 0, size, 0, &block);
            if (!rc && block) {
                rc = CMBlockBufferReplaceDataBytes(&length, block, 0, 4);
                if (!rc) rc = CMBlockBufferReplaceDataBytes(slices[0].bytes, block, 4, slices[0].size);
                if (!rc) rc = CMSampleBufferCreateReady(NULL, block, format, 1, 1, &timing, 1, &size, &sample);
            }
        }
    }
    if (block) CFRelease(block);
    if (format) CFRelease(format);
    if (rc && sample) { CFRelease(sample); sample = NULL; }
    if (sample) *expected = clip->crc[0];
    return sample;
}
#endif

static NSString *hardwareReport(VTDecompressionSessionRef session) {
    CFTypeRef value = NULL;
    OSStatus rc = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
                                        NULL, &value);
    NSString *text = rc ? [NSString stringWithFormat:@"硬解未知 %d", rc] : @"硬解未知";
    if (!rc && value && CFGetTypeID(value) == CFBooleanGetTypeID())
        text = CFBooleanGetValue(value) ? @"报告硬解" : @"报告软解";
    if (value) CFRelease(value);
    return text;
}

#if CHECK27_PREVIEW_VT_POOL
// An allocated buffer may be uninitialized. Never lock or read any control.
static NSString *allocationReport(OSStatus rc, CVPixelBufferRef buffer) {
    if (rc) return [NSString stringWithFormat:@"失败 %d", rc];
    if (!buffer) return @"返回 0 但为空";
    if (CFGetTypeID(buffer) != CVPixelBufferGetTypeID()) return @"类型异常";
    if (CVPixelBufferGetWidth(buffer) != W || CVPixelBufferGetHeight(buffer) != H ||
        CVPixelBufferGetPixelFormatType(buffer) != NV12) return @"尺寸或格式不符";
    if (!CVPixelBufferIsPlanar(buffer) || CVPixelBufferGetPlaneCount(buffer) != 2) return @"平面数异常";
    for (unsigned p = 0; p < 2; ++p) {
        if (CVPixelBufferGetWidthOfPlane(buffer, p) != (W >> p) ||
            CVPixelBufferGetHeightOfPlane(buffer, p) != (H >> p) ||
            CVPixelBufferGetBytesPerRowOfPlane(buffer, p) < W) return @"平面布局异常";
    }
    return CVPixelBufferGetIOSurface(buffer) ? @"720p 420v 有 IOSurface" : @"720p 420v 无 IOSurface";
}

// Independent Core Video controls. Never modify or copy the decoder's attributes.
static NSString *independentPool(BOOL requestSurface, CheckAllowed room) {
    if (!room()) return @"未测";
    NSMutableDictionary *attrs = [@{(__bridge NSString *)kCVPixelBufferWidthKey: @(W),
                                    (__bridge NSString *)kCVPixelBufferHeightKey: @(H),
                                    (__bridge NSString *)kCVPixelBufferPixelFormatTypeKey: @(NV12)} mutableCopy];
    if (requestSurface) attrs[(__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey] = @{};
    CVPixelBufferPoolRef pool = NULL;
    CVPixelBufferRef buffer = NULL;
    if (!room()) return @"未测";
    CVReturn rc = CVPixelBufferPoolCreate(NULL, NULL, (__bridge CFDictionaryRef)attrs, &pool);
    NSString *text = nil, *timeout = @"建池超时";
    if (room()) {
        if (rc) text = [NSString stringWithFormat:@"建池失败 %d", rc];
        else if (!pool) text = @"建池返回 0 但为空";
        else if (CFGetTypeID(pool) != CVPixelBufferPoolGetTypeID()) text = @"池类型异常";
        else if (room()) {
            timeout = @"取缓冲区超时";
            rc = CVPixelBufferPoolCreatePixelBuffer(NULL, pool, &buffer);
            if (room()) text = [@"取缓冲区 " stringByAppendingString:allocationReport(rc, buffer)];
        }
    }
    if (buffer) CFRelease(buffer);
    if (pool) CFRelease(pool);
    return room() && text ? text : timeout;
}

// Only after synchronous decode has returned, outside the receipt lock. Keep
// the original gate and reserve half the worker window for the remaining work.
// A synchronous framework call cannot be interrupted. Discard late answers.
static NSString *poolReport(VTDecompressionSessionRef session, CheckAllowed allowed, double end) {
    NSProcessInfo *process = NSProcessInfo.processInfo;
    const double until = process.systemUptime + .050;
    if (until > end - 3.) return @"同会话分配未测，余量不足，独立池未测";
    CheckAllowed room = ^BOOL { return allowed() && process.systemUptime < until; };
    NSString *shared = @"未测", *key = @"未测", *pool = @"未测", *black = @"未测";
    if (room()) {
        CFTypeRef value = NULL;
        OSStatus rc = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_PixelBufferPoolIsShared,
                                            NULL, &value);
        if (!room()) shared = @"超时";
        else if (rc) shared = [NSString stringWithFormat:@"未知 %d", rc];
        else if (!value || CFGetTypeID(value) != CFBooleanGetTypeID()) shared = @"未知";
        else shared = CFBooleanGetValue(value) ? @"是" : @"否";
        if (value) CFRelease(value);
    }
    if (room()) {
        CFTypeRef value = NULL;
        OSStatus rc = VTSessionCopyProperty(session, kVTDecompressionPropertyKey_PixelBufferPool, NULL, &value);
        if (!room()) pool = @"查询超时";
        else if (rc) pool = [NSString stringWithFormat:@"查询失败 %d", rc];
        else if (!value) pool = @"未提供";
        else if (CFGetTypeID(value) != CVPixelBufferPoolGetTypeID()) pool = @"类型异常";
        else if (room()) {
            CVPixelBufferPoolRef target = (CVPixelBufferPoolRef)value;
            CFDictionaryRef attrs = CVPixelBufferPoolGetPixelBufferAttributes(target);
            if (!room()) key = @"超时";
            else if (!attrs) key = @"未知";
            else key = CFDictionaryContainsKey(attrs, kCVPixelBufferIOSurfacePropertiesKey) ? @"有" : @"无";
            if (room()) {
                CVPixelBufferRef buffer = NULL;
                rc = CVPixelBufferPoolCreatePixelBuffer(NULL, target, &buffer);
                pool = room() ? allocationReport(rc, buffer) : @"分配超时";
                if (buffer) CFRelease(buffer);
                if (!room()) pool = @"分配超时";
            }
        }
        if (value) CFRelease(value);
    }
    if (room()) {
        CVPixelBufferRef buffer = NULL;
        OSStatus rc = VTDecompressionSessionCopyBlackPixelBuffer(session, &buffer);
        black = room() ? allocationReport(rc, buffer) : @"超时";
        if (buffer) CFRelease(buffer);
        if (!room()) black = @"超时";
    }
    // Use only what is left of this clip's 50 ms. Release each control before the next one.
    NSString *plain = independentPool(NO, room);
    NSString *surface = independentPool(YES, room);
    return [NSString stringWithFormat:@"同会话分配（不计出图）· IOSurface 属性键 %@\n共池 %@，输出池 %@，黑帧 %@"
            "\n独立 CV 池（不计出图）· 普通 %@\n显式请求 IOSurface %@", key, shared, pool, black, plain, surface];
}
#endif

static BOOL timeMatches(CMTime t, unsigned tick) {
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch && !(t.flags & kCMTimeFlags_HasBeenRounded)
           && CMTimeCompare(t, CMTimeMake(tick, 30)) == 0;
}

static uint8_t stillChannel(int n) {
    return n <= 0 ? 0 : n >= 255 * 256 ? 255 : (uint8_t)((n + 128) / 256);
}

// One limited-range 2x2 luma average per interleaved chroma sample.
// Never retain a decoder surface or copy its padding into the preview.
static uint8_t *copyStill(const uint8_t *y, size_t ys, const uint8_t *uv, size_t uvs,
                          BOOL use601, CheckAllowed allowed) {
    _Static_assert(W == 2 * VTStillWidth && H == 2 * VTStillHeight, "Half-size thumbnail");
    uint8_t *pixels = malloc(VTStillBytes);
    if (!pixels) return NULL;
    for (unsigned row = 0; row < VTStillHeight; ++row) {
        if (!(row % 16) && !allowed()) { free(pixels); return NULL; }
        const uint8_t *a = y + 2 * row * ys, *b = a + ys, *c = uv + row * uvs;
        uint8_t *out = pixels + row * VTStillWidth * 4;
        for (unsigned i = 0; i < W; i += 2, out += 4) {
            int luma = (a[i] + a[i+1] + b[i] + b[i+1] + 2) / 4;
            int base = 298 * (luma - 16), u = c[i] - 128, v = c[i+1] - 128;
            out[0] = stillChannel(base + (use601 ? 409 : 459) * v);
            out[1] = stillChannel(base - (use601 ? 100 : 55) * u - (use601 ? 208 : 136) * v);
            out[2] = stillChannel(base + (use601 ? 516 : 541) * u);
            out[3] = 255;
        }
    }
    return pixels;
}

static NSString *checkNV12(CVPixelBufferRef image, uint32_t expected, VTCounts *counts, CheckAllowed stillGate) {
    if (CFGetTypeID(image) != CVPixelBufferGetTypeID()) return @"图像类型异常";
    OSType format = CVPixelBufferGetPixelFormatType(image);
    size_t w = CVPixelBufferGetWidth(image), h = CVPixelBufferGetHeight(image);
    if (format != NV12 || w != W || h != H)
        return [NSString stringWithFormat:@"格式异常 %08x，%zu × %zu", format, w, h];
    if (!CVPixelBufferIsPlanar(image) || CVPixelBufferGetPlaneCount(image) != 2)
        return @"平面布局异常";
    // Neither clip requires a particular matrix tag. Count exactly what was attached.
    CFTypeRef matrix = CVBufferCopyAttachment(image, kCVImageBufferYCbCrMatrixKey, NULL);
    BOOL untagged = !matrix;
    BOOL use709 = matrix && CFEqual(matrix, kCVImageBufferYCbCrMatrix_ITU_R_709_2);
    BOOL use601 = matrix && CFEqual(matrix, kCVImageBufferYCbCrMatrix_ITU_R_601_4);
    if (untagged) ++counts->untagged;
    else if (use709) ++counts->matrix709;
    else if (use601) ++counts->matrix601;
    else ++counts->other;
    if (matrix) CFRelease(matrix);
    CVReturn rc = CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) return [NSString stringWithFormat:@"锁定失败 %d", rc];
    uLong crc = 0;
    NSString *error = nil;
    const uint8_t *planes[2] = {0};
    size_t strides[2] = {0};
    for (unsigned p = 0; p < 2; ++p) {
        const uint8_t *bytes = CVPixelBufferGetBaseAddressOfPlane(image, p);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(image, p);
        unsigned rows = H >> p;
        if (!bytes || stride < W || stride > 16384 ||
            CVPixelBufferGetWidthOfPlane(image, p) != (W >> p) ||
            CVPixelBufferGetHeightOfPlane(image, p) != rows) {
            error = [NSString stringWithFormat:@"%@ 布局异常，行距 %zu", p ? @"UV" : @"Y", stride];
            break;
        }
        planes[p] = bytes;
        strides[p] = stride;
        if (stride == W) crc = crc32(crc, bytes, W * rows);
        else for (unsigned y = 0; y < rows; ++y) crc = crc32(crc, bytes + y * stride, W);
    }
    if (stillGate && !error && crc == expected && (untagged || use709 || use601) && stillGate()) {
        counts->still601 = use601;
        counts->assumed709 = untagged;
        counts->still = copyStill(planes[0], strides[0], planes[1], strides[1], use601, stillGate);
    }
    rc = CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (error) return error;
    if (rc) return [NSString stringWithFormat:@"解锁失败 %d", rc];
    ++counts->layout;
    if (crc != expected)
        return [NSString stringWithFormat:@"像素 CRC32 %08x，预期 %08x", (uint32_t)crc, expected];
    counts->crc = (uint32_t)crc32_combine(counts->crc, crc, Active);
    ++counts->checked;
    return nil;
}

static NSString *submit(VTDecompressionSessionRef session, CMSampleBufferRef sample, unsigned n,
                        uint32_t expected, VTCounts *counts, CheckAllowed allowed) {
    PreviewVTReceipt *receipt = [PreviewVTReceipt new];
    if (!receipt) return @"无法分配回调记录";
    VTDecompressionOutputHandler handler = [^(OSStatus status, VTDecodeInfoFlags flags, CVImageBufferRef image,
                                              CMTime pts, CMTime duration) {
        @synchronized (receipt) {
            if (receipt->closed) return;
            VTOutput *r = &receipt->output;
            ++r->calls;
            r->pictures += image != NULL;
            r->flags |= flags;
            if (!r->error) r->error = status;
            if (r->calls == 1) {
                r->pts = pts;
                r->duration = duration;
                if (image) r->image = CVPixelBufferRetain(image);
            }
        }
    } copy];
    if (!allowed()) return @"已停止";
    ++counts->submitted;
    VTDecodeInfoFlags flags = 0;
    // No async or temporal processing. The pinned pictures are IDR then 29 P frames.
    OSStatus rc = VTDecompressionSessionDecodeFrameWithOutputHandler(session, sample, 0, &flags, handler);
    VTOutput r;
    @synchronized (receipt) {
        receipt->closed = YES;
        r = receipt->output;
        receipt->output.image = NULL;
    }
    counts->callbacks += r.calls;
    counts->images += r.pictures;
    VTDecodeInfoFlags combined = flags | r.flags;
    BOOL dropped = (combined & (kVTDecodeInfo_FrameDropped | kVTDecodeInfo_SkippedLeadingFrameDropped)) != 0;
    counts->drops += dropped;
#if CHECK27_PREVIEW_VT_POOL
    // Exclude async, dropped, interrupted and unknown flags on either side.
    if (!n && !rc && r.calls == 1 && !r.pictures && !(combined & ~kVTDecodeInfo_ImageBufferModifiable))
        counts->missingIDR = YES;
#endif
    NSString *error = nil;
    if (!allowed()) error = @"已停止";
    else if (rc) error = [NSString stringWithFormat:@"提交失败 %d", rc];
    else if (r.error) error = [NSString stringWithFormat:@"回调错误 %d", r.error];
    else if (dropped) error = @"解码器丢帧";
    else if (combined & kVTDecodeInfo_FrameInterrupted) error = @"图像输出中断";
    else if (!r.calls) error = @"未收到回调";
    else if (r.calls != 1) error = [NSString stringWithFormat:@"回调 %u 次", r.calls];
    else if (!r.image) error = @"回调无图";
    else if (!timeMatches(r.pts, n))
        error = [NSString stringWithFormat:@"时间戳异常 %lld/%d，预期 %u/30", r.pts.value, r.pts.timescale, n];
    else if (!timeMatches(r.duration, 1))
        error = [NSString stringWithFormat:@"帧时长异常 %lld/%d，预期 1/30", r.duration.value, r.duration.timescale];
    else {
        ++counts->timing;
        BOOL capture = counts->wantStill && n == VTFrames-1 &&
                       !(combined & ~kVTDecodeInfo_ImageBufferModifiable);
        error = checkNV12(r.image, expected, counts, capture ? allowed : nil);
    }
    if (r.image) CVPixelBufferRelease(r.image);
    return error && combined ? [NSString stringWithFormat:@"%@，标志 %u/%u", error, flags, r.flags] : error;
}

// Absence of NotSync declares a sync sample. Keep the IDR untouched.
static BOOL setNotSync(CMSampleBufferRef sample) {
    CFArrayRef entries = CMSampleBufferGetSampleAttachmentsArray(sample, true);
    if (!entries || CFArrayGetCount(entries) != 1) return NO;
    CFMutableDictionaryRef flags = (CFMutableDictionaryRef)CFArrayGetValueAtIndex(entries, 0);
    if (!flags || CFGetTypeID(flags) != CFDictionaryGetTypeID()) return NO;
    CFDictionarySetValue(flags, kCMSampleAttachmentKey_NotSync, kCFBooleanTrue);
    return CFDictionaryGetValue(flags, kCMSampleAttachmentKey_NotSync) == kCFBooleanTrue;
}

static NSString *decodeSlice(VTDecompressionSessionRef session, CMVideoFormatDescriptionRef format, Slice slice,
                             unsigned n, uint32_t expected, VTCounts *counts, CheckAllowed allowed) {
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    size_t size = slice.size + 4;
    uint32_t length = CFSwapInt32HostToBig((uint32_t)slice.size);
    CMTime pts = CMTimeMake(n, 30);
    CMSampleTimingInfo timing = {CMTimeMake(1, 30), pts, pts};
    OSStatus rc = CMBlockBufferCreateWithMemoryBlock(NULL, NULL, size, NULL, NULL, 0, size, 0, &block);
    if (!rc && block) {
        rc = CMBlockBufferReplaceDataBytes(&length, block, 0, 4);
        if (!rc) rc = CMBlockBufferReplaceDataBytes(slice.bytes, block, 4, slice.size);
        if (!rc) rc = CMSampleBufferCreateReady(NULL, block, format, 1, 1, &timing, 1, &size, &sample);
    }
    NSString *error = nil;
    if (rc || !sample) error = [NSString stringWithFormat:@"压缩样本失败 %d", rc];
    else if (slice.notSync && !setNotSync(sample)) error = @"无法标记非同步样本";
    else error = submit(session, sample, n, expected, counts, allowed);
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
    return error;
}

static PreviewVTStatus runClip(unsigned index, CheckAllowed allowed, CheckResult result, __unused double end,
                               PreviewVTImage image) {
    const struct Clip *clip = &clips[index];
    const uint8_t *sets[3] = {0};
    size_t sizes[3] = {0};
    Slice slices[VTFrames] = {0};
    CMVideoFormatDescriptionRef format = NULL;
    VTDecompressionSessionRef session = NULL;
    VTCounts c = {.wantStill = image != nil};
    NSString *report = @"硬解未知", *error = nil;
#if CHECK27_PREVIEW_VT_POOL
    NSString *evidence = nil;
#endif
    NSDictionary *attrs = @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey: @(NV12)};
    if (!split(clip, index != 0, sets, sizes, slices)) {
        error = @"样片结构异常";
        goto finish;
    }
    OSStatus rc = index ?
        CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, 3, sets, sizes, 4, NULL, &format) :
        CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, 2, sets, sizes, 4, &format);
    if (rc || !format) { error = [NSString stringWithFormat:@"格式描述失败 %d", rc]; goto finish; }
    CMVideoDimensions dimensions = CMVideoFormatDescriptionGetDimensions(format);
    if (dimensions.width != W || dimensions.height != H) { error = @"编码尺寸异常"; goto finish; }
    if (!allowed()) goto finish;
    rc = VTDecompressionSessionCreate(NULL, format, NULL, (__bridge CFDictionaryRef)attrs, NULL, &session);
    if (rc || !session) { error = [NSString stringWithFormat:@"会话失败 %d", rc]; goto finish; }
    for (unsigned n = 0; n < VTFrames && allowed(); ++n) @autoreleasepool {
        NSString *issue = decodeSlice(session, format, slices[n], n, clip->crc[n], &c, allowed);
        if (issue) {
            error = [NSString stringWithFormat:@"第 %u 帧，%@", n+1, issue];
            break;
        }
    }
    if (allowed()) report = hardwareReport(session);
#if CHECK27_PREVIEW_VT_POOL
    if (error && c.missingIDR && allowed()) evidence = poolReport(session, allowed, end);
#endif
    if (!error && c.checked == VTFrames && c.crc != clip->all) error = @"整段 CRC32 不符";
finish:
    if (session) {
        VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    if (format) CFRelease(format);
    BOOL stopped = !allowed();
    BOOL ok = !stopped && !error && c.submitted == VTFrames && c.callbacks == VTFrames && c.images == VTFrames &&
        !c.drops && c.timing == VTFrames && c.layout == VTFrames && c.checked == VTFrames && c.crc == clip->all;
    NSString *reason = stopped ? @"已停止" : ok ? @"通过" : error ?: @"帧数不足";
    NSString *digest = c.checked ? [NSString stringWithFormat:@"%@ CRC32 %08x",
        c.checked == VTFrames ? @"整段" : @"已核验部分", c.crc] : @"未核验 CRC32";
    NSString *detail = [NSString stringWithFormat:
        @"%@ · %@ · %@\n提交 %u，回调 %u，有图 %u，丢帧标记 %u\n"
         "时间戳与帧时长 %u，420v 布局 %u，核验 %u/30\n矩阵 709 共 %u，601 共 %u，其他 %u，未标 %u\n"
         "%@，整段预期 %08x",
        index ? @"HEVC" : @"H.264", report, reason, c.submitted, c.callbacks, c.images, c.drops, c.timing,
        c.layout, c.checked, c.matrix709, c.matrix601, c.other, c.untagged,
        digest, clip->all];
#if CHECK27_PREVIEW_VT_POOL
    if (!stopped && evidence) detail = [detail stringByAppendingFormat:@"\n%@", evidence];
#endif
    result(index, detail, ok);
    if (c.still) {
        if (ok && allowed()) {
            NSData *rgba = [[NSData alloc] initWithBytesNoCopy:c.still length:VTStillBytes freeWhenDone:YES];
            NSString *matrix = c.assumed709 ? @"矩阵未标，按 709 换色" : c.still601 ? @"601" : @"709";
            if (rgba && allowed()) image(rgba, [NSString stringWithFormat:@"HEVC 末帧 · %@ · %@", report, matrix]);
        } else free(c.still);
    }
    return stopped ? PreviewVTStopped : ok ? PreviewVTOK : PreviewVTFailed;
}

PreviewVTStatus RunPreviewVT(CheckAllowed allowed, CheckResult result) {
    return RunPreviewVTStill(allowed, result, nil);
}

PreviewVTStatus RunPreviewVTStill(CheckAllowed allowed, CheckResult result, PreviewVTImage image) {
    if (!allowed || !result || NSThread.isMainThread) return PreviewVTFailed;
    NSProcessInfo *process = NSProcessInfo.processInfo;
    double end = process.systemUptime + 6.;
    __block BOOL stopped = NO;
    CheckAllowed gate = ^BOOL {
        if (!stopped && (!allowed() || process.thermalState >= NSProcessInfoThermalStateSerious ||
                         process.systemUptime >= end)) stopped = YES;
        return !stopped;
    };
    PreviewVTStatus overall = PreviewVTOK;
    for (unsigned index=0; index<2; ++index) @autoreleasepool {
        if (!gate()) return PreviewVTStopped;
        PreviewVTStatus status = runClip(index, gate, result, end, index == 1 && overall == PreviewVTOK ? image : nil);
        if (status == PreviewVTStopped) return status;
        if (status != PreviewVTOK) overall = PreviewVTFailed;
    }
    return gate() ? overall : PreviewVTStopped;
}
#endif
