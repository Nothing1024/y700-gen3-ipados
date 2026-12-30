// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bounded, in-memory API checks. No web page, radio operation or network request.
#import <Foundation/Foundation.h>
#import <JavaScriptCore/JavaScriptCore.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ImageIO/ImageIO.h>
#import <Network/Network.h>
#include <TargetConditionals.h>
#include <arpa/inet.h>
#include <errno.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <time.h>
#include <unistd.h>

#if TB_APP_MTU
#if !TB_APP_SUITE || !TB_APP_PHASES
#error "MTU verification requires the timed application suite"
#endif
#include "AppMtu26.h"
#endif

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include <fcntl.h>
#include <poll.h>
#include <sys/sysctl.h>
#include "../tb321fu-gpu27/Thermal27.h"
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Physical iPadOS port or macOS control only"
#endif

enum { W = 64, H = 32, Bytes = W * H * 4, JsReference = 774368 };
#ifndef TB_APP_TEXT_STEPS
#define TB_APP_TEXT_STEPS 0
#endif
#if TB_APP_TEXT_STEPS && !TB_APP_MTU
#error "Text steps require the full timed suite"
#endif
#ifndef TB_APP_PCM
#define TB_APP_PCM 0
#endif
#if TB_APP_PCM && !TB_APP_TEXT_STEPS
#error "The numerical PCM check requires the text steps suite"
#endif
#ifndef TB_APP_RATE
#define TB_APP_RATE 0
#endif
#if TB_APP_RATE && !TB_APP_PCM
#error "Rate conversion requires the numerical PCM check"
#endif
#ifndef TB_APP_TEXT_TIMING
#define TB_APP_TEXT_TIMING 0
#endif
#if TB_APP_TEXT_TIMING && !TB_APP_RATE
#error "CoreText timing requires the rate conversion suite"
#endif
#ifndef TB_APP_PLANAR
#define TB_APP_PLANAR 0
#endif
#if TB_APP_PLANAR && !TB_APP_TEXT_TIMING
#error "Planar PCM requires the timed text suite"
#endif
#ifndef TB_APP_RESUME
#define TB_APP_RESUME 0
#endif
#if TB_APP_RESUME && !TB_APP_PLANAR
#error "Interrupted PCM conversion requires the planar PCM suite"
#endif
#ifndef TB_APP_ORIENTATION
#define TB_APP_ORIENTATION 0
#endif
#if TB_APP_ORIENTATION && (!TB_APP_TEXT_STEPS || TB_APP_PCM)
#error "JPEG orientation requires only the v8 text steps suite"
#endif
#ifndef TB_APP_EARLY_REPEAT
#define TB_APP_EARLY_REPEAT 0
#endif
#if TB_APP_EARLY_REPEAT && (TB_APP_EARLY_REPEAT != 1 || TB_APP_ORIENTATION != 1)
#error "The 55-second follow-up requires the complete v14 suite"
#endif
#if TB_APP_TEXT_PROFILE && (TB_APP_TEXT_PROFILE != 1 || TB_APP_POWER_STATE != 1 || \
                            TB_APP_IMAGE_PAIR || TB_APP_IMAGE_EAGER || TB_APP_PCM || TB_APP_RATE || \
                            TB_APP_TEXT_TIMING || TB_APP_PLANAR || TB_APP_RESUME)
#error "CoreText profiling requires the v16 power suite without the PCM or image extensions"
#endif
#if TB_APP_JPEG420
#if TB_APP_JPEG420 != 1 || TB_APP_POWER_STATE != 1 || TB_APP_IMAGE_PAIR || TB_APP_IMAGE_EAGER || \
    TB_APP_HEIC_RGB || TB_APP_TEXT_PROFILE || TB_APP_PCM || TB_APP_RATE || TB_APP_PLANAR || \
    TB_APP_TEXT_TIMING || TB_APP_RESUME
#error "JPEG 4:2:0 requires the unextended v16 power state suite"
#endif
__attribute__((used)) static const char jpeg420_marker[] = "TB321FU_APP_JPEG420_102";
#endif
#if TB_APP_APNG
#if TB_APP_APNG != 1 || TB_APP_POWER_STATE != 1 || TB_APP_IMAGE_PAIR || TB_APP_IMAGE_EAGER || \
    TB_APP_HEIC_RGB || TB_APP_TEXT_PROFILE || TB_APP_PCM || TB_APP_RATE || TB_APP_PLANAR || \
    TB_APP_TEXT_TIMING || TB_APP_RESUME || TB_APP_JPEG420
