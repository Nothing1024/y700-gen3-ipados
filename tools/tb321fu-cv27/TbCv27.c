// SPDX-License-Identifier: BSD-2-Clause-Patent
// Local-only 420v round trip. Own buffers only. No media, UI, or VT session.
#include <TargetConditionals.h>
#include <CoreFoundation/CoreFoundation.h>
#include <CoreVideo/CoreVideo.h>
#if !TB_CV_TRANSFER
#include <IOSurface/IOSurfaceRef.h>
#include <mach/mach.h>
#endif
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#if TB_CV_TRANSFER
#if TB_CV_TRANSFER != 1 || TB_CV_SELF
#error "Pixel transfer is a standalone CV mode"
#endif
#elif TB_CV_SELF
#include "MetalControl26.h"
#include "SurfaceObservation26.h"
#define CV_VERSION "4"
#else
#define CV_VERSION "3"
#endif
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include <arpa/inet.h>
#include <fcntl.h>
#include <os/proc.h>
#include <poll.h>
#include <sys/socket.h>
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Use a physical iPad or macOS control"
#endif

#if !TB_CV_TRANSFER
enum { Format = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange };
struct Layout { unsigned w, h, alignment, bottom; };
static const struct Layout cases[] = {
    {320, 192, 4096, 0}, {1280, 720, 4096, 16},
    {320, 192, 256, 0},  {1280, 720, 256, 0}
};
struct Check { const char *stage; CVReturn rc; unsigned checked, errors; };
struct Result {
    struct Check source, direct, port;
    unsigned stride[2], surface[2], bottom;
    bool attrs, values;
};

static CFMutableDictionaryRef dictionary(void) {
    return CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
}

static bool number(CFMutableDictionaryRef dict, CFStringRef key, int64_t value) {
    CFNumberRef n = CFNumberCreate(NULL, kCFNumberSInt64Type, &value);
    if (!n) return false;
    CFDictionarySetValue(dict, key, n);
    CFRelease(n);
    return true;
}

// Only visible 420v samples count. Never inspect alignment or extended bytes.
static void pixels(CVPixelBufferRef pb, const struct Layout *l, bool write, struct Check *c) {
    c->stage = "layout";
    size_t left, right, top, bottom;
    CVPixelBufferGetExtendedPixels(pb, &left, &right, &top, &bottom);
    if (left || right || top || bottom != l->bottom || CVPixelBufferGetPixelFormatType(pb) != Format ||
        CVPixelBufferGetWidth(pb) != l->w || CVPixelBufferGetHeight(pb) != l->h ||
        CVPixelBufferGetPlaneCount(pb) != 2) return;
    IOSurfaceRef surface = CVPixelBufferGetIOSurface(pb);
    if (!surface || IOSurfaceGetPixelFormat(surface) != Format || IOSurfaceGetPlaneCount(surface) != 2 ||
        IOSurfaceGetWidth(surface) != l->w ||
        (IOSurfaceGetHeight(surface) != l->h && IOSurfaceGetHeight(surface) != l->h + l->bottom)) return;
    CVPixelBufferLockFlags flags = write ? 0 : kCVPixelBufferLock_ReadOnly;
    c->stage = "lock";
    c->rc = CVPixelBufferLockBaseAddress(pb, flags);
    if (c->rc) return;
    const uintptr_t base = (uintptr_t)IOSurfaceGetBaseAddress(surface);
    const size_t size = IOSurfaceGetAllocSize(surface);
    c->stage = "planes";
    for (unsigned p = 0; p < 2; ++p) {
        const size_t width = l->w >> p, height = l->h >> p;
        const size_t stride = CVPixelBufferGetBytesPerRowOfPlane(pb, p);
        uint8_t *plane = CVPixelBufferGetBaseAddressOfPlane(pb, p);
        const uintptr_t offset = (uintptr_t)plane - base;
        if (!base || !plane || offset >= size || (uintptr_t)plane % l->alignment || stride < l->w || stride % 128 ||
            (size - offset) / stride < height || CVPixelBufferGetWidthOfPlane(pb, p) != width ||
            CVPixelBufferGetHeightOfPlane(pb, p) != height || IOSurfaceGetWidthOfPlane(surface, p) != width ||
            IOSurfaceGetHeightOfPlane(surface, p) < height || IOSurfaceGetBytesPerElementOfPlane(surface, p) != p + 1 ||
            IOSurfaceGetBytesPerRowOfPlane(surface, p) != stride) goto done;
        for (size_t y = 0; y < height; ++y) {
            uint8_t *row = plane + y * stride;
            for (unsigned x = 0; x < l->w; ++x) {
                uint8_t v = (uint8_t)(16 + (17 * x + 31 * y + 53 * p) % 220);
                if (write) row[x] = v;
                else c->errors += row[x] != v;
            }
            c->checked += l->w;
        }
    }
    c->stage = c->errors ? "pixels" : "ok";
done:
    c->rc = CVPixelBufferUnlockBaseAddress(pb, flags);
    if (c->rc) c->stage = "unlock";
}

