// SPDX-License-Identifier: BSD-2-Clause-Patent
// Convert the two pinned silent MP4s to complete, verified Annex B access units.
#import "TbFrameLocal27.h"
#import <Foundation/Foundation.h>
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetTrack.h>
#import <AVFoundation/AVAssetReader.h>
#import <AVFoundation/AVAssetReaderOutput.h>
#import <CoreMedia/CoreMedia.h>
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#if CHECK27_PREVIEW_LOCAL
#include <os/lock.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#if !TB_AV_LOCAL || !__has_feature(objc_arc)
#error Requires local movie fixtures and ARC
#endif
#if TB_FRAME_LOCAL_WAKE
#if !TB_FRAME_MOTION || CHECK27_PREVIEW_LOCAL
#error The main-loop wake experiment is for the standalone motion reader only
#endif
#import <CoreFoundation/CFRunLoop.h>
#include <time.h>
#endif

enum { Frames = 30, Markers = 8 };
struct Movie {
    const uint8_t *bytes, *rgb, *alt;
    unsigned length, offset[Frames+1], crc[Frames], all;
};
#include "MovieFixtures.h"
#if TB_FRAME_REORDER
_Static_assert(sizeof reorderPTS / sizeof reorderPTS[0] == Frames &&
               sizeof reorderDTS / sizeof reorderDTS[0] == Frames, "expected two packet timelines");
#endif
_Static_assert(sizeof movies / sizeof movies[0] == 2 && sizeof filenames / sizeof filenames[0] == 2,
               "expected two local movies");

// No worker borrows the caller's output or calls its time/temperature gate.
// The worker is the sole writer. Publish complete packets under the same
// short lock used to take the snapshot on cancellation.
@interface TbFrameLocalJob : NSObject {
@public
    struct TbFrameLocal progress;
#if TB_FRAME_VERIFIED_READ
    bool preflight; // Set before dispatch. Only the worker writes the two disjoint regions.
#endif
#if TB_FRAME_LOCAL_WAKE
    CFRunLoopSourceRef wake;
#endif
#if TB_FRAME_MOTION
    // Sole worker reuses this heap allocation for both file and sample checks.
    uint8_t packet[16 * 1024];
#endif
}
@property(atomic) BOOL stopped;
@property(atomic, strong) AVURLAsset *asset;
@property(atomic, strong) AVAssetReader *reader;
@end
#if CHECK27_PREVIEW_LOCAL
// Both the reader and any detached cancellation retain the job. Keep the
// next manual start out until the last of those references has gone away.
// Keep baseline arm64 code in the iPhoneOS app. The critical sections
// cover only the count, never a reader call, a callback or a dispatch.
static os_unfair_lock jobLock = OS_UNFAIR_LOCK_INIT;
static unsigned liveJobs;
bool tb_frame_local_busy(void) {
    os_unfair_lock_lock(&jobLock);
    bool busy = liveJobs != 0;
    os_unfair_lock_unlock(&jobLock);
    return busy;
}
#endif
@implementation TbFrameLocalJob
#if CHECK27_PREVIEW_LOCAL
- (instancetype)init {
    self = [super init];
    if (self) {
        os_unfair_lock_lock(&jobLock);
        ++liveJobs;
        os_unfair_lock_unlock(&jobLock);
    }
    return self;
}
- (void)dealloc {
    os_unfair_lock_lock(&jobLock);
    --liveJobs;
    os_unfair_lock_unlock(&jobLock);
}
#endif
@end

#if TB_FRAME_LOCAL_WAKE
static void read_mark(TbFrameLocalJob *job, unsigned index) {
    job->progress.readMarks[index] = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000;
}

#if TB_FRAME_ASSET_PARTS
static void asset_mark(TbFrameLocalJob *job, unsigned index) {
    job->progress.assetMarks[index] = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000;
}
#endif

// A private, one-shot source lets the main run loop return on completion,
// independently of its timeout. It never calls the caller's gate or output.
static void handled(void *context) { (void)context; }

