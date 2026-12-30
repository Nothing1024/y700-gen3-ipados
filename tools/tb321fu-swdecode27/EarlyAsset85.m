// SPDX-License-Identifier: BSD-2-Clause-Patent
// One fixed local URL, optional asset construction, no tracks or playback.
#import "EarlyAsset85.h"
#import <AVFoundation/AVFoundation.h>
#import <CoreFoundation/CFRunLoop.h>
#import <Foundation/Foundation.h>
#import <TargetConditionals.h>
#import <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#if (!TB_SWDECODE_EARLY_ASSET && !TB_SWDECODE_LOCAL_URL) || (TB_SWDECODE_EARLY_ASSET && TB_SWDECODE_LOCAL_URL)
#error "Choose exactly one of early asset or local URL"
#endif
#if !TB_SWDECODE_PARTS || !__has_feature(objc_arc)
#error "Local file controls require the first-packet phases and ARC"
#endif

#include "EarlyAssetBytes85.h"
_Static_assert(sizeof tb_sw_early_mp4 == 116251, "Expected the fixed 1080p H.264 movie");

@interface TbEarlyAssetJob85 : NSObject {
@public
    CFRunLoopSourceRef wake;
    bool finished, success;
#if TB_SWDECODE_PIXEL_PREP121
    struct SWAsset121 timing;
#endif
}
@property(atomic) BOOL stopped;
@end
@implementation TbEarlyAssetJob85
@end

static bool active(TbEarlyAssetJob85 *job, uint64_t until_ns) {
    return !job.stopped && clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) < until_ns;
}

static NSURL *verified_url(TbEarlyAssetJob85 *job, uint64_t until_ns) {
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
    NSURL *dir = [NSURL fileURLWithPath:@"/usr/libexec" isDirectory:YES];
#elif TARGET_OS_OSX
    NSURL *dir = NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent;
#else
#error Requires the tablet or macOS control
#endif
    NSURL *url = [dir URLByAppendingPathComponent:@"tb321fu-av27-264-9bed7293171efea7.mp4" isDirectory:NO];
    if (!url.isFileURL || !url.fileSystemRepresentation || !active(job, until_ns)) return nil;
    int fd = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat st;
    bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size == (off_t)sizeof tb_sw_early_mp4;
    bool eof = false;
    size_t used = 0;
    uint8_t chunk[1024];
    while (ok && active(job, until_ns)) {
        size_t remaining = sizeof tb_sw_early_mp4 - used;
        ssize_t n = read(fd, chunk, MIN(sizeof chunk, remaining + 1));
        if (n < 0 && errno == EINTR) continue;
        if (!n) { eof = !remaining; break; }
        if (n < 0 || (size_t)n > remaining || memcmp(chunk, tb_sw_early_mp4 + used, (size_t)n)) break;
        used += (size_t)n;
    }
    return !close(fd) && eof && active(job, until_ns) ? url : nil;
}

#if TB_SWDECODE_PIXEL_PREP121
static uint64_t worker_cpu121(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) || t.tv_sec < 0 ||
        t.tv_nsec < 0 || t.tv_nsec >= 1000000000 ||
        (uint64_t)t.tv_sec > (UINT64_MAX - (uint64_t)t.tv_nsec) / 1000000000ULL)
        return UINT64_MAX;
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}
#endif

static bool construct(TbEarlyAssetJob85 *job, uint64_t until_ns) {
    NSURL *url = verified_url(job, until_ns);
    if (!url) return false;
#if TB_SWDECODE_PIXEL_PREP121
    job->timing.verified = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#endif
#if TB_SWDECODE_EARLY_ASSET
    NSDictionary *options = @{
        AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
        AVURLAssetOverrideMIMETypeKey:@"video/mp4", AVURLAssetAllowsCellularAccessKey:@NO,
        AVURLAssetAllowsExpensiveNetworkAccessKey:@NO, AVURLAssetAllowsConstrainedNetworkAccessKey:@NO
    };
    if (!active(job, until_ns)) return false;
#if TB_SWDECODE_PIXEL_PREP121
    job->timing.begin = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    job->timing.cpu_begin = worker_cpu121();
    if (!job->timing.begin || job->timing.begin >= until_ns || job.stopped) return false;
#endif
    AVURLAsset *asset = [[AVURLAsset alloc] initWithURL:url options:options];
#if TB_SWDECODE_PIXEL_PREP121
    job->timing.cpu_end = worker_cpu121();
    job->timing.end = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#endif
    if (!asset) return false;
    [asset cancelLoading];
#endif
    return active(job, until_ns);
}

static void handled(void *context) { (void)context; }

#if TB_SWDECODE_PIXEL_PREP121
bool tb_sw_early_asset121(bool (*allowed)(void *), void *context, uint64_t until_ns,
                          struct SWAsset121 *result) {
    if (!result) return false;
    *result = (struct SWAsset121){0};
#else
bool tb_sw_early_asset85(bool (*allowed)(void *), void *context, uint64_t until_ns) {
#endif
    if (!allowed || !allowed(context)) return false;
    @autoreleasepool {
        if (![NSThread isMainThread]) return false;
        TbEarlyAssetJob85 *job = [TbEarlyAssetJob85 new];
        dispatch_queue_t queue = dispatch_get_global_queue(QOS_CLASS_UTILITY, 0);
        if (!job || !queue) return false;
        CFRunLoopSourceContext source = { .perform = handled };
        CFRunLoopSourceRef wake = CFRunLoopSourceCreate(NULL, 0, &source);
        if (!wake) return false;
        job->wake = wake;
        CFRunLoopAddSource(CFRunLoopGetMain(), wake, kCFRunLoopDefaultMode);
#if TB_SWDECODE_PIXEL_PREP121
        job->timing.submitted = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#endif
        dispatch_async(queue, ^{
#if TB_SWDECODE_PIXEL_PREP121
            job->timing.entered = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#endif
            bool success = false;
            @autoreleasepool {
                @try { success = construct(job, until_ns); }
                @catch (NSException *e) { success = false; }
            }
#if TB_SWDECODE_PIXEL_PREP121
            job->timing.drained = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#endif
            // Signal only after asset cleanup. A late return sees a detached
            // wake source and cannot use the caller's gate or output.
            @synchronized (job) {
                if (job->wake) {
                    job->success = success;
                    job->finished = true;
                    CFRunLoopSourceSignal(job->wake);
                    CFRunLoopWakeUp(CFRunLoopGetMain());
                }
            }
        });
        bool ok = false;
        while (allowed(context)) {
            @synchronized (job) {
                if (job->finished) {
                    ok = job->success;
#if TB_SWDECODE_PIXEL_PREP121
                    // Only the waiting main thread touches caller-owned storage.
                    if (ok) *result = job->timing;
#endif
                    break;
                }
            }
            CFRunLoopRunResult result = CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.005, true);
            if (result != kCFRunLoopRunTimedOut && result != kCFRunLoopRunHandledSource) break;
        }
        job.stopped = YES;
        @synchronized (job) { job->wake = NULL; }
        CFRunLoopSourceInvalidate(wake);
        CFRelease(wake);
        return ok;
    }
}
