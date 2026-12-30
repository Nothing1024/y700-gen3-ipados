// SPDX-License-Identifier: BSD-2-Clause-Patent
// One offscreen Metal pass and a byte-exact private-texture round trip.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <TargetConditionals.h>
#include <dlfcn.h>
#include <time.h>
#include <unistd.h>

#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include "MetalWindow27.h"
#include "Fault27.h"
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Only for the physical iPadOS port and a macOS control"
#endif

#if TB_GPU_CALLBACK
#define MODE "callback"
#else
#define MODE "poll"
#endif

enum { Width = 128, Height = 64, Row = 4 * Width, Plane = Row * Height };
#if TB_GPU_COPY
#define WORK "copy"
enum { ResultBytes = Plane };
#else
#define WORK "full"
enum { ResultBytes = 2 * Plane };
#endif
struct Result {
    unsigned t, initUs, commitUs, checked, clearErrors, blitErrors;
    int gpu, command, peer;
    long errorCode;
    bool reported;
#if TARGET_OS_IOS
    struct TbMetalGate gate;
#endif
};

static uint64_t now_us(void)
{
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000;
}

#if TARGET_OS_IOS
static const char *gate_status(struct Result *r, const char *status)
{
    r->t = r->gate.reading.sample.t;
    r->gpu = r->gate.reading.sample.gpu;
    return status;
}

static const char *qualify(struct Result *r)
{
    return gate_status(r, tb_metal_qualify(&r->gate, 50, 45000000));
}

static const char *recheck(struct Result *r)
{
    return gate_status(r, tb_metal_recheck(&r->gate, 50, false));
}

// A single local observer receives a bounded stream. Never read requests.
static int connect_observer(void)
{
    struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43274), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) return -1;
    int fd = -1;
    struct sockaddr_in peer = {0};
    socklen_t len = sizeof peer;
    if (fcntl(sock, F_SETFL, O_NONBLOCK) == 0 &&
        bind(sock, (struct sockaddr *)&address, sizeof address) == 0 && listen(sock, 1) == 0) {
        struct pollfd pending = {.fd = sock, .events = POLLIN};
        if (poll(&pending, 1, 8000) == 1 && (pending.revents & POLLIN))
            fd = accept(sock, (struct sockaddr *)&peer, &len);
    }
    close(sock);
    if (fd >= 0 && (len != sizeof peer || peer.sin_family != AF_INET ||
                    peer.sin_addr.s_addr != htonl(INADDR_LOOPBACK))) {
        close(fd);
        return -1;
    }
    return fd;
}

