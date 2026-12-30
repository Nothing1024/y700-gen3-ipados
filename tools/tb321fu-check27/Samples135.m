// SPDX-License-Identifier: BSD-2-Clause-Patent
// One immutable, validated sample at a time. No display or asset access here.
#define SAMPLES135_INTERNAL 1
#import "Samples135.h"
#include <libavcodec/avcodec.h>
#include <dispatch/dispatch.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#if defined(__OPTIMIZE_SIZE__) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif

// Process-wide: a renderer can retain an image beyond this run. A slot is
// reclaimed only after the release callback frees its backing. A nonblocking
// admission check also avoids depending on the target's inline LSE atomics.
static dispatch_semaphore_t slots135(void) {
    static dispatch_once_t once;
    static dispatch_semaphore_t slots;
    dispatch_once(&once, ^{ slots = dispatch_semaphore_create(4); });
    return slots;
}

static uint8_t *allocate135(size_t size) {
    dispatch_semaphore_t slots = slots135();
    if (!slots || dispatch_semaphore_wait(slots, DISPATCH_TIME_NOW) != 0) return NULL;
    uint8_t *b = malloc(size);
    if (!b) dispatch_semaphore_signal(slots);
    return b;
}

static void release135(void *base) {
    free(base);
    dispatch_semaphore_signal(slots135());
}

enum { W = 1920, H = 1080, Frames = 30, Active = W * H * 3 / 2 };
#include "Sample420133.h"

NSString *supply135(AVFrame *frame, BOOL hevc, unsigned n, uint32_t decodedCRC,
                    CheckAllowed gate, SampleSink135 sink, SampleState135 *state) {
    CMSampleBufferRef held = NULL;
    const uint8_t *storage = NULL;
    // Keep a throwing gate from unwinding through a pixel-buffer lock.
    CheckAllowed safe = ^BOOL {
        @try { return gate(); }
        @catch (NSException *e) { (void)e; return NO; }
    };
    @try {
        const char *failure = sample420_133(frame, hevc, n, decodedCRC, safe, state, &held, &storage);
        if (failure) {
            if (!strcmp(failure, "limit")) return @"420v 分配失败或已有 4 张未释放";
            if (!strcmp(failure, "stop")) return @"420v 核验中止";
            return @"420v 封装、时间或像素核验失败";
        }
        if (!held || !storage || !safe()) return @"交接已停止";
        if (!sink(n, held, storage)) {
            state->declined = YES;
            return @"交接已中止";
        }
        return safe() ? nil : @"交接已停止";
    } @finally {
        if (held) CFRelease(held);
    }
}

static BOOL eligible135(CheckAllowed allowed) {
    return allowed && NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious &&
           allowed();
}

// Called only while locked. For our own disjoint backing verify both plane
// pointers and all guards. Otherwise require two non-overlapping active spans
// whose complete extent fits into the reported allocation, as in rows128.
static int match135(BOOL hevc, CVPixelBufferRef p, const uint8_t *storage, CheckAllowed allowed) {
    if (storage && !layout133(p, storage)) return -2;
    const uint8_t *base[2];
    size_t stride[2];
    uintptr_t begin[2], end[2];
    for (unsigned plane = 0; plane < 2; ++plane) {
        base[plane] = CVPixelBufferGetBaseAddressOfPlane(p, plane);
        stride[plane] = CVPixelBufferGetBytesPerRowOfPlane(p, plane);
        if (!base[plane] || stride[plane] < W || stride[plane] > 16384 ||
            CVPixelBufferGetWidthOfPlane(p, plane) != (W >> plane) ||
            CVPixelBufferGetHeightOfPlane(p, plane) != (H >> plane)) return -2;
        size_t span = stride[plane] * ((H >> plane)-1) + W;
        begin[plane] = (uintptr_t)base[plane];
        if (begin[plane] > UINTPTR_MAX - span) return -2;
        end[plane] = begin[plane] + span;
    }
    unsigned lo = begin[0] < begin[1] ? 0 : 1, hi = 1 - lo;
    if (end[lo] > begin[hi] || (!storage && end[hi]-begin[lo] > CVPixelBufferGetDataSize(p))) return -2;
    uLong crc = 0;
    for (unsigned plane = 0; plane < 2; ++plane) {
        for (unsigned y = 0; y < (H >> plane); ++y) {
            if (!(y % 32) && !eligible135(allowed)) return -4;
            crc = crc32(crc, base[plane] + stride[plane]*y, W);
        }
    }
    if (storage && !guards133(storage)) return -2;
    const uint32_t *table = reference135(hevc);
    int found = -3;
    for (int i = 0; i < Frames; ++i) if (crc == table[i]) {
        if (found >= 0) return -3;
        found = i;
    }
    return found;
}

int readback135(BOOL hevc, CVPixelBufferRef pixel, CVPixelBufferRef latest,
                const uint8_t *latestStorage, CVPixelBufferRef previous,
                const uint8_t *previousStorage, CheckAllowed allowed, BOOL *same, unsigned *tags) {
    if (same) *same = NO;
    if (tags) *tags = 0;
    if (!pixel) return -1;
    @try {
        if (NSThread.isMainThread || !eligible135(allowed)) return -4;
        if (CFGetTypeID(pixel) != CVPixelBufferGetTypeID() ||
            CVPixelBufferGetPixelFormatType(pixel) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
            !CVPixelBufferIsPlanar(pixel) || CVPixelBufferGetPlaneCount(pixel) != 2 ||
            CVPixelBufferGetWidth(pixel) != W || CVPixelBufferGetHeight(pixel) != H) return -2;
        BOOL known = pixel == latest || pixel == previous;
        const uint8_t *storage = pixel == latest ? latestStorage : pixel == previous ? previousStorage : NULL;
        if (known && (!storage || (pixel == latest && pixel == previous && storage != previousStorage)))
            return -2;
        if (!eligible135(allowed)) return -4;
        CVPixelBufferLockFlags lock = kCVPixelBufferLock_ReadOnly;
        if (CVPixelBufferLockBaseAddress(pixel, lock)) return -5;
        int result = -4;
        unsigned bits = 0;
        @try {
            if (eligible135(allowed)) {
                result = match135(hevc, pixel, storage, allowed);
                if (result == -3 || result >= 0) {
                    if (tag133(pixel, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2)) bits |= 1;
                    if (tag133(pixel, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2)) bits |= 2;
                    if (tag133(pixel, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2)) bits |= 4;
                }
            }
        } @finally {
            if (CVPixelBufferUnlockBaseAddress(pixel, lock)) result = -5;
        }
        if (result == -4 || !eligible135(allowed)) return -4;
        if (result == -3 || result >= 0) {
            if (same) *same = known;
            if (tags) *tags = bits;
        }
        return result;
    } @catch (NSException *e) {
        (void)e;
        return -2;
    }
}