static void rewrap(IOSurfaceRef surface, const struct Layout *l, struct Check *c) {
    // CoreMedia forwards the nonzero extended pixel counts on first import.
    CFMutableDictionaryRef attrs = dictionary();
    c->stage = "attributes";
    if (!attrs) return;
    if (!l->bottom || number(attrs, kCVPixelBufferExtendedPixelsBottomKey, l->bottom)) {
        CVPixelBufferRef pb = NULL;
        c->stage = "rewrap";
        c->rc = CVPixelBufferCreateWithIOSurface(NULL, surface, attrs, &pb);
        if (!c->rc && pb) pixels(pb, l, false, c);
        if (pb) CFRelease(pb);
    }
    CFRelease(attrs);
}

static void probe(const struct Layout *l, struct Result *r) {
    CFMutableDictionaryRef attrs = dictionary(), empty = dictionary();
    CVPixelBufferRef pb = NULL;
    r->source.stage = "attributes";
    r->direct.stage = r->port.stage = "skipped";
    if (!attrs || !empty || !number(attrs, kCVPixelBufferBytesPerRowAlignmentKey, 128) ||
        !number(attrs, kCVPixelBufferPlaneAlignmentKey, l->alignment) ||
        (l->bottom && !number(attrs, kCVPixelBufferExtendedPixelsBottomKey, l->bottom))) goto done;
    CFDictionarySetValue(attrs, kCVPixelBufferIOSurfacePropertiesKey, empty);
    r->source.stage = "create";
    r->source.rc = CVPixelBufferCreate(NULL, l->w, l->h, Format, attrs, &pb);
    if (r->source.rc || !pb) goto done;
    r->source.stage = "surface";
    IOSurfaceRef surface = CVPixelBufferGetIOSurface(pb);
    if (!surface) goto done;
    CFDictionaryRef actual = CVPixelBufferCopyCreationAttributes(pb);
    if (actual) {
        CFTypeRef props = CFDictionaryGetValue(actual, kCVPixelBufferIOSurfacePropertiesKey);
        r->attrs = props && CFGetTypeID(props) == CFDictionaryGetTypeID();
        CFRelease(actual);
    }
    // IOSurfaceCopyAllValues contains attachments, not the immutable geometry.
    CFStringRef key = CFSTR("org.unixnu.tb321fu.cv27.check");
    IOSurfaceSetValue(surface, key, kCFBooleanTrue);
    CFDictionaryRef values = IOSurfaceCopyAllValues(surface);
    if (values) {
        r->values = CFDictionaryGetValue(values, key) == kCFBooleanTrue;
        CFRelease(values);
    }
    IOSurfaceRemoveValue(surface, key);
    size_t bottom = 0;
    CVPixelBufferGetExtendedPixels(pb, NULL, NULL, NULL, &bottom);
    r->bottom = (unsigned)bottom;
    r->surface[0] = (unsigned)IOSurfaceGetWidth(surface);
    r->surface[1] = (unsigned)IOSurfaceGetHeight(surface);
    for (unsigned p = 0; p < 2; ++p) r->stride[p] = (unsigned)IOSurfaceGetBytesPerRowOfPlane(surface, p);
    pixels(pb, l, true, &r->source);
    if (strcmp(r->source.stage, "ok")) goto done;
    rewrap(surface, l, &r->direct);
    r->port.stage = "export";
    mach_port_t port = IOSurfaceCreateMachPort(surface);
    if (!MACH_PORT_VALID(port)) goto done;
    IOSurfaceRef imported = IOSurfaceLookupFromMachPort(port);
    mach_port_deallocate(mach_task_self(), port);
    r->port.stage = "import";
    if (imported) {
        if (IOSurfaceGetID(imported) == IOSurfaceGetID(surface)) rewrap(imported, l, &r->port);
        CFRelease(imported);
    }
done:
    if (pb) CFRelease(pb);
    if (attrs) CFRelease(attrs);
    if (empty) CFRelease(empty);
}

