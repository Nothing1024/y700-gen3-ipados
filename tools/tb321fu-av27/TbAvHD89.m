// SPDX-License-Identifier: BSD-2-Clause-Patent
// One fixed silent clip. Keep the TbAv27 qualification and transport.
#if defined(TB_AV_FORMAT305) && (TB_AV_FORMAT305 != 1 || TB_AV_SYNC271 != 1)
#error "Slot format observations require the direct-sync counters"
#endif
#if defined(TB_AV_SYNC271) && (TB_AV_SYNC271 != 1 || TB_AV_RECORD227 != 1)
#error "Direct-sync observations require the session callback record"
#endif
#if defined(TB_AV_PORT227) && (TB_AV_PORT227 != 1 || TB_AV_ASYNC215 != 1)
#error "The single-use receipt port requires asynchronous submission"
#endif
#if defined(TB_AV_RECORD227) && (TB_AV_RECORD227 != 1 || TB_AV_PORT227 != 1)
#error "The session callback record requires the single-use receipt port"
#endif
#if defined(TB_AV_WAIT215) && (TB_AV_WAIT215 != 1 || TB_AV_SURFACE185 != 1)
#error "Waiting requires the timed 720p IOSurface request"
#endif
#if defined(TB_AV_ASYNC215) && (TB_AV_ASYNC215 != 1 || TB_AV_WAIT215 != 1)
#error "Asynchronous submission requires explicit waiting"
#endif
#if defined(TB_AV_SURFACE185) && (TB_AV_SURFACE185 != 1 || TB_AV_MAIN720145 != 1)
#error "AV surface observation requires the fixed Main 720p reader"
#endif
#if defined(TB_AV_MAIN720145) && (TB_AV_MAIN720145 != 1 || TB_AV_ELIGIBILITY136 != 1)
#error "HEVC Main 720p requires TB_AV_ELIGIBILITY136=1"
#endif
#if defined(TB_AV_ELIGIBILITY136) && (TB_AV_ELIGIBILITY136 != 1 || TB_AV_SHARED126 != 1)
#error "HEVC eligibility requires TB_AV_SHARED126=1"
#endif
#if defined(TB_AV_SHARED126) && (TB_AV_SHARED126 != 1 || TB_AV_HANDOFF109 != 1)
#error "The shared pool observation requires TB_AV_HANDOFF109=1"
#endif
#if TB_AV_HANDOFF109 && (TB_AV_HANDOFF109 != 1 || TB_AV_IDR101 != 1)
#error "Handoff counters require TB_AV_IDR101=1"
#endif
#if defined(TB_AV_ERROR399) && (TB_AV_ERROR399 != 1 || TB_AV_NATIVE389 != 1 || TB_AV_PLAIN377 != 1 || TB_AV_READER329 != 1)
#error "Numeric errors require the paired native Reader"
#endif
#if defined(TB_AV_NATIVE389) && (TB_AV_NATIVE389 != 1 || TB_AV_PLAIN377 != 1 || TB_AV_READER329 != 1)
#error "The native source comparison requires the paired Reader"
#endif
#if defined(TB_AV_PLAIN377)
#import "AvPlain377.h"
#endif
#if defined(TB_AV_PLAYER349)
#if TB_AV_PLAYER349 != 1 || defined(TB_AV_READER329)
#error "An independent player cannot run the decoded Reader"
#endif
#import "AvInput349.h"
#elif defined(TB_AV_READER329)
#import "../tb321fu-check27/HD97.h"
#elif TB_AV_IDR101
#if TB_AV_IDR101 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || TB_AV_DELIVERY92
#error "The single IDR requires the fixed HEVC input without delivery counters"
#endif
#import "../tb321fu-check27/HD97.h"
#else
#import "../tb321fu-check27/SystemHD82.h"
#endif
#if TB_AV_DELIVERY92 && (TB_AV_DELIVERY92 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1)
#error "Delivery requires the existing fixed HEVC input"
#endif
#if !TB_AV_HD89
#error "Build both the reader and this entry point with TB_AV_HD89=1"
#endif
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

