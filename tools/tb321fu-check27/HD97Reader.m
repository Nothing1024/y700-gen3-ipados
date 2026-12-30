// SPDX-License-Identifier: BSD-2-Clause-Patent
// One compressed IDR from the pinned silent HEVC file. Both routes borrow
// the same input contract. No frame conversion, retiming, or playback here.
#if defined(TB_AV_ERROR399) && (TB_AV_ERROR399 != 1 || TB_AV_NATIVE389 != 1 || TB_AV_PLAIN377 != 1 || TB_AV_READER329 != 1)
#error "Numeric errors require the paired native Reader"
#endif
#import "HD97.h"
#if defined(TB_AV_PLAIN377)
#import "../tb321fu-av27/AvPlain377.h"
#endif
#import "HDMedia82.h"
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetTrack.h>
#import <AVFoundation/AVAssetReader.h>
#import <AVFoundation/AVAssetReaderOutput.h>
#include <CommonCrypto/CommonDigest.h>
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#if defined(TB_AV_MAIN720145) || defined(CHECK27_DELIVERY_MAIN720147) || defined(TB_AV_READER329)
enum { FileBytes = 2735, First = 984, PacketBytes = HD97PacketBytes, Markers = 8 };
static const char filename[] = "tb321fu-av27-265-60aebc80a64f2d8b.mp4";
static const char sha720[] = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742";
_Static_assert(sizeof sha720 == 2 * CC_SHA256_DIGEST_LENGTH + 1 && First + PacketBytes <= FileBytes,
               "fixed HEVC Main 720p input");
#else
enum { Slot = 1, FileBytes = 92580, First = 1017, PacketBytes = 13112 - First, Markers = 8 };
_Static_assert(Slot < HDMedia82ClipCount && First + PacketBytes <= FileBytes, "fixed HEVC input");
static const char filename[] = "tb321fu-av27-265-0be1a3eda669e1e8.mp4";
#endif

struct Read97 {
    uint64_t begin, deadline;
    const char *status;
    NSInteger error;
    unsigned fileBytes, markers, packetBytes;
    CMItemCount samples;
    BOOL tracks, timing;
#if TB_AV_ELIGIBILITY136
    NSDictionary *__strong eligibility;
#endif
#if defined(TB_AV_READER329)
    HD97Observe329 __strong observe;
    NSDictionary *__strong image;
    unsigned images, readyMarkers, pts0Markers;
    NSInteger terminal;
#if defined(TB_AV_PLAIN377)
    BOOL plain377;
#if defined(TB_AV_NATIVE389)
    NSMutableData *__strong movie389;
    NSDictionary *__strong sample389;
    unsigned outputs389;
#if defined(TB_AV_ERROR399)
    NSArray *__strong errors399;
#endif
#endif
#endif
#endif
    CMSampleBufferRef sample; // Only this worker owns the +1 returned by copyNextSampleBuffer.
};

static BOOL proceed(struct Read97 *r, HD97Gate gate) {
    BOOL active = gate && gate();
    NSProcessInfoThermalState heat = NSProcessInfo.processInfo.thermalState;
    uint64_t now = HD97NowNS();
    if (!r->begin || now < r->begin || now >= r->deadline || r->deadline - r->begin > 6ull * NSEC_PER_SEC)
        r->status = "deadline";
    else if (heat != NSProcessInfoThermalStateNominal && heat != NSProcessInfoThermalStateFair)
        r->status = "thermal";
    else if (!active) r->status = "cancelled";
    else return YES;
    return NO;
}

#if defined(TB_AV_ELIGIBILITY136)
#include "../tb321fu-av27/AvEligibility136.h"
#endif

static NSURL *checkedFile(uint8_t *bytes, struct Read97 *r, HD97Gate gate) {
#if defined(TB_AV_MAIN720145) || defined(CHECK27_DELIVERY_MAIN720147) || defined(TB_AV_READER329)
    const char *sha = sha720;
#else
    const HDMedia82Clip *m = &HDMedia82Clips[Slot];
    r->status = "manifest";
    if (strcmp(m->name, filename) || strlen(m->sha256) != 2 * CC_SHA256_DIGEST_LENGTH ||
        m->codec != 265 || m->width != 1920 || m->height != 1080 || m->count != 30 ||
        m->step != 1000 || m->timescale != 30000 || m->bytes != FileBytes ||
        m->nv12Bytes != 3110400 || m->crc[0] != 0x848353e4u) return nil;
    const char *sha = m->sha256;
#endif
    r->status = "local_file";
#if TB_AV_IDR101 == 1 || defined(TB_AV_READER329)
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    NSURL *root = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#elif TARGET_OS_OSX
    NSURL *root = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#else
#error "The IDR command line supports iPadOS devices and macOS only"
#endif
    NSURL *url = [root URLByAppendingPathComponent:@(filename) isDirectory:NO];
#else
    NSURL *url = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@(filename) isDirectory:NO];