// Small allocation controls. Surface presence is observed even when the caller
// did not request one. Only the explicit surface cases require one.
struct Control { const char *stage; int rc; bool surface; };
enum { YuvSize = 128, BgraSize = 64, Bytes = BgraSize * BgraSize * 4 };
static const char *const names[] = {
    "plain_420v", "surface_420v", "plain_bgra", "surface_bgra", "bytes_bgra",
    "raw_420v", "port_420v", "raw_bgra", "port_bgra"
};
enum { Count = sizeof names / sizeof *names };
static void inspect(struct Control *c, CVPixelBufferRef pb, OSType format, bool require,
                    IOSurfaceRef original) {
    if (!pb) return;
    if (!c->rc) {
        IOSurfaceRef surface = CVPixelBufferGetIOSurface(pb);
        c->surface = surface != NULL;
        unsigned size = format == Format ? YuvSize : BgraSize;
        if (CVPixelBufferGetWidth(pb) != size || CVPixelBufferGetHeight(pb) != size ||
            CVPixelBufferGetPixelFormatType(pb) != format ||
            CVPixelBufferGetPlaneCount(pb) != (format == Format ? 2 : 0)) c->stage = "layout";
        else if ((require && !surface) ||
                 (original && IOSurfaceGetID(surface) != IOSurfaceGetID(original))) c->stage = "binding";
        else c->stage = "ok";
    }
    CFRelease(pb);
}

static void small_cv(struct Control *c, OSType format, bool require) {
    CFMutableDictionaryRef attrs = NULL, empty = NULL;
    CVPixelBufferRef pb = NULL;
    if (require) {
        c->stage = "attributes";
        attrs = dictionary();
        empty = dictionary();
        if (!attrs || !empty) goto done;
        CFDictionarySetValue(attrs, kCVPixelBufferIOSurfacePropertiesKey, empty);
    }
    unsigned size = format == Format ? YuvSize : BgraSize;
    c->stage = "create";
    c->rc = CVPixelBufferCreate(NULL, size, size, format, attrs, &pb);
    inspect(c, pb, format, require, NULL);
done:
    if (empty) CFRelease(empty);
    if (attrs) CFRelease(attrs);
}

static bool provided_bytes(struct Control *c) {
    void *storage = NULL;
    c->stage = "memory";
    c->rc = posix_memalign(&storage, Bytes, Bytes);
    if (c->rc || !storage) return false;
    volatile uint8_t *p = storage;
    for (unsigned i = 0; i < Bytes; ++i) p[i] = (uint8_t)(i ^ 0xa5);
    for (unsigned i = 0; i < Bytes; ++i) {
        if (p[i] != (uint8_t)(i ^ 0xa5)) {
            free(storage);
            return false;
        }
    }
    CVPixelBufferRef pb = NULL;
    c->stage = "create";
    c->rc = CVPixelBufferCreateWithBytes(NULL, BgraSize, BgraSize, kCVPixelFormatType_32BGRA,
                                        storage, BgraSize * 4, NULL, NULL, NULL, &pb);
    inspect(c, pb, kCVPixelFormatType_32BGRA, false, NULL);
    free(storage);
    return true;
}

static bool yuv_planes(CFMutableDictionaryRef attrs) {
    CFMutableArrayRef planes = CFArrayCreateMutable(NULL, 2, &kCFTypeArrayCallBacks);
    if (!planes) return false;
    for (unsigned p = 0; p < 2; ++p) {
        CFMutableDictionaryRef plane = dictionary();
        bool ok = plane && number(plane, kIOSurfacePlaneWidth, YuvSize >> p) &&
            number(plane, kIOSurfacePlaneHeight, YuvSize >> p) &&
            number(plane, kIOSurfacePlaneBytesPerRow, YuvSize) &&
            number(plane, kIOSurfacePlaneBytesPerElement, p + 1) &&
            number(plane, kIOSurfacePlaneOffset, p * YuvSize * YuvSize);
        if (ok) CFArrayAppendValue(planes, plane);
        if (plane) CFRelease(plane);
        if (!ok) {
            CFRelease(planes);
            return false;
        }
    }
    CFDictionarySetValue(attrs, kIOSurfacePlaneInfo, planes);
    CFRelease(planes);
    return true;
}

