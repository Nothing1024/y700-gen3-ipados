// SPDX-License-Identifier: BSD-2-Clause-Patent
// Serial AVFoundation checks with two immutable silent movies.
#import <Foundation/Foundation.h>
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetTrack.h>
#if !TB_AV_SEQUENCE
#import <AVFoundation/AVAssetImageGenerator.h>
#endif
#import <AVFoundation/AVAssetReader.h>
#import <AVFoundation/AVAssetReaderOutput.h>
#import <AVFoundation/AVAssetResourceLoader.h>
#import <CoreGraphics/CoreGraphics.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include "../tb321fu-gpu27/Thermal27.h"
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Run on the tablet or the Mac control host"
#endif

enum { W = 1280, H = 720, Frames = 30, Grid = 925, Steps = 6 };
struct Movie {
    const uint8_t *bytes, *rgb, *alt;
    unsigned length, offset[Frames+1], crc[Frames], all;
};
#include "Fixtures.h"

static const char *const methods[] = {"generator", "demux", "reader"};
// Keep the stable wire order. Finish both readers before a stalled image
// generator can consume the entire cool startup window.
#if TB_AV_SEQUENCE
#if !TB_AV_LOCAL
#error "The sequence control requires the pinned local files"
#endif
static const unsigned order[] = {2, 3, 4, 5};
#else
static const unsigned order[] = {2, 3, 4, 5, 0, 1};
#endif
enum { Attempts = sizeof order / sizeof order[0] };
struct Result {
    const char *stage;
    int64_t error, underlying;
    unsigned frames, checked, peak709, peak601, crc, requests, delivered, markers, verified;
#if TB_AV_LOCAL
    uint32_t markerPts;
    unsigned markerNoPts, markerOffGrid, markerEmpty, markerDropped, markerEnd, markerTagged;
    unsigned markerReady, markerFailed;
    OSStatus markerStatus;
#endif
};
struct Gate { unsigned t, cpu; };
static uint64_t now_ms(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000000; }

#if TARGET_OS_IOS
static bool snapshot(struct Gate *g, struct TbSample *s, bool *cool) {
    uint32_t words[3][64];
    size_t size = sizeof words;
    if (sysctlbyname("kern.tb321fu.snapshot27", words, &size, NULL, 0) || !tb_sample(words, size, s))
        return false;
    const uint32_t *p = words[0], *aux = words[1];
    g->t = s->t;
    g->cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
    *cool = g->cpu && g->cpu < 80000 && tb_cool(*s) && s->gpu > 0 && !aux[50] && aux[52] == 100 &&
            (!(p[34] & 4) || (p[37] && p[37] < 43000));
    return true;
}

static const char *qualify(struct Gate *g, uint64_t *end) {
    struct TbSample prev = {0};
    const uint64_t until = now_ms() + 27000;
    while (now_ms() < until) {
        struct Gate next;
        struct TbSample sample;
        bool cool;
        if (snapshot(&next, &sample, &cool)) {
            if (sample.t > 55 || sample.t < prev.t) break;
            bool fresh = tb_fresh(prev, sample) && sample.t == prev.t + 5 &&
                         sample.elapsed - prev.elapsed <= 7000;
            prev = sample;
            if (fresh && sample.t >= 45 && (cool || sample.t == 55)) {
                *g = next;
                if (!cool) return "thermal";
                const uint64_t limit = now_ms() + (73 - sample.t) * 1000;
                if (limit < *end) *end = limit;
                return NULL;
            }
        }
        usleep(250000);
    }
    return "snapshot";
}

static bool publish(const char *line, size_t size) {
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43277), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int listener = socket(AF_INET, SOCK_STREAM, 0), fd = -1;
    if (listener < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    if (!fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (const struct sockaddr *)&address, sizeof address) && !listen(listener, 1)) {
        struct pollfd pending = {.fd = listener, .events = POLLIN};
        if (poll(&pending, 1, 8000) == 1 && (pending.revents & POLLIN))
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
}
#endif