static void notify_done(TbFrameLocalJob *job, dispatch_group_t group, dispatch_queue_t queue) {
    dispatch_group_notify(group, queue, ^{
        @synchronized (job) {
            if (job->wake) {
                CFRunLoopSourceSignal(job->wake);
                CFRunLoopWakeUp(CFRunLoopGetMain());
            }
        }
    });
}

static void detach_wake(TbFrameLocalJob *job) {
    CFRunLoopSourceRef wake;
    @synchronized (job) {
        wake = job->wake;
        job->wake = NULL;
    }
    CFRunLoopSourceInvalidate(wake);
    CFRelease(wake);
}
#endif

#if TB_FRAME_VERIFIED_READ
enum { FileStart = 64 * 1024, AvcLength = 62960, HevcLength = 61407 };
_Static_assert(AvcLength <= FileStart && HevcLength <= FileStart &&
               FileStart + 64164u + 1 <= sizeof(((struct TbFrameLocal *)0)->data) &&
               FileStart + 62636u + 1 <= sizeof(((struct TbFrameLocal *)0)->data),
               "The Annex B result must not overlap the verified MP4 or its EOF probe");
#endif

static NSURL *verified_url(unsigned index, TbFrameLocalJob *job) {
    const struct Movie *m = &movies[index];
#if CHECK27_PREVIEW_LOCAL && TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    NSURL *dir = NSBundle.mainBundle.resourceURL;
#elif TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    NSURL *dir = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#elif TARGET_OS_OSX
    NSURL *dir = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#else
#error Requires the tablet or macOS control
#endif
    NSString *name = [NSString stringWithUTF8String:filenames[index]];
    NSURL *url = [dir URLByAppendingPathComponent:name isDirectory:NO];
#if TB_FRAME_MOTION
    if (!url.isFileURL || !url.fileSystemRepresentation || !m->bytes ||
#if TB_FRAME_REORDER
        m->length != (index ? 62636u : 64164u) || m->length >= sizeof job->progress.data ||
        m->offset[0] != (index ? 1316u : 1204u) || m->offset[Frames] != m->length) return nil;
#else
        m->length != (index ? 101798u : 123661u) || m->length >= sizeof job->progress.data ||
        m->offset[0] != (index ? 1016u : 948u) || m->offset[Frames] != m->length) return nil;
#endif
    for (unsigned n = 0; n < Frames; ++n)
        if (m->offset[n+1] <= m->offset[n] || m->offset[n+1] > m->length ||
            m->offset[n+1] - m->offset[n] >= sizeof job->packet) return nil;
#else
    uint8_t bytes[4096];
    if (!url.isFileURL || !url.fileSystemRepresentation || !m->length || m->length >= sizeof bytes ||
        !m->offset[0] || m->offset[Frames] != m->length) return nil;
#endif
    int fd = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat st;
    bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size == m->length;
    size_t used = 0;
#if TB_FRAME_MOTION
#if TB_FRAME_VERIFIED_READ
    bool eof = false;
#endif
    while (ok && !job.stopped) {
#if TB_FRAME_VERIFIED_READ
        uint8_t *chunk = job->preflight ? job->progress.data + FileStart + used : job->packet;
        ssize_t n = read(fd, chunk, MIN(1024u, m->length + 1 - used));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { ok = eof = !n; break; }
        if ((size_t)n > m->length - used || memcmp(chunk, m->bytes + used, (size_t)n)) {
#else
        ssize_t n = read(fd, job->packet, MIN(1024u, m->length + 1 - used));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { ok = !n; break; }
        if ((size_t)n > m->length - used || memcmp(job->packet, m->bytes + used, (size_t)n)) {
#endif
            ok = false;
            break;
        }
        used += (size_t)n;
    }
    close(fd);
#if TB_FRAME_VERIFIED_READ
    if (job->preflight && !eof) return nil;
#endif
    if (!ok || used != m->length) return nil;
#else
    while (ok && used <= m->length) {
        ssize_t n = read(fd, bytes + used, m->length + 1 - used);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { ok = !n; break; }
        used += (size_t)n;
    }
    close(fd);
    if (!ok || used != m->length || memcmp(bytes, m->bytes, used)) return nil;
#endif
    @synchronized (job) {
        if (job.stopped) return nil;
        job->progress.verified = m->length;
    }
    return url;
}

