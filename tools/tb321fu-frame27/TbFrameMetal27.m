// SPDX-License-Identifier: BSD-2-Clause-Patent
// One upload and one draw per stripe. The default reads a private target via blit.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <time.h>
#include <unistd.h>
#include "TbFrameMetal27.h"
#include <TbFrameShader27.h>

enum { Width = TbVideoWidth, Height = TbTargetHeight, Row = Width * 4, Plane = Row * Height };
#if TB_FRAME_LINEAR_TARGET
#if !TB_FRAME_REORDER
#error "Linear output requires reordered motion with 180-row bands"
#endif
#if TB_FRAME_THREE_STRIPES
_Static_assert(Width == 1280 && Height == 240 && Plane == 1228800, "Unexpected v28 linear stripe");
#else
_Static_assert(Width == 1280 && Height == 180 && Plane == 921600, "Unexpected linear stripe");
#endif
#endif
#if TB_FRAME_YUV_GPU != TB_FRAME_SHADER_YUV_GPU
#error "The embedded frame shader must match the upload format"
#endif
#if TB_FRAME_YUV_GPU
#if !TB_FRAME_SINGLE || !TB_FRAME_PROFILE || !TB_FRAME_NOTIFY || TB_FRAME_ROW_PAIR || TB_FRAME_NEON_PAIR
#error "Packed NV12 requires the single striped notification path"
#endif
// One tightly packed NV12 stripe. Only the input changes. The caller and
// shared readback buffer still reserve a full RGBA stripe each.
enum { UploadWidth = Width / 4, UploadHeight = Height + Height / 2, UploadRow = Width };
_Static_assert(Width == 1280 && Height == 180 && UploadRow * UploadHeight == 345600,
               "The fragment shader expects a 1280 x 180 NV12 stripe");
#else
enum { UploadWidth = Width, UploadHeight = Height, UploadRow = Row };
#endif
static const char *stage = "idle";
static bool ready;
// The native queue and textures only have weak references to the device.
static id<MTLDevice> device;
static id<MTLCommandQueue> queue;
static id<MTLRenderPipelineState> pipeline;
static id<MTLTexture> upload, target;
static id<MTLBuffer> result;
#if TB_FRAME_LINEAR_UPLOAD
static id<MTLBuffer> uploadBuffer;
static uint8_t *inputPixels;

uint8_t *tb_frame_metal_input(void) { return ready ? inputPixels : NULL; }
#endif
static Class passClass;

const char *tb_frame_metal_stage(void) { return stage; }

void tb_frame_metal_stop(void)
{
    ready = false;
    result = nil;
    target = nil;
    upload = nil;
#if TB_FRAME_LINEAR_UPLOAD
    inputPixels = NULL;
    uploadBuffer = nil;
#endif
    pipeline = nil;
    queue = nil;
    device = nil;
    // Keep the final stage readable after releasing the resources.
}

static bool fail(const char *reason)
{
    stage = reason;
    return false;
}

#if TB_FRAME_PROGRESS
// Single-threaded one-shot probe. Never reset the cursor, even on a failed
// start. A later frame cannot publish the same label twice.
static unsigned nextMark;
#define METAL_STEP(index, name) do {                  \
    stage = (name);                                   \
    if (nextMark == (index)) {                        \
        ++nextMark;                                   \
        if (!tb_frame_progress(name)) return fail("gate"); \
    }                                                 \
} while (0)
#else
#define METAL_STEP(index, name) do { stage = (name); } while (0)
#endif

static uint64_t micros(void)
{
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000;
}

