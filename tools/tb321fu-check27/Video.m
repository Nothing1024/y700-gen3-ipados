// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Checks.h"
#import "FirstFrames.h"
#import <VideoToolbox/VideoToolbox.h>

enum { Width = 320, Height = 192, NV12 = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange };

// Reference limited-range Y, Cb, Cr for the four quadrants of frame zero.
static unsigned badBytes(BOOL hevc, unsigned plane, const uint8_t *base, size_t stride) {
    static const uint8_t colors[][3] = {
        {48,104,160}, {96,160,96}, {144,128,80}, {208,96,144}
    };
    unsigned bad = 0, rows = Height >> plane;
    for (unsigned y = 0; y < rows; ++y) {
        const uint8_t *line = base + y * stride;
        for (unsigned x = 0; x < Width; ++x) {
            unsigned cell = 2 * (y >= rows / 2) + (x >= Width / 2);
            unsigned expected = colors[cell][plane ? 1 + (x & 1) : 0];
            // The HEVC bitstream reconstructs these two Y samples as 97 instead of the
            // original flat 96. Verify all bytes against the decoded reference.
            if (hevc && !plane && y == 95 && (x == 193 || x == 257)) expected = 97;
            bad += line[x] != expected;
        }
    }
    return bad;
}

static NSString *checkImage(CVPixelBufferRef image, BOOL hevc) {
    if (CVPixelBufferGetPixelFormatType(image) != NV12 || CVPixelBufferGetPlaneCount(image) != 2 ||
        CVPixelBufferGetWidth(image) != Width || CVPixelBufferGetHeight(image) != Height)
        return @"图像格式异常";
    CVReturn rc = CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) return [NSString stringWithFormat:@"锁定失败 %d", rc];
    unsigned bad[2] = {0}, checked = 0;
    for (unsigned p = 0; p < 2; ++p) {
        const uint8_t *bytes = CVPixelBufferGetBaseAddressOfPlane(image, p);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(image, p);
        if (!bytes || stride < Width || stride > 16384 ||
            CVPixelBufferGetWidthOfPlane(image, p) != (Width >> p) ||
            CVPixelBufferGetHeightOfPlane(image, p) != (Height >> p)) break;
        bad[p] = badBytes(hevc, p, bytes, stride);
        ++checked;
    }
    rc = CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) return [NSString stringWithFormat:@"解锁失败 %d", rc];
    if (checked != 2) return @"平面布局异常";
    return (bad[0] || bad[1]) ?
        [NSString stringWithFormat:@"Y 错 %u，UV 错 %u 字节", bad[0], bad[1]] : nil;
}

static NSString *decoderType(VTDecompressionSessionRef session) {
    CFTypeRef hardware = NULL;
    OSStatus rc = VTSessionCopyProperty(session,
        kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, NULL, &hardware);
    NSString *type = @"硬解未知";
    if (!rc && hardware && CFGetTypeID(hardware) == CFBooleanGetTypeID())
        type = CFBooleanGetValue(hardware) ? @"报告硬解" : @"报告软解";
    if (hardware) CFRelease(hardware);
    return type;
}

static NSString *submit(VTDecompressionSessionRef session, CMSampleBufferRef sample, BOOL hevc, BOOL *ok) {
    __block unsigned count = 0;
    __block OSStatus code = 0;
    __block BOOL received = NO;
    __block VTDecodeInfoFlags callback = 0;
    __block NSString *issue = nil;
    VTDecodeInfoFlags flags = 0;
    // With both asynchronous and temporal processing disabled the callback completes before return.
    OSStatus rc = VTDecompressionSessionDecodeFrameWithOutputHandler(session, sample, 0, &flags,
        ^(OSStatus status, VTDecodeInfoFlags info, CVImageBufferRef image, CMTime pts, CMTime duration) {
            (void)duration;
            ++count;
            code = status;
            callback = info;
            received = image != NULL;
            if (status || !image || (info & kVTDecodeInfo_FrameDropped)) return;
            issue = (CMTIME_IS_NUMERIC(pts) && pts.timescale > 0 && !pts.epoch && !pts.value) ?
                checkImage(image, hevc) : @"时间戳异常";
        });
    if (!count) return [NSString stringWithFormat:@"提交 %d，未回调，标志 %u", rc, (unsigned)flags];
    BOOL dropped = ((flags | callback) & kVTDecodeInfo_FrameDropped) != 0;
    *ok = !rc && count == 1 && !code && received && !dropped && !issue;
    if (*ok) return @"有图，Y 和 UV 共 92160 字节一致";
    return [NSString stringWithFormat:@"提交 %d，回调 %d × %u，%@%@%@", rc, code, count,
        received ? @"有图" : @"无图", dropped ? @"，丢帧" : @"",
        issue ? [@"，" stringByAppendingString:issue] : @""];
}

void CheckVideo(unsigned row, BOOL hevc, CheckAllowed allowed, CheckResult result) {
    if (!allowed()) return;
    const uint8_t *avc[] = {tb_video_264_0, tb_video_264_1};
    const size_t a[] = {sizeof tb_video_264_0, sizeof tb_video_264_1};
    const uint8_t *hvc[] = {tb_video_265_0, tb_video_265_1, tb_video_265_2};
    const size_t h[] = {sizeof tb_video_265_0, sizeof tb_video_265_1, sizeof tb_video_265_2};
    const uint8_t *bytes = hevc ? tb_video_265_3 : tb_video_264_2;
    const size_t size = hevc ? sizeof tb_video_265_3 : sizeof tb_video_264_2;
    CMSampleTimingInfo timing = {CMTimeMake(1, 30), CMTimeMake(0, 30), CMTimeMake(0, 30)};
    CMVideoFormatDescriptionRef format = NULL;
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef sample = NULL;
    VTDecompressionSessionRef session = NULL;
    NSDictionary *attributes = @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey: @(NV12)};
    NSString *stage = @"视频格式", *message = nil;
    BOOL ok = NO;
    OSStatus rc = hevc ?
        CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL, 3, hvc, h, 4, NULL, &format) :
        CMVideoFormatDescriptionCreateFromH264ParameterSets(NULL, 2, avc, a, 4, &format);
    if (rc || !format) goto done;
    stage = @"压缩数据";
    rc = CMBlockBufferCreateWithMemoryBlock(NULL, (void *)bytes, size, kCFAllocatorNull,
                                            NULL, 0, size, 0, &block);
    if (rc || !block) goto done;
    stage = @"首帧样本";
    rc = CMSampleBufferCreateReady(NULL, block, format, 1, 1, &timing, 1, &size, &sample);
    if (rc || !sample || !allowed()) goto done;
    stage = @"解码会话";
    rc = VTDecompressionSessionCreate(NULL, format, NULL, (__bridge CFDictionaryRef)attributes, NULL, &session);
    if (rc || !session || !allowed()) goto done;
    message = submit(session, sample, hevc, &ok);
    if (allowed()) message = [NSString stringWithFormat:@"%@ · %@", message, decoderType(session)];
done:
    if (session) {
        VTDecompressionSessionInvalidate(session);
        CFRelease(session);
    }
    if (sample) CFRelease(sample);
    if (block) CFRelease(block);
    if (format) CFRelease(format);
    if (!message) message = [NSString stringWithFormat:@"%@失败 %d，未提交", stage, rc];
    if (allowed()) result(row, message, ok);
}