static bool tracks(AVURLAsset *asset, AVMediaType type, AVAssetTrack **video) {
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSArray<AVAssetTrack *> *found = nil;
    [asset loadTracksWithMediaType:type completionHandler:^(NSArray<AVAssetTrack *> *list, NSError *error) {
        if (!error) found = list;
        dispatch_semaphore_signal(done);
    }];
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 4 * NSEC_PER_SEC)) ||
        !found || found.count != (video ? 1u : 0u)) return false;
    if (video) *video = found.firstObject;
    return true;
}

static bool nal(const uint8_t *p, size_t n, unsigned codec, unsigned type) {
    if (n < 2 || (p[0] & 0x80)) return false;
    return codec ? ((p[0] >> 1) & 63) == type && (p[1] & 7) : (p[0] & 31) == type;
}

static const uint8_t start[] = {0, 0, 0, 1};
struct Prefix { uint8_t bytes[256]; size_t length; };

#if TB_FRAME_MOTION
// Parameter-set positions inside the two fixed avcC and hvcC records.
#define REORDER_PARAMETERS {{559, 590}, {575, 604, 654}}
static bool motion_prefix(unsigned index, const uint8_t *bytes, size_t size) {
#if TB_FRAME_REORDER
    static const unsigned parameter[2][3] = REORDER_PARAMETERS;
    const struct Movie *m = &movies[index];
    if (size != (index ? 87u : 42u)) return false;
#else
    static const unsigned parameter[2][3] = {{559, 590}, {575, 604, 652}};
    const struct Movie *m = &movies[index];
    if (size != (index ? 85u : 42u)) return false;
#endif
    unsigned head = 0;
    for (unsigned i = 0; i < 2 + index; ++i) {
        const unsigned pos = parameter[index][i];
        const unsigned len = ((unsigned)m->bytes[pos-2] << 8) | m->bytes[pos-1];
        if (len < 2 || len > m->offset[0] - pos || head + 4 + len > size ||
            memcmp(bytes + head, start, 4) || memcmp(bytes + head + 4, m->bytes + pos, len))
            return false;
        head += 4 + len;
    }
    return head == size;
}
#endif

static bool parameters(CMFormatDescriptionRef fmt, unsigned codec, struct Prefix *p) {
    if (!fmt || CMFormatDescriptionGetMediaType(fmt) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(fmt) != (codec ? kCMVideoCodecType_HEVC : kCMVideoCodecType_H264))
        return false;
    CMVideoDimensions dim = CMVideoFormatDescriptionGetDimensions(fmt);
    if (dim.width != 1280 || dim.height != 720) return false;
    for (unsigned i = 0; i < 2 + codec; ++i) {
        const uint8_t *bytes = NULL;
        size_t length = 0, count = 0;
        int header = 0;
        OSStatus rc = codec ?
            CMVideoFormatDescriptionGetHEVCParameterSetAtIndex(fmt, i, &bytes, &length, &count, &header) :
            CMVideoFormatDescriptionGetH264ParameterSetAtIndex(fmt, i, &bytes, &length, &count, &header);
        if (rc || !bytes || header != 4 || count != 2 + codec ||
            p->length > sizeof p->bytes - 4 || length > sizeof p->bytes - 4 - p->length ||
            !nal(bytes, length, codec, (codec ? 32 : 7) + i)) return false;
        memcpy(p->bytes + p->length, start, 4);
        memcpy(p->bytes + p->length + 4, bytes, length);
        p->length += 4 + length;
    }
#if TB_FRAME_MOTION
    return motion_prefix(codec, p->bytes, p->length);
#else
    return true;
#endif
}