static uint64_t now_ns(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

#if TB_AV_IDR101 || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
#if TB_AV_HANDOFF109 || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
#include "AvHandoff109.h"
#if defined(TB_AV_SYNC271) || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
#include "AvSync271.h"
#endif
#endif
// Preserve the original stop contract, including a stop inside pixel validation.
static const char *idr_stop(NSString *stage) {
    if (![stage isKindOfClass:NSString.class] || !stage.length ||
        [stage isEqual:@"exception"] || [stage isEqual:@"invalid_call"] ||
        [stage isEqual:@"thread"] || [stage isEqual:@"worker"] || [stage isEqual:@"missing"])
        return "reader_exception";
    if ([stage isEqual:@"clock"] || [stage isEqual:@"deadline"]) return "timeout";
    if ([stage isEqual:@"thermal"]) return "thermal";
    if ([stage isEqual:@"cancelled"]) return "snapshot";
    return NULL;
}

#if defined(TB_AV_PLAYER349)
#include "AvPlayer349.h"
#elif defined(TB_AV_READER329)
#include "AvObserve329.h"
#else
static const char *read_idr(uint64_t deadline, HD97Gate eligible, NSDictionary *__strong *row) {
    NSDictionary *reader = nil, *vt = nil;
#if TB_AV_HANDOFF109
    struct AvPoint109 points[2] = {0};
#if defined(TB_AV_SYNC271)
    struct AvSync271 sync[2] = {0};
#endif
#endif
    CMSampleBufferRef packet = NULL, image = NULL;
    uint64_t start = now_ns(), finish = 0, reader_us = 0, vt_us = 0;
    if (!start || start >= deadline || deadline - start > 6ull * NSEC_PER_SEC) return "timeout";
    @try {
        packet = HD97CopyIDR(deadline, eligible, &reader);
        finish = now_ns();
        if (finish < start || finish >= deadline) return "timeout";
        reader_us = (finish - start) / 1000;
        const char *stop = idr_stop(reader[@"status"]);
        if (stop) return stop;
        if ([reader[@"status"] isEqual:@"ok"] != (packet != NULL)) return "reader_exception";
        if (packet) {
            if (!eligible()) return "snapshot";
#if TB_AV_HANDOFF109
            stop = observe109(&points[0], deadline, &finish, eligible);
            if (stop) return stop;
#if defined(TB_AV_SYNC271)
            stop = observeSync271(&sync[0], deadline, &finish, eligible);
            if (stop) return stop;
#endif
#endif
            start = now_ns();
            if (start < finish || start >= deadline) return "timeout";
            // Borrow the reader's complete compressed sample, including its format and timing.
            image = HD97CopyVTImage(packet, deadline, eligible, &vt);
            finish = now_ns();
            if (finish < start || finish >= deadline) return "timeout";
            vt_us = (finish - start) / 1000;
            stop = idr_stop(vt[@"status"]);
            if (!stop && vt[@"pixel_status"]) stop = idr_stop(vt[@"pixel_status"]);
            if (stop) return stop;
            if ([vt[@"status"] isEqual:@"ok"] != (image != NULL) ||
                (image && (![vt[@"pixel_status"] isEqual:@"ok"] || ![vt[@"matched"] boolValue])))
                return "reader_exception";
#if TB_AV_HANDOFF109
            stop = observe109(&points[1], deadline, &finish, eligible);
            if (stop) return stop;
#if defined(TB_AV_SYNC271)
            stop = observeSync271(&sync[1], deadline, &finish, eligible);
            if (stop) return stop;
#endif
#endif
        }
    } @finally {
        if (image) CFRelease(image);
        if (packet) CFRelease(packet);
    }
    if (!eligible()) return "snapshot";
    uint64_t done = now_ns();
    if (done < finish || done >= deadline) return "timeout";
    *row = @{@"reader":reader, @"vt":vt ?: NSNull.null,
#if TB_AV_HANDOFF109
             @"handoff":@[pair109(&points[0]), pair109(&points[1])],
#if defined(TB_AV_SYNC271)
             @"sync271":@[values109(sync[0].words, SyncWords271, sync[0].present),
                          values109(sync[1].words, SyncWords271, sync[1].present)],
#if defined(TB_AV_FORMAT305)
             @"format305":@[values109(sync[0].words + SyncWords271, FormatWords305, sync[0].present),
                            values109(sync[1].words + SyncWords271, FormatWords305, sync[1].present)],
#endif
#endif
#endif
             @"reader_us":@(reader_us), @"vt_us":@(vt_us)};
#if TB_AV_HANDOFF109
    if ([vt[@"status"] isEqual:@"ok"] && !consistent109(points)) return "counters";
#if defined(TB_AV_SYNC271)
    if ([vt[@"status"] isEqual:@"ok"] && !consistentSync271(sync, points)) return "counters";
#if defined(TB_AV_FORMAT305)
    if ([vt[@"status"] isEqual:@"ok"] && !consistentFormat305(sync)) return "counters";
#endif
#endif
#endif
    return !vt ? "reader" : [vt[@"status"] isEqual:@"ok"] ? "ok" : "vt";
}
#endif

#endif

// Only this worker uses the gate. Equal timestamps are expected within a
// five-second sample period. Remember the first rejection until completion.
static const char *read_one(struct Gate initial, uint64_t deadline, NSDictionary *__strong *row) {
    __block const char *blocked = NULL;
#if TARGET_OS_IOS
    __block unsigned last = initial.t;
    BOOL (^eligible)(void) = ^BOOL {
        if (blocked) return NO;
        struct TbSample sample;
        struct Gate current;
        bool cool;
        if (!snapshot(&current, &sample, &cool) || current.t < last) blocked = "snapshot";
        else if (!cool) blocked = "thermal";
        else last = current.t;
        return !blocked;
    };
#else
    (void)initial;
    BOOL (^eligible)(void) = ^BOOL { return YES; };
#endif
    if (now_ns() >= deadline) return "timeout";
    if (!eligible()) return blocked;
#if TB_AV_IDR101 || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
#if defined(TB_AV_PLAYER349)
    const char *status = read_349(deadline, eligible, row);
#elif defined(TB_AV_READER329)
    const char *status = read_329(deadline, eligible, row);
#else
    const char *status = read_idr(deadline, eligible, row);
#endif
    // A rejection inside either HD97 step remains latched by eligible().
    if (blocked && strcmp(status, "timeout")) {
        *row = nil;
        return blocked;
    }
    return status;
#else
#if TB_AV_HD89 && TB_AV_HEVC90
    NSDictionary *raw = HDRead82Until(1, deadline, eligible);
#else
    NSDictionary *raw = HDRead82Until(0, deadline, eligible);
#endif
    NSString *stage = raw[@"stage"];
    if ([stage isEqual:@"deadline"]) return "timeout";
    if ([stage isEqual:@"thermal"]) return "thermal";
    if (blocked || [stage isEqual:@"cancelled"]) return blocked ?: "snapshot";
    if (![stage isKindOfClass:NSString.class] || [stage isEqual:@"invalid_call"]) return "reader_exception";

    // SystemHD82 includes luma160 only after checking all 14400 bytes against
    // the pinned SHA-256. Never expose the image, including on failure.
    BOOL full = [stage isEqual:@"ok"], partial = [stage isEqual:@"decoded_pts"];
    NSData *image = raw[@"luma160"];
    if ((full || partial) && (![image isKindOfClass:NSData.class] || image.length != 14400 ||
                              [raw[@"strict_timing"] boolValue] != full)) return "reader_exception";
    NSMutableDictionary *clean = [raw mutableCopy];
    [clean removeObjectForKey:@"luma160"];
    clean[@"luma_verified"] = full || partial ? @YES : @NO;
    *row = [clean copy];
    return full ? "ok" : partial ? "decoded_pts" : "reader";
#endif
}

// Dispatch time counts against the six seconds. The main thread never
// lends a result pointer to the worker or waits for a late reader to drain.
static const char *attempt(struct Gate initial, uint64_t end, NSDictionary *__strong *out) {
    const uint64_t start = now_ns();
    if (end > UINT64_MAX / NSEC_PER_MSEC || end * NSEC_PER_MSEC <= start) return "timeout";
    const uint64_t deadline = start + MIN(end * NSEC_PER_MSEC - start, 6ull * NSEC_PER_SEC);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block NSDictionary *result = nil;
    __block const char *status = NULL;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            @try {
                NSDictionary *clean = nil;
                status = read_one(initial, deadline, &clean);
                result = clean;
            } @catch (NSException *exception) {
                (void)exception;
                result = nil;
                status = "reader_exception";
            }
        }
        dispatch_semaphore_signal(done);
    });
    for (;;) {
        uint64_t t = now_ns();
        if (t < start || t >= deadline) return "timeout";
        if (!dispatch_semaphore_wait(done, DISPATCH_TIME_NOW)) {
            uint64_t finished = now_ns();
            if (finished < t || finished >= deadline) return "timeout";
            *out = result;
            return status;
        }
        NSTimeInterval slice = (double)MIN(deadline - t, 5ull * NSEC_PER_MSEC) / NSEC_PER_SEC;
        @autoreleasepool {
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:slice]];
        }
    }
}