#endif
    if (!url.isFileURL || !url.fileSystemRepresentation || !proceed(r,gate)) return nil;
    int fd = open(url.fileSystemRepresentation, O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if (fd < 0) { r->error = errno; return nil; }
    @try {
        struct stat st;
        if (fstat(fd,&st)) { r->error = errno; return nil; }
        if (!S_ISREG(st.st_mode) || st.st_size != FileBytes) return nil;
        size_t n = 0;
        while (n <= FileBytes) {
            if (!proceed(r,gate)) return nil;
            ssize_t got = read(fd, bytes+n, FileBytes+1-n);
            if (got < 0 && errno == EINTR) continue;
            if (got < 0) { r->error = errno; return nil; }
            if (!got) break;
            n += (size_t)got;
        }
        if (n != FileBytes) return nil;
    } @finally {
        close(fd);
    }
    r->status = "sha256";
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    static const char hex[] = "0123456789abcdef";
    if (!proceed(r,gate) || !CC_SHA256(bytes,FileBytes,digest)) return nil;
    for (unsigned i = 0; i < sizeof digest; ++i)
        if (sha[2*i] != hex[digest[i] >> 4] || sha[2*i+1] != hex[digest[i] & 15]) return nil;
    r->fileBytes = FileBytes;
    return url;
}

// The asynchronous callback retains its own storage, never the worker, UI or output.
static NSArray<AVAssetTrack *> *load(AVURLAsset *asset, AVMediaType type,
                                    struct Read97 *r, HD97Gate gate) {
    if (!proceed(r,gate)) return nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSArray<AVAssetTrack *> *tracks;
    __block NSInteger error;
    [asset loadTracksWithMediaType:type completionHandler:^(NSArray<AVAssetTrack *> *a, NSError *e) {
        tracks = e ? nil : a;
        error = e.code;
        dispatch_semaphore_signal(done);
    }];
    for (;;) {
        if (!proceed(r,gate)) return nil;
        uint64_t now = HD97NowNS();
        if (now < r->begin || now >= r->deadline) { r->status = "deadline"; return nil; }
        uint64_t slice = MIN(r->deadline - now, 50ull * NSEC_PER_MSEC);
        if (!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,(int64_t)slice))) break;
    }
    if (!proceed(r,gate)) return nil;
    if (!tracks) r->error = error;
    return tracks;
}

static BOOL geometry(CMFormatDescriptionRef desc) {
    if (!desc || CMFormatDescriptionGetMediaType(desc) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(desc) != kCMVideoCodecType_HEVC) return NO;
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(desc);
    return size.width == HD97Width && size.height == HD97Height;
}

static BOOL parameters(CMFormatDescriptionRef desc, const uint8_t *bytes) {
    // hvcC offsets specific to this file. A packet contains only a length-prefixed IDR.
#if defined(TB_AV_MAIN720145) || defined(CHECK27_DELIVERY_MAIN720147) || defined(TB_AV_READER329)
    static const unsigned offsets[] = {575,604,649}, sizes[] = {24,40,6};
#else
    static const unsigned offsets[] = {575,604,653}, sizes[] = {24,44,6};
#endif
    if (!geometry(desc)) return NO;
    for (unsigned i = 0; i < 3; ++i) {
        const uint8_t *set = NULL;
        size_t length = 0, count = 0;
        int prefix = 0;
        if (CMVideoFormatDescriptionGetHEVCParameterSetAtIndex(desc,i,&set,&length,&count,&prefix) ||
            !set || length != sizes[i] || count != 3 || prefix != 4 ||
            ((set[0] >> 1) & 63u) != 32u+i || memcmp(set,bytes+offsets[i],length)) return NO;
    }
    return YES;
}