#if TB_AV_LOCAL
// Both names come from the pinned fixture generator. There is no path input
// or directory enumeration. Recheck the complete tiny file before each method.
static NSURL *local_movie(unsigned index, const struct Movie *movie, struct Result *r) {
#if TARGET_OS_IOS
    NSURL *dir = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#else
    NSURL *dir = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#endif
    NSString *name = [NSString stringWithUTF8String:filenames[index % 2]];
    NSURL *url = [dir URLByAppendingPathComponent:name isDirectory:NO];
    if (!url.isFileURL || !url.fileSystemRepresentation) { r->stage = "url"; return nil; }
    int fd = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) { r->error = errno; r->stage = "file_open"; return nil; }
    struct stat st;
    uint8_t bytes[4096];
    if (fstat(fd, &st)) {
        r->error = errno;
        r->stage = "file_stat";
    } else if (!S_ISREG(st.st_mode)) {
        r->stage = "file_stat";
    } else if (st.st_size != movie->length || movie->length >= sizeof bytes) {
        r->stage = "file_mismatch";
    } else {
        size_t used = 0;
        while (used <= movie->length) {
            ssize_t n = read(fd, bytes + used, movie->length + 1 - used);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) { r->error = errno; r->stage = "file_read"; break; }
            if (!n) break;
            used += (size_t)n;
        }
        if (!r->stage && (used != movie->length || memcmp(bytes, movie->bytes, used)))
            r->stage = "file_mismatch";
    }
    close(fd);
    if (r->stage) return nil;
    r->verified = movie->length;
    return url;
}
#else
// AVAssetReader uses a private URL scheme backed only by this object. The
// delegate runs on its own serial queue and never issues an external request.
@interface LocalMovie : NSObject <AVAssetResourceLoaderDelegate>
@property(nonatomic, copy) NSURL *url;
@property(nonatomic, copy) NSData *data;
@property(atomic) unsigned requests;
@property(atomic) unsigned delivered;
@end
@implementation LocalMovie
- (BOOL)resourceLoader:(AVAssetResourceLoader *)loader
     shouldWaitForLoadingOfRequestedResource:(AVAssetResourceLoadingRequest *)request {
    (void)loader;
    if (![self.url isEqual:request.request.URL] || self.requests >= 128) return NO;
    AVAssetResourceLoadingDataRequest *r = request.dataRequest;
    AVAssetResourceLoadingContentInformationRequest *info = request.contentInformationRequest;
    if (!r && !info) return NO;
    NSRange range = {0};
    if (r) {
        long long first = r.requestedOffset, next = r.currentOffset;
        NSUInteger size = self.data.length;
        if (first < 0 || next < first || (uint64_t)next > size ||
            (!r.requestsAllDataToEndOfResource && r.requestedLength < 0)) return NO;
        NSUInteger end = r.requestsAllDataToEndOfResource ? size :
            (NSUInteger)first + MIN(size - (NSUInteger)first, (NSUInteger)r.requestedLength);
        if ((NSUInteger)next > end) return NO;
        range = NSMakeRange((NSUInteger)next, end - (NSUInteger)next);
    }
    self.requests++;
    if (info) {
        info.contentType = @"public.mpeg-4";
        info.contentLength = (long long)self.data.length;
        info.byteRangeAccessSupported = YES;
    }
    if (range.length) {
        [r respondWithData:[self.data subdataWithRange:range]];
        self.delivered += (unsigned)range.length;
    }
    [request finishLoading];
    return YES;
}
@end

#endif
static void fail(struct Result *r, const char *stage, NSError *error) {
    r->stage = stage;
    r->error = error.code;
    NSError *underlying = error.userInfo[NSUnderlyingErrorKey];
    if ([underlying isKindOfClass:NSError.class]) r->underlying = underlying.code;
}