static NSData *encode(struct Gate g, const char *status, NSDictionary *row) {
    NSDictionary *body = @{
#if defined(TB_AV_PLAYER349)
        @"platform":@PLATFORM, @"version":@24, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_ERROR399)
        @"platform":@PLATFORM, @"version":@27, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_NATIVE389)
        @"platform":@PLATFORM, @"version":@26, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_PLAIN377)
        @"platform":@PLATFORM, @"version":@25, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_READER329)
        @"platform":@PLATFORM, @"version":@23, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_FORMAT305)
        @"platform":@PLATFORM, @"version":@22, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_SYNC271)
        @"platform":@PLATFORM, @"version":@21, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_RECORD227)
        @"platform":@PLATFORM, @"version":@20, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_PORT227)
        @"platform":@PLATFORM, @"version":@19, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_ASYNC215)
        @"platform":@PLATFORM, @"version":@18, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_WAIT215)
        @"platform":@PLATFORM, @"version":@17, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_SURFACE185)
        @"platform":@PLATFORM, @"version":@16, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_MAIN720145)
        @"platform":@PLATFORM, @"version":@15, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_ELIGIBILITY136)
        @"platform":@PLATFORM, @"version":@14, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif defined(TB_AV_SHARED126)
        @"platform":@PLATFORM, @"version":@13, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif TB_AV_HANDOFF109
        @"platform":@PLATFORM, @"version":@12, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif TB_AV_IDR101
        @"platform":@PLATFORM, @"version":@11, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif TB_AV_DELIVERY92
        @"platform":@PLATFORM, @"version":@10, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#elif TB_AV_HD89 && TB_AV_HEVC90
        @"platform":@PLATFORM, @"version":@9, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#else
        @"platform":@PLATFORM, @"version":@8, @"ok":!strcmp(status, "ok") ? @YES : @NO,
