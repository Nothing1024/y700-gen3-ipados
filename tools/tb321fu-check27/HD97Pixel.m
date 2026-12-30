// SPDX-License-Identifier: BSD-2-Clause-Patent
// First verified HEVC image, shared by VT delivery and display readback.
#import "HD97.h"
#import "HDMedia82.h"
#include <zlib.h>
#if defined(TB_AV_PLAIN377)
#import "../tb321fu-av27/AvPlain377.h"
#endif

enum { Width97 = HD97Width, Height97 = HD97Height, Active97 = Width97 * Height97 * 3 / 2 };

static NSString *stop97(uint64_t deadline, HD97Gate gate, uint64_t *last) {
    uint64_t now = HD97NowNS();
    if (!now || now < *last || now >= deadline || deadline - now > 6000000000ULL) return @"deadline";
    NSProcessInfoThermalState thermal = NSProcessInfo.processInfo.thermalState;
    if (thermal != NSProcessInfoThermalStateNominal && thermal != NSProcessInfoThermalStateFair)
        return @"thermal";
    BOOL allowed = gate && gate();
    *last = HD97NowNS();
    if (*last < now || *last >= deadline) return @"deadline";
    return allowed ? nil : @"cancelled";
}

static NSString *tag97(CVPixelBufferRef image, CFStringRef key, CFStringRef reference) {
    CFTypeRef value = CVBufferCopyAttachment(image, key, NULL);
    if (!value) return @"missing";
    BOOL match = CFGetTypeID(value) == CFStringGetTypeID() && CFEqual(value, reference);
    CFRelease(value);
    return match ? @"709" : @"other";
}

static NSString *rows97(CVPixelBufferRef image, uint64_t deadline, HD97Gate gate,
#if defined(TB_AV_PLAIN377)
                        uint64_t *last, uint32_t *digest, BOOL *same377) {
    unsigned difference = 0;
#else
                        uint64_t *last, uint32_t *digest) {
#endif
    const uint8_t *base[2];
    size_t stride[2];
    uintptr_t begin[2], end[2];
    NSString *stop = stop97(deadline, gate, last);
    if (stop) return stop;
    // A planar buffer's generic base can be a descriptor. Inspect the two
    // locked pixel ranges directly before reading any active byte.
    for (unsigned p = 0; p < 2; ++p) {
        base[p] = CVPixelBufferGetBaseAddressOfPlane(image, p);
        if (!base[p] || CVPixelBufferGetWidthOfPlane(image, p) != (Width97 >> p) ||
            CVPixelBufferGetHeightOfPlane(image, p) != (Height97 >> p)) return @"planes";
        stride[p] = CVPixelBufferGetBytesPerRowOfPlane(image, p);
        if (stride[p] < Width97 || stride[p] > 16384) return @"stride";
        size_t span = stride[p] * ((Height97 >> p) - 1) + Width97;
        begin[p] = (uintptr_t)base[p];
        if (begin[p] > UINTPTR_MAX - span) return @"length";
        end[p] = begin[p] + span;
    }
    unsigned lo = begin[0] <= begin[1] ? 0 : 1, hi = 1 - lo;
    if (end[lo] > begin[hi] || end[hi] - begin[lo] > CVPixelBufferGetDataSize(image))
        return @"length";
    uLong crc = crc32(0L, Z_NULL, 0);
    for (unsigned p = 0; p < 2; ++p) {
        for (unsigned y = 0; y < (Height97 >> p); ++y) {
            if (!(y % 32) && (stop = stop97(deadline, gate, last))) return stop;
            crc = crc32(crc, base[p] + y * stride[p], Width97);
#if defined(TB_AV_PLAIN377)
            if (same377) {
                // All active bytes, including the chroma plane. Never compare padding.
                const uint8_t *row = base[p] + y * stride[p];
                unsigned left = p ? 128 : y < Height97/2 ? 48 : 192;
                unsigned right = p ? 128 : y < Height97/2 ? 192 : 48;
                for (unsigned x=0; x<Width97/2; ++x) {
                    difference |= row[x] ^ left;
                    difference |= row[x+Width97/2] ^ right;
                }
            }
#endif
        }
    }
#if defined(TB_AV_PLAIN377)
    if (same377) *same377 = difference == 0;
#endif
    *digest = (uint32_t)crc;
    return nil;
}

