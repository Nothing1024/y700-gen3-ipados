// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two immutable app resources. No caller URL, player control or image copies.
#import "PlayerSample128.h"
#import "HDMedia82.h"
#import <AVFoundation/AVAssetTrack.h>
#import <CoreMedia/CoreMedia.h>
#include <CommonCrypto/CommonDigest.h>
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

typedef BOOL (^Gate128)(void);
typedef struct { uint64_t start, last; } Clock128;

static Clock128 begin128(void) {
    uint64_t t = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    return (Clock128){t, t};
}

// The tap deadline is part of eligible. Also cap this call even if a
// caller inadvertently supplies an unbounded gate.
static BOOL allowed128(Clock128 *clock, Gate128 eligible, NSString **stage) {
    BOOL active = eligible && eligible();
    NSProcessInfoThermalState heat = NSProcessInfo.processInfo.thermalState;
    uint64_t t = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    NSString *reason;
    if (!clock->start || t < clock->last || t - clock->start >= 6ull*NSEC_PER_SEC) reason = @"deadline";
    else if (heat != NSProcessInfoThermalStateNominal && heat != NSProcessInfoThermalStateFair) reason = @"thermal";
    else if (!active) reason = @"cancelled";
    else {
        clock->last = t;
        return YES;
    }
    if (stage) *stage = reason;
    return NO;
}

static const HDMedia82Clip *clip128(unsigned slot) {
    static const char *const names[] = {
        "tb321fu-av27-264-9bed7293171efea7.mp4",
        "tb321fu-av27-265-0be1a3eda669e1e8.mp4"
    };
    if (slot > 1) return NULL;
    const HDMedia82Clip *m = &HDMedia82Clips[slot];
    if (strcmp(m->name, names[slot]) || strlen(m->sha256) != 2*CC_SHA256_DIGEST_LENGTH ||
        m->bytes != (slot ? 92580u : 116251u) || m->codec != 264 + slot ||
        m->width != 1920 || m->height != 1080 || m->nv12Bytes != 3110400 ||
        m->timescale != 30000 || m->step != 1000 || m->count != 30 || !m->crc) return NULL;
    return m;
}

static NSURL *file128(const HDMedia82Clip *m, Clock128 *clock, Gate128 gate, NSString **stage) {
    *stage = @"local_file";
    NSURL *url = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@(m->name) isDirectory:NO];
    if (!url.isFileURL || !url.fileSystemRepresentation || !allowed128(clock,gate,stage)) return nil;
    int fd = open(url.fileSystemRepresentation, O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_NOFOLLOW);
    if (fd < 0) return nil;
    uint8_t *bytes = NULL;
    BOOL verified = NO;
    @try {
        struct stat st;
        if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != m->bytes) return nil;
        bytes = malloc(m->bytes + 1u);
        if (!bytes) return nil;
        size_t used = 0;
        for (;;) {
            if (!allowed128(clock,gate,stage)) return nil;
            ssize_t got = read(fd, bytes + used, m->bytes + 1u - used);
            if (got < 0 && errno == EINTR) continue;
            if (got < 0 || (size_t)got > m->bytes - used) return nil;
            if (!got) break;
            used += (size_t)got;
        }
        if (used != m->bytes || !allowed128(clock,gate,stage)) return nil;
        *stage = @"sha256";
        uint8_t digest[CC_SHA256_DIGEST_LENGTH];
        static const char hex[] = "0123456789abcdef";
        if (!CC_SHA256(bytes, m->bytes, digest)) return nil;
        for (unsigned i = 0; i < sizeof digest; ++i)
            if (m->sha256[2*i] != hex[digest[i] >> 4] ||
                m->sha256[2*i+1] != hex[digest[i] & 15]) return nil;
        verified = YES;
    } @finally {
        free(bytes);
        if (close(fd)) verified = NO;
    }
    if (!verified) *stage = @"local_file";
    return verified && allowed128(clock,gate,stage) ? url : nil;
}