static bool publish(int fd, const char *line, size_t n)
{
    size_t sent = 0;
    while (sent < n) {
        ssize_t step = send(fd, line + sent, n - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (step <= 0) return false;
        sent += (size_t)step;
    }
    return true;
}
#if TB_GPU_SUPERVISE
#include "Supervise27.h"
#endif
#endif

static bool stage(const struct Result *r, const char *name)
{
#if TARGET_OS_IOS
    char line[192];
    int n = snprintf(line, sizeof line,
        "{\"platform\":\"ipados\",\"version\":4,\"mode\":\"" MODE "\",\"work\":\"" WORK "\",\"stage\":\"%s\","
        "\"t\":%u,\"gpu_mc\":%d,\"command\":%d}\n", name, r->t, r->gpu, r->command);
    return n > 0 && n < (int)sizeof line && publish(r->peer, line, (size_t)n);
#else
    (void)r;
    (void)name;
    return true;
#endif
}

static uint8_t pattern(unsigned i)
{
    return (uint8_t)((i * 73u) ^ (i >> 3) ^ ((i / Row) * 29u));
}

static void verify(struct Result *r, const uint8_t *pixels)
{
#if TB_GPU_COPY
    for (unsigned i = 0; i < Plane; ++i) r->blitErrors += pixels[i] != pattern(i);
#else
    const uint8_t red[4] = {255, 0, 0, 255};
    for (unsigned i = 0; i < Plane; ++i) {
        r->clearErrors += pixels[i] != red[i % 4];
        r->blitErrors += pixels[Plane + i] != pattern(i);
    }
#endif
    r->checked = ResultBytes;
}

// Send the result while command and resources still have strong owners.
// A fault in driver cleanup must not erase a completed observation.
static int finish(struct Result *r, const char *status)
{
    if (r->reported) return 1;
    r->reported = true;
    char line[1024], gpu[16] = "null";
    if (r->t) snprintf(gpu, sizeof gpu, "%d", r->gpu);
    const bool ok = !strcmp(status, "ok");
    const int n = snprintf(line, sizeof line,
        "{\"platform\":\"%s\",\"version\":4,\"mode\":\"" MODE "\",\"work\":\"" WORK "\","
        "\"ok\":%s,\"status\":\"%s\","
        "\"t\":%u,\"gpu_mc\":%s,\"init_us\":%u,\"commit_us\":%u,\"command\":%d,\"error_code\":%ld,"
        "\"checked\":%u,\"mismatches\":%u,\"clear_errors\":%u,\"blit_errors\":%u}\n",
        PLATFORM, ok ? "true" : "false", status, r->t, gpu, r->initUs, r->commitUs,
        r->command, r->errorCode, r->checked, r->clearErrors + r->blitErrors,
        r->clearErrors, r->blitErrors);
    if (n <= 0 || n >= (int)sizeof line) return 1;
#if TARGET_OS_IOS
    atomic_store(&tb_fault_fd, -1);
    const bool sent = publish(r->peer, line, (size_t)n);
    close(r->peer);
    return sent && ok ? 0 : 1;
#else
    return fwrite(line, 1, (size_t)n, stdout) == (size_t)n && ok ? 0 : 1;
#endif
}

#define HOLD __attribute__((objc_precise_lifetime))

static int probe(struct Result *r)
{
    const uint64_t start = now_us();
    // Keep the system framework loaded through autorelease pool drainage.
    // Preserve the SDK function's NS_RETURNS_RETAINED calling convention.
    void *metal = dlopen("/System/Library/Frameworks/Metal.framework/Metal", RTLD_NOW | RTLD_LOCAL);
    if (!metal) return finish(r, "framework");
    __typeof__(MTLCreateSystemDefaultDevice) *create = dlsym(metal, "MTLCreateSystemDefaultDevice");
    if (!create) return finish(r, "symbol");
#if TARGET_OS_IOS
    tb_image(TbMetal, TB_CODE(create), "Metal");
#endif
#if !TB_GPU_COPY
    Class textureClass = objc_lookUpClass("MTLTextureDescriptor");
    Class passClass = objc_lookUpClass("MTLRenderPassDescriptor");
    if (!textureClass || !passClass) return finish(r, "symbol");
#endif
    if (!stage(r, "device")) return 1;
    HOLD id<MTLDevice> device = create();
    if (!device) return finish(r, "device");
    if (!stage(r, "queue")) return 1;
    HOLD id<MTLCommandQueue> queue = [device newCommandQueue];
    if (!queue) return finish(r, "queue");
    if (!stage(r, "buffer")) return 1;
    HOLD id<MTLBuffer> source = [device newBufferWithLength:Plane options:MTLResourceStorageModeShared];
    HOLD id<MTLBuffer> result = [device newBufferWithLength:ResultBytes options:MTLResourceStorageModeShared];
    if (!source.contents || !result.contents || source.length < Plane || result.length < ResultBytes)
        return finish(r, "buffer");
#if !TB_GPU_COPY
    MTLTextureDescriptor *desc = [textureClass
        texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
        width:Width height:Height mipmapped:NO];
    desc.usage = MTLTextureUsageRenderTarget;
    desc.storageMode = MTLStorageModePrivate;
    HOLD id<MTLTexture> target = [device newTextureWithDescriptor:desc];
    desc.usage = MTLTextureUsageShaderRead;
    HOLD id<MTLTexture> copy = [device newTextureWithDescriptor:desc];
    if (!target || !copy) return finish(r, "buffer");
#endif
    uint8_t *input = source.contents;
    for (unsigned i = 0; i < Plane; ++i) input[i] = pattern(i);
    memset(result.contents, 0x5a, ResultBytes);

    if (!stage(r, "command")) return 1;
    HOLD id<MTLCommandBuffer> cb = [queue commandBuffer];
    if (!cb) return finish(r, "command");
#if TARGET_OS_IOS
    IMP commit = class_getMethodImplementation(object_getClass(cb), @selector(commit));
    tb_image(TbNative, TB_CODE(commit), "NativeAdrenoMetal");
#endif
#if !TB_GPU_COPY
    if (!stage(r, "render")) return 1;
    MTLRenderPassDescriptor *pass = [passClass renderPassDescriptor];
    pass.colorAttachments[0].texture = target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(1, 0, 0, 1);
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> render = [cb renderCommandEncoderWithDescriptor:pass];
    if (!render) return finish(r, "render");
    [render endEncoding];
#endif

    if (!stage(r, "blit")) return 1;
    id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
    if (!blit) return finish(r, "blit");
#if TB_GPU_COPY
    [blit copyFromBuffer:source sourceOffset:0 toBuffer:result destinationOffset:0 size:Plane];
#else
    const MTLOrigin origin = MTLOriginMake(0, 0, 0);
    const MTLSize size = MTLSizeMake(Width, Height, 1);
    [blit copyFromTexture:target sourceSlice:0 sourceLevel:0 sourceOrigin:origin sourceSize:size
                 toBuffer:result destinationOffset:0 destinationBytesPerRow:Row destinationBytesPerImage:Plane];
    [blit copyFromBuffer:source sourceOffset:0 sourceBytesPerRow:Row sourceBytesPerImage:Plane
              sourceSize:size toTexture:copy destinationSlice:0 destinationLevel:0 destinationOrigin:origin];
    [blit copyFromTexture:copy sourceSlice:0 sourceLevel:0 sourceOrigin:origin sourceSize:size
                 toBuffer:result destinationOffset:Plane destinationBytesPerRow:Row destinationBytesPerImage:Plane];
#endif
    [blit endEncoding];

    if (!stage(r, "ready")) return 1;
#if TB_GPU_CALLBACK
    HOLD dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [cb addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        (void)completed;
        dispatch_semaphore_signal(done);
    }];
#endif
    r->initUs = (unsigned)(now_us() - start);
    if (r->initUs > 3000000) return finish(r, "timeout");
#if TARGET_OS_IOS
    const char *gate = recheck(r);
    if (gate) return finish(r, gate);
#endif
    if (!stage(r, "commit")) return 1;
    const uint64_t before = now_us();
#if TB_GPU_CALLBACK
    const dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC);