#error "APNG requires the unextended v16 power state suite"
#endif
__attribute__((used)) static const char apng_marker[] = "TB321FU_APP_APNG_114";
#endif
#if defined(TB_APP_USAGE320)
#if TB_APP_USAGE320 != 1 || TB_APP_USAGE291 != 1
#error "Early self usage observation requires the full v25 suite"
#endif
__attribute__((used)) static const char first_usage_marker[] = "TB321FU_APP_USAGE_320";
#endif
#if defined(TB_APP_USAGE291)
#if TB_APP_USAGE291 != 1 || TB_APP_IRQ_OBSERVE157 != 1
#error "Self usage observation requires the v24 joint CPU suite"
#endif
__attribute__((used)) static const char usage_marker[] = "TB321FU_APP_USAGE_291";
#endif
#if TB_APP_IRQ_OBSERVE157
#if TB_APP_IRQ_OBSERVE157 != 1 || TB_APP_CPU_EVENTS != 1
#error "Joint observation requires the v23 app events suite"
#endif
__attribute__((used)) static const char joint_marker[] = "TB321FU_APP_IRQ_OBSERVE_157";
#endif
#if TB_APP_CPU_EVENTS
#if TB_APP_CPU_EVENTS != 1 || TB_APP_APNG != 1
#error "CPU events require the v22 APNG suite"
#endif
__attribute__((used)) static const char cpu_events_marker[] = "TB321FU_APP_CPU_EVENTS_115";
#endif
#if TB_APP_HEIC_RGB && (TB_APP_HEIC_RGB != 1 || TB_APP_IMAGE_PAIR != 1 || TB_APP_IMAGE_EAGER || TB_APP_TEXT_PROFILE)
#error "HEIC RGB replaces the HEIC draw check in the v17 image pair only"
#endif
#if TB_APP_IMAGE_EAGER && (TB_APP_IMAGE_EAGER != 1 || TB_APP_IMAGE_PAIR != 1)
#error "Immediate HEIC decoding requires the complete image pair"
#endif
#if TB_APP_IMAGE_PAIR && (TB_APP_IMAGE_PAIR != 1 || TB_APP_POWER_STATE != 1)
#error "Static image checks require the complete power state suite"
#endif
#if TB_APP_POWER_STATE
#if TB_APP_POWER_STATE != 1 || TB_APP_EARLY_REPEAT != 1 || TB_APP_TEXT_STEPS != 1 || \
    TB_APP_MTU != 1 || TB_APP_PHASES != 1 || TB_APP_SUITE != 1
#error "Read-only power samples require the complete v15 follow-up"
#endif
#include "AppPowerState56.h"
#endif
struct Path {
    const char *state;
    unsigned callbacks;
    bool wifi, v4, v6, dns;
};
struct Interface {
    const char *state;
    bool up, running, v4, v6;
};
struct Observation {
    unsigned t, cpu;
    struct Path path;
    struct Interface en0;
#if TARGET_OS_IOS && TB_APP_POWER_STATE
    struct TbSample anchor;
#endif
};
struct Capacity {
    const char *status;
    uint64_t totalMiB, availableMiB;
#if TB_APP_APNG
    bool read_only;
#endif
};
struct Media {
    const char *status;
    int error;
    bool available;
    unsigned type, flags;
};
struct Result {
    unsigned js, rawChecked, rawErrors, pngBytes, pngChecked, pngErrors;
    unsigned jpegChecked, jpegErrors, jpegMaxError;
    struct Capacity capacity;
    struct Media media;
#if TB_APP_MTU
    struct AppMtu mtu;
#endif
    struct Observation first, late;
};

#if TARGET_OS_IOS
// Use the same CRC, freshness and GPU limits as the Metal check. Also require
// a valid and cool CPU, normal governor operation and safe battery if present.
static const char *qualify(struct Observation *r, bool late, uint64_t deadline)
{
    // v15 keeps the same freshness and thermal gates. Only move the
    // second observation into the existing first window, before the busy period.
#if TB_APP_EARLY_REPEAT
    enum { followStart = 55, followEnd = 55, followElapsed = 57000 };
#else
    enum { followStart = 75, followEnd = 80, followElapsed = 82000 };
#endif
    struct TbSample prev = {0};
    for (unsigned attempt = 0; attempt < 260 && clock_gettime_nsec_np(CLOCK_MONOTONIC) < deadline;
         ++attempt, usleep(250000)) {
        uint32_t data[3][64];
        size_t size = sizeof data;
        struct TbSample sample;
        if (sysctlbyname("kern.tb321fu.snapshot27", data, &size, NULL, 0) ||
            !tb_sample(data, size, &sample)) continue;
        const uint32_t *p = data[0], *aux = data[1];
        if (sample.t > 85 || sample.t < prev.t || (late && (sample.t > followEnd || sample.elapsed > followElapsed))) break;
        const bool fresh = tb_fresh(prev, sample) && sample.t == prev.t + 5 &&
                           sample.elapsed - prev.elapsed <= 7000;
        prev = sample;
        if (late && sample.t == followEnd && !fresh) break;
        const unsigned first = TB_APP_TEXT_STEPS ? 45u : 35u;
        if (!fresh || sample.t < (late ? followStart : first) || (sample.t > 55 && sample.t < 75)) continue;
        const uint32_t cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
        bool safe = cpu && cpu < 80000 && tb_cool(sample) && sample.gpu > 0 &&
                    !aux[50] && aux[52] == 100 &&
                    (!(p[34] & 4) || (p[37] && p[37] < 43000));
        if (!safe && late && sample.t == followEnd) break;
        if (!safe && sample.t < 85) continue;
        r->t = sample.t;
        r->cpu = cpu;
#if TB_APP_POWER_STATE
        if (late) r->anchor = sample;
#endif
        return safe ? NULL : "thermal";
    }
    return "snapshot";
}

static bool publish_once(const char *line, size_t n)
{
    const struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43275), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int fd = -1, listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t len = sizeof peer;
    if (!fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (const struct sockaddr *)&address, sizeof address) && !listen(listener, 1)) {
        struct pollfd pending = {.fd = listener, .events = POLLIN};
        if (poll(&pending, 1, 10000) == 1 && (pending.revents & POLLIN))
            fd = accept(listener, (struct sockaddr *)&peer, &len);
    }
    close(listener);
    if (fd < 0) return false;
    size_t sent = 0;
    if (len == sizeof peer && peer.sin_family == AF_INET &&
        peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK)) {
        while (sent < n) {
            ssize_t step = send(fd, line + sent, n - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
            if (step <= 0) break;
            sent += (size_t)step;
        }
    }
    close(fd);
    return sent == n;
}
#endif