static NSArray<AVAssetTrack *> *tracks128(AVURLAsset *asset, AVMediaType type,
                                          Clock128 *clock, Gate128 gate, NSString **stage) {
    *stage = @"load_tracks";
    if (!allowed128(clock,gate,stage)) return nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    if (!done) return nil;
    // Late completion retains only local state, never the gate or worker outputs.
    __block NSArray<AVAssetTrack *> *tracks = nil;
    [asset loadTracksWithMediaType:type completionHandler:^(NSArray<AVAssetTrack *> *a, NSError *error) {
        tracks = error ? nil : a;
        dispatch_semaphore_signal(done);
    }];
    for (;;) {
        if (!allowed128(clock,gate,stage)) return nil;
        uint64_t remaining = 6ull*NSEC_PER_SEC - (clock->last - clock->start);
        int64_t slice = (int64_t)MIN(remaining, 25ull*NSEC_PER_MSEC);
        if (!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, slice))) break;
    }
    return allowed128(clock,gate,stage) ? tracks : nil;
}

static BOOL verify128(AVURLAsset *asset, const HDMedia82Clip *m,
                      Clock128 *clock, Gate128 gate, NSString **stage) {
    *stage = @"reference_policy";
    if (asset.referenceRestrictions != AVAssetReferenceRestrictionForbidAll) return NO;
    NSArray *video = tracks128(asset, AVMediaTypeVideo, clock, gate, stage);
    if (!video) return NO;
    NSArray *audio = tracks128(asset, AVMediaTypeAudio, clock, gate, stage);
    if (!audio) return NO;
    *stage = @"track_count";
    if (video.count != 1 || audio.count || asset.tracks.count != 1 ||
        !allowed128(clock,gate,stage)) return NO;
    *stage = @"format";
    AVAssetTrack *track = video.firstObject;
    NSArray *formats = track.formatDescriptions;
    if (formats.count != 1 || !allowed128(clock,gate,stage)) return NO;
    CMFormatDescriptionRef desc = (__bridge CMFormatDescriptionRef)formats.firstObject;
    FourCharCode subtype = m->codec == 264 ? kCMVideoCodecType_H264 : kCMVideoCodecType_HEVC;
    if (!desc || CFGetTypeID(desc) != CMFormatDescriptionGetTypeID() ||
        CMFormatDescriptionGetMediaType(desc) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(desc) != subtype) return NO;
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(desc);
    return size.width == (int32_t)m->width && size.height == (int32_t)m->height &&
           allowed128(clock,gate,stage);
}

AVURLAsset *playerAsset128(unsigned slot, Gate128 eligible, NSString **stage) {
    *stage = @"invalid_call";
    @try {
        if (NSThread.isMainThread || slot > 1) return nil;
        Clock128 clock = begin128();
        if (!allowed128(&clock,eligible,stage)) return nil;
        *stage = @"manifest";
        const HDMedia82Clip *m = clip128(slot);
        if (!m) return nil;
        NSURL *url = file128(m,&clock,eligible,stage);
        if (!url) return nil;
        *stage = @"asset";
        AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:@{
            AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
            AVURLAssetOverrideMIMETypeKey:@"video/mp4",
            AVURLAssetPreferPreciseDurationAndTimingKey:@YES,
            AVURLAssetAllowsCellularAccessKey:@NO,
            AVURLAssetAllowsExpensiveNetworkAccessKey:@NO,
            AVURLAssetAllowsConstrainedNetworkAccessKey:@NO,
#if TARGET_OS_OSX
            AVURLAssetShouldSupportAliasDataReferencesKey:@NO,
#endif
        }];
        if (!asset) return nil;
        BOOL accepted = NO;
        @try {
            if (!allowed128(&clock,eligible,stage) || !verify128(asset,m,&clock,eligible,stage)) return nil;
            *stage = @"ok";
            accepted = YES;
            return asset;
        } @finally {
            if (!accepted) [asset cancelLoading];
        }
    } @catch (__unused NSException *exception) {
        *stage = @"exception";
        return nil;
    }
}

