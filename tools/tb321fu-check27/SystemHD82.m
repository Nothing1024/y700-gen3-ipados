// SPDX-License-Identifier: BSD-2-Clause-Patent
// Local file, track and sample checks adapted from tools/tb321fu-av27/TbAv27.m.
// No player, display, audio output, external loader or caller-controlled paths.
#import "SystemHD82.h"
#import "HDMedia82.h"
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetTrack.h>
#import <AVFoundation/AVAssetReader.h>
#import <AVFoundation/AVAssetReaderOutput.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#include <CommonCrypto/CommonDigest.h>
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#if TB_AV_DELIVERY92 && (TB_AV_DELIVERY92 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1)
#error "Delivery observations require the fixed HD HEVC reader"
#endif

enum { MaxFrames = 30, MaxFile = 128 * 1024, LumaBytes = 160 * 90 };
// First-frame luma at cell centres, checked against the four fixed reference decodes.
static const char *const lumaSHA[] = {
    "128d983131d3c6941cf218a38141d1c323388a09918a56b21570758f74214524",
    "6874524c47e37e02f19a99b13b9a9857ed1f9f78605a6a178cada2c001f3b4d9",
    "b987ee31faed128cfceeecc3e7148458b53a4433c1d5c71cc24bf56d309a85af",
    "d6d68b7406f8b483973a275b0d9f504a8f4c879b6185252dba6c85f0fd55ec51",
};
_Static_assert(HDMedia82ClipCount == sizeof lumaSHA / sizeof lumaSHA[0], "thumbnail references");
static const char *const fixed[] = {
    "tb321fu-av27-264-9bed7293171efea7.mp4", "tb321fu-av27-265-0be1a3eda669e1e8.mp4",
    "tb321fu-av27-264-4eb4be20ff5fb72c.mp4", "tb321fu-av27-265-49c2ef541cae1949.mp4"
};
_Static_assert(HDMedia82ClipCount == sizeof fixed / sizeof fixed[0], "fixed local clips");

struct Result {
    const char *stage;
    NSInteger error;
    uint32_t verified, frames, markers, checked, all, frame[MaxFrames];
#if TB_AV_HD89 && TB_AV_HEVC90
    uint8_t markerInfo[MaxFrames + 8][3];
#endif
#if TB_AV_DELIVERY92
    uint32_t delivery[3][21];
    bool deliveryValid[3];
#endif
    uint32_t durationMatch, durationInvalid, ptsMatch, ptsAbsent, dtsMatch, dtsAbsent, crcMatch;
    CMTime lastDuration;
    bool tracksOK, completed;
    uint8_t *luma;  // Owned by the current worker, never retained by a callback.
    uint64_t begin, deadline, setup, start, firstImage, copy, verify, toEOF;
};

static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

static BOOL proceed(struct Result *r, BOOL (^eligible)(void)) {
    BOOL allowed = eligible && eligible();
    uint64_t t = now();
    if (t < r->begin || t >= r->deadline || r->deadline - r->begin > 6ull * NSEC_PER_SEC)
        r->stage = "deadline";
    else if (NSProcessInfo.processInfo.thermalState >= NSProcessInfoThermalStateSerious)
        r->stage = "thermal";
    else if (!allowed) r->stage = "cancelled";
    else return YES;
    return NO;
}

#if TB_AV_DELIVERY92 && TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include "../tb321fu-av27/AvDelivery92.h"
#endif

static bool matches(const void *data, CC_LONG length, const char *expected) {
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    if (!data || !CC_SHA256(data, length, digest)) return false;
    const char *hex = "0123456789abcdef";
    for (unsigned j = 0; j < sizeof digest; j++)
        if (expected[2*j] != hex[digest[j] >> 4] || expected[2*j+1] != hex[digest[j] & 15])
            return false;
    return true;
}