static AVAssetTrack *tracks(AVURLAsset *asset, AVMediaType type, struct Result *r) {
    bool video = [type isEqualToString:AVMediaTypeVideo];
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSArray<AVAssetTrack *> *found = nil;
    __block NSError *failure = nil;
    [asset loadTracksWithMediaType:type completionHandler:^(NSArray<AVAssetTrack *> *list, NSError *e) {
        found = list;
        failure = e;
        dispatch_semaphore_signal(done);
    }];
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 4000000000ll))) {
        r->stage = "tracks_timeout";
        return nil;
    }
    if (failure || !found || found.count != (video ? 1u : 0u)) {
        fail(r, video ? "video_tracks" : "audio_tracks", failure);
        return nil;
    }
    return found.firstObject;
}

static bool timestamp(CMTime time, unsigned frame) {
    return CMTIME_IS_NUMERIC(time) && time.timescale > 0 && !time.epoch && time.value >= 0 &&
           time.value <= INT64_MAX / 30 && time.value * 30 == (int64_t)time.timescale * frame;
}

#if TB_AV_LOCAL
// Only called for accepted, payload-free pixel-reader markers. Record key
// presence, never the attachment values, individual timestamps or their order.
static void observe_marker(CMSampleBufferRef sample, struct Result *r) {
    // Observe only. Never request data, wait for readiness or count a marker as an image.
    OSStatus status = 0;
    if (CMSampleBufferDataIsReady(sample)) ++r->markerReady;
    else if (CMSampleBufferHasDataFailed(sample, &status)) {
        if (!r->markerFailed) r->markerStatus = status;
        ++r->markerFailed;
    }
    CMTime pts = CMSampleBufferGetOutputPresentationTimeStamp(sample);
    if (!CMTIME_IS_NUMERIC(pts) || pts.timescale <= 0)
        pts = CMSampleBufferGetPresentationTimeStamp(sample);
    if (!CMTIME_IS_NUMERIC(pts) || pts.timescale <= 0) {
        ++r->markerNoPts;
    } else {
        unsigned frame = 0;
        while (frame < Frames && !timestamp(pts, frame)) ++frame;
        if (frame == Frames) ++r->markerOffGrid;
        else r->markerPts |= 1u << frame;
    }
    bool empty = CMGetAttachment(sample, kCMSampleBufferAttachmentKey_EmptyMedia, NULL) ||
                 CMGetAttachment(sample, kCMSampleBufferAttachmentKey_PermanentEmptyMedia, NULL) ||
                 CMGetAttachment(sample, kCMSampleBufferAttachmentKey_DisplayEmptyMediaImmediately, NULL);
    bool dropped = CMGetAttachment(sample, kCMSampleBufferAttachmentKey_DroppedFrameReason, NULL) ||
                   CMGetAttachment(sample, kCMSampleBufferAttachmentKey_DroppedFrameReasonInfo, NULL);
    bool end = CMGetAttachment(sample, kCMSampleBufferAttachmentKey_EndsPreviousSampleDuration, NULL) != NULL;
    r->markerEmpty += empty;
    r->markerDropped += dropped;
    r->markerEnd += end;
    r->markerTagged += empty || dropped || end;
}
#endif

#if !TB_AV_SEQUENCE
static bool point(const uint8_t *data, unsigned x, unsigned y, const struct Movie *movie, struct Result *r) {
    const uint8_t *pixel = data + 4 * (y * W + x);
    if (pixel[3] != 255 || r->checked >= Grid * 3) return false;
    for (unsigned i = 0; i < 3; ++i) {
        unsigned k = 3 * r->checked + i;
        unsigned d = (unsigned)abs(pixel[i] - movie->rgb[k]);
        unsigned alt = (unsigned)abs(pixel[i] - movie->alt[k]);
        if (d > r->peak709) r->peak709 = d;
        if (alt > r->peak601) r->peak601 = alt;
    }
    ++r->checked;
    return true;
}