// The first AVC sample repeats the SPS and PPS from the format description.
// Require byte equality, then emit only one copy. HEVC carries just the IDR.
static bool append(TbFrameLocalJob *job, const struct Prefix *prefix, unsigned codec,
                   uint8_t *bytes, unsigned size) {
    struct TbFrameLocal *r = &job->progress;
    unsigned frame = r->samples;
    size_t skip = 0;
    if (frame >= Frames || r->length > sizeof r->data) return false;
    if (frame && (prefix->length > r->length || memcmp(prefix->bytes, r->data, prefix->length))) return false;
    for (unsigned i = 0; i < (!codec && !frame ? 3u : 1u); ++i) {
        if (size - skip < 4) return false;
        uint8_t *p = bytes + skip;
        uint32_t n = ((uint32_t)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
        bool duplicate = !codec && !frame && i < 2;
#if TB_FRAME_REORDER
        // Fixed AVC/HEVC fixtures: one IDR, then alternating reference P and non-reference B.
        uint8_t header = codec ? (!frame ? 0x28 : frame & 1 ? 0x02 : 0x00) :
                         duplicate ? 0x67 + i : !frame ? 0x65 : frame & 1 ? 0x41 : 0x01;
        if (n < 2 || n > size - skip - 4 || p[4] != header || (codec && p[5] != 1)) return false;
#else
        unsigned type = duplicate ? 7 + i : frame ? 1 : codec ? 20 : 5;
        if (n > size - skip - 4 || !nal(p + 4, n, codec, type)) return false;
#endif
        memcpy(p, start, 4);
        if (!duplicate) {
            if (skip + 4 + n != size) return false;
            break;
        }
        skip += 4 + n;
    }
    if (skip && (skip != prefix->length || memcmp(bytes, prefix->bytes, skip))) return false;
    size_t head = frame ? 0 : prefix->length;
    if (head + size - skip > sizeof r->data - r->length) return false;
    @synchronized (job) {
        if (job.stopped) return false;
        if (head) memcpy(r->data, prefix->bytes, head);
        memcpy(r->data + r->length + head, bytes + skip, size - skip);
        r->length += (unsigned)(head + size - skip);
        r->payload += size;
        r->offsets[++r->samples] = r->length;
    }
    return true;
}

static bool timestamp(CMTime t, unsigned frame) {
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch && t.value >= 0 &&
           t.value <= INT64_MAX / 30 && t.value * 30 == (int64_t)t.timescale * frame;
}

#if TB_FRAME_REORDER
// In both pinned MP4s AVAssetReader reports one packet per buffer. Its edit
// timeline starts exactly one frame after the signed demux timestamps.
static bool reordered_time(CMTime pts, CMTime dts, CMTime duration, unsigned packet) {
    return packet < Frames && pts.flags == kCMTimeFlags_Valid && dts.flags == kCMTimeFlags_Valid &&
           duration.flags == kCMTimeFlags_Valid && timestamp(pts, reorderPTS[packet] + 1) &&
           timestamp(dts, reorderDTS[packet] + 1) && timestamp(duration, 1);
}

static bool reordered_buffer(CMSampleBufferRef sample, unsigned packet) {
    if (!reordered_time(CMSampleBufferGetPresentationTimeStamp(sample),
                        CMSampleBufferGetDecodeTimeStamp(sample), CMSampleBufferGetDuration(sample), packet))
        return false;
    CFArrayRef entries = CMSampleBufferGetSampleAttachmentsArray(sample, false);
    if (!entries || CFArrayGetCount(entries) != 1) return false;
    CFDictionaryRef flags = CFArrayGetValueAtIndex(entries, 0);
    if (!flags || CFGetTypeID(flags) != CFDictionaryGetTypeID()) return false;
    const void *notSync = CFDictionaryGetValue(flags, kCMSampleAttachmentKey_NotSync);
    const void *partial = CFDictionaryGetValue(flags, kCMSampleAttachmentKey_PartialSync);
    return (packet ? notSync == kCFBooleanTrue : (!notSync || notSync == kCFBooleanFalse)) &&
           (!partial || partial == kCFBooleanFalse);
}
#endif

static bool consume(CMSampleBufferRef sample, TbFrameLocalJob *job, unsigned index, unsigned *markers) {
    if (!CMSampleBufferIsValid(sample) || CMSampleBufferGetImageBuffer(sample)) return false;
    CMItemCount count = CMSampleBufferGetNumSamples(sample);
    CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
    if (!count) return !block && !CMSampleBufferGetTotalSampleSize(sample) && ++*markers <= Markers;
    const struct Movie *m = &movies[index];
    unsigned first = job->progress.samples;
    struct Prefix prefix = {0};
    if (!block || count < 1 || count > (CMItemCount)(Frames - first) ||
#if TB_FRAME_REORDER
        count != 1 || !CMSampleBufferDataIsReady(sample) || !reordered_buffer(sample, first) ||
#else
        !CMSampleBufferDataIsReady(sample) || !timestamp(CMSampleBufferGetPresentationTimeStamp(sample), first) ||
#endif
        !parameters(CMSampleBufferGetFormatDescription(sample), index, &prefix)) return false;
    size_t total = CMBlockBufferGetDataLength(block), used = 0;
    if (total != CMSampleBufferGetTotalSampleSize(sample) ||
        total != m->offset[first + count] - m->offset[first]) return false;
    for (CMItemCount i = 0; i < count; ++i) {
        unsigned frame = first + (unsigned)i;
        unsigned off = m->offset[frame], end = m->offset[frame+1];
#if TB_FRAME_MOTION
        uint8_t *bytes = job->packet;
        const size_t capacity = sizeof job->packet;
#else
        uint8_t bytes[1024];
        const size_t capacity = sizeof bytes;
#endif
        CMSampleTimingInfo info;
        if (job.stopped || end <= off || end > m->length || end-off > capacity || end-off > total-used ||
#if TB_FRAME_REORDER
            CMSampleBufferGetSampleTimingInfo(sample, i, &info) ||
            !reordered_time(info.presentationTimeStamp, info.decodeTimeStamp, info.duration, frame) ||
#else
            CMSampleBufferGetSampleTimingInfo(sample, i, &info) || !timestamp(info.presentationTimeStamp, frame) ||
#if TB_FRAME_MOTION
            !timestamp(info.duration, 1) || !timestamp(info.decodeTimeStamp, frame) ||
#endif
#endif
            CMSampleBufferGetSampleSize(sample, i) != end-off ||
            CMBlockBufferCopyDataBytes(block, used, end-off, bytes) || memcmp(bytes, m->bytes + off, end-off) ||
            !append(job, &prefix, index, bytes, end-off)) return false;
        used += end-off;
    }
    return used == total;
}

#if TB_FRAME_MOTION
// Verify the completed stream against the pinned avcC / hvcC records and
// individual MP4 samples, without embedding a second copy of the Annex B stream.
static bool motion_complete(unsigned index, const struct TbFrameLocal *r) {
    const struct Movie *m = &movies[index];
#if TB_FRAME_REORDER
    const unsigned head = index ? 87u : 42u;
    if (r->verified != m->length || r->samples != Frames || r->payload != m->length - m->offset[0] ||
        r->length != (index ? 61407u : 62960u) || r->length > sizeof r->data ||
#else
    const unsigned head = index ? 85u : 42u;
    if (r->verified != m->length || r->samples != Frames || r->payload != m->length - m->offset[0] ||
        r->length != (index ? 100867u : 122713u) || r->length > sizeof r->data ||
#endif
        r->offsets[0] || r->offsets[Frames] != r->length || !motion_prefix(index, r->data, head))
        return false;
    for (unsigned n = 0; n < Frames; ++n) {
        unsigned off = m->offset[n], size = m->offset[n+1] - off;
        unsigned begin = r->offsets[n], end = r->offsets[n+1];
        if (end <= begin || end > r->length || end - begin >= 16 * 1024 ||
            end - begin != size + (!n && index ? head : 0)) return false;
        if (!n) {
            if (end - begin <= head) return false;
            if (!index) off += head; // AVC repeats its parameter sets in the first sample.
            begin += head;
        }
        if (end - begin <= 4 || memcmp(r->data + begin, start, 4) ||
            memcmp(r->data + begin + 4, m->bytes + off + 4, end - begin - 4)) return false;
    }
    return true;
}

static void motion_counts(struct TbFrameLocal *out, const struct TbFrameLocal *r) {
    out->verified = r->verified;
    out->samples = r->samples;
    out->payload = r->payload;
    out->length = r->length;
}
#endif

#if TB_FRAME_VERIFIED_READ
// Only after verified_url read every byte and saw EOF. Parameter sets and all
// samples come from that file. Embedded arrays remain comparison targets only.
static bool unpack_verified(unsigned index, TbFrameLocalJob *job) {
    const struct Movie *m = &movies[index];
    struct TbFrameLocal *r = &job->progress;
    const unsigned limit = index ? HevcLength : AvcLength;
    if (r->verified != m->length || m->length >= sizeof r->data - FileStart ||
        m->length - m->offset[0] + (index ? 87u : 0u) != limit || limit > FileStart) return false;
    uint8_t *file = r->data + FileStart;
    static const unsigned positions[2][3] = REORDER_PARAMETERS;
    struct Prefix prefix = {0};
    for (unsigned i = 0; i < 2 + index; ++i) {
        const unsigned off = positions[index][i];
        if (off < 2 || off >= m->offset[0]) return false;
        const unsigned n = ((unsigned)file[off-2] << 8) | file[off-1];
        if (n < 2 || n > m->offset[0] - off || prefix.length + 4 + n > sizeof prefix.bytes)
            return false;
        memcpy(prefix.bytes + prefix.length, start, 4);
        memcpy(prefix.bytes + prefix.length + 4, file + off, n);
        prefix.length += 4 + n;
    }
    if (!motion_prefix(index, prefix.bytes, prefix.length)) return false;
    for (unsigned i = 0; i < Frames; ++i) {
        const unsigned off = m->offset[i], size = m->offset[i+1] - off;
        const unsigned leading = !i && index ? (unsigned)prefix.length : 0;
        // The pinned packet timeline is checked here; the actual CMSampleBuffer
        // timestamps and sync flags are checked separately by tb_frame_local.
        const int pts = !i || i == Frames-1 ? (int)i : (int)i + (i & 1 ? 1 : -1);
        if (job.stopped || reorderPTS[i] != pts || reorderDTS[i] != (int)i - 1 ||
            off > m->length || size > m->length - off || r->length > limit ||
            size + leading > limit - r->length || !append(job, &prefix, index, file + off, size))
            return false;
    }
    if (job.stopped || r->length != limit || !motion_complete(index, r)) return false;
    memset(file, 0, m->length);
    return true;
}
#endif

static bool read_local(unsigned index, TbFrameLocalJob *job) {
    NSURL *url = verified_url(index, job);
    if (!url) return false;
#if TB_FRAME_VERIFIED_READ
#if TB_FRAME_EARLY_ASSET
    // Only the first verified file visits the existing restricted constructor.
    // Do not reuse this object or consume any of its tracks before the audit.
    if (job->preflight) {
        if (!unpack_verified(index, job)) return false;
        if (index) return true;
    }
#else
    if (job->preflight) return unpack_verified(index, job);
#endif
#endif
#if TB_FRAME_LOCAL_WAKE
    read_mark(job, 1);
#endif
    NSDictionary *options = @{
        AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
        AVURLAssetOverrideMIMETypeKey:@"video/mp4", AVURLAssetAllowsCellularAccessKey:@NO,
        AVURLAssetAllowsExpensiveNetworkAccessKey:@NO, AVURLAssetAllowsConstrainedNetworkAccessKey:@NO
    };
    AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:options];
    job.asset = asset;
    AVAssetTrack *video = nil;
#if TB_FRAME_ASSET_PARTS
    asset_mark(job, 0);
#if TB_FRAME_EARLY_ASSET
    if (job->preflight) {
        const uint64_t begin = job->progress.readMarks[1], end = job->progress.assetMarks[0];
        if (!asset || job.stopped || end <= begin || end - begin > UINT32_MAX) return false;
        job->progress.earlyAssetUs = (unsigned)(end - begin);
        return true;
    }
#endif
    if (!asset || job.stopped || !tracks(asset, AVMediaTypeVideo, &video) || !video) return false;
    asset_mark(job, 1);
    if (job.stopped || !tracks(asset, AVMediaTypeAudio, NULL) || job.stopped) return false;
#else
    if (!asset || job.stopped || !tracks(asset, AVMediaTypeVideo, &video) || !video ||
        job.stopped || !tracks(asset, AVMediaTypeAudio, NULL) || job.stopped) return false;
#endif
#if TB_FRAME_LOCAL_WAKE
    read_mark(job, 2);
#endif
    NSError *error = nil;
    AVAssetReader *reader = [[AVAssetReader alloc] initWithAsset:asset error:&error];
    job.reader = reader;
    if (!reader || error || job.stopped) return false;
#if TB_FRAME_ASSET_PARTS
    asset_mark(job, 2);
#endif
    AVAssetReaderTrackOutput *out = [[AVAssetReaderTrackOutput alloc] initWithTrack:video outputSettings:nil];
    if (!out || ![reader canAddOutput:out]) return false;
    out.alwaysCopiesSampleData = NO;
    [reader addOutput:out];
#if TB_FRAME_ASSET_PARTS
    asset_mark(job, 3);
#endif
    if (job.stopped || ![reader startReading]) return false;
#if TB_FRAME_LOCAL_WAKE
    read_mark(job, 3);
#endif
    unsigned markers = 0;
    for (unsigned i = 0; i <= Frames + Markers; ++i) @autoreleasepool {
        if (job.stopped) return false;
        CMSampleBufferRef sample = [out copyNextSampleBuffer];
        if (!sample) {
            if (reader.status != AVAssetReaderStatusCompleted || job->progress.samples != Frames) return false;
#if TB_FRAME_LOCAL_WAKE
            if (job.stopped || !motion_complete(index, &job->progress)) return false;
            read_mark(job, 4);
            return true;
#elif TB_FRAME_MOTION
            return !job.stopped && motion_complete(index, &job->progress);
#else
            return true;
#endif
        }
        bool ok;
        @try { ok = consume(sample, job, index, &markers); }
        @finally { CFRelease(sample); }
        if (!ok) return false;
    }
    return false;
}

static void cancel(TbFrameLocalJob *job) {
    // Cancellation and the worker's cleanup may race. Take each object
    // exactly once and make no AVFoundation calls while holding the lock.
    AVAssetReader *reader;
    AVURLAsset *asset;
    @synchronized (job) {
        reader = job.reader;
        job.reader = nil;
        asset = job.asset;
        job.asset = nil;
    }
    if (reader.status == AVAssetReaderStatusReading) [reader cancelReading];
    [asset cancelLoading];
}

#if TB_FRAME_VERIFIED_READ
static bool read_one(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed, bool preflight) {
#else
bool tb_frame_local(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed) {
#endif
    if (!out) return false;
    memset(out, 0, sizeof *out);
#if CHECK27_PREVIEW_LOCAL
    if (NSThread.isMainThread) return false;
#endif
    if (index > 1 || !allowed || !allowed()) return false;
    @autoreleasepool {
        TbFrameLocalJob *job = [TbFrameLocalJob new];
        dispatch_group_t group = dispatch_group_create();
        dispatch_queue_t queue = dispatch_get_global_queue(QOS_CLASS_UTILITY, 0);
        if (!job || !group || !queue) return false;
#if TB_FRAME_VERIFIED_READ
        job->preflight = preflight;
#endif
#if TB_FRAME_LOCAL_WAKE
        const bool main = [NSThread isMainThread];
        if (main) {
            CFRunLoopSourceContext context = { .perform = handled };
            job->wake = CFRunLoopSourceCreate(NULL, 0, &context);
            if (!job->wake) return false;
            CFRunLoopAddSource(CFRunLoopGetMain(), job->wake, kCFRunLoopDefaultMode);
        }
#endif
        __block bool success = false;
        dispatch_group_async(group, queue, ^{
#if TB_FRAME_LOCAL_WAKE
            read_mark(job, 0);
#endif
            @autoreleasepool {
                @try { success = read_local(index, job); }
                @catch (NSException *e) { success = false; }
                @finally { cancel(job); }
            }
#if TB_FRAME_LOCAL_WAKE
            if (success) read_mark(job, 5);
#endif
        });
        // Only the original thread consults the caller's deadline. Keep the
        // main run loop alive for AVFoundation while synchronous reads run elsewhere.
#if TB_FRAME_LOCAL_WAKE
        if (main) notify_done(job, group, queue);
        bool serving = true;
#elif CHECK27_PREVIEW_LOCAL
        const bool main = false;
#else
        const bool main = [NSThread isMainThread];
#endif
        for (;;) {
            bool done = !dispatch_group_wait(group, main ? DISPATCH_TIME_NOW :
                                             dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_MSEC));
#if TB_FRAME_LOCAL_WAKE
            // The group orders the worker's six writes before this call.
            // A subsequent denial still returns counters only, never marks.
            if (done && success) read_mark(job, 6);
            bool permitted = allowed() && serving;
            if (main && (done || !permitted)) detach_wake(job);
            if (!permitted) {
#else
            if (!allowed()) {
#endif
                @synchronized (job) {
                    job.stopped = YES;
#if TB_FRAME_MOTION
                    motion_counts(out, &job->progress);
#else
                    *out = job->progress;
#endif
                }
                if (!done) dispatch_async(queue, ^{ @autoreleasepool { cancel(job); } });
                return false;
            }
            if (done) {
#if TB_FRAME_MOTION
                if (!success) { motion_counts(out, &job->progress); return false; }
#endif
#if TB_FRAME_VERIFIED_READ
                if (preflight) {
                    memset(job->progress.readMarks, 0, sizeof job->progress.readMarks);
                    memset(job->progress.assetMarks, 0, sizeof job->progress.assetMarks);
                }
#endif
                *out = job->progress;
                return success;
            }
#if TB_FRAME_LOCAL_WAKE
            if (main) {
                CFRunLoopRunResult result = CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.005, true);
                // Do not retry a stopped or empty run loop.
                serving = result == kCFRunLoopRunTimedOut || result == kCFRunLoopRunHandledSource;
            }
#else
            if (main) [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.005]];
#endif
        }
    }
}