// Validate both locked ranges before the first byte. The generic planar
// base can point at a descriptor rather than the beginning of the image.
static int rows128(CVPixelBufferRef p, const HDMedia82Clip *m, Clock128 *clock, Gate128 gate) {
    const uint8_t *base[2];
    size_t stride[2];
    uintptr_t begin[2], end[2];
    for (unsigned i = 0; i < 2; ++i) {
        base[i] = CVPixelBufferGetBaseAddressOfPlane(p,i);
        if (!base[i]) return PlayerFrame128Unreadable;
        stride[i] = CVPixelBufferGetBytesPerRowOfPlane(p,i);
        if (CVPixelBufferGetWidthOfPlane(p,i) != (m->width >> i) ||
            CVPixelBufferGetHeightOfPlane(p,i) != (m->height >> i) ||
            stride[i] < m->width || stride[i] > 16384) return PlayerFrame128Format;
        size_t span = stride[i]*((m->height >> i)-1) + m->width;
        begin[i] = (uintptr_t)base[i];
        if (begin[i] > UINTPTR_MAX - span) return PlayerFrame128Format;
        end[i] = begin[i] + span;
    }
    unsigned lo = begin[0] <= begin[1] ? 0 : 1, hi = 1 - lo;
    if (end[lo] > begin[hi] || end[hi] - begin[lo] > CVPixelBufferGetDataSize(p))
        return PlayerFrame128Format;
    uLong crc = 0;
    for (unsigned i = 0; i < 2; ++i) {
        for (unsigned y = 0; y < (m->height >> i); ++y) {
            if (!(y % 32) && !allowed128(clock,gate,NULL)) return PlayerFrame128Cancelled;
            crc = crc32(crc, base[i] + y * stride[i], m->width);
        }
    }
    int found = PlayerFrame128Mismatch;
    for (unsigned i = 0; i < m->count; ++i) {
        if (m->crc[i] != (uint32_t)crc) continue;
        if (found >= 0) return PlayerFrame128Mismatch;
        found = (int)i;
    }
    return found;
}

int playerFrame128(unsigned slot, CVPixelBufferRef pixel, Gate128 eligible) {
    if (!pixel) return PlayerFrame128Missing;
    const HDMedia82Clip *m = clip128(slot);
    if (!m) return PlayerFrame128Format;
    @try {
        Clock128 clock = begin128();
        if (NSThread.isMainThread || !allowed128(&clock,eligible,NULL)) return PlayerFrame128Cancelled;
        if (CFGetTypeID(pixel) != CVPixelBufferGetTypeID() ||
            CVPixelBufferGetPixelFormatType(pixel) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
            CVPixelBufferGetWidth(pixel) != m->width || CVPixelBufferGetHeight(pixel) != m->height ||
            !CVPixelBufferIsPlanar(pixel) || CVPixelBufferGetPlaneCount(pixel) != 2)
            return PlayerFrame128Format;
        if (!allowed128(&clock,eligible,NULL)) return PlayerFrame128Cancelled;
        const CVPixelBufferLockFlags flags = kCVPixelBufferLock_ReadOnly;
        if (CVPixelBufferLockBaseAddress(pixel,flags)) return PlayerFrame128Unreadable;
        int result;
        CVReturn unlock;
        @try {
            result = rows128(pixel,m,&clock,eligible);
        } @finally {
            unlock = CVPixelBufferUnlockBaseAddress(pixel,flags);
        }
        if (unlock) return PlayerFrame128Unreadable;
        return allowed128(&clock,eligible,NULL) ? result : PlayerFrame128Cancelled;
    } @catch (__unused NSException *exception) {
        return PlayerFrame128Unreadable;
    }
}