#endif
        @"status":@(status), @"t":@(g.t), @"cpu_mc":@(g.cpu), @"results":row ? @[row] : @[]
    };
    NSData *data = [NSJSONSerialization dataWithJSONObject:body options:0 error:nil];
    if (!data.length || data.length >= 4095) return nil;
    NSMutableData *line = [data mutableCopy];
    [line appendBytes:"\n" length:1];
    return line;
}

int main(int argc, char **argv) {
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
        NSData *line = nil;
        @try {
            NSDictionary *row = nil;
            if (!status) status = attempt(initial, end, &row);
#if defined(TB_AV_PORT227)
            // Commit only after the last check. A stale arrival during the
            // final counter read or encoding must never escape as a good frame.
            if (status) {
                NSData *encoded = encode(initial, status, row);
                BOOL frame = [row[@"vt"] isKindOfClass:NSDictionary.class] &&
                             [row[@"vt"][@"status"] isEqual:@"ok"];
                if (encoded && (!frame || HD97PortCanPublish227())) line = encoded;
            }
#else
            if (status) line = encode(initial, status, row);
#endif
        } @catch (NSException *exception) {
            (void)exception;
        }
        if (!line) {
            status = "reader_exception";
            line = encode(initial, status, nil);
        }
        if (!line) return 1;
#if TARGET_OS_IOS
        bool sent = publish(line.bytes, line.length);
#else
        bool sent = fwrite(line.bytes, 1, line.length, stdout) == line.length;
#endif
        return sent && !strcmp(status, "ok") ? 0 : 1;
    }
}