static NSString *inspect97(CVPixelBufferRef image, uint64_t deadline, HD97Gate gate,
#if defined(TB_AV_PLAIN377)
                           NSMutableDictionary *facts, BOOL plain) {
    BOOL same377 = NO;
#else
                           NSMutableDictionary *facts) {
#endif
    if (NSThread.isMainThread) return @"worker";
    uint64_t last = 0;
    NSString *stop = stop97(deadline, gate, &last);
    if (stop) return stop;
    if (!image) return @"missing";
    if (CFGetTypeID(image) != CVPixelBufferGetTypeID()) return @"type";
    OSType format = CVPixelBufferGetPixelFormatType(image);
    facts[@"format"] = @(format);
    facts[@"matrix"] = tag97(image, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2);
    facts[@"primaries"] = tag97(image, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2);
    facts[@"transfer"] = tag97(image, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2);
    if (format != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) return @"format";
    if (CVPixelBufferGetWidth(image) != Width97 || CVPixelBufferGetHeight(image) != Height97)
        return @"dimensions";
    if (!CVPixelBufferIsPlanar(image) || CVPixelBufferGetPlaneCount(image) != 2) return @"planes";
    stop = stop97(deadline, gate, &last);
    if (stop) return stop;
    const CVPixelBufferLockFlags flags = kCVPixelBufferLock_ReadOnly;
    if (CVPixelBufferLockBaseAddress(image, flags)) return @"lock";
    uint32_t crc = 0;
    CVReturn unlock;
    @try {
#if defined(TB_AV_PLAIN377)
        stop = rows97(image,deadline,gate,&last,&crc,plain ? &same377 : NULL);
#else
        stop = rows97(image, deadline, gate, &last, &crc);
#endif
    } @finally {
        unlock = CVPixelBufferUnlockBaseAddress(image, flags);
    }
    if (unlock) return @"unlock";
    if (stop) return stop;
    stop = stop97(deadline, gate, &last);
    if (stop) return stop;
    facts[@"checked"] = @(Active97);
    facts[@"crc"] = @(crc);
#if defined(TB_AV_PLAIN377)
    if (plain) {
        facts[@"byte_match"] = same377 ? @YES : @NO;
        return same377 && crc == 0x7231fb6du ? @"ok" : @"pixels";
    }
#endif
#if defined(TB_AV_MAIN720145) || defined(CHECK27_DELIVERY_MAIN720147) || defined(TB_AV_READER329)
    return crc == 0x877301adu ? @"ok" : @"pixels";
#else
    return crc == HDMedia82CRC1[0] ? @"ok" : @"pixels";
#endif
}

#if defined(TB_AV_PLAIN377)
static BOOL check377(CVPixelBufferRef image, uint64_t deadlineNS, HD97Gate gate, NSDictionary **facts, BOOL plain) {
#else
BOOL HD97Check420(CVPixelBufferRef image, uint64_t deadlineNS, HD97Gate gate, NSDictionary **facts) {
#endif
    if (!facts) return NO;
    NSMutableDictionary *summary = [NSMutableDictionary dictionary];
    NSString *status;
    @try {
#if defined(TB_AV_PLAIN377)
        status = inspect97(image,deadlineNS,gate,summary,plain);
#else
        status = inspect97(image, deadlineNS, gate, summary);
#endif
    } @catch (NSException *exception) {
        status = @"exception";
    }
    BOOL matched = [status isEqualToString:@"ok"];
    summary[@"status"] = status;
    summary[@"matched"] = @(matched);
    *facts = [summary copy];
    return matched;
}

#if defined(TB_AV_PLAIN377)
BOOL HD97Check420(CVPixelBufferRef image, uint64_t deadlineNS, HD97Gate gate, NSDictionary **facts) {
    return check377(image,deadlineNS,gate,facts,NO);
}

BOOL HD97CheckPlain377(CVPixelBufferRef image, uint64_t deadlineNS, HD97Gate gate, NSDictionary **facts) {
    return check377(image,deadlineNS,gate,facts,YES);
}
#endif