// No JS bindings or host objects are installed. Verify parsing, Unicode
// iteration, typed-array writes and an exact integer reduction.
static unsigned javascript(void)
{
    static const char script[] =
        "(() => { const s = JSON.parse('{\"w\":64,\"h\":32,\"label\":\"中😀\"}');"
        "if (s.label.length !== 3 || Array.from(s.label).length !== 2) return 0;"
        "const a = new Uint8Array(s.w * s.h);"
        "for (let i = 0; i < a.length; ++i) a[i] = 17*(i%s.w) + 13*Math.floor(i/s.w);"
        "return a.reduce((n, x, i) => n+x*(1+(i%s.w)%5), 0); })()";
    JSGlobalContextRef context = JSGlobalContextCreate(NULL);
    if (!context) return 0;
    unsigned result = 0;
    JSStringRef text = JSStringCreateWithUTF8CString(script);
    if (text) {
        JSValueRef exception = NULL;
        JSValueRef value = JSEvaluateScript(context, text, NULL, NULL, 1, &exception);
        if (!exception && value && JSValueIsNumber(context, value)) {
            double n = JSValueToNumber(context, value, &exception);
            if (!exception && n > 0 && n <= UINT32_MAX && n == (unsigned)n) result = (unsigned)n;
        }
        JSStringRelease(text);
    }
    JSGlobalContextRelease(context);
    return result;
}

static unsigned check_pixels(const uint8_t *bytes)
{
    unsigned errors = 0;
    for (unsigned y = 0; y < H; ++y)
        for (unsigned x = 0; x < W; ++x) {
            // Row zero in the backing store contains the highest Quartz y.
            const bool right = x >= W / 2, top = y < H / 2;
            const uint8_t expected[4] = {right == top ? 255 : 0, right ? 255 : 0,
                                         top && !right ? 255 : 0, 255};
            for (unsigned c = 0; c < 4; ++c)
                errors += bytes[(y * W + x) * 4 + c] != expected[c];
        }
    return errors;
}

static void graphics(struct Result *r)
{
    uint8_t raw[Bytes] = {0}, output[Bytes] = {0};
    CGColorSpaceRef color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!color) return;
    const CGBitmapInfo format = kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big;
    CGContextRef ctx = CGBitmapContextCreate(raw, W, H, 8, W * 4, color, format);
    CGContextRef decoded = CGBitmapContextCreate(output, W, H, 8, W * 4, color, format);
    CGImageRef image = NULL, roundtrip = NULL;
    CGImageDestinationRef dst = NULL;
    CGImageSourceRef src = NULL;
    CFMutableDataRef png = CFDataCreateMutable(NULL, 0);
    if (!ctx || !decoded || !png) goto cleanup;
    CGContextSetBlendMode(ctx, kCGBlendModeCopy);
    const unsigned colors[4][3] = {{1,0,0}, {0,1,0}, {0,0,1}, {1,1,0}};
    for (unsigned i = 0; i < 4; ++i) {
        CGContextSetRGBFillColor(ctx, colors[i][0], colors[i][1], colors[i][2], 1);
        CGContextFillRect(ctx, CGRectMake((i % 2)*W/2, (i / 2)*H/2, W/2, H/2));
    }
    CGContextFlush(ctx);
    r->rawErrors = check_pixels(raw);
    r->rawChecked = Bytes;
    image = CGBitmapContextCreateImage(ctx);
    dst = CGImageDestinationCreateWithData(png, CFSTR("public.png"), 1, NULL);
    if (!image || !dst) goto cleanup;
    CGImageDestinationAddImage(dst, image, NULL);
    if (!CGImageDestinationFinalize(dst) || CFDataGetLength(png) < 8 ||
        memcmp(CFDataGetBytePtr(png), "\x89PNG\r\n\x1a\n", 8)) goto cleanup;
    r->pngBytes = (unsigned)CFDataGetLength(png);
    src = CGImageSourceCreateWithData(png, NULL);
    if (!src || CGImageSourceGetCount(src) != 1 || !CGImageSourceGetType(src) ||
        !CFEqual(CGImageSourceGetType(src), CFSTR("public.png"))) goto cleanup;
    roundtrip = CGImageSourceCreateImageAtIndex(src, 0, NULL);
    if (!roundtrip || CGImageGetWidth(roundtrip) != W || CGImageGetHeight(roundtrip) != H)
        goto cleanup;
    CGContextSetBlendMode(decoded, kCGBlendModeCopy);
    CGContextDrawImage(decoded, CGRectMake(0, 0, W, H), roundtrip);
    CGContextFlush(decoded);
    r->pngErrors = check_pixels(output);
    r->pngChecked = Bytes;
cleanup:
    if (roundtrip) CGImageRelease(roundtrip);
    if (src) CFRelease(src);
    if (dst) CFRelease(dst);
    if (image) CGImageRelease(image);
    if (png) CFRelease(png);
    if (decoded) CGContextRelease(decoded);
    if (ctx) CGContextRelease(ctx);
    CGColorSpaceRelease(color);
}