static bool prepare(void)
{
    if (!tb_frame_allowed()) return fail("gate");
    const uint64_t end = micros() + 3000000;
    stage = "framework";
    static void *metal;
    if (!metal) metal = dlopen("/System/Library/Frameworks/Metal.framework/Metal", RTLD_NOW | RTLD_LOCAL);
    if (!metal) return false;
    stage = "symbol";
    __typeof__(MTLCreateSystemDefaultDevice) *create = dlsym(metal, "MTLCreateSystemDefaultDevice");
    Class stringClass = objc_lookUpClass("NSString");
    Class textureClass = objc_lookUpClass("MTLTextureDescriptor");
    Class pipelineClass = objc_lookUpClass("MTLRenderPipelineDescriptor");
    passClass = objc_lookUpClass("MTLRenderPassDescriptor");
    if (!create || !stringClass || !textureClass || !pipelineClass || !passClass) return false;

    METAL_STEP(0, "device");
    device = create();
    if (!device) return false;
    METAL_STEP(1, "library");
    dispatch_data_t data = dispatch_data_create(frameShader, sizeof frameShader, NULL,
                                                 DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    if (!data) return false;
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithData:data error:&error];
    if (!library) return false;
    stage = "vertex";
    id<MTLFunction> vs = [library newFunctionWithName:[stringClass stringWithUTF8String:"tb_video_vertex"]];
    if (!vs) return false;
    stage = "fragment";
    id<MTLFunction> fs = [library newFunctionWithName:[stringClass stringWithUTF8String:"tb_video_fragment"]];
    if (!fs) return false;
    if (micros() >= end) return fail("timeout");
    if (!tb_frame_allowed()) return fail("gate");
    METAL_STEP(2, "pipeline");
    MTLRenderPipelineDescriptor *pd = [[pipelineClass alloc] init];
    pd.vertexFunction = vs;
    pd.fragmentFunction = fs;
    pd.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
    pipeline = [device newRenderPipelineStateWithDescriptor:pd error:&error];
    if (!pipeline) return false;
    if (micros() >= end) return fail("timeout");
    stage = "queue";
    queue = [device newCommandQueue];
    if (!queue) return false;
    METAL_STEP(3, "target");
    MTLTextureDescriptor *src = [textureClass texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
        width:UploadWidth height:UploadHeight mipmapped:NO];
    src.storageMode = MTLStorageModeShared;
    src.usage = MTLTextureUsageShaderRead;
#if !TB_FRAME_LINEAR_UPLOAD
    upload = [device newTextureWithDescriptor:src];
#endif
    MTLTextureDescriptor *dst = [textureClass texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
        width:Width height:Height mipmapped:NO];
#if TB_FRAME_LINEAR_TARGET
    // The shared result also backs the render target. Keep the separate CPU
    // source and the sentinel. Unsupported views must never change modes.
    const NSUInteger align = [device minimumLinearTextureAlignmentForPixelFormat:MTLPixelFormatRGBA8Unorm];
    if (!align || Row % align) return false;
#if TB_FRAME_LINEAR_UPLOAD
    // Keep the CPU reference independent of the destination. Only the
    // read-only shader input shares its storage with the reference.
    src.cpuCacheMode = MTLCPUCacheModeDefaultCache;
    uploadBuffer = [device newBufferWithLength:Plane options:MTLResourceStorageModeShared |
                    MTLResourceCPUCacheModeDefaultCache];
    inputPixels = uploadBuffer.contents;
    if (!inputPixels || uploadBuffer.length < Plane || uploadBuffer.storageMode != MTLStorageModeShared ||
        uploadBuffer.cpuCacheMode != MTLCPUCacheModeDefaultCache) return false;
    upload = [uploadBuffer newTextureWithDescriptor:src offset:0 bytesPerRow:Row];
    if (!upload || upload.buffer != uploadBuffer || upload.bufferOffset || upload.bufferBytesPerRow != Row ||
        upload.width != Width || upload.height != Height || upload.pixelFormat != MTLPixelFormatRGBA8Unorm ||
        upload.storageMode != MTLStorageModeShared || upload.cpuCacheMode != MTLCPUCacheModeDefaultCache ||
        upload.usage != MTLTextureUsageShaderRead) return false;
#endif
    dst.storageMode = MTLStorageModeShared;
    dst.usage = MTLTextureUsageRenderTarget;
    result = [device newBufferWithLength:Plane options:MTLResourceStorageModeShared];
    if (!upload || !result.contents || result.length < Plane) return false;
#if TB_FRAME_LINEAR_UPLOAD
    // Reject any overlap before the first CPU conversion, as well as at submit.
    const uintptr_t in = (uintptr_t)inputPixels, out = (uintptr_t)result.contents;
    if (result == uploadBuffer || !out || in > UINTPTR_MAX - Plane || out > UINTPTR_MAX - Plane ||
        (in < out + Plane && out < in + Plane)) return false;
#endif
    target = [result newTextureWithDescriptor:dst offset:0 bytesPerRow:Row];
    if (!target || target.buffer != result || target.bufferOffset || target.bufferBytesPerRow != Row ||
        target.width != Width || target.height != Height || target.pixelFormat != MTLPixelFormatRGBA8Unorm ||
        target.storageMode != MTLStorageModeShared || !(target.usage & MTLTextureUsageRenderTarget)) return false;
#else
    dst.storageMode = MTLStorageModePrivate;
    dst.usage = MTLTextureUsageRenderTarget;
    target = [device newTextureWithDescriptor:dst];
    result = [device newBufferWithLength:Plane options:MTLResourceStorageModeShared];
    if (!upload || !target || !result.contents || result.length < Plane) return false;
#endif
    if (micros() >= end) return fail("timeout");
    stage = "ok";
    return true;
}