static NSURL *checkedFile(unsigned slot, const HDMedia82Clip *m, struct Result *r) {
    r->stage = "manifest";
    if (strcmp(m->name, fixed[slot]) || strlen(m->sha256) != CC_SHA256_DIGEST_LENGTH * 2 ||
        !m->bytes || m->bytes > MaxFile || m->codec != 264 + (slot & 1) ||
        m->width != (slot < 2 ? 1920 : 3840) || m->height != (slot < 2 ? 1080 : 2160) ||
        m->nv12Bytes != m->width * m->height * 3 / 2 ||
        m->count != (slot < 2 ? MaxFrames : 4) || m->timescale != 30000 || m->step != 1000)
        return nil;
#if TARGET_OS_OSX
    NSURL *root = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#elif TARGET_OS_IOS && TB_AV_HD89
    NSURL *root = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#else
    NSURL *root = NSBundle.mainBundle.resourceURL;
#endif
    NSURL *url = [root URLByAppendingPathComponent:@(fixed[slot]) isDirectory:NO];
    r->stage = "local_file";
    if (!url.isFileURL || !url.fileSystemRepresentation) return nil;
    int fd = open(url.fileSystemRepresentation, O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if (fd < 0) { r->error = errno; return nil; }
    struct stat st;
    uint8_t *data = NULL;
    size_t n = 0;
    if (fstat(fd, &st)) r->error = errno;
    else if (S_ISREG(st.st_mode) && st.st_size == m->bytes) {
        data = malloc(m->bytes + 1);
        if (!data) r->error = ENOMEM;
    }
    bool eof = false;
    while (data && n <= m->bytes) {
        ssize_t got = read(fd, data + n, m->bytes + 1 - n);
        if (got < 0 && errno == EINTR && now() < r->deadline) continue;
        if (got < 0) { r->error = errno; break; }
        if (got == 0) { eof = true; break; }
        n += (size_t)got;
    }
    close(fd);
    bool valid = eof && n == m->bytes;
    if (valid) {
        r->stage = "sha256";
        valid = matches(data, (CC_LONG)n, m->sha256);
    }
    free(data);
    if (!valid) return nil;
    r->verified = m->bytes;
    return url;
}

// On timeout, the completion block retains only its own local state.
static NSArray<AVAssetTrack *> *load(AVURLAsset *asset, AVMediaType type,
                                    struct Result *r, BOOL (^eligible)(void)) {
    if (!proceed(r, eligible)) return nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSArray<AVAssetTrack *> *tracks;
    __block NSInteger error;
    [asset loadTracksWithMediaType:type completionHandler:^(NSArray<AVAssetTrack *> *a, NSError *e) {
        tracks = e ? nil : a;
        error = e.code;
        dispatch_semaphore_signal(done);
    }];
    // The absolute deadline belongs to the tap. A late completion may
    // signal its retained semaphore, but cannot access this result or pixels.
    for (;;) {
        if (!proceed(r, eligible)) return nil;
        uint64_t t = now();
        if (t >= r->deadline || t < r->begin) { r->stage = "deadline"; return nil; }
        uint64_t slice = MIN(r->deadline - t, 50ull * NSEC_PER_MSEC);
        if (!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)slice))) break;
    }
    if (!proceed(r, eligible)) return nil;
    if (!tracks) { r->stage = "load_tracks"; r->error = error; }
    return tracks;
}

static AVAssetTrack *onlyVideo(AVURLAsset *asset, const HDMedia82Clip *m, struct Result *r,
                               BOOL (^eligible)(void)) {
    NSArray<AVAssetTrack *> *video = load(asset, AVMediaTypeVideo, r, eligible);
    if (!video || !proceed(r, eligible)) return nil;
    NSArray<AVAssetTrack *> *audio = load(asset, AVMediaTypeAudio, r, eligible);
    if (!audio || !proceed(r, eligible)) return nil;
    r->stage = "track_count";
    if (video.count != 1 || audio.count || asset.tracks.count != 1) return nil;
    AVAssetTrack *v = video.firstObject;
    r->stage = "format";
    NSArray *formats = v.formatDescriptions;
    if (formats.count != 1) return nil;
    CMFormatDescriptionRef desc = (__bridge CMFormatDescriptionRef)formats.firstObject;
    FourCharCode subtype = m->codec == 264 ? kCMVideoCodecType_H264 : kCMVideoCodecType_HEVC;
    if (CMFormatDescriptionGetMediaType(desc) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(desc) != subtype) return nil;
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(desc);
    if (size.width != (int32_t)m->width || size.height != (int32_t)m->height) return nil;
    r->tracksOK = true;
    return v;
}