// The test reconstructs this baseline JFIF from eight flat YCbCr tiles, 4:4:4,
// one DC coefficient per block. This fixture does not depend on the PNG encoder.
enum { JpegW = 32, JpegH = 16, JpegTolerance = 3 };
static const uint8_t synthetic_jpeg[] = {
    0xff,0xd8,0xff,0xe0,0x00,0x10,0x4a,0x46,0x49,0x46,0x00,0x01,0x01,0x00,0x00,0x01,
    0x00,0x01,0x00,0x00,0xff,0xdb,0x00,0x43,0x00,0x08,0x08,0x08,0x08,0x08,0x08,0x08,
    0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,
    0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,
    0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,
    0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0x08,0xff,0xc0,0x00,0x11,0x08,0x00,0x10,
    0x00,0x20,0x03,0x01,0x11,0x00,0x02,0x11,0x00,0x03,0x11,0x00,0xff,0xc4,0x00,0x2e,
    0x00,0x00,0x00,0x00,0x09,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,
    0x00,0x00,0x01,0x02,0x03,0x04,0x05,0x06,0x07,0x08,0x10,0x01,0x00,0x00,0x00,0x00,
    0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0xff,0xda,0x00,0x0c,
    0x03,0x01,0x00,0x02,0x00,0x03,0x00,0x00,0x3f,0x00,0x73,0xe0,0x01,0xba,0x28,0xcd,
    0xc1,0xb7,0x3c,0x43,0x99,0x3c,0xd3,0x2e,0x6b,0x8c,0x09,0xd7,0x95,0x66,0x48,0xfe,
    0x4f,0x14,0xce,0x14,0x87,0x40,0x7c,0x84,0x53,0xc4,0x7f,0xff,0xd9,
};
static const uint8_t jpeg_rgb[8][3] = {
    {32,32,32}, {169,60,40}, {81,164,216}, {222,222,222},
    {132,202,18}, {184,66,188}, {16,108,105}, {211,163,187},
};

static void jpeg(struct Result *r)
{
    uint8_t output[JpegW * JpegH * 4] = {0};
    CFDataRef data = CFDataCreateWithBytesNoCopy(NULL, synthetic_jpeg, sizeof synthetic_jpeg, kCFAllocatorNull);
    CGImageSourceRef source = data ? CGImageSourceCreateWithData(data, NULL) : NULL;
    CGImageRef image = NULL;
    CGColorSpaceRef color = NULL;
    CGContextRef target = NULL;
    if (!source || CGImageSourceGetCount(source) != 1 || !CGImageSourceGetType(source) ||
        !CFEqual(CGImageSourceGetType(source), CFSTR("public.jpeg"))) goto done;
    image = CGImageSourceCreateImageAtIndex(source, 0, NULL);
    if (!image || CGImageGetWidth(image) != JpegW || CGImageGetHeight(image) != JpegH ||
        CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete) goto done;
    color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!color) goto done;
    target = CGBitmapContextCreate(output, JpegW, JpegH, 8, JpegW * 4, color,
                                  kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!target) goto done;
    CGContextSetBlendMode(target, kCGBlendModeCopy);
    CGContextDrawImage(target, CGRectMake(0, 0, JpegW, JpegH), image);
    CGContextFlush(target);
    for (unsigned y = 0; y < JpegH; ++y) {
        for (unsigned x = 0; x < JpegW; ++x) {
            const uint8_t *expected = jpeg_rgb[(y / 8) * 4 + x / 8];
            const uint8_t *pixel = output + (y * JpegW + x) * 4;
            unsigned peak = 0;
            for (unsigned c = 0; c < 4; ++c) {
                unsigned error = (unsigned)abs(pixel[c] - (c == 3 ? 255 : expected[c]));
                if (error > peak) peak = error;
            }
            if (peak > r->jpegMaxError) r->jpegMaxError = peak;
            r->jpegErrors += peak > JpegTolerance;
            ++r->jpegChecked;
        }
    }
done:
    if (target) CGContextRelease(target);
    if (color) CGColorSpaceRelease(color);
    if (image) CGImageRelease(image);
    if (source) CFRelease(source);
    if (data) CFRelease(data);
}

static uint64_t rounded_mib(uint64_t bytes)
{
    const uint64_t unit = 1ull << 20;
    return bytes / unit + (bytes % unit >= unit / 2);
}

static struct Capacity capacity(void)
{
    // Use aggregate capacity and (for v22) the read-only bit, never names or identifiers.
    struct statfs stats;
    struct Capacity unavailable = {.status = "unavailable"};
    if (statfs("/private/var", &stats)) return unavailable;
    const uint64_t size = stats.f_bsize, total = stats.f_blocks, available = stats.f_bavail;
    if (!size || !total || available > total || total > UINT64_MAX / size) return unavailable;
    const uint64_t totalMiB = rounded_mib(total * size);
    if (!totalMiB) return unavailable;
#if TB_APP_APNG
    return (struct Capacity){.status = "ok", .totalMiB = totalMiB,
                             .availableMiB = rounded_mib(available * size),
                             .read_only = (stats.f_flags & MNT_RDONLY) != 0};
#else
    return (struct Capacity){.status = "ok", .totalMiB = totalMiB,
                             .availableMiB = rounded_mib(available * size)};
#endif
}