static bool pixels(CGImageRef image, const struct Movie *movie, unsigned frame, struct Result *r) {
    CGColorSpaceRef color = CGImageGetColorSpace(image);
    if (CGImageGetWidth(image) != W || CGImageGetHeight(image) != H || !color ||
        CGColorSpaceGetModel(color) != kCGColorSpaceModelRGB) return false;
    NSMutableData *raster = [NSMutableData dataWithLength:4*W*H];
    uint8_t *data = raster.mutableBytes;
    if (!data) return false;
    CGContextRef ctx = CGBitmapContextCreate(data, W, H, 8, 4*W, color,
                                             kCGBitmapByteOrder32Little | kCGImageAlphaPremultipliedFirst);
    if (!ctx) return false;
    CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
    CGContextSetBlendMode(ctx, kCGBlendModeCopy);
    CGContextDrawImage(ctx, CGRectMake(0, 0, W, H), image);
    CGContextRelease(ctx);
    const unsigned x[] = {W/2-16, 3*W/4, W/2-16, 3*W/4, 16*frame+64};
    const unsigned y[] = {H/4, H/4, 3*H/4, 3*H/4, H/4};
    for (unsigned i = 0; i < 5; ++i)
        if (!point(data, x[i], y[i], movie, r)) return false;
    for (unsigned j = 9; j < H; j += 32)
        for (unsigned i = 9; i < W; i += 32)
            if (!point(data, i, j, movie, r)) return false;
    return r->peak709 <= 3 && r->checked == Grid * (r->frames + 1);
}

static void thumbnails(AVURLAsset *asset, const struct Movie *movie, struct Result *r) {
    AVAssetImageGenerator *gen = [[AVAssetImageGenerator alloc] initWithAsset:asset];
    if (!gen) { r->stage = "generator"; return; }
    gen.requestedTimeToleranceBefore = kCMTimeZero;
    gen.requestedTimeToleranceAfter = kCMTimeZero;
    for (unsigned i = 0; i < 3; ++i) @autoreleasepool {
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        __block id held = nil;
        __block CMTime pts = kCMTimeInvalid;
        __block NSError *failure = nil;
        const unsigned frame = selection[i];
        [gen generateCGImageAsynchronouslyForTime:CMTimeMake(frame, 30)
            completionHandler:^(CGImageRef image, CMTime actual, NSError *error) {
                held = (__bridge id)image;
                pts = actual;
                failure = error;
                dispatch_semaphore_signal(done);
            }];
        if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 7000000000ll))) {
            r->stage = "image_timeout";
            [gen cancelAllCGImageGeneration];
            return;
        }
        if (failure || !held) { fail(r, "image", failure); return; }
        if (!timestamp(pts, frame)) { r->stage = "pts"; return; }
        if (!pixels((__bridge CGImageRef)held, movie, frame, r)) { r->stage = "pixels"; return; }
        ++r->frames;
    }
    r->stage = "ok";
}
#endif

static bool packets(CMSampleBufferRef sample, const struct Movie *m, struct Result *r) {
    CMBlockBufferRef buf = CMSampleBufferGetDataBuffer(sample);
    if (!buf) return false;
    size_t used = 0;
    // Compressed track outputs may batch several samples into one CMBlockBuffer.
    for (CMItemCount i = 0; i < CMSampleBufferGetNumSamples(sample); ++i) {
        unsigned off = m->offset[r->frames], len = m->offset[r->frames+1] - off;
        uint8_t bytes[1024];
        CMSampleTimingInfo info;
        if (CMSampleBufferGetSampleTimingInfo(sample, i, &info) ||
            !timestamp(info.presentationTimeStamp, r->frames) || len > sizeof bytes ||
            len != CMSampleBufferGetSampleSize(sample, i) ||
            CMBlockBufferCopyDataBytes(buf, used, len, bytes) || memcmp(bytes, m->bytes + off, len)) return false;
        r->checked += len;
        r->crc = (uint32_t)crc32(r->crc, bytes, len);
        ++r->frames;
        used += len;
    }
    return used == CMBlockBufferGetDataLength(buf);
}