#endif
    [cb commit];
#if TB_GPU_CALLBACK
    if (!stage(r, "wait")) return 1;
    const long timedOut = dispatch_semaphore_wait(done, deadline);
    r->commitUs = (unsigned)(now_us() - before);
    if (timedOut || r->commitUs > 3000000) return finish(r, "timeout");
#endif
    if (!stage(r, "status")) return 1;
    for (;;) {
        r->commitUs = (unsigned)(now_us() - before);
        if (r->commitUs > 3000000) return finish(r, "timeout");
        const int current = (int)cb.status;
        r->commitUs = (unsigned)(now_us() - before);
        if (current != r->command) {
            if (current < (int)MTLCommandBufferStatusCommitted ||
                current > (int)MTLCommandBufferStatusError || current < r->command)
                return finish(r, "command");
            r->command = current;
            if (!stage(r, "observed")) return 1;
        }
        if (r->commitUs > 3000000) return finish(r, "timeout");
        if (current >= (int)MTLCommandBufferStatusCompleted) break;
#if TB_GPU_CALLBACK
        return finish(r, "command");
#else
        usleep(1000);
#endif
    }
    if (!stage(r, "error")) return 1;
    NSError *err = cb.error;
    if (err || r->command != MTLCommandBufferStatusCompleted) {
        r->errorCode = err.code;
        return finish(r, "command");
    }
    if (!stage(r, "readback")) return 1;
    const uint8_t *pixels = result.contents;
    if (!pixels) return finish(r, "command");
    verify(r, pixels);
    return finish(r, (r->clearErrors || r->blitErrors) ? "verify" : "ok");
}

static int run_probe(struct Result *r)
{
#if TARGET_OS_IOS
    if (!stage(r, "load")) return 1;
    tb_watch(r->peer);
#endif
    @autoreleasepool {
        @try { return probe(r); }
        @catch (id exception) { (void)exception; return finish(r, "exception"); }
    }
}

int main(int argc, char **argv)
{
    struct Result r = {.command = -1};
    const char *status = NULL;
#if TARGET_OS_IOS
#if TB_GPU_SUPERVISE
    if (argc == 2 && !strcmp(argv[1], TB_WORKER_ARG)) {
        alarm(6);
        if (!tb_worker_socket()) return 2;
        r.peer = TbWorkerSocket;
        status = gate_status(&r, tb_metal_recheck(&r.gate, 50, true));
        return status ? finish(&r, status) : run_probe(&r);
    }
#endif
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(79);
    unsigned delay = 8;
    while (delay) delay = sleep(delay);
    status = qualify(&r);
    r.peer = connect_observer();
    if (r.peer < 0) return 1;
    alarm(8);
    if (!status) status = recheck(&r);
#if TB_GPU_SUPERVISE
    return status ? finish(&r, status) : tb_supervise(&r);
#endif
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(10);
#endif
    return status ? finish(&r, status) : run_probe(&r);
}
