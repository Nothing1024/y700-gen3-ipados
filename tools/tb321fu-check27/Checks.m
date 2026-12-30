// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Checks.h"
#import <CoreVideo/CoreVideo.h>
#import <IOSurface/IOSurfaceRef.h>
#import <Metal/Metal.h>
#import <dispatch/dispatch.h>

static void pixel(unsigned row, OSType format, BOOL shared, BOOL metal, CheckResult result) {
    NSDictionary *attrs = nil;
    NSString *surfaceKey = (__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey;
    if (metal) {
        NSString *key = (__bridge NSString *)kCVPixelBufferMetalCompatibilityKey;
        attrs = shared ? @{key: @YES, surfaceKey: @{}} : @{key: @YES};
    } else if (shared) attrs = @{surfaceKey: @{}};
    CVPixelBufferRef pixel = NULL;
    CVReturn code = CVPixelBufferCreate(NULL, 64, 64, format, (__bridge CFDictionaryRef)attrs, &pixel);
    if (!metal && (code != kCVReturnSuccess || !pixel)) {
        if (pixel) CFRelease(pixel);
        result(row, [NSString stringWithFormat:@"创建失败  %d", code], NO);
        return;
    }
    BOOL backed = pixel && CVPixelBufferGetIOSurface(pixel);
    BOOL layout = pixel && CVPixelBufferGetWidth(pixel) == 64 && CVPixelBufferGetHeight(pixel) == 64 &&
        CVPixelBufferGetPixelFormatType(pixel) == format &&
        CVPixelBufferGetPlaneCount(pixel) == (format == kCVPixelFormatType_32BGRA ? 0 : 2);
    BOOL ok = code == kCVReturnSuccess && layout && (!shared || backed);
    if (metal) {
        result(row, [NSString stringWithFormat:@"返回 %d，缓冲 %d，IOSurface %d，布局 %d",
                     code, pixel != NULL, backed, layout], ok);
    } else {
        result(row, !layout ? @"布局异常" : backed ? @"有 IOSurface" :
               shared ? @"缺少 IOSurface" : @"普通内存", ok);
    }
    if (pixel) CFRelease(pixel);
}

static uint8_t pattern(unsigned i) { return (uint8_t)((i * 29u) ^ (i >> 8) ^ 0xA5u); }

static NSString *copyOnce(CheckAllowed allowed) {
    enum { N = 32768 };
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    if (!device) return @"没有可用设备";
    id<MTLCommandQueue> queue = [device newCommandQueue];
    if (!queue) return @"队列创建失败";
    if (!allowed()) return @"已停止";
    id<MTLBuffer> src = [device newBufferWithLength:N options:MTLResourceStorageModeShared];
    __attribute__((objc_precise_lifetime)) id<MTLBuffer> dst =
        [device newBufferWithLength:N options:MTLResourceStorageModeShared];
    if (!src.contents || !dst.contents || src.length < N || dst.length < N) return @"分配失败";
    uint8_t *from = src.contents, *to = dst.contents;
    for (unsigned i = 0; i < N; ++i) {
        from[i] = pattern(i);
        to[i] = ~from[i];
    }
    id<MTLCommandBuffer> command = queue.commandBuffer;
    id<MTLBlitCommandEncoder> blit = command.blitCommandEncoder;
    if (!blit) return @"编码器创建失败";
    [blit copyFromBuffer:src sourceOffset:0 toBuffer:dst destinationOffset:0 size:N];
    [blit endEncoding];
    if (!allowed()) return @"未提交";
    // A late completion owns only this command's semaphore, never the caller or its buffers.
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    if (!done) return @"等待初始化失败";
    [command addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        (void)completed;
        dispatch_semaphore_signal(done);
    }];
    if (!allowed()) return @"未提交";
    [command commit];
    for (;;) {
        if (!allowed()) return @"已停止等待";
        MTLCommandBufferStatus status = command.status;
        if (status == MTLCommandBufferStatusError || status == MTLCommandBufferStatusCompleted) {
            NSError *error = command.error;
            if (error || status == MTLCommandBufferStatusError)
                return [NSString stringWithFormat:@"命令失败  %ld", (long)error.code];
            break;
        }
        // Wake immediately on notification. Recheck cancellation and status even if it is lost.
        dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_MSEC));
    }
    if (!allowed()) return @"已停止等待";
    // dst has precise lifetime so ARC cannot release it while we inspect its data.
    const uint8_t *readback = dst.contents;
    if (!readback) return @"无法读回";
    unsigned bad = 0;
    for (unsigned i = 0; i < N; ++i) bad += readback[i] != pattern(i);
    return bad ? [NSString stringWithFormat:@"%u 字节不符", bad] : nil;
}

void RunChecks(CheckAllowed ready, CheckResult result) {
    // Once the app loses its foreground or thermal allowance, do not resume this run.
    __block BOOL stopped = NO;
    CheckAllowed allowed = ^BOOL{
        if (!stopped && !ready()) stopped = YES;
        return !stopped;
    };
    if (!allowed()) return;
    IOSurfaceRef surface = IOSurfaceCreate((__bridge CFDictionaryRef)@{
        (__bridge NSString *)kIOSurfaceAllocSize: @16384
    });
    size_t size = surface ? IOSurfaceGetAllocSize(surface) : 0;
    if (surface) CFRelease(surface);
    result(0, !size ? @"分配失败" : [NSString stringWithFormat:@"%zu 字节", size], size >= 16384);
    for (unsigned i = 0; i < 4 && allowed(); ++i) {
        pixel(i + 1, i < 2 ? kCVPixelFormatType_32BGRA : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
              i & 1u, NO, result);
    }
    // Match CV27 v4 before starting either decoder or creating a Metal device.
    // The original eight results keep their row numbers and pass criteria.
    for (unsigned i = 0; i < MetalControlCount && allowed(); ++i) {
        pixel(BaseCheckCount + i, kCVPixelFormatType_32BGRA, i != 0, YES, result);
    }
    CheckVideo(5, NO, allowed, result);
    CheckVideo(6, YES, allowed, result);
    if (!allowed()) return;
    NSString *error = copyOnce(allowed);
    if (allowed()) result(7, error ?: @"32768 字节一致", !error);
}