static BOOL exact(CMTime time, int frame) {
    return CMTIME_IS_NUMERIC(time) && time.timescale > 0 && !time.epoch &&
           !CMTIME_HAS_BEEN_ROUNDED(time) && !CMTimeCompare(time,CMTimeMake(frame*1000,30000));
}

#if defined(TB_AV_READER329)
#include "../tb321fu-av27/AvReader329.h"
#else
static BOOL syncFlags(CMSampleBufferRef sample) {
    CFArrayRef list = CMSampleBufferGetSampleAttachmentsArray(sample,false);
    if (!list) return YES;
    if (CFArrayGetCount(list) != 1) return NO;
    CFDictionaryRef flags = CFArrayGetValueAtIndex(list,0);
    if (!flags || CFGetTypeID(flags) != CFDictionaryGetTypeID()) return NO;
    const CFStringRef keys[] = {kCMSampleAttachmentKey_NotSync, kCMSampleAttachmentKey_PartialSync,
                               kCMSampleAttachmentKey_DoNotDisplay, kCMSampleAttachmentKey_DisplayImmediately};
    for (unsigned i = 0; i < sizeof keys / sizeof keys[0]; ++i) {
        const void *v = CFDictionaryGetValue(flags,keys[i]);
        if (v && v != kCFBooleanFalse) return NO;
    }
    return YES;
}

// Preserve the reader's sample, timing, attachments and format verbatim.
static BOOL inspect(struct Read97 *r, const uint8_t *bytes) {
    CMSampleBufferRef s = r->sample;
    r->status = "sample";
    if (!s || !CMSampleBufferIsValid(s)) return NO;
    CMItemCount n = CMSampleBufferGetNumSamples(s);
    CMBlockBufferRef block = CMSampleBufferGetDataBuffer(s);
    if (n == 0) {
        r->status = "marker";
        if (r->markers >= Markers || block || CMSampleBufferGetImageBuffer(s) ||
            CMSampleBufferGetTotalSampleSize(s)) return NO;
        ++r->markers;
        return YES;
    }
    if (n < 0) return NO;
    r->samples = n;
    if (n != 1) { r->status = "grouped"; return NO; }
    if (!block || CMSampleBufferGetImageBuffer(s) || !CMSampleBufferDataIsReady(s)) return NO;
    r->status = "timing";
    CMSampleTimingInfo timing;
    if (CMSampleBufferGetSampleTimingInfo(s,0,&timing) ||
        !exact(timing.presentationTimeStamp,0) || !exact(timing.decodeTimeStamp,0) || !exact(timing.duration,1) ||
        !exact(CMSampleBufferGetPresentationTimeStamp(s),0) || !exact(CMSampleBufferGetDecodeTimeStamp(s),0) ||
        !exact(CMSampleBufferGetDuration(s),1) || !exact(CMSampleBufferGetOutputPresentationTimeStamp(s),0) ||
        !exact(CMSampleBufferGetOutputDuration(s),1)) return NO;
    r->timing = YES;
    r->status = "sync";
    if (!syncFlags(s)) return NO;
    r->status = "parameters";
    if (!parameters(CMSampleBufferGetFormatDescription(s),bytes)) return NO;
    r->status = "packet";
    if (CMSampleBufferGetTotalSampleSize(s) != PacketBytes || CMSampleBufferGetSampleSize(s,0) != PacketBytes ||
        CMBlockBufferGetDataLength(block) != PacketBytes) return NO;
    uint8_t part[4096];
    for (size_t pos = 0; pos < PacketBytes; pos += sizeof part) {
        size_t size = MIN(sizeof part,PacketBytes-pos);
        if (CMBlockBufferCopyDataBytes(block,pos,size,part) || memcmp(part,bytes+First+pos,size)) return NO;
        if (!pos) {
            uint32_t len = (uint32_t)part[0]<<24 | (uint32_t)part[1]<<16 | (uint32_t)part[2]<<8 | part[3];
            if (len != PacketBytes-4 || ((part[4] >> 1) & 63u) != 20) return NO;
        }
    }
    r->packetBytes = PacketBytes;
    return YES;
}