static bool decoded(CMSampleBufferRef sample, const struct Movie *m, struct Result *r) {
    CVImageBufferRef image = CMSampleBufferGetImageBuffer(sample);
    if (!image || CVPixelBufferGetWidth(image) != W || CVPixelBufferGetHeight(image) != H ||
        CVPixelBufferGetPlaneCount(image) != 2 ||
        CVPixelBufferGetPixelFormatType(image) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) return false;
    r->error = CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (r->error) return false;
    unsigned crc = 0, all = r->crc;
    bool valid = true;
    for (unsigned plane = 0; plane < 2; ++plane) {
        const uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(image, plane);
        size_t stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane);
        if (!base || stride < W || stride > 16384 ||
            CVPixelBufferGetWidthOfPlane(image, plane) != (W >> plane) ||
            CVPixelBufferGetHeightOfPlane(image, plane) != (H >> plane)) {
            valid = false;
            break;
        }
        for (unsigned y = 0; y < (H >> plane); ++y) {
            crc = (uint32_t)crc32(crc, base + stride * y, W);
            all = (uint32_t)crc32(all, base + stride * y, W);
        }
    }
    r->error = CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (r->error || !valid || crc != m->crc[r->frames]) return false;
    r->checked += W * H * 3 / 2;
    r->crc = all;
    return true;
}

static void read_movie(AVURLAsset *asset, AVAssetTrack *track, const struct Movie *movie,
                       bool compressed, struct Result *r) {
    NSError *e = nil;
    AVAssetReader *reader = [[AVAssetReader alloc] initWithAsset:asset error:&e];
    if (!reader || e) { fail(r, "init", e); return; }
    NSDictionary *settings = compressed ? nil : @{
        (__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
    };
    AVAssetReaderTrackOutput *out = [[AVAssetReaderTrackOutput alloc] initWithTrack:track outputSettings:settings];
    if (!out || ![reader canAddOutput:out]) { r->stage = "output"; return; }
    out.alwaysCopiesSampleData = NO;
    [reader addOutput:out];
    if (![reader startReading]) { fail(r, "start", reader.error); return; }
    unsigned markerLimit = 8;
#if TB_AV_LOCAL
    if (!compressed) markerLimit += Frames;
#endif
    // Each successful call consumes at least one frame or one marker.
    // Reserve one final call for end-of-stream or the first violation.
    for (unsigned i = 0; i <= Frames + markerLimit; ++i) @autoreleasepool {
        CMSampleBufferRef sample = [out copyNextSampleBuffer];
        if (!sample) {
            if (r->frames != Frames || reader.status != AVAssetReaderStatusCompleted) fail(r, "read", reader.error);
            else if (!compressed && r->crc != movie->all) r->stage = "crc";
            else r->stage = "ok";
            break;
        }
        CMItemCount count = CMSampleBufferGetNumSamples(sample);
        // A zero-sample boundary must have no payload and never counts as a frame.
        if (count == 0) {
            if (r->markers >= markerLimit || !CMSampleBufferIsValid(sample) ||
                CMSampleBufferGetDataBuffer(sample) || CMSampleBufferGetImageBuffer(sample) ||
                CMSampleBufferGetTotalSampleSize(sample)) r->stage = "marker";
            else {
                ++r->markers;
#if TB_AV_LOCAL
                if (!compressed) observe_marker(sample, r);
#endif
            }
            CFRelease(sample);
            if (r->stage) break;
            continue;
        }
        if (count < 1 || count > (CMItemCount)(Frames - r->frames) || (!compressed && count != 1))
            r->stage = "count";
        else if (!timestamp(CMSampleBufferGetPresentationTimeStamp(sample), r->frames)) r->stage = "pts";
        else if (compressed) {
            if (!packets(sample, movie, r)) r->stage = "packet";
        } else if (!decoded(sample, movie, r)) r->stage = "frame";
        else ++r->frames;
        CFRelease(sample);
        if (r->stage) break;
    }
    if (reader.status == AVAssetReaderStatusReading) [reader cancelReading];
}

static struct Result run(unsigned index) {
    struct Result r = {0};
    const struct Movie *movie = &movies[index % 2];
    const bool generator = index < 2;
#if TB_AV_SEQUENCE
    if (generator) return (struct Result){.stage = "disabled"};
#endif
    @autoreleasepool {
#if TB_AV_LOCAL
        NSURL *url = local_movie(index, movie, &r);
        if (!url) return r;
#else
        LocalMovie *source = [LocalMovie new];
        source.data = [NSData dataWithBytes:movie->bytes length:movie->length];
        if (generator) {
            NSString *encoded = [source.data base64EncodedStringWithOptions:0];
            source.url = [NSURL URLWithString:[@"data:video/mp4;base64," stringByAppendingString:encoded]];
        } else {
            source.url = [NSURL URLWithString:[NSString stringWithFormat:@"tb321fu-fixture://clip/%u.mp4", index]];
        }
        if (!source.url || !source.data || source.url.isFileURL ||
            ![source.url.scheme isEqualToString:generator ? @"data" : @"tb321fu-fixture"]) {
            r.stage = "url";
            return r;
        }
        NSURL *url = source.url;
#endif
        NSDictionary *options = @{
            AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
            AVURLAssetOverrideMIMETypeKey:@"video/mp4",
            AVURLAssetAllowsCellularAccessKey:@NO, AVURLAssetAllowsExpensiveNetworkAccessKey:@NO,
            AVURLAssetAllowsConstrainedNetworkAccessKey:@NO
        };
        AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:options];
        if (!asset) { r.stage = "asset"; return r; }
#if !TB_AV_LOCAL
        if (!generator) {
            dispatch_queue_t q = dispatch_queue_create("tb321fu.av27.loader", DISPATCH_QUEUE_SERIAL);
            [asset.resourceLoader setDelegate:source queue:q];
        }
#endif
        @try {
            AVAssetTrack *video = tracks(asset, AVMediaTypeVideo, &r);
            if (!r.stage) (void)tracks(asset, AVMediaTypeAudio, &r);
            if (!r.stage) {
#if !TB_AV_SEQUENCE
                if (generator) thumbnails(asset, movie, &r);
                else
#endif
                    read_movie(asset, video, movie, index < 4, &r);
            }
        } @finally {
#if !TB_AV_LOCAL
            if (!generator) [asset.resourceLoader setDelegate:nil queue:nil];
#endif
            [asset cancelLoading];
        }
#if TB_AV_LOCAL
        if (!r.stage) r.stage = generator ? "image" : "read";
#else
        r.requests = source.requests;
        r.delivered = source.delivered;
        if (!r.stage || (!generator && !strcmp(r.stage, "ok") && (!r.requests || r.delivered < movie->length)))
            r.stage = "loader";
#endif
    }
    return r;
}