static bool exact(CMTime t, const HDMedia82Clip *m, unsigned step) {
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch &&
           !CMTIME_HAS_BEEN_ROUNDED(t) &&
           !CMTimeCompare(t, CMTimeMake((int64_t)step * m->step, (int32_t)m->timescale));
}

// The fixed inputs have exactly 12x12 or 24x24 luma pixels per output cell.
// Video-range Y' maps 16..235 to 0..255, rounded to nearest and clipped.
static void firstLuma(uint8_t *dst, const uint8_t *base, size_t stride, unsigned width) {
    const unsigned step = width / 160;
    for (unsigned y = 0; y < 90; ++y) {
        const uint8_t *row = base + (step * y + step / 2) * stride;
        for (unsigned x = 0; x < 160; ++x) {
            unsigned v = row[step * x + step / 2];
            dst[160*y+x] = v <= 16 ? 0 : v >= 235 ? 255 : ((v-16)*255+109)/219;
        }
    }
}

// Read the first luma thumbnail under the same lock as the active-row CRCs.
static bool checksum(CVPixelBufferRef p, const HDMedia82Clip *m, struct Result *r) {
    if (!p || CVPixelBufferGetPixelFormatType(p) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetWidth(p) != m->width || CVPixelBufferGetHeight(p) != m->height ||
        CVPixelBufferGetPlaneCount(p) != 2) return false;
    r->error = CVPixelBufferLockBaseAddress(p, kCVPixelBufferLock_ReadOnly);
    if (r->error) return false;
    uint32_t crc = 0, all = r->all;
    bool valid = true;
    for (unsigned i = 0; i < 2; ++i) {
        const uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(p, i);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(p, i);
        if (!base || stride < m->width || stride > 16384 ||
            CVPixelBufferGetWidthOfPlane(p, i) != (m->width >> i) ||
            CVPixelBufferGetHeightOfPlane(p, i) != (m->height >> i)) {
            valid = false;
            break;
        }
        if (!i && !r->frames) firstLuma(r->luma, base, stride, m->width);
        for (unsigned y = 0; y < (m->height >> i); ++y) {
            crc = (uint32_t)crc32(crc, base + stride * y, m->width);
            all = (uint32_t)crc32(all, base + stride * y, m->width);
        }
    }
    r->error = CVPixelBufferUnlockBaseAddress(p, kCVPixelBufferLock_ReadOnly);
    if (r->error || !valid) return false;
    r->checked += m->nv12Bytes;
    r->all = all;
    r->frame[r->frames] = crc;
    if (crc == m->crc[r->frames]) ++r->crcMatch;
    return true;
}

