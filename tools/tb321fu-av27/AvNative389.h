// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the second track in the opt-in v26 diagnostic uses outputSettings:nil.
// Inspect the returned object in place. The independent transfer below reads
// the verified MOV payload, never the output of either Reader.
#pragma once
#if TB_AV_NATIVE389 != 1 || TB_AV_PLAIN377 != 1 || TB_AV_READER329 != 1
#error "The native-format check requires the paired Reader"
#endif
#import <VideoToolbox/VTPixelTransferSession.h>
#include <zlib.h>

static const char marker389[] __attribute__((used)) = "TB321FU_AV_NATIVE_389";
enum { Offset389 = 36, Row389 = HD97Width*2, Bytes389 = HD97Height*Row389 };
_Static_assert(Row389 == 2560 && Bytes389 == 1843200, "fixed 720p packed 2vuy");

static const uint8_t *payload389(struct Read97 *r) {
    if (!r->plain377 || !r->fileBytes || r->fileBytes != r->movie389.length ||
        r->fileBytes < Offset389 + Bytes389) return NULL;
    return (const uint8_t *)r->movie389.bytes + Offset389;
}

static BOOL packed389(CVPixelBufferRef p) {
    return p && CFGetTypeID(p) == CVPixelBufferGetTypeID() &&
           CVPixelBufferGetPixelFormatType(p) == kCVPixelFormatType_422YpCbCr8 &&
           CVPixelBufferGetWidth(p) == HD97Width && CVPixelBufferGetHeight(p) == HD97Height &&
           !CVPixelBufferIsPlanar(p) && CVPixelBufferGetPlaneCount(p) == 0;
}

// Called only while locked. The span includes inter-row padding, not padding
// after the last active row. Never touch padding or retain the base address.
static uint8_t *packedBase389(CVPixelBufferRef p, size_t *stride) {
    if (!packed389(p)) return NULL;
    uint8_t *base = CVPixelBufferGetBaseAddress(p);
    size_t step = CVPixelBufferGetBytesPerRow(p);
    if (!base || step < Row389 || step > 16384) return NULL;
    size_t span = step * (HD97Height-1) + Row389;
    if (span > CVPixelBufferGetDataSize(p) || (uintptr_t)base > UINTPTR_MAX-span) return NULL;
    *stride = step;
    return base;
}

// Do not make a contiguous-block assumption. An image is accessed only under
// a read-only lock. The caller rejects samples containing both representations.
static BOOL compare389(struct Read97 *r, HD97Gate gate, CVPixelBufferRef image,
                       CMBlockBufferRef block, uint32_t *digest, BOOL *equal) {
    const uint8_t *expected = payload389(r);
    if (!expected || (!!image == !!block) || !proceed(r,gate)) return NO;
    if (block && (CFGetTypeID(block) != CMBlockBufferGetTypeID() ||
                  CMBlockBufferGetDataLength(block) != Bytes389)) return NO;
    if (image && (!packed389(image) || CVPixelBufferLockBaseAddress(image,kCVPixelBufferLock_ReadOnly)))
        return NO;
    BOOL same = YES;
    uLong crc = crc32(0L,Z_NULL,0);
    CVReturn unlock = kCVReturnSuccess;
    @try {
        size_t step = 0;
        const uint8_t *base = image ? packedBase389(image,&step) : NULL;
        if (image && !base) return NO;
        uint8_t row[Row389];
        for (unsigned y=0; y<HD97Height; ++y) {
            if (!(y%32) && !proceed(r,gate)) return NO;
            size_t offset = y*(size_t)Row389;
            if (block && CMBlockBufferCopyDataBytes(block,offset,Row389,row)) return NO;
            const uint8_t *pixels = image ? base + y*step : row;
            if (memcmp(pixels,expected+offset,Row389)) same = NO;
            crc = crc32(crc,pixels,Row389);
        }
    } @finally {
        if (image) unlock = CVPixelBufferUnlockBaseAddress(image,kCVPixelBufferLock_ReadOnly);
    }
    if (unlock || !proceed(r,gate)) return NO;
    *digest = (uint32_t)crc;
    *equal = same && *digest == 0xb2dddb95u;
    return YES;
}