// Never block the main run loop on synchronous reader calls. A timed-out
// worker owns only its own state, so a late completion cannot touch the report.
static bool attempt(unsigned index, uint64_t end, struct Result *out) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block struct Result result = {0};
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            @try { result = run(index); }
            @catch (NSException *exception) { (void)exception; result.stage = "exception"; }
        }
        dispatch_semaphore_signal(done);
    });
    while (now_ms() < end) @autoreleasepool {
        if (!dispatch_semaphore_wait(done, DISPATCH_TIME_NOW)) { *out = result; return true; }
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.005]];
    }
    out->stage = "timeout";
    return false;
}

#if TB_AV_SEQUENCE
// One post-run snapshot. Each codec has matched, passed, mismatch and
// invalid counters. Outcomes may still be pending when the snapshot arrives.
static bool read_sequence(uint32_t words[8]) {
    size_t size = 8 * sizeof(uint32_t);
    if (sysctlbyname("kern.tb321fu.vtsequence27", words, &size, NULL, 0) ||
        size != 8 * sizeof(uint32_t)) return false;
    for (unsigned i = 0; i < 8; ++i)
        if (words[i] > Frames) return false;
    for (unsigned i = 0; i < 8; i += 4)
        if (words[i+1] + words[i+2] + words[i+3] > words[i]) return false;
    return true;
}
#endif