#if TB_AV_HD89 && TB_AV_HEVC90
// Inspect only already validated, payload-free boundaries. Keep arrival order
// and record presence only for the drop reason, never the attachment value.
static void recordMarker(CMSampleBufferRef sample, const HDMedia82Clip *m, uint8_t info[3]) {
    CMTime pts = CMSampleBufferGetPresentationTimeStamp(sample);
    CMTime duration = CMSampleBufferGetDuration(sample);
    unsigned p = CMTIME_IS_INVALID(pts) ? 31 : 32;
    if (CMTIME_IS_NUMERIC(pts)) {
        for (unsigned i = 0; i <= 30; ++i)
            if (exact(pts, m, i)) { p = i; break; }
    }
    unsigned flags = 0;
    if (CMGetAttachment(sample, kCMSampleBufferAttachmentKey_EmptyMedia, NULL) == kCFBooleanTrue) flags |= 1;
    if (CMGetAttachment(sample, kCMSampleBufferAttachmentKey_PermanentEmptyMedia, NULL) == kCFBooleanTrue) flags |= 2;
    if (CMGetAttachment(sample, kCMSampleBufferAttachmentKey_EndsPreviousSampleDuration, NULL) == kCFBooleanTrue) flags |= 4;
    if (CMGetAttachment(sample, kCMSampleBufferAttachmentKey_DroppedFrameReason, NULL)) flags |= 8;
    if (CMSampleBufferDataIsReady(sample)) flags |= 16;
    info[0] = (uint8_t)p;
    info[1] = CMTIME_IS_INVALID(duration) ? 0 : exact(duration, m, 1) ? 1 : exact(duration, m, 0) ? 2 : 3;
    info[2] = (uint8_t)flags;
}
#endif
static bool inspect(CMSampleBufferRef sample, const HDMedia82Clip *m, struct Result *r) {
    r->stage = "sample";
    if (!CMSampleBufferIsValid(sample)) return false;
    CMItemCount n = CMSampleBufferGetNumSamples(sample);
    if (n == 0) {
        r->stage = "marker";
        if (r->markers >= m->count + 8 || CMSampleBufferGetDataBuffer(sample) ||
            CMSampleBufferGetImageBuffer(sample) || CMSampleBufferGetTotalSampleSize(sample)) return false;
#if TB_AV_HD89 && TB_AV_HEVC90
        recordMarker(sample, m, r->markerInfo[r->markers]);
#endif
        ++r->markers;
        return true;
    }
    if (n != 1 || !CMSampleBufferDataIsReady(sample) || r->frames >= m->count) return false;
    CMTime pts = CMSampleBufferGetPresentationTimeStamp(sample);
    CMTime dts = CMSampleBufferGetDecodeTimeStamp(sample);
    CMTime duration = CMSampleBufferGetDuration(sample);
    r->stage = "nv12";
    if (!checksum(CMSampleBufferGetImageBuffer(sample), m, r)) return false;
    r->lastDuration = duration;
    if (CMTIME_IS_INVALID(duration)) ++r->durationInvalid;
    else r->durationMatch += exact(duration, m, 1);
    if (CMTIME_IS_INVALID(pts)) ++r->ptsAbsent;
    else r->ptsMatch += exact(pts, m, r->frames);
    if (CMTIME_IS_INVALID(dts)) ++r->dtsAbsent;
    else r->dtsMatch += exact(dts, m, r->frames);
    ++r->frames;
    return true;
}