// A path update tests the user-facing API. It neither scans nor connects.
// All callbacks and the readback run on one queue. The block owns its state
// even when a late cancellation races a timeout.
static struct Path observe_path(void)
{
    nw_path_monitor_t monitor = nw_path_monitor_create_with_type(nw_interface_type_wifi);
    if (!monitor) return (struct Path){.state = "unavailable"};
    dispatch_queue_t queue = dispatch_queue_create("tb321fu.app.path", DISPATCH_QUEUE_SERIAL);
    dispatch_semaphore_t first = dispatch_semaphore_create(0);
    __block struct Path latest = {.state = "timeout"};
    nw_path_monitor_set_queue(monitor, queue);
    nw_path_monitor_set_update_handler(monitor, ^(nw_path_t path) {
        switch (nw_path_get_status(path)) {
        case nw_path_status_satisfied: latest.state = "satisfied"; break;
        case nw_path_status_unsatisfied: latest.state = "unsatisfied"; break;
        case nw_path_status_satisfiable: latest.state = "satisfiable"; break;
        default: latest.state = "invalid"; break;
        }
        latest.wifi = nw_path_uses_interface_type(path, nw_interface_type_wifi);
        latest.v4 = nw_path_has_ipv4(path);
        latest.v6 = nw_path_has_ipv6(path);
        latest.dns = nw_path_has_dns(path);
        if (++latest.callbacks == 1) dispatch_semaphore_signal(first);
    });
    nw_path_monitor_start(monitor);
    const long waitStatus = dispatch_semaphore_wait(first, dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC));
    nw_path_monitor_cancel(monitor);
    // An update already executing can finish after the first wait expired.
    if (waitStatus != 0) return (struct Path){.state = "timeout"};
    __block struct Path copy;
    dispatch_sync(queue, ^{ copy = latest; });
    return copy;
}

// Only inspect the flags and unicast address families of en0. Do not inspect
// AF_LINK data or retain, format or send addresses or interface identifiers.
static struct Interface observe_en0(void)
{
    struct ifaddrs *list = NULL;
    if (getifaddrs(&list)) return (struct Interface){.state = "unavailable"};
    struct Interface result = {.state = "absent"};
    for (const struct ifaddrs *p = list; p; p = p->ifa_next) {
        if (!p->ifa_name || strcmp(p->ifa_name, "en0")) continue;
        result.state = "present";
        result.up = (p->ifa_flags & IFF_UP) != 0;
        result.running = (p->ifa_flags & IFF_RUNNING) != 0;
        const struct sockaddr *sa = p->ifa_addr;
        if (!sa || sa->sa_len < 2) continue;
        if (sa->sa_family == AF_INET && sa->sa_len >= sizeof(struct sockaddr_in)) {
            const uint32_t a = ntohl(((const struct sockaddr_in *)sa)->sin_addr.s_addr);
            const unsigned first = a >> 24;
            if (first && first != 127 && first < 224 && !IN_LINKLOCAL(a)) result.v4 = true;
        } else if (sa->sa_family == AF_INET6 && sa->sa_len >= sizeof(struct sockaddr_in6)) {
            const struct in6_addr *a = &((const struct sockaddr_in6 *)sa)->sin6_addr;
            if (!IN6_IS_ADDR_UNSPECIFIED(a) && !IN6_IS_ADDR_LOOPBACK(a) &&
                !IN6_IS_ADDR_LINKLOCAL(a) && !IN6_IS_ADDR_SITELOCAL(a) &&
                !IN6_IS_ADDR_MULTICAST(a) && !IN6_IS_ADDR_V4COMPAT(a) &&
                !IN6_IS_ADDR_V4MAPPED(a)) result.v6 = true;
        }
    }
    if (list) freeifaddrs(list);
    return result;
}

static void observe(struct Observation *sample)
{
    sample->path = observe_path();
    sample->en0 = observe_en0();
}

// Darwin's public net/if_media.h masks are absent from the iPhoneOS 27.3 SDK.
// Check them on the Mac control and keep the device wire format identical.
enum { TypeMask = 0xe0, WifiType = 0x80, StatusMask = 3 };
#if TARGET_OS_OSX
#include <net/if_media.h>
_Static_assert(TypeMask == IFM_NMASK && WifiType == IFM_IEEE80211 &&
               StatusMask == (IFM_AVALID | IFM_ACTIVE), "unexpected Darwin media constants");
#endif
_Static_assert(sizeof(struct ifmediareq) == 44 && offsetof(struct ifmediareq, ifm_ulist) == 36 &&
               sizeof(int) == 4, "unexpected 64-bit ifmediareq layout");

static struct Media read_media(int fd)
{
    struct ifmediareq query = {.ifm_name = "en0"};
    if (ioctl(fd, SIOCGIFMEDIA, &query) < 0)
        return (struct Media){.status = "query_error", .error = errno};
    if (query.ifm_count < 0) return (struct Media){.status = "invalid_count"};
    if (!query.ifm_count) return (struct Media){.status = "empty"};
    if (query.ifm_count != 1) return (struct Media){.status = "not_single"};

    // Keep the sentinel in the Wi-Fi media family so XNU's compatibility
    // conversion of Ethernet words cannot masquerade as a driver write.
    const int sentinel = query.ifm_current == 0x40000080 ? 0x50000080 : 0x40000080;
    int word = sentinel;
    struct ifmediareq list = {.ifm_name = "en0", .ifm_count = 1, .ifm_ulist = &word};
    if (ioctl(fd, SIOCGIFMEDIA, &list) < 0)
        return (struct Media){.status = "list_error", .error = errno};
    if (list.ifm_count != 1) return (struct Media){.status = "count_changed"};
    const unsigned type = list.ifm_current & TypeMask;
    const char *status = word == sentinel ? "unfilled" :
                         word != list.ifm_current ? "mismatch" :
                         type != WifiType ? "other_type" : "ok";
    return (struct Media){.status = status, .available = true, .type = type,
                          .flags = list.ifm_status & StatusMask};
}