static void inspect389(struct Read97 *r, CMSampleBufferRef sample, HD97Gate gate) {
    CVImageBufferRef img = CMSampleBufferGetImageBuffer(sample);
    CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
    CMFormatDescriptionRef desc = CMSampleBufferGetFormatDescription(sample);
    BOOL one = CMSampleBufferGetNumSamples(sample) == 1;
    BOOL ready = CMSampleBufferDataIsReady(sample) != 0;
    BOOL pixel = img && CFGetTypeID(img) == CVPixelBufferGetTypeID();
    BOOL video = desc && CMFormatDescriptionGetMediaType(desc) == kCMMediaType_Video;
    OSType subtype = video ? CMFormatDescriptionGetMediaSubType(desc) : 0;
    BOOL format = NO;
    if (subtype == kCMVideoCodecType_422YpCbCr8) {
        CMVideoDimensions d = CMVideoFormatDescriptionGetDimensions(desc);
        format = d.width == HD97Width && d.height == HD97Height &&
                 (!img || (pixel && CMVideoFormatDescriptionMatchesImageBuffer(desc,img)));
    }
    BOOL times = one && exact(CMSampleBufferGetPresentationTimeStamp(sample),0) &&
                 exact(CMSampleBufferGetOutputPresentationTimeStamp(sample),0) &&
                 exact(CMSampleBufferGetDecodeTimeStamp(sample),0) &&
                 exact(CMSampleBufferGetDuration(sample),1) &&
                 exact(CMSampleBufferGetOutputDuration(sample),1);
    uint32_t crc = 0;
    BOOL match = NO;
    BOOL checked = one && ready && format && (!!img != !!block) &&
                   (!block || (CMSampleBufferGetTotalSampleSize(sample) == Bytes389 &&
                               CMSampleBufferGetSampleSize(sample,0) == Bytes389)) &&
                   compare389(r,gate,img,block,&crc,&match);
    if (halted329(r)) return;
    r->sample389 = @{@"kind":img ? (block ? @"both" : @"image") : (block ? @"block" : @"neither"),
                     @"one":@(one), @"ready":@(ready), @"format":subtype ? @(subtype) : NSNull.null,
                     @"description":@(format), @"has_surface":pixel ? @((BOOL)(CVPixelBufferGetIOSurface(img)!=NULL)) : NSNull.null,
                     @"timing":@(times), @"checked":@(checked ? Bytes389 : 0),
                     @"crc":checked ? @(crc) : NSNull.null, @"matched":@(match)};
}

static const char *nativeEOF389(const struct Read97 *r) {
    if (!r->outputs389) return "count";
    if (![r->sample389[@"matched"] boolValue]) return "payload";
    return [r->sample389[@"timing"] boolValue] ? "ok" : "timing";
}

