// SPDX-License-Identifier: BSD-2-Clause-Patent
// One offscreen render pass and one private -> shared blit.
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
#include "../tb321fu-gpu27/MetalWindow27.h"
#include "../tb321fu-gpu27/Fault27.h"
#define PLATFORM "ipados"
#elif TARGET_OS_OSX
#define PLATFORM "macos"
#else
#error "Only for the physical iPadOS port and a macOS control"
#endif

enum { Width = 128, Height = 64, Row = 4 * Width, Plane = Row * Height };
enum { InitLimit = 5500000, CommitLimit = 2500000 };
#include <TbShader27.h>
#if TB_DRAW_OFFLINE
#if TB_DRAW_TRIPLE
#define DRAW_VERSION "3"
#else
#define DRAW_VERSION "2"
#endif
#define LIBRARY_SELECTOR @selector(newLibraryWithData:error:)
#else
#define DRAW_VERSION "1"
#define LIBRARY_SELECTOR @selector(newLibraryWithSource:options:error:)
#endif

struct Result {
    uint64_t started;
    unsigned t, initUs, compileUs, pipelineUs, commitUs, checked, drawErrors, clearErrors;
    int gpu, command, peer, errorCode;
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
    return gate_status(r, tb_metal_qualify(&r->gate, 45, 20000000));
}

static const char *recheck(struct Result *r)
{
    return gate_status(r, tb_metal_recheck(&r->gate, 45, false));
}