bool tb_frame_metal_start(void)
{
    @autoreleasepool {
        @try {
            tb_frame_metal_stop();
            ready = prepare();
        } @catch (id exception) {
            ready = fail("exception");
        }
        if (!ready) tb_frame_metal_stop();
        return ready;
    }
}

#if TB_FRAME_PROFILE
static bool render_frame(const uint8_t *rgba, size_t stride, struct TbFramePass *info)
#else
static bool render_frame(const uint8_t *rgba, size_t stride, uint8_t *readback, size_t capacity)
#endif
{
    if (!tb_frame_allowed()) return fail("gate");
    const uint64_t begin = micros();
    uint64_t end = begin + 1000000;
#if TB_FRAME_NOTIFY
    if (info->deadline_us < end) end = info->deadline_us;
    if (begin >= end) return fail("timeout");
#endif
#if TB_FRAME_PROFILE && !TB_FRAME_PACED
    uint8_t *readback = info->spare;
    const size_t capacity = Plane;
#endif
    METAL_STEP(4, "upload");
    // The existing first argument borrows packed NV12 in the YUV variant.
#if TB_FRAME_YUV_GPU
    if (stride != UploadRow) return false;
#endif
#if TB_FRAME_PACED
    // No secondary CPU region. The upload and shared readback must still be disjoint.
    if (!rgba || stride != UploadRow || !info->use_notify || info->next || info->spare) return false;
    const uintptr_t src = (uintptr_t)rgba;
    const size_t span = Plane;
    if (src > UINTPTR_MAX - span) return false;
#else
    if (!rgba || !readback || stride < UploadRow || stride > (SIZE_MAX - UploadRow) / (UploadHeight - 1) ||
        capacity < Plane) return false;
    const uintptr_t src = (uintptr_t)rgba, dst = (uintptr_t)readback;
    const size_t span = (UploadHeight - 1) * stride + UploadRow;
    if (src > UINTPTR_MAX - span || dst > UINTPTR_MAX - Plane ||
        (dst < src + span && src < dst + Plane)) return false;
#endif
    void *sentinel = result.contents;
    if (!sentinel) return false;
#if TB_FRAME_PROFILE
    // No CPU workspace may overlap the GPU destination.
    const uintptr_t shared = (uintptr_t)sentinel;
    if (shared > UINTPTR_MAX - Plane || (shared < src + span && src < shared + Plane) ||
#if !TB_FRAME_PACED
        (shared < dst + Plane && dst < shared + Plane) ||
#endif
        result.length < Plane) return false;
#endif
#if TB_FRAME_NV12_PREFETCH
    // The upcoming NV12 input must be disjoint from the pending upload,
    // the immutable RGBA reference and the GPU's shared readback buffer.
    if (!info->use_notify || info->next >= TbStripes || !!info->ahead != !!info->next) return false;
    if (info->ahead) {
        const uintptr_t p = (uintptr_t)info->ahead;
        if (p > UINTPTR_MAX - span || (p < src + span && src < p + span) ||
            (p < dst + Plane && dst < p + span) || (p < shared + Plane && shared < p + span))
            return false;
    }
#endif
#if TB_FRAME_LINEAR_UPLOAD
    if (rgba != inputPixels || uploadBuffer.contents != rgba || uploadBuffer.length < Plane) return false;
#else
    [upload replaceRegion:MTLRegionMake2D(0, 0, UploadWidth, UploadHeight) mipmapLevel:0
                withBytes:rgba bytesPerRow:stride];
#endif
    memset(sentinel, 0x5a, Plane);

    stage = "command";
    __attribute__((objc_precise_lifetime)) id<MTLCommandBuffer> cb = [queue commandBuffer];
    if (!cb) return false;
#if TB_FRAME_PROGRESS
    // A failed progress write must not abandon an active render encoder.
    METAL_STEP(5, "draw");
#endif
    stage = "render";
    MTLRenderPassDescriptor *pass = [passClass renderPassDescriptor];
    pass.colorAttachments[0].texture = target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 0);
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> render = [cb renderCommandEncoderWithDescriptor:pass];
    if (!render) return false;
    stage = "draw";
    [render setRenderPipelineState:pipeline];
    [render setViewport:(MTLViewport){0, 0, Width, Height, 0, 1}];
    [render setScissorRect:(MTLScissorRect){0, 0, Width, Height}];
    [render setFragmentTexture:upload atIndex:0];
    [render drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [render endEncoding];

#if !TB_FRAME_LINEAR_TARGET
    stage = "blit";
    id<MTLBlitCommandEncoder> blit = [cb blitCommandEncoder];
    if (!blit) return false;
    [blit copyFromTexture:target sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
        sourceSize:MTLSizeMake(Width, Height, 1) toBuffer:result destinationOffset:0
        destinationBytesPerRow:Row destinationBytesPerImage:Plane];
    [blit endEncoding];
#endif
    if (!tb_frame_allowed()) return fail("gate");
    if (micros() >= end) return fail("timeout");
#if TB_FRAME_NOTIFY
    dispatch_semaphore_t wake = nil;
    bool expired = false;
    if (info->use_notify) {
        // Private to this command. The block owns only the semaphore, so a
        // late callback cannot access the caller's stack or wake another pass.
        wake = dispatch_semaphore_create(0);
        if (!wake) return fail("command");
        [cb addCompletedHandler:^(id<MTLCommandBuffer> completed) {
            (void)completed;
            dispatch_semaphore_signal(wake);
        }];
        if (!tb_frame_allowed()) return fail("gate");
        if (micros() >= end) return fail("timeout");
    }
#endif
    METAL_STEP(6, "commit");
    [cb commit];
#if TB_FRAME_PROFILE
    const uint64_t submitted = micros();
#endif
    METAL_STEP(7, "status");
    for (;;) {
        MTLCommandBufferStatus status = cb.status;
#if TB_FRAME_NOTIFY
        // A semaphore signal is never proof of a successful GPU command.
        if (wake && cb.error) return fail("driver");
#endif
        if (micros() >= end) return fail("timeout");
        if (status == MTLCommandBufferStatusCompleted) break;
        if (status != MTLCommandBufferStatusCommitted && status != MTLCommandBufferStatusScheduled)
            return fail("driver");
#if TB_FRAME_POLL
#if TB_FRAME_NOTIFY
#if TB_FRAME_NV12_PREFETCH
        // Run at most once, only after commit and a pending status. If the
        // command is already complete, the next iteration restores normally.
        if (wake && info->ahead && !info->attempted) {
            if (!tb_frame_allowed()) return fail("gate");
            const uint64_t before = micros();
            if (before >= end) return fail("timeout");
            info->attempted = true;
            info->valid = tb_frame_next_nv12(info->index, info->frame, info->next, info->ahead);
            const uint64_t after = micros();
            if (after >= end) return fail("timeout");
            info->prefetch_us = (unsigned)(after - before);
            if (!tb_frame_allowed()) return fail("gate");
            continue;
        }
#endif
        if (wake) {
            if (!tb_frame_allowed()) return fail("gate");
            // Bound spurious wakeups too. Normal timeouts need at most 50
            // checks in a one-second command, even if the handler is lost.
            if (info->notice.calls >= 64) return fail("driver");
            const uint64_t before = micros();
            if (before >= end) return fail("timeout");
            const uint64_t slice = end - before < 20000 ? end - before : 20000;
            const dispatch_time_t until = dispatch_time(DISPATCH_TIME_NOW, (int64_t)(slice*NSEC_PER_USEC));
            expired = dispatch_semaphore_wait(wake, until) != 0;
            const unsigned elapsed = (unsigned)(micros()-before);
            ++info->notice.calls;
            info->notice.total_us += elapsed;
            if (elapsed > info->notice.max_us) info->notice.max_us = elapsed;
            info->notice.timeouts += expired;
            continue;
        }
#endif
        // Check the same gate on the first pending poll in both groups.
        // Only the requested sleep interval differs. No speculative work.
        if (!info->sleep.calls && !tb_frame_allowed()) return fail("gate");
        const uint64_t before = micros();
        if (before >= end) return fail("timeout");
        usleep(tb_frame_poll_delay(info->fixed_poll, before - submitted));
        const uint64_t after = micros();
        if (after >= end) return fail("timeout");
        tb_frame_note_sleep(&info->sleep, (unsigned)(after - before));
#elif TB_FRAME_PROFILE
        // Never submit another command or touch the shared destination here.
        if (info->next && !info->attempted) {
            if (!tb_frame_allowed()) return fail("gate");
            const uint64_t before = micros();
            if (before >= end) return fail("timeout");
            info->attempted = true;
            info->valid = tb_frame_prefetch(info->index, info->next, info->spare);
            info->prefetch_us = (unsigned)(micros()-before);
            continue;
        }
#if TB_FRAME_PAIR
        if (info->copy) usleep(1000);
        else
#endif
            usleep(micros()-submitted < 8000 ? 250 : 1000);
#else
        usleep(1000);
#endif
    }
    if (cb.error) return fail("driver");
#if TB_FRAME_NOTIFY
    if (wake) {
        info->notice.immediate = !info->notice.calls;
        info->notice.fallback = expired;
    }
#endif
#if TB_FRAME_PROFILE
    const uint64_t completed = micros();
    if (completed >= end) return fail("timeout");
#endif
    METAL_STEP(8, "readback");
    const void *pixels = result.contents;
    if (!pixels) return false;
#if TB_FRAME_PROFILE
    if (pixels != sentinel || result.length < Plane) return false;
    if (micros() >= end) return fail("timeout");
    info->submit_us = (unsigned)(submitted-begin);
    info->wait_us = (unsigned)(completed-submitted);
    info->pixels = pixels;
#else
    memcpy(readback, pixels, Plane);
#endif
    stage = "ok";
    return true;
}

#if TB_FRAME_PROFILE
bool tb_frame_metal_profile(const uint8_t *rgba, size_t stride, struct TbFramePass *info)
#else
bool tb_frame_metal_draw(const uint8_t *rgba, size_t stride, uint8_t *readback, size_t readbackBytes)
#endif
{
#if TB_FRAME_PROFILE
    if (!info) return false;
    info->pixels = NULL;
    info->attempted = info->valid = false;
    info->submit_us = info->wait_us = info->prefetch_us = 0;
#if TB_FRAME_NOTIFY
    info->notice = (struct TbFrameNotify){0};
#endif
#if TB_FRAME_POLL
    info->sleep = (struct TbFrameSleep){0};
#endif
#endif
    if (!ready) return false;
    // A failed or timed-out command must never share its buffers with the
    // next upload. Normal Metal command buffers retain resources until done.
    ready = false;
    @autoreleasepool {
        @try {
#if TB_FRAME_PROFILE
            ready = render_frame(rgba, stride, info);
#else
            ready = render_frame(rgba, stride, readback, readbackBytes);
#endif
        } @catch (id exception) {
            return fail("exception");
        }
        return ready;
    }
}