// Construct a separate source from the single payload in our pinned, verified
// file. No Reader output is substituted, repaired or fed back into the Reader.
static NSDictionary *transfer389(struct Read97 *r, HD97Gate gate) {
    const uint8_t *payload = payload389(r);
    if (!payload) { r->status = "exception"; return nil; }
    CVPixelBufferRef source = NULL, destination = NULL;
    VTPixelTransferSessionRef session = NULL;
    id srcSurface = NSNull.null, dstSurface = NSNull.null;
    NSDictionary *pixels = nil;
    OSStatus error = 0;
    NSString *stage = @"source";
    @try {
        do {
            if (!proceed(r,gate)) return nil;
            error = CVPixelBufferCreate(NULL,HD97Width,HD97Height,kCVPixelFormatType_422YpCbCr8,NULL,&source);
            if (error || !source) break;
            srcSurface = @((BOOL)(CVPixelBufferGetIOSurface(source) != NULL));
            stage = @"fill";
            if (!proceed(r,gate)) return nil;
            if (!packed389(source)) break;
            error = CVPixelBufferLockBaseAddress(source,0);
            if (error) break;
            BOOL filled = NO;
            @try {
                size_t step = 0;
                uint8_t *base = packedBase389(source,&step);
                if (base) {
                    for (unsigned y=0; y<HD97Height; ++y) {
                        if (!(y%32) && !proceed(r,gate)) return nil;
                        memcpy(base+y*step,payload+y*(size_t)Row389,Row389);
                    }
                    filled = YES;
                }
            } @finally { error = CVPixelBufferUnlockBaseAddress(source,0); }
            if (error || !filled) break;
            stage = @"destination";
            if (!proceed(r,gate)) return nil;
            error = CVPixelBufferCreate(NULL,HD97Width,HD97Height,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                        NULL,&destination);
            if (error || !destination) break;
            dstSurface = @((BOOL)(CVPixelBufferGetIOSurface(destination) != NULL));
            stage = @"session";
            if (!proceed(r,gate)) return nil;
            error = VTPixelTransferSessionCreate(NULL,&session);
            if (error || !session) break;
            stage = @"transfer";
            if (!proceed(r,gate)) return nil;
            error = VTPixelTransferSessionTransferImage(session,source,destination);
            if (error) break;
            if (!proceed(r,gate)) return nil;
            stage = @"pixels";
            BOOL good = HD97CheckPlain377(destination,r->deadline,gate,&pixels);
            NSString *s = pixels[@"status"];
            if ([s isEqual:@"deadline"] || [s isEqual:@"thermal"] || [s isEqual:@"cancelled"]) {
                r->status = [s isEqual:@"deadline"] ? "deadline" : [s isEqual:@"thermal"] ? "thermal" : "cancelled";
                return nil;
            }
            if (!s || [s isEqual:@"exception"] || [s isEqual:@"worker"] || [s isEqual:@"missing"] ||
                good != [pixels[@"matched"] boolValue] || good != [s isEqual:@"ok"]) {
                r->status = "exception";
                return nil;
            }
            if (good) stage = @"ok";
        } while (0);
    } @finally {
        if (session) { VTPixelTransferSessionInvalidate(session); CFRelease(session); }
        if (destination) CFRelease(destination);
        if (source) CFRelease(source);
    }
    if (!proceed(r,gate)) return nil;
    return @{@"status":stage, @"error":@(error), @"src_surface":srcSurface, @"dst_surface":dstSurface,
             @"checked":pixels[@"checked"] ?: @0, @"crc":pixels[@"crc"] ?: NSNull.null,
             @"matched":@([stage isEqual:@"ok"])};
}

static NSDictionary *nativeReport389(struct Read97 *r, HD97Gate gate) {
    if (halted329(r) || !strcmp(r->status,"invalid_call")) return @{@"status":@(r->status)};
    NSDictionary *transfer = r->fileBytes ? transfer389(r,gate) : nil;
    if (halted329(r) || !proceed(r,gate)) return @{@"status":@(r->status)};
    if ((r->fileBytes && !transfer) || (r->outputs389 && !r->sample389)) return @{@"status":@"exception"};
    return @{@"status":@(r->status), @"error":@(r->error), @"file_bytes":@(r->fileBytes),
#if defined(TB_AV_ERROR399)
             @"errors":r->errors399 ?: @[],
#endif
             @"tracks":@(r->tracks), @"markers":@(r->markers), @"ready_markers":@(r->readyMarkers),
             @"pts0_markers":@(r->pts0Markers), @"outputs":@(r->outputs389), @"sample":r->sample389 ?: NSNull.null,
             @"transfer":transfer ?: NSNull.null, @"terminal":r->terminal < 0 ? NSNull.null : @(r->terminal)};
}