static void readFrames(AVAssetReader *reader, AVAssetReaderTrackOutput *out,
                       const HDMedia82Clip *m, struct Result *r, BOOL (^eligible)(void)) {
    uint64_t begin = now();
    BOOL started = [reader startReading];
    r->start = now() - begin;
    if (!proceed(r, eligible)) return;
    if (!started) { r->stage = "start"; r->error = reader.error.code; return; }
    // Up to count images and count + 8 markers. Leave one final call for EOF.
    for (unsigned i = 0; i <= 2 * m->count + 8; ++i) @autoreleasepool {
        if (!proceed(r, eligible)) return;
        uint64_t t = now();
        CMSampleBufferRef sample = [out copyNextSampleBuffer];
        uint64_t got = now();
        r->copy += got - t;
        if (!sample) {
            r->toEOF = got - begin;
            if (!proceed(r, eligible)) return;
            r->completed = reader.status == AVAssetReaderStatusCompleted;
            if (!r->completed) { r->stage = "read"; r->error = reader.error.code; }
            else if (r->frames != m->count) r->stage = "count";
            else if (r->ptsMatch != m->count) r->stage = "pts";
            else if (r->dtsMatch + r->dtsAbsent != m->count) r->stage = "dts";
            else if (r->durationMatch + r->durationInvalid != m->count) r->stage = "duration";
            else if (r->crcMatch != m->count || r->all != m->all) r->stage = "crc";
            else if (r->durationInvalid || r->dtsAbsent) r->stage = "decoded_pts";
            else r->stage = "ok";
#if TB_AV_DELIVERY92 && TARGET_OS_IOS && !TARGET_OS_SIMULATOR
            // Reader status is final for this attempt. Cleanup still runs in @finally.
            (void)observeDelivery92(r, 2, eligible);
#endif
            return;
        }
        unsigned previous = r->frames;
        bool valid = false;
        @try {
            if (proceed(r, eligible)) {
                uint64_t checkStart = now();
                valid = inspect(sample, m, r);
                r->verify += now() - checkStart;
            }
        } @finally {
            CFRelease(sample);
        }
        if (!valid) return;
        if (previous == 0 && r->frames == 1) r->firstImage = got - begin;
#if TB_AV_DELIVERY92 && TARGET_OS_IOS && !TARGET_OS_SIMULATOR
        // Each valid sample increments exactly one counter, even on a missed observation.
        if (r->frames + r->markers == 1 && !observeDelivery92(r, 1, eligible)) return;
#endif
    }
    r->stage = "call_limit";
}

static void run(unsigned slot, const HDMedia82Clip *m, struct Result *r, BOOL (^eligible)(void)) {
    uint64_t begin = r->begin;
#if TB_AV_DELIVERY92 && TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    if (!observeDelivery92(r, 0, eligible)) return;
#else
    if (!proceed(r, eligible)) return;
#endif
    NSURL *url = checkedFile(slot, m, r);
    if (!url || !proceed(r, eligible)) return;
    NSDictionary *options = @{
        AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
        AVURLAssetOverrideMIMETypeKey:@"video/mp4",
        AVURLAssetPreferPreciseDurationAndTimingKey:@YES,
        AVURLAssetAllowsCellularAccessKey:@NO,
        AVURLAssetAllowsExpensiveNetworkAccessKey:@NO,
        AVURLAssetAllowsConstrainedNetworkAccessKey:@NO,
#if TARGET_OS_OSX
        AVURLAssetShouldSupportAliasDataReferencesKey:@NO,
#endif
    };
    AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:options];
    if (!asset) { r->stage = "asset"; return; }
    AVAssetReader *reader = nil;
    @try {
        if (asset.referenceRestrictions != AVAssetReferenceRestrictionForbidAll) {
            r->stage = "reference_policy";
            return;
        }
        AVAssetTrack *track = onlyVideo(asset, m, r, eligible);
        if (!track || !proceed(r, eligible)) return;
        NSError *e = nil;
        reader = [[AVAssetReader alloc] initWithAsset:asset error:&e];
        if (!reader || e) { r->stage = "init"; r->error = e.code; return; }
        NSDictionary *settings = @{
            (__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
        };
        AVAssetReaderTrackOutput *out = [[AVAssetReaderTrackOutput alloc] initWithTrack:track
                                                                        outputSettings:settings];
        if (!out || ![reader canAddOutput:out]) { r->stage = "output"; return; }
        out.alwaysCopiesSampleData = NO;
        [reader addOutput:out];
        if (!proceed(r, eligible)) return;
        r->setup = now() - begin;
        readFrames(reader, out, m, r, eligible);
    } @finally {
        if (reader.status == AVAssetReaderStatusReading) [reader cancelReading];
        [asset cancelLoading];
    }
}

static bool decoded(const struct Result *r) {
    return !strcmp(r->stage, "ok") || !strcmp(r->stage, "decoded_pts");
}