static void wrap_raw(struct Control *c, IOSurfaceRef surface, OSType format) {
    CVPixelBufferRef pb = NULL;
    c->stage = "rewrap";
    c->rc = CVPixelBufferCreateWithIOSurface(NULL, surface, NULL, &pb);
    inspect(c, pb, format, true, surface);
}

// The raw surface and its port remain local. Attempt the port round trip
// independently of whether CoreVideo accepted the original surface.
static void raw_pair(struct Control *direct, struct Control *port, OSType format) {
    unsigned size = format == Format ? YuvSize : BgraSize;
    direct->stage = "attributes";
    port->stage = "skipped";
    CFMutableDictionaryRef attrs = dictionary();
    if (!attrs) return;
    bool valid = number(attrs, kIOSurfaceWidth, size) && number(attrs, kIOSurfaceHeight, size) &&
        number(attrs, kIOSurfacePixelFormat, format) &&
        (format == Format ? yuv_planes(attrs) : (number(attrs, kIOSurfaceBytesPerElement, 4) &&
                                                number(attrs, kIOSurfaceBytesPerRow, size * 4)));
    IOSurfaceRef surface = valid ? IOSurfaceCreate(attrs) : NULL;
    CFRelease(attrs);
    if (valid) direct->stage = "surface";
    if (!surface) return;
    wrap_raw(direct, surface, format);
    port->stage = "export";
    mach_port_t local = IOSurfaceCreateMachPort(surface);
    if (MACH_PORT_VALID(local)) {
        IOSurfaceRef imported = IOSurfaceLookupFromMachPort(local);
        mach_port_deallocate(mach_task_self(), local);
        port->stage = "import";
        if (imported) {
            if (IOSurfaceGetID(imported) == IOSurfaceGetID(surface)) wrap_raw(port, imported, format);
            CFRelease(imported);
        }
    }
    CFRelease(surface);
}

// A size-only surface needs no pixel format, video framework or plane layout.
// Run the first one before making a CoreVideo call. Each request is distinct.
enum SurfaceKind { Size16, Size4, Unformatted, AutoBGRA, AlignedBGRA, SurfaceCount };
static const char *const surface_names[] = {"size16", "size4", "unformatted", "auto_bgra", "aligned_bgra"};
struct Allocation {
    const char *stage;
    int observed_errno;
    size_t bytes, row, w, h;
    OSType format;
};

static void allocate_surface(struct Allocation *a, enum SurfaceKind kind, size_t row) {
    a->stage = "attributes";
    CFMutableDictionaryRef dict = dictionary();
    if (!dict) return;
    size_t minimum = kind == Size4 ? 4096 : 16384;
    if (kind <= Size4) {
        if (!number(dict, kIOSurfaceAllocSize, minimum)) goto done;
    } else {
        if (!number(dict, kIOSurfaceWidth, BgraSize) || !number(dict, kIOSurfaceHeight, BgraSize) ||
            !number(dict, kIOSurfaceBytesPerElement, 4)) goto done;
        if (kind >= AutoBGRA && !number(dict, kIOSurfacePixelFormat, kCVPixelFormatType_32BGRA)) goto done;
        if (kind == AlignedBGRA) {
            if (row < BgraSize * 4 || row > 65536 / BgraSize) {
                a->stage = "limit";
                goto done;
            }
            minimum = row * BgraSize;
            if (!number(dict, kIOSurfaceBytesPerRow, row) || !number(dict, kIOSurfaceAllocSize, minimum)) goto done;
        }
    }
    // The API documents its nullable result, not errno. Preserve the caller's
    // errno and sample the incidental thread-local value before any getters.
    int saved = errno;
    errno = 0;
    IOSurfaceRef s = IOSurfaceCreate(dict);
    a->observed_errno = errno;
    errno = saved;
    a->stage = "create";
    if (s) {
        a->bytes = IOSurfaceGetAllocSize(s);
        a->w = IOSurfaceGetWidth(s);
        a->h = IOSurfaceGetHeight(s);
        a->row = IOSurfaceGetBytesPerRow(s);
        a->format = IOSurfaceGetPixelFormat(s);
        bool valid = a->bytes >= minimum;
        if (kind > Size4)
            valid &= a->w == BgraSize && a->h == BgraSize && a->row >= BgraSize * 4 &&
                     a->row <= a->bytes / BgraSize;
        if (kind >= AutoBGRA) valid &= a->format == kCVPixelFormatType_32BGRA;
        if (kind == AlignedBGRA) valid &= a->row == row;
        a->stage = valid ? "ok" : "layout";
        CFRelease(s);
    }
done:
    CFRelease(dict);
}