static bool report(struct Gate g, const char *status, const struct Result *results) {
    BOOL ok = !strcmp(status, "ok");
    const char *extra = "";
#if TB_AV_SEQUENCE
    uint32_t words[8] = {0};
    char sequence[64];
    if (read_sequence(words)) {
        int len = snprintf(sequence, sizeof sequence, "\"sequence\":[%u,%u,%u,%u,%u,%u,%u,%u],",
                           words[0], words[1], words[2], words[3], words[4], words[5], words[6], words[7]);
        if (len <= 0 || (size_t)len >= sizeof sequence) return false;
        extra = sequence;
    } else extra = "\"sequence\":null,";
#endif
    char line[4096];
    int n = snprintf(line, sizeof line,
        "{\"platform\":\"" PLATFORM "\",\"version\":%u,\"ok\":%s,\"status\":\"%s\","
        "\"t\":%u,\"cpu_mc\":%u,%s\"results\":[",
#if TB_AV_SEQUENCE
        7u,
#elif TB_AV_LOCAL
        6u,
#else
        2u,
#endif
        ok ? "true" : "false", status, g.t, g.cpu, extra);
    if (n <= 0 || (size_t)n >= sizeof line) return false;
    size_t used = (size_t)n;
    for (unsigned i = 0; i < Steps; ++i) {
        const struct Result *r = &results[i];
#if TB_AV_LOCAL
        char readiness[96] = {0};
        if (i >= 4) {
            int len = snprintf(readiness, sizeof readiness,
                ",\"marker_ready\":%u,\"marker_failed\":%u,\"marker_status\":%d",
                r->markerReady, r->markerFailed, (int)r->markerStatus);
            if (len <= 0 || (size_t)len >= sizeof readiness) return false;
        }
#endif
        n = snprintf(line + used, sizeof line - used,
            "%s{\"method\":\"%s\",\"codec\":%u,\"stage\":\"%s\",\"error\":%lld,\"underlying\":%lld,"
            "\"frames\":%u,\"checked\":%u,\"peak709\":%u,\"peak601\":%u,\"crc32\":%u,"
            "\"requests\":%u,\"delivered\":%u,\"markers\":%u"
#if TB_AV_LOCAL
            ",\"verified\":%u,\"marker_pts_unique\":%u,\"marker_no_pts\":%u,\"marker_off_grid\":%u,"
            "\"marker_empty\":%u,\"marker_dropped\":%u,\"marker_end\":%u,\"marker_tagged\":%u%s"
#endif
            "}%s",
            i ? "," : "", methods[i/2], 264+i%2, r->stage ? r->stage : "skipped", r->error, r->underlying,
            r->frames, r->checked, r->peak709, r->peak601, r->crc, r->requests, r->delivered, r->markers,
#if TB_AV_LOCAL
            r->verified, (unsigned)__builtin_popcount(r->markerPts), r->markerNoPts, r->markerOffGrid,
            r->markerEmpty, r->markerDropped, r->markerEnd, r->markerTagged, readiness,
#endif
            i+1 == Steps ? "]}\n" : "");
        if (n <= 0 || (size_t)n >= sizeof line - used) return false;
        used += (size_t)n;
    }
#if TARGET_OS_IOS
    return publish(line, used);
#else
    return fwrite(line, 1, used, stdout) == used;
#endif
}

int main(int argc, char **argv) {
    struct Result results[Steps] = {0};
#if TB_AV_SEQUENCE
    results[0].stage = results[1].stage = "disabled";
#endif
    struct Gate initial = {0};
    const char *status = NULL;
    uint64_t end = now_ms() + 38000;
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(48);
    status = qualify(&initial, &end);
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(42);
#endif
    @autoreleasepool {
        for (unsigned i = 0; !status && i < Attempts; ++i) {
            if (now_ms() >= end) { status = "timeout"; break; }
#if TARGET_OS_IOS
            struct TbSample sample;
            struct Gate current;
            bool cool;
            if (!snapshot(&current, &sample, &cool) || current.t < initial.t) { status = "snapshot"; break; }
            if (!cool) { status = "thermal"; break; }
#endif
            if (!attempt(order[i], end, &results[order[i]])) status = "timeout";
        }
        if (!status) {
            status = "ok";
            for (unsigned i = 0; i < Attempts; ++i)
                if (strcmp(results[order[i]].stage, "ok")) { status = methods[order[i]/2]; break; }
        }
        bool sent = report(initial, status, results);
        return sent && !strcmp(status, "ok") ? 0 : 1;
    }
}