static int observer(void)
{
    struct sockaddr_in addr = {.sin_len = sizeof addr, .sin_family = AF_INET,
        .sin_port = htons(43278), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) return -1;
    int fd = -1;
    struct sockaddr_in peer = {0};
    socklen_t len = sizeof peer;
    if (fcntl(sock, F_SETFL, O_NONBLOCK) == 0 &&
        bind(sock, (struct sockaddr *)&addr, sizeof addr) == 0 && listen(sock, 1) == 0) {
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
#else
static const char *recheck(struct Result *r) { (void)r; return NULL; }
#endif

static bool publish(const struct Result *r, const char *line, size_t n)
{
#if TARGET_OS_IOS
    while (n) {
        ssize_t step = send(r->peer, line, n, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (step <= 0) return false;
        line += step;
        n -= step;
    }
    return true;
#else
    (void)r;
    return fwrite(line, 1, n, stdout) == n && fflush(stdout) == 0;
#endif
}

static bool stage(const struct Result *r, const char *name)
{
    char line[192];
    int n = snprintf(line, sizeof line,
        "{\"platform\":\"" PLATFORM "\",\"version\":" DRAW_VERSION ",\"stage\":\"%s\",\"t\":%u,"
        "\"gpu_mc\":%d,\"command\":%d,\"elapsed_us\":%u}\n",
        name, r->t, r->gpu, r->command, (unsigned)(now_us() - r->started));
    return n > 0 && n < (int)sizeof line && publish(r, line, (size_t)n);
}

static void verify(struct Result *r, const uint8_t *pixels)
{
    const uint8_t red[] = {255, 0, 0, 255}, green[] = {0, 255, 0, 255};
    for (unsigned y = 0; y < Height; ++y) {
        for (unsigned x = 0; x < Width; ++x) {
            bool inside = x >= Width/4 && x < 3*Width/4 && y >= Height/4 && y < 3*Height/4;
            for (unsigned c = 0; c < 4; ++c) {
                uint8_t value = pixels[y * Row + x * 4 + c];
                if (inside) r->drawErrors += value != green[c];
                else r->clearErrors += value != red[c];
            }
        }
    }
    r->checked = Plane;
}

static int finish(struct Result *r, const char *status)
{
    if (r->reported) return 1;
    r->reported = true;
    char line[640], gpu[16] = "null";
    if (r->t) snprintf(gpu, sizeof gpu, "%d", r->gpu);
    if (r->started && !r->initUs) r->initUs = (unsigned)(now_us() - r->started);
    const bool ok = !strcmp(status, "ok");
    const int n = snprintf(line, sizeof line,
        "{\"platform\":\"" PLATFORM "\",\"version\":" DRAW_VERSION ",\"ok\":%s,\"status\":\"%s\","
        "\"t\":%u,\"gpu_mc\":%s,\"command\":%d,\"error_code\":%d,"
        "\"init_us\":%u,\"compile_us\":%u,\"pipeline_us\":%u,\"commit_us\":%u,"
        "\"checked\":%u,\"mismatches\":%u,\"draw_errors\":%u,\"clear_errors\":%u}\n",
        ok ? "true" : "false", status, r->t, gpu, r->command, r->errorCode,
        r->initUs, r->compileUs, r->pipelineUs, r->commitUs, r->checked,
        r->drawErrors + r->clearErrors, r->drawErrors, r->clearErrors);
#if TARGET_OS_IOS
    atomic_store(&tb_fault_fd, -1);
#endif
    bool sent = n > 0 && n < (int)sizeof line && publish(r, line, (size_t)n);
#if TARGET_OS_IOS
    close(r->peer);
#endif
    return sent && ok ? 0 : 1;
}

#define STEP(name) do { if (!stage(r, name)) return 1; } while (0)
#define CHECK_GATE() do { const char *reason = recheck(r); if (reason) return finish(r, reason); } while (0)
#define HOLD __attribute__((objc_precise_lifetime))

static int draw(struct Result *r)
{
    void *metal = dlopen("/System/Library/Frameworks/Metal.framework/Metal", RTLD_NOW | RTLD_LOCAL);
    if (!metal) return finish(r, "framework");
    __typeof__(MTLCreateSystemDefaultDevice) *create = dlsym(metal, "MTLCreateSystemDefaultDevice");
    Class stringClass = objc_lookUpClass("NSString");
    Class textureClass = objc_lookUpClass("MTLTextureDescriptor");
    Class passClass = objc_lookUpClass("MTLRenderPassDescriptor");
    Class pipelineClass = objc_lookUpClass("MTLRenderPipelineDescriptor");
    if (!create || !stringClass || !textureClass || !passClass || !pipelineClass)
        return finish(r, "symbol");
#if TARGET_OS_IOS
    tb_image(TbMetal, TB_CODE(create), "Metal");
#endif
    STEP("device");
    HOLD id<MTLDevice> device = create();
    if (!device) return finish(r, "device");
#if TARGET_OS_IOS
    IMP lib = class_getMethodImplementation(object_getClass(device), LIBRARY_SELECTOR);
    tb_image(TbNative, TB_CODE(lib), "NativeAdrenoMetal");
#endif
    CHECK_GATE();
    STEP("library");
    NSError *error = nil;
#if TB_DRAW_OFFLINE
    HOLD dispatch_data_t data = dispatch_data_create(shader, sizeof shader, NULL,
                                                     DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    if (!data) return finish(r, "library");
    uint64_t before = now_us();
    HOLD id<MTLLibrary> library = [device newLibraryWithData:data error:&error];
#else
    NSString *source = [stringClass stringWithUTF8String:shader];
    uint64_t before = now_us();
    HOLD id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
#endif
    r->compileUs = (unsigned)(now_us() - before);
    if (!library) {
        r->errorCode = (int)error.code;
        return finish(r, "library");
    }
    STEP("vertex");
    HOLD id<MTLFunction> vs = [library newFunctionWithName:[stringClass stringWithUTF8String:"tb_vertex"]];
    if (!vs) return finish(r, "vertex");
    STEP("fragment");
    HOLD id<MTLFunction> fs = [library newFunctionWithName:[stringClass stringWithUTF8String:"tb_fragment"]];
    if (!fs) return finish(r, "fragment");
    CHECK_GATE();
    STEP("pipeline");
    MTLRenderPipelineDescriptor *pd = [[pipelineClass alloc] init];
    pd.vertexFunction = vs;
    pd.fragmentFunction = fs;
    pd.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
    error = nil;
    before = now_us();
    HOLD id<MTLRenderPipelineState> pipeline = [device newRenderPipelineStateWithDescriptor:pd error:&error];
    r->pipelineUs = (unsigned)(now_us() - before);
    if (!pipeline) {
        r->errorCode = (int)error.code;
        return finish(r, "pipeline");
    }
    STEP("queue");
    HOLD id<MTLCommandQueue> queue = [device newCommandQueue];
    if (!queue) return finish(r, "queue");
    STEP("target");
    MTLTextureDescriptor *desc = [textureClass texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
        width:Width height:Height mipmapped:NO];
    desc.usage = MTLTextureUsageRenderTarget;
    desc.storageMode = MTLStorageModePrivate;
    HOLD id<MTLTexture> target = [device newTextureWithDescriptor:desc];
    HOLD id<MTLBuffer> result = [device newBufferWithLength:Plane options:MTLResourceStorageModeShared];
    if (!target || !result.contents || result.length < Plane) return finish(r, "target");
    memset(result.contents, 0x5a, Plane);
#if TB_DRAW_TRIPLE
    // Pad to 8 bytes. The encoder reads only the first three indices.
    const uint16_t indices[] = {0, 1, 2, 0};
    HOLD id<MTLBuffer> indexBuffer = [device newBufferWithLength:sizeof indices
                                                         options:MTLResourceStorageModeShared];
    if (!indexBuffer.contents || indexBuffer.length < sizeof indices) return finish(r, "target");
    memcpy(indexBuffer.contents, indices, sizeof indices);
#endif

    STEP("command");
    HOLD id<MTLCommandBuffer> cb = [queue commandBuffer];
    if (!cb) return finish(r, "command");
    STEP("render");
    MTLRenderPassDescriptor *pass = [passClass renderPassDescriptor];
    pass.colorAttachments[0].texture = target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(1, 0, 0, 1);
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> render = [cb renderCommandEncoderWithDescriptor:pass];
    if (!render) return finish(r, "render");
    STEP("bind");
    [render setRenderPipelineState:pipeline];
    [render setViewport:(MTLViewport){0, 0, Width, Height, 0, 1}];
#if TB_DRAW_TRIPLE
    // Unequal widths give a different draw_errors count for each missing strip.
    [render setScissorRect:(MTLScissorRect){32, 16, 16, 32}];
#else
    [render setScissorRect:(MTLScissorRect){Width/4, Height/4, Width/2, Height/2}];
#endif
    STEP("draw");
    [render drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
#if TB_DRAW_TRIPLE
    [render setScissorRect:(MTLScissorRect){48, 16, 20, 32}];
    [render drawIndexedPrimitives:MTLPrimitiveTypeTriangle indexCount:3 indexType:MTLIndexTypeUInt16
                      indexBuffer:indexBuffer indexBufferOffset:0];
    [render setScissorRect:(MTLScissorRect){68, 16, 28, 32}];
    [render drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
#endif
    [render endEncoding];
    STEP("blit");
    id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
    if (!blit) return finish(r, "blit");
    [blit copyFromTexture:target sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
        sourceSize:MTLSizeMake(Width, Height, 1) toBuffer:result destinationOffset:0
        destinationBytesPerRow:Row destinationBytesPerImage:Plane];
    [blit endEncoding];
    STEP("ready");
    CHECK_GATE();
    r->initUs = (unsigned)(now_us() - r->started);
    if (r->initUs > InitLimit) return finish(r, "timeout");
    STEP("commit");
    before = now_us();
    [cb commit];
    STEP("status");
    for (;;) {
        r->commitUs = (unsigned)(now_us() - before);
        if (r->commitUs > CommitLimit) return finish(r, "timeout");
        const int current = (int)cb.status;
        r->commitUs = (unsigned)(now_us() - before);
        if (current != r->command) {
            if (current < (int)MTLCommandBufferStatusCommitted ||
                current > (int)MTLCommandBufferStatusError || current < r->command)
                return finish(r, "driver");
            r->command = current;
            STEP("observed");
        }
        if (r->commitUs > CommitLimit) return finish(r, "timeout");
        if (current >= (int)MTLCommandBufferStatusCompleted) break;
        usleep(1000);
    }
    STEP("error");
    error = cb.error;
    if (error || r->command != MTLCommandBufferStatusCompleted) {
        r->errorCode = (int)error.code;
        return finish(r, "driver");
    }
    STEP("readback");
    const uint8_t *pixels = result.contents;
    if (!pixels) return finish(r, "driver");
    verify(r, pixels);
    return finish(r, (r->drawErrors || r->clearErrors) ? "verify" : "ok");
}

int main(int argc, char **argv)
{
    struct Result data = {.command = -1};
    struct Result *r = &data;
#if TARGET_OS_IOS
    if (argc != 2 || strcmp(argv[1], "--timed-probe")) return 2;
    alarm(94);
    unsigned delay = 8;
    while (delay) delay = sleep(delay);
    const char *status = qualify(r);
    r->peer = observer();
    if (r->peer < 0) return 1;
    alarm(9);
    if (status) return finish(r, status);
    CHECK_GATE();
#else
    if (argc != 2 || strcmp(argv[1], "--host-test")) return 2;
    alarm(9);
#endif
    r->started = now_us();
    STEP("load");
#if TARGET_OS_IOS
    tb_watch(r->peer);
#endif
    @autoreleasepool {
        @try { return draw(r); }
        @catch (id exception) { (void)exception; return finish(r, "exception"); }
    }
}