static bool surface_report(struct Allocation *a, char *line, size_t *used, size_t cap, const char **overall) {
    const bool type = IOSurfaceGetTypeID() != 0;
    const size_t row = IOSurfaceAlignProperty(kIOSurfaceBytesPerRow, BgraSize * 4);
    int n = snprintf(line + *used, cap - *used,
        "},\"iosurface\":{\"type_ok\":%s,\"maximum\":[%zu,%zu,%zu],"
        "\"alignment\":[%zu,%zu,%zu],\"aligned_row\":%zu",
        type ? "true" : "false", IOSurfaceGetPropertyMaximum(kIOSurfaceWidth),
        IOSurfaceGetPropertyMaximum(kIOSurfaceHeight), IOSurfaceGetPropertyMaximum(kIOSurfaceBytesPerRow),
        IOSurfaceGetPropertyAlignment(kIOSurfaceBytesPerRow),
        IOSurfaceGetPropertyAlignment(kIOSurfacePlaneBytesPerRow),
        IOSurfaceGetPropertyAlignment(kIOSurfaceOffset), row);
    if (n <= 0 || (size_t)n >= cap - *used) return false;
    *used += (size_t)n;
    for (enum SurfaceKind kind = Size16; kind < SurfaceCount; ++kind) {
        if (kind != Size16) allocate_surface(&a[kind], kind, row);
        const struct Allocation *s = &a[kind];
        if (!strcmp(*overall, "ok") && (!type || strcmp(s->stage, "ok"))) *overall = "iosurface";
        n = snprintf(line + *used, cap - *used, ",\"%s\":[\"%s\",%d,%zu,%zu,%zu,%zu,%u]",
                     surface_names[kind], s->stage, s->observed_errno, s->bytes, s->row, s->w, s->h, s->format);
        if (n <= 0 || (size_t)n >= cap - *used) return false;
        *used += (size_t)n;
    }
    return true;
}

static const char *status(const struct Result *r) {
    if (strcmp(r->source.stage, "ok")) return "source";
    if (strcmp(r->direct.stage, "ok")) return "direct";
    if (strcmp(r->port.stage, "ok")) return "port";
    return r->attrs && r->values ? "ok" : "dictionary";
}
#endif

#if TARGET_OS_IOS
static bool publish(const char *line, size_t size) {
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43276), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int listener = socket(AF_INET, SOCK_STREAM, 0), fd = -1;
    if (listener < 0) return false;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    if (!fcntl(listener, F_SETFL, O_NONBLOCK) &&
        !bind(listener, (struct sockaddr *)&address, sizeof address) && !listen(listener, 1)) {
        struct pollfd pending = {.fd = listener, .events = POLLIN};
        if (poll(&pending, 1, 40000) == 1 && (pending.revents & POLLIN))
            fd = accept(listener, (struct sockaddr *)&peer, &length);
    }
    close(listener);
    if (fd < 0) return false;
    size_t sent = 0;
    if (length == sizeof peer && peer.sin_family == AF_INET && peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK)) {
        while (sent < size) {
            ssize_t step = send(fd, line + sent, size - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
            if (step <= 0) break;
            sent += (size_t)step;
        }
    }
    close(fd);
    return sent == size;
}
#endif