static void readFirst(struct Read97 *r, const uint8_t *bytes, AVAssetReader *reader,
                      AVAssetReaderTrackOutput *out, HD97Gate gate) {
    r->status = "start";
    if (!proceed(r,gate)) return;
    if (![reader startReading]) { r->error = reader.error.code; return; }
    for (unsigned i = 0; i <= Markers; ++i) @autoreleasepool {
        if (!proceed(r,gate)) return;
        r->sample = [out copyNextSampleBuffer];
        if (!proceed(r,gate)) return;
        AVAssetReaderStatus state = reader.status;
        if (!r->sample || (state != AVAssetReaderStatusReading && state != AVAssetReaderStatusCompleted)) {
            r->status = "read";
            r->error = reader.error.code;
            return;
        }
        if (!inspect(r,bytes)) return;
        if (r->samples) { r->status = "ok"; return; }
        CFRelease(r->sample);
        r->sample = NULL;
    }
}

#endif

#if defined(TB_AV_PLAIN377)
static const char marker377[] __attribute__((used)) = "TB321FU_AV_PLAIN_377";
static const char plainName377[] = "tb321fu-av27-2vuy-1df419a16f26679a.mov";
static const char plainSHA377[] = "1df419a16f26679a866a69f40e227493a3da3a38df2a8cc3069711cd2443c182";
enum { PlainSize377 = 1843941 };
_Static_assert(sizeof plainSHA377 == 2 * CC_SHA256_DIGEST_LENGTH + 1 &&
               HD97Width == 1280 && HD97Height == 720, "fixed uncompressed control");

static NSURL *checkedPlain377(struct Read97 *r, HD97Gate gate) {
    r->status = "local_file";
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    NSURL *root = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#elif TARGET_OS_OSX
    NSURL *root = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#else
#error "The Reader control supports only iPadOS devices and macOS"
#endif
    NSURL *url = [root URLByAppendingPathComponent:@(plainName377) isDirectory:NO];
    if (!url.isFileURL || !url.fileSystemRepresentation || !proceed(r,gate)) return nil;
    int fd = open(url.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if (fd < 0) { r->error = errno; return nil; }
    CC_SHA256_CTX ctx;
    @try {
        struct stat st;
        if (fstat(fd,&st)) { r->error = errno; return nil; }
        if (!S_ISREG(st.st_mode) || st.st_size != PlainSize377 || !CC_SHA256_Init(&ctx)) return nil;
#if defined(TB_AV_NATIVE389)
        // Retain exactly the bytes covered by the MOV digest, with no reopen.
        r->movie389 = [NSMutableData dataWithLength:PlainSize377];
        if (!r->movie389 || !r->movie389.mutableBytes) { r->status = "exception"; return nil; }
#endif
        uint8_t chunk[32768];
        size_t total = 0;
        for (;;) {
            if (!proceed(r,gate)) return nil;
            ssize_t n = read(fd,chunk,MIN(sizeof chunk,PlainSize377+1u-total));
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) { r->error = errno; return nil; }
            if (n == 0) break;
            total += (size_t)n;
            if (total > PlainSize377 || !CC_SHA256_Update(&ctx,chunk,(CC_LONG)n)) return nil;
#if defined(TB_AV_NATIVE389)
            memcpy((uint8_t *)r->movie389.mutableBytes + total - (size_t)n,chunk,(size_t)n);
#endif
        }
        if (total != PlainSize377) return nil;
    } @finally { close(fd); }
    r->status = "sha256";
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    static const char hex[] = "0123456789abcdef";
    if (!proceed(r,gate) || !CC_SHA256_Final(digest,&ctx)) return nil;
    for (unsigned i=0; i<sizeof digest; ++i)
        if (plainSHA377[2*i] != hex[digest[i] >> 4] || plainSHA377[2*i+1] != hex[digest[i] & 15]) return nil;
    r->fileBytes = PlainSize377;
    return url;
}

static BOOL plainFormat377(AVAssetTrack *track, CMFormatDescriptionRef desc) {
    if (!desc || CMFormatDescriptionGetMediaType(desc) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(desc) != kCMVideoCodecType_422YpCbCr8) return NO;
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(desc);
    CMTimeRange range = track.timeRange;
    return size.width == HD97Width && size.height == HD97Height &&
           exact(range.start,0) && exact(range.duration,1);
}
#endif