#if TB_FRAME_VERIFIED_READ
bool tb_frame_local(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed) {
    return read_one(index, out, allowed, false);
}

bool tb_frame_verified_read(unsigned index, struct TbFrameLocal *out, TbFrameLocalGate allowed) {
    if (!out) return false;
    if (read_one(index, out, allowed, true)) return true;
    memset(out, 0, sizeof *out);
    return false;
}
#endif

#if CHECK27_PREVIEW_LOCAL
// Fixed foreground pair. Only the caller checks its gate or owns output.
// A late worker can finish cancellation using its own retained job.
bool tb_frame_local_pair(struct TbFrameLocal out[2], TbFrameLocalGate allowed) {
    if (!out) return false;
    memset(out, 0, 2 * sizeof *out);
    if (NSThread.isMainThread || !allowed || !allowed()) return false;
    @autoreleasepool {
        TbFrameLocalJob *jobs[2] = { [TbFrameLocalJob new], [TbFrameLocalJob new] };
        dispatch_group_t group = dispatch_group_create();
        dispatch_queue_t queue = dispatch_get_global_queue(QOS_CLASS_UTILITY, 0);
        if (!jobs[0] || !jobs[1] || !group || !queue) return false;
        unsigned launched = 0;
        for (unsigned i = 0; i < 2; ++i) {
            if (!allowed()) break;
            ++launched;
            TbFrameLocalJob *job = jobs[i];
            dispatch_group_async(group, queue, ^{
                @autoreleasepool {
                    @try {
                        if (!job.stopped && !read_local(i, job)) job.stopped = YES;
                    }
                    @catch (NSException *e) { job.stopped = YES; }
                    @finally { cancel(job); }
                }
            });
        }
        while (launched == 2 && allowed() && !jobs[0].stopped && !jobs[1].stopped) {
            if (!dispatch_group_wait(group, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_MSEC))) {
                if (!allowed() || jobs[0].stopped || jobs[1].stopped) return false;
                // A completed group orders both workers' final writes.
                out[0] = jobs[0]->progress;
                out[1] = jobs[1]->progress;
                return true;
            }
        }
        for (unsigned i = 0; i < 2; ++i) {
            TbFrameLocalJob *job = jobs[i];
            job.stopped = YES;
            dispatch_async(queue, ^{ @autoreleasepool { cancel(job); } });
        }
        return false;
    }
}
#endif