#if TB_CV_TRANSFER
#include "TransferProbe27.h"
#endif
#define CHECK_FORMAT "[\"%s\",%d,%u,%u]"
#define CHECK_FIELDS(c) (c).stage, (c).rc, (c).checked, (c).errors
int main(int argc, char **argv) {
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(79);
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(10);
#endif
#if TB_CV_TRANSFER
    return transfer_probe();
#else
#if TB_CV_SELF
    struct CvObservation obs = {0};
    cv_snapshot(&obs, 0);
#endif
#if TARGET_OS_IOS
    unsigned delay = 35;
    while (delay) delay = sleep(delay);
#endif
    const char *overall = "ok";
    struct Allocation allocation[SurfaceCount] = {0};
#if TB_CV_SELF
    cv_snapshot(&obs, 1);
#endif
    allocate_surface(&allocation[Size16], Size16, 0);
#if TB_CV_SELF
    cv_snapshot(&obs, 2);
#endif
    char line[4096] = "{\"platform\":\"" PLATFORM "\",\"version\":" CV_VERSION ",\"cases\":[";
    size_t used = strlen(line);
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        struct Result r = {0};
        const struct Layout *l = &cases[i];
        probe(l, &r);
        if (!strcmp(overall, "ok")) overall = status(&r);
        int n = snprintf(line + used, sizeof line - used,
            "%s{\"width\":%u,\"height\":%u,\"alignment\":%u,\"padding\":%u,\"bottom\":%u,"
            "\"surface\":[%u,%u],\"stride\":[%u,%u],\"attrs\":%s,\"values\":%s,"
            "\"source\":" CHECK_FORMAT ",\"direct\":" CHECK_FORMAT ",\"port\":" CHECK_FORMAT "}",
            i ? "," : "", l->w, l->h, l->alignment, l->bottom, r.bottom, r.surface[0], r.surface[1],
            r.stride[0], r.stride[1], r.attrs ? "true" : "false", r.values ? "true" : "false",
            CHECK_FIELDS(r.source), CHECK_FIELDS(r.direct), CHECK_FIELDS(r.port));
        if (n <= 0 || (size_t)n >= sizeof line - used) return 1;
        used += (size_t)n;
    }
    size_t available = 0;
#if TARGET_OS_IOS
    available = os_proc_available_memory();
#endif
    struct Control controls[Count] = {0};
    bool memory = provided_bytes(&controls[4]);
    small_cv(&controls[0], Format, false);
    small_cv(&controls[1], Format, true);
    small_cv(&controls[2], kCVPixelFormatType_32BGRA, false);
    small_cv(&controls[3], kCVPixelFormatType_32BGRA, true);
    raw_pair(&controls[5], &controls[6], Format);
    raw_pair(&controls[7], &controls[8], kCVPixelFormatType_32BGRA);
    int n = snprintf(line + used, sizeof line - used,
        "],\"controls\":{\"page_size\":%d,\"available_bytes\":%zu,\"memory_ok\":%s",
        getpagesize(), available, memory ? "true" : "false");
    if (n <= 0 || (size_t)n >= sizeof line - used) return 1;
    used += (size_t)n;
    for (unsigned i = 0; i < Count; ++i) {
        const struct Control *c = &controls[i];
        if (!strcmp(overall, "ok") && strcmp(c->stage, "ok")) overall = "controls";
        n = snprintf(line + used, sizeof line - used, ",\"%s\":[\"%s\",%d,%s]",
                     names[i], c->stage, c->rc, c->surface ? "true" : "false");
        if (n <= 0 || (size_t)n >= sizeof line - used) return 1;
        used += (size_t)n;
    }
    if (!surface_report(allocation, line, &used, sizeof line, &overall)) return 1;
#if TB_CV_SELF
    cv_snapshot(&obs, 3);
    tb_cv26_metal_control(obs.metal);
    cv_snapshot(&obs, 4);
    if (!cv_observe_report(&obs, line, &used, sizeof line, &overall)) return 1;
#endif
    const bool ok = !strcmp(overall, "ok");
    n = snprintf(line + used, sizeof line - used, "},\"status\":\"%s\",\"ok\":%s}\n",
                     overall, ok ? "true" : "false");
    if (n <= 0 || (size_t)n >= sizeof line - used) return 1;
    used += (size_t)n;
#if TARGET_OS_IOS
    return publish(line, used) && ok ? 0 : 1;
#else
    return fwrite(line, 1, used, stdout) == used && ok ? 0 : 1;
#endif
#endif
}