// An unbound ioctl descriptor only. No connection, packet or interface change.
static struct Media observe_media(struct Result *r)
{
    const bool present = !strcmp(r->first.en0.state, "present");
    int fd = present ? socket(AF_INET, SOCK_DGRAM, 0) : -1;
    if (fd < 0) {
        struct Media missing = {.status = present ? "socket_error" : "unavailable",
                                .error = present ? errno : 0};
#if TB_APP_MTU
        r->mtu = (struct AppMtu){.status = missing.status, .error = missing.error};
#endif
        return missing;
    }
    const struct Media media = read_media(fd);
#if TB_APP_MTU
    r->mtu = read_mtu(fd);
#endif
    close(fd);
    return media;
}

static const char *probe(struct Result *r)
{
    r->js = javascript();
    graphics(r);
    jpeg(r);
    r->capacity = capacity();
    observe(&r->first);
    r->media = observe_media(r);
    if (r->js != JsReference) return "js";
    if (r->rawChecked != Bytes || r->rawErrors) return "rgba";
    if (r->pngChecked != Bytes || r->pngErrors) return "png";
    if (r->jpegChecked != JpegW * JpegH || r->jpegErrors) return "jpeg";
    if (!r->first.path.callbacks || !strcmp(r->first.path.state, "invalid")) return "path";
    if (!strcmp(r->first.en0.state, "unavailable")) return "interface";
    return "ok";
}

static const char *boolean(bool value) { return value ? "true" : "false"; }

#if TB_APP_SUITE
#include "AppSuite27.h"
#if TB_APP_ORIENTATION && !TB_APP_POWER_STATE
enum { Version = TB_APP_EARLY_REPEAT ? 15 : 14, LineLimit = 4096 };
#elif defined(TB_APP_USAGE320)
enum { Version = 26, LineLimit = 4095 };
#elif defined(TB_APP_USAGE291)
enum { Version = 25, LineLimit = 4095 };
#elif TB_APP_IRQ_OBSERVE157
enum { Version = 24, LineLimit = 4095 };
#elif TB_APP_CPU_EVENTS
enum { Version = 23, LineLimit = 4095 };
#elif TB_APP_APNG
enum { Version = 22, LineLimit = 4095 };
#elif TB_APP_JPEG420
enum { Version = 21, LineLimit = 4096 };
#elif TB_APP_HEIC_RGB
enum { Version = 20, LineLimit = 4096 };
#elif TB_APP_TEXT_PROFILE
enum { Version = 19, LineLimit = 4096 };
#elif TB_APP_IMAGE_EAGER
enum { Version = 18, LineLimit = 4096 };
#elif TB_APP_IMAGE_PAIR
enum { Version = 17, LineLimit = 4096 };
#elif TB_APP_POWER_STATE
enum { Version = 16, LineLimit = 4096 };
#elif TB_APP_MTU
enum { Version = 7 + TB_APP_TEXT_STEPS + TB_APP_PCM + TB_APP_RATE + TB_APP_TEXT_TIMING + TB_APP_PLANAR + TB_APP_RESUME,
       LineLimit = 4096 };
#elif TB_APP_PHASES
enum { Version = 6, LineLimit = 4096 };
#else
enum { Version = 5, LineLimit = 4096 };
#endif
#else
enum { Version = 4, LineLimit = 2048 };
#endif

static bool fields(char *buffer, size_t size, const struct Observation *sample)
{
    const struct Path p = sample->path;
    const struct Interface link = sample->en0;
    const int n = snprintf(buffer, size,
        "\"t\":%u,\"cpu_mc\":%u,\"path\":\"%s\",\"callbacks\":%u,\"uses_wifi\":%s,"
        "\"ipv4\":%s,\"ipv6\":%s,\"dns\":%s,\"en0\":\"%s\",\"en0_up\":%s,"
        "\"en0_running\":%s,\"en0_ipv4\":%s,\"en0_ipv6\":%s",
        sample->t, sample->cpu, p.state, p.callbacks, boolean(p.wifi), boolean(p.v4),
        boolean(p.v6), boolean(p.dns), link.state, boolean(link.up), boolean(link.running),
        boolean(link.v4), boolean(link.v6));
    return n > 0 && (size_t)n < size;
}