static void run(struct Read97 *r, uint8_t *bytes, HD97Gate gate) {
#if defined(TB_AV_PLAIN377)
    NSURL *url = r->plain377 ? checkedPlain377(r,gate) : checkedFile(bytes,r,gate);
#else
    NSURL *url = checkedFile(bytes,r,gate);
#endif
    if (!url || !proceed(r,gate)) return;
    r->status = "asset";
    AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:@{
        AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
#if defined(TB_AV_PLAIN377)
        AVURLAssetOverrideMIMETypeKey:(r->plain377 ? @"video/quicktime" : @"video/mp4"),
#else
        AVURLAssetOverrideMIMETypeKey:@"video/mp4",
#endif
        AVURLAssetPreferPreciseDurationAndTimingKey:@YES,
        AVURLAssetAllowsCellularAccessKey:@NO,
        AVURLAssetAllowsExpensiveNetworkAccessKey:@NO,
        AVURLAssetAllowsConstrainedNetworkAccessKey:@NO,
#if TARGET_OS_OSX
        AVURLAssetShouldSupportAliasDataReferencesKey:@NO,
#endif
    }];
    AVAssetReader *reader = nil;
    @try {
        if (!asset || !proceed(r,gate) ||
            asset.referenceRestrictions != AVAssetReferenceRestrictionForbidAll) return;
        r->status = "tracks";
        NSArray *video = load(asset,AVMediaTypeVideo,r,gate);
        if (!video || video.count != 1) return;
        NSArray *audio = load(asset,AVMediaTypeAudio,r,gate);
        if (!audio || audio.count || asset.tracks.count != 1) return;
        AVAssetTrack *track = video.firstObject;
        r->status = "format";
        NSArray *formats = track.formatDescriptions;
#if defined(TB_AV_PLAIN377)
        if (formats.count != 1) return;
        CMFormatDescriptionRef desc = (__bridge CMFormatDescriptionRef)formats.firstObject;
        if (!(r->plain377 ? plainFormat377(track,desc) : parameters(desc,bytes)) ||
#elif defined(TB_AV_READER329)
        if (formats.count != 1 || !parameters((__bridge CMFormatDescriptionRef)formats.firstObject,bytes) ||
#else
        if (formats.count != 1 || !geometry((__bridge CMFormatDescriptionRef)formats.firstObject) ||
#endif
            !proceed(r,gate)) return;
#if TB_AV_ELIGIBILITY136
        if (!observe136(r,gate,asset,track)) return;
#endif
        r->tracks = YES;
        r->status = "reader";
        NSError *error = nil;
        reader = [[AVAssetReader alloc] initWithAsset:asset error:&error];
        if (!reader || error) { r->error = error.code; return; }
        if (!proceed(r,gate)) return;
#if defined(TB_AV_READER329)
        reader.timeRange = CMTimeRangeMake(kCMTimeZero,CMTimeMake(1000,30000));
        NSDictionary *settings = @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:
                                    @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)};
#if defined(TB_AV_NATIVE389)
        if (r->plain377) settings = nil;
#endif
        AVAssetReaderTrackOutput *out = [[AVAssetReaderTrackOutput alloc] initWithTrack:track outputSettings:settings];
#else
        AVAssetReaderTrackOutput *out = [[AVAssetReaderTrackOutput alloc] initWithTrack:track outputSettings:nil];
#endif
        if (!out || ![reader canAddOutput:out] || !proceed(r,gate)) return;
        out.alwaysCopiesSampleData = NO;
        [reader addOutput:out];
#if defined(TB_AV_READER329)
        if (!r->observe(0)) { r->status = "cancelled"; return; }
        decoded329(r,reader,out,gate);
        if (halted329(r) || !proceed(r,gate)) return;
        if (!r->observe(1)) r->status = "cancelled";
#else
        readFirst(r,bytes,reader,out,gate);
#endif
    } @finally {
        if (reader.status == AVAssetReaderStatusReading) [reader cancelReading];
        [asset cancelLoading];
    }
}