NSDictionary *HDRead82Until(unsigned slot, uint64_t deadlineNS, BOOL (^eligible)(void)) {
    if (slot >= HDMedia82ClipCount || NSThread.isMainThread) return @{@"stage":@"invalid_call"};
    const HDMedia82Clip *m = &HDMedia82Clips[slot];
    struct Result r = { .stage = "incomplete", .begin = now(), .deadline = deadlineNS };
    NSData *image = nil;
    @try {
        if (proceed(&r, eligible)) {
            __attribute__((objc_precise_lifetime)) NSMutableData *draft =
                [NSMutableData dataWithLength:LumaBytes];
            r.luma = draft.mutableBytes;
            if (!r.luma) r.stage = "thumbnail";
            else run(slot, m, &r, eligible);
            r.luma = NULL;
            if (decoded(&r) && proceed(&r, eligible)) {
                image = [draft copy];
                if (image.length != LumaBytes || !matches(image.bytes, LumaBytes, lumaSHA[slot]))
                    r.stage = "thumbnail";
            }
        }
    } @catch (NSException *exception) {
        (void)exception;
        r.stage = "exception";
    }
    NSMutableArray *crc = [NSMutableArray arrayWithCapacity:r.frames];
    for (unsigned i = 0; i < r.frames; ++i) [crc addObject:@(r.frame[i])];
    NSMutableDictionary *result = [@{
        @"slot":@(slot), @"codec":@(m->codec), @"width":@(m->width), @"height":@(m->height),
        @"stage":@(r.stage), @"error":@(r.error), @"mp4_verified_bytes":@(r.verified),
        @"single_video_no_audio":@(r.tracksOK), @"completed":@(r.completed),
        @"frames":@(r.frames), @"empty_markers":@(r.markers), @"nv12_bytes":@(r.checked),
        @"pts_match":@(r.ptsMatch), @"pts_absent":@(r.ptsAbsent), @"duration_match":@(r.durationMatch),
        @"duration_invalid":@(r.durationInvalid), @"strict_timing":@(r.ptsMatch == m->count &&
            r.dtsMatch == m->count && r.durationMatch == m->count),
        @"last_duration":CMTIME_IS_INVALID(r.lastDuration) ? NSNull.null :
            @[@(r.lastDuration.value), @(r.lastDuration.timescale)],
        @"dts_match":@(r.dtsMatch), @"dts_absent":@(r.dtsAbsent),
        @"crc_match":@(r.crcMatch), @"crc":[crc copy], @"all":@(r.all),
        @"setup_us":@(r.setup/1000), @"start_us":@(r.start/1000), @"copy_us":@(r.copy/1000),
        @"first_image_us":@(r.firstImage/1000), @"verify_us":@(r.verify/1000),
        @"reader_to_eof_us":@(r.toEOF/1000)
    } mutableCopy];
#if TB_AV_HD89 && TB_AV_HEVC90
    NSMutableArray *markers = [NSMutableArray arrayWithCapacity:r.markers];
    for (unsigned i = 0; i < r.markers; ++i) {
        const uint8_t *v = r.markerInfo[i];
        [markers addObject:@[@((unsigned)v[0]), @((unsigned)v[1]), @((unsigned)v[2])]];
    }
    result[@"marker_info"] = [markers copy];
#endif
#if TB_AV_DELIVERY92
    NSMutableArray *delivery = [NSMutableArray arrayWithCapacity:3];
    for (unsigned i = 0; i < 3; ++i) {
        if (!r.deliveryValid[i]) { [delivery addObject:NSNull.null]; continue; }
        NSMutableArray *counts = [NSMutableArray arrayWithCapacity:21];
        for (unsigned j = 0; j < 21; ++j) [counts addObject:@(r.delivery[i][j])];
        [delivery addObject:[counts copy]];
    }
    result[@"delivery"] = [delivery copy];
#endif
    if (decoded(&r)) {
        @try {
            if (proceed(&r, eligible)) result[@"luma160"] = image;
            else result[@"stage"] = @(r.stage);
        } @catch (NSException *exception) {
            (void)exception;
            result[@"stage"] = @"exception";
        }
    }
    return [result copy];
}