int main(int argc, char **argv)
{
    struct Result r = {.first = {.path = {.state = "skipped"}, .en0 = {.state = "skipped"}},
                       .capacity = {.status = "skipped"}, .media = {.status = "skipped"}};
#if TB_APP_MTU
    r.mtu.status = "skipped";
#endif
    const char *status = NULL;
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(79);
    // Both windows share one deadline. Leave room for the final two-second
    // callback and ten-second loopback listener within the process alarm.
    const uint64_t deadline = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 65ull * NSEC_PER_SEC;
    status = qualify(&r.first, false, deadline);
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(10);
#endif
    @autoreleasepool {
        if (!status) status = probe(&r);
        const char *extra = "";
#if TB_APP_SUITE
        struct AppSuite suite = {.sql = "skipped", .text = "skipped", .pdf = "skipped"};
#if TB_APP_PHASES
        struct AppPhase phases[3] = {0};
        dispatch_group_t workers = dispatch_group_create();
#endif
        if (strcmp(status, "thermal") && strcmp(status, "snapshot")) {
            uint64_t cap = UINT64_MAX;
#if TARGET_OS_IOS
            // Reserve the final ten-second listener and one second of slack.
            cap = deadline + 3ull * NSEC_PER_SEC;
#endif
#if TB_APP_PHASES
            suite = run_phases(cap, r.first.t >= 75, phases, workers);
#else
            uint64_t until = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 750ull * NSEC_PER_MSEC;
            suite = run_suite(until < cap ? until : cap);
#endif
        }
#if TB_APP_APNG
        char suiteData[1536];
#elif TB_APP_TEXT_PROFILE || TB_APP_JPEG420
        char suiteData[1280];
#elif TB_APP_IMAGE_EAGER || TB_APP_HEIC_RGB
        char suiteData[1536];
#elif TB_APP_IMAGE_PAIR
        char suiteData[1408];
#else
        char suiteData[TB_APP_RESUME ? 1664 : TB_APP_PLANAR ? 1536 : TB_APP_TEXT_TIMING ? 1280 : TB_APP_RATE ? 1152 :
                       TB_APP_PCM || TB_APP_ORIENTATION ? 1024 : 768];
#endif
        if (!suite_fields(suiteData, sizeof suiteData, &suite)) return 1;
#if TB_APP_PHASES
        if (!append_phases(suiteData, sizeof suiteData, phases)) return 1;
#endif
#if TB_APP_MTU
        if (!append_mtu(suiteData, sizeof suiteData, &r.mtu)) return 1;
#if TB_APP_TEXT_STEPS
        size_t used = strlen(suiteData);
        int count = snprintf(suiteData + used, sizeof suiteData - used, ",\"text_steps\":%u",
                             atomic_load(&suite.text_steps));
        if (count <= 0 || (size_t)count >= sizeof suiteData - used) return 1;
#if TB_APP_ORIENTATION
        if (!append_orientation(suiteData, sizeof suiteData, &suite.orientation)) return 1;
#if TB_APP_TEXT_PROFILE
        if (!append_text_timing(suiteData, sizeof suiteData, &suite.text_timing)) return 1;
#endif
#endif
#if TB_APP_JPEG420
        if (!append_jpeg420(suiteData, sizeof suiteData, &suite.jpeg420)) return 1;
#endif
#if TB_APP_APNG
        if (!append_apng(suiteData, sizeof suiteData, &suite.apng, &r.capacity)) return 1;
#endif
#if TB_APP_IMAGE_PAIR
        if (!append_image69(suiteData, sizeof suiteData, "webp", &suite.webp)) return 1;
#if TB_APP_HEIC_RGB
        if (!append_rgb91(suiteData, sizeof suiteData, &suite.heic_rgb)) return 1;
#else
        if (!append_image69(suiteData, sizeof suiteData, "heic", &suite.heic)) return 1;
#endif
#endif
#if TB_APP_PCM
        used += (size_t)count;
        const struct AppPcm *pcm = &suite.pcm;
        count = snprintf(suiteData + used, sizeof suiteData - used,
            ",\"pcm\":{\"status\":\"%s\",\"code\":%d,\"float_checked\":%u,\"float_errors\":%u,"
            "\"int_checked\":%u,\"int_errors\":%u}", pcm->status ?: "skipped", pcm->code,
            pcm->float_checked, pcm->float_errors, pcm->int_checked, pcm->int_errors);
        if (count <= 0 || (size_t)count >= sizeof suiteData - used) return 1;
#if TB_APP_RATE
        if (!append_rate(suiteData, sizeof suiteData, &suite.rate)) return 1;
#if TB_APP_TEXT_TIMING
        if (!append_text_timing(suiteData, sizeof suiteData, &suite.text_timing)) return 1;
#if TB_APP_PLANAR
        if (!append_planar(suiteData, sizeof suiteData, &suite.planar)) return 1;
#if TB_APP_RESUME
        if (!append_resume(suiteData, sizeof suiteData, &suite.resume)) return 1;
#endif
#endif
#endif
#endif
#endif
#endif
#endif
        extra = suiteData;
#endif
#if TARGET_OS_IOS
        if (!strcmp(status, "ok") && r.first.t < (TB_APP_EARLY_REPEAT ? 55u : 75u) &&
            !qualify(&r.late, true, deadline)) {
#if TB_APP_PHASES
            // Never start another framework while a timed-out call is still running.
            if (dispatch_group_wait(workers, DISPATCH_TIME_NOW)) r.late = (struct Observation){0};
#endif
            if (r.late.t) observe(&r.late);
        }
#endif
#if TB_APP_SUITE
        if (!strcmp(status, "ok") && !suite_ok(&suite)) status = "suite";
#endif
#if TB_APP_MTU
        if (!strcmp(status, "ok") && strcmp(r.mtu.status, "ok")) status = "mtu";
#endif
#if TB_APP_ORIENTATION
        if (!strcmp(status, "ok") && (!suite.orientation.status || strcmp(suite.orientation.status, "ok")))
            status = "orientation";
#endif
#if TB_APP_JPEG420
        if (!strcmp(status, "ok") && (!suite.jpeg420.stage || strcmp(suite.jpeg420.stage, "ok")))
            status = "jpeg420";
#endif
#if TB_APP_APNG
        if (!strcmp(status, "ok") && (!suite.apng.stage || strcmp(suite.apng.stage, "ok")))
            status = "apng";
        if (!strcmp(status, "ok") && (strcmp(r.capacity.status, "ok") || r.capacity.read_only))
            status = "storage";
#endif
#if TB_APP_IMAGE_PAIR
        if (!strcmp(status, "ok") && (!suite.webp.stage || strcmp(suite.webp.stage, "ok"))) status = "webp";
#if TB_APP_HEIC_RGB
        if (!strcmp(status, "ok") && (!suite.heic_rgb.stage || strcmp(suite.heic_rgb.stage, "rgbOK")))
            status = "heic_rgb";
#else
        if (!strcmp(status, "ok") && (!suite.heic.stage || strcmp(suite.heic.stage, "ok"))) status = "heic";
#endif
#endif
#if TB_APP_PCM
        if (!strcmp(status, "ok") && (!suite.pcm.status || strcmp(suite.pcm.status, "ok"))) status = "pcm";
#endif
#if TB_APP_RATE
        if (!strcmp(status, "ok") && (!suite.rate.status || strcmp(suite.rate.status, "ok"))) status = "rate";
#endif
#if TB_APP_PLANAR
        if (!strcmp(status, "ok") && (!suite.planar.status || strcmp(suite.planar.status, "ok"))) status = "planar";
#endif
#if TB_APP_RESUME
        if (!strcmp(status, "ok") && (!suite.resume.status || strcmp(suite.resume.status, "ok"))) status = "resume";
#endif
#if TARGET_OS_IOS && TB_APP_EARLY_REPEAT
        // Preserve an earlier suite error, and never pass a missing follow-up.
        if (!strcmp(status, "ok") && (!r.late.t || !r.late.path.callbacks ||
            !strcmp(r.late.path.state, "invalid") || !strcmp(r.late.en0.state, "unavailable")))
            status = "repeat";
#endif
        const bool ok = !strcmp(status, "ok");
#if defined(TB_APP_USAGE291)
        struct AppUsage291 usage = {0};
#endif
#if TB_APP_CPU_EVENTS
        struct AppEvent115 events[AppPowerCount] = {0};
#endif
#if TB_APP_POWER_STATE
        struct AppPowerPoint power[AppPowerCount] = {0};
#if TARGET_OS_IOS
        if (ok && r.late.t == 55 && !dispatch_group_wait(workers, DISPATCH_TIME_NOW))
#if defined(TB_APP_USAGE291)
            app_power_sample(power, r.late.anchor, events, &usage, deadline);
#elif TB_APP_CPU_EVENTS
            app_power_sample(power, r.late.anchor, events, deadline);
#else
            app_power_sample(power, r.late.anchor, deadline);
#endif
#endif
#if TB_APP_CPU_EVENTS
        char withPower[sizeof suiteData + 832];
#else
        char withPower[sizeof suiteData + 320];
#endif
        if (!app_power_fields(withPower, sizeof withPower, suiteData, power)) return 1;
#if TB_APP_CPU_EVENTS
        if (!append_events115(withPower, sizeof withPower, events)) return 1;
        if (ok && !app_events115_complete(power, events)) status = "events";
#endif
        extra = withPower;
#endif
#if defined(TB_APP_USAGE291)
        char usageFields[192];
        if (!usage_fields291(usageFields, sizeof usageFields, &usage)) return 1;
#endif
        char first[320], late[320];
#if TB_APP_CPU_EVENTS
        // The original follow-up remains mandatory in both event variants.
        const bool accepted = ok && !strcmp(status, "ok");
#else
        const bool accepted = ok;
#endif
        if (!fields(first, sizeof first, &r.first)) return 1;
        if (r.late.t && !fields(late, sizeof late, &r.late)) return 1;
        char total[24] = "null", available[24] = "null";
        if (r.capacity.totalMiB) {
            snprintf(total, sizeof total, "%llu", (unsigned long long)r.capacity.totalMiB);
            snprintf(available, sizeof available, "%llu", (unsigned long long)r.capacity.availableMiB);
        }
        char mediaType[16] = "null", mediaFlags[16] = "null";
        if (r.media.available) {
            snprintf(mediaType, sizeof mediaType, "%u", r.media.type);
            snprintf(mediaFlags, sizeof mediaFlags, "%u", r.media.flags);
        }
        char line[LineLimit + 1];
        const int n = snprintf(line, sizeof line,
            "{\"platform\":\"%s\",\"version\":%d,\"status\":\"%s\",\"ok\":%s,%s,"
            "\"js_result\":%u,\"js_ok\":%s,\"rgba_checked\":%u,\"rgba_errors\":%u,"
            "\"png_bytes\":%u,\"png_checked\":%u,\"png_errors\":%u,"
            "\"jpeg_checked\":%u,\"jpeg_errors\":%u,\"jpeg_max_error\":%u,"
            "\"media\":{\"status\":\"%s\",\"errno\":%d,\"type\":%s,\"flags\":%s},"
            "\"var_status\":\"%s\",\"var_total_mib\":%s,\"var_available_mib\":%s,\"late\":%s%s%s%s"
#if defined(TB_APP_USAGE320)
            ",\"usage320\":%s"
#elif defined(TB_APP_USAGE291)
            ",\"usage291\":%s"
#endif
            "}\n",
            PLATFORM, Version, status, boolean(accepted), first, r.js, boolean(r.js == JsReference),
            r.rawChecked, r.rawErrors, r.pngBytes, r.pngChecked, r.pngErrors,
            r.jpegChecked, r.jpegErrors, r.jpegMaxError,
            r.media.status, r.media.error, mediaType, mediaFlags, r.capacity.status, total, available,
            r.late.t ? "{" : "", r.late.t ? late : "null", r.late.t ? "}" : "", extra
#if defined(TB_APP_USAGE291)
            , usageFields
#endif
            );
        if (n <= 0 || n >= (int)sizeof line) return 1;
#if TARGET_OS_IOS
        return publish_once(line, (size_t)n) && accepted ? 0 : 1;
#else
        return fwrite(line, 1, (size_t)n, stdout) == (size_t)n && accepted ? 0 : 1;
#endif
    }
}