#if defined(TB_AV_READER329)
#if defined(TB_AV_PLAIN377)
static NSDictionary *readSource377(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observe, BOOL plain) {
#else
NSDictionary *HD97Read329(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observe) {
#endif
    struct Read97 r = {.begin = HD97NowNS(), .deadline = deadlineNS, .status = "invalid_call",
                       .terminal = -1, .observe = observe};
#if defined(TB_AV_PLAIN377)
    r.plain377 = plain;
#endif
    uint8_t bytes[FileBytes+1];
    if (!NSThread.isMainThread && gate && observe && proceed(&r,gate)) {
        run(&r,bytes,gate);
        if (!halted329(&r)) (void)proceed(&r,gate);
    }
#if defined(TB_AV_NATIVE389)
    if (plain) return nativeReport389(&r,gate);
#endif
    return @{@"status":@(r.status), @"error":@(r.error), @"file_bytes":@(r.fileBytes),
#if defined(TB_AV_ERROR399)
             @"errors":r.errors399 ?: @[],
#endif
             @"tracks":@(r.tracks), @"markers":@(r.markers), @"ready_markers":@(r.readyMarkers),
             @"pts0_markers":@(r.pts0Markers), @"images":@(r.images), @"image":r.image ?: NSNull.null,
             @"terminal":r.terminal < 0 ? NSNull.null : @(r.terminal)};
}
#if defined(TB_AV_PLAIN377)
NSDictionary *HD97Read329(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observe) {
    return readSource377(deadlineNS,gate,observe,NO);
}

static NSDictionary *stop377(NSString *stage) {
    if ([stage isEqual:@"thermal"] || [stage isEqual:@"cancelled"] || [stage isEqual:@"deadline"])
        return @{@"status":stage};
    return @{@"status":@"exception"};
}

NSDictionary *HD97ReadPair377(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observeHEVC) {
    @try {
        uint64_t begin = HD97NowNS();
        if (NSThread.isMainThread || !gate || !observeHEVC) return stop377(nil);
        if (!begin || deadlineNS <= begin || deadlineNS-begin > 6ull*NSEC_PER_SEC)
            return stop377(@"deadline");
        NSDictionary *reader = HD97Read329(deadlineNS,gate,observeHEVC);
        NSString *stage = reader[@"status"];
        if (![stage isKindOfClass:NSString.class] || [stage isEqual:@"invalid_call"] ||
            [stage isEqual:@"exception"] || [stage isEqual:@"deadline"] ||
            [stage isEqual:@"thermal"] || [stage isEqual:@"cancelled"]) return stop377(stage);
        uint64_t split = HD97NowNS();
        if (split < begin || split >= deadlineNS) return stop377(@"deadline");
        // Only the original HEVC phase observes counters. Both controls use
        // the same stop gate. Neither is evidence of an HEVC output image.
        NSDictionary *plain = readSource377(deadlineNS,gate,^BOOL(unsigned point) {
            return point < 2;
        },YES);
        stage = plain[@"status"];
        if (![stage isKindOfClass:NSString.class] || [stage isEqual:@"invalid_call"] ||
            [stage isEqual:@"exception"] || [stage isEqual:@"deadline"] ||
            [stage isEqual:@"thermal"] || [stage isEqual:@"cancelled"]) return stop377(stage);
        uint64_t end = HD97NowNS();
        if (end < split || end >= deadlineNS) return stop377(@"deadline");
        return @{@"reader":reader, @"reader_us":@((split-begin)/1000),
                 @"plain377":plain, @"plain_us":@((end-split)/1000)};
    } @catch (NSException *exception) {
        (void)exception;
        return stop377(nil);
    }
}
#endif
#else
CMSampleBufferRef HD97CopyIDR(uint64_t deadlineNS, HD97Gate gate, NSDictionary **facts) {
    if (!facts) return NULL;
    struct Read97 r = {.begin = HD97NowNS(), .deadline = deadlineNS, .status = "invalid_call"};
    uint8_t *bytes = NULL;
    @try {
        if (!NSThread.isMainThread && gate && proceed(&r,gate)) {
            r.status = "local_file";
            bytes = malloc(FileBytes+1);
            if (bytes) {
                @autoreleasepool { run(&r,bytes,gate); }
                if (!strcmp(r.status,"ok")) (void)proceed(&r,gate);
            } else r.error = ENOMEM;
        }
    } @catch (__unused NSException *e) {
        r.status = "exception";
    }
    free(bytes);
    *facts = @{@"status":@(r.status), @"error":@(r.error), @"file_bytes":@(r.fileBytes),
#if TB_AV_ELIGIBILITY136
               @"eligibility":r.tracks ? r.eligibility : NSNull.null,
#endif
               @"tracks":@(r.tracks), @"markers":@(r.markers), @"samples":@(r.samples),
               @"packet_bytes":@(r.packetBytes), @"timing":@(r.timing)};
    if (!strcmp(r.status,"ok")) return r.sample;
    if (r.sample) CFRelease(r.sample);
    return NULL;
}
#endif
