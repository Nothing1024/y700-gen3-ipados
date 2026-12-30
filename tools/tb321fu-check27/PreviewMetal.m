// SPDX-License-Identifier: BSD-2-Clause-Patent
// One strip in flight. No drawable, IOSurface, device queries or CPU fallback.
#if CHECK27_PREVIEW_METAL
#import "PreviewMetal.h"
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include <TbFrameShader27.h>
#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif
#if !TB_FRAME_SHADER_YUV_GPU
#error "Expected the offline NV12 fragment shader"
#endif

enum { W = PreviewWidth, H = PreviewHeight / 4, Row = 4*W, Stripe = H*Row };
_Static_assert(W == 1280 && H == 180 && Stripe == 921600, "Unexpected shader dimensions");

// A callback keeps exactly its own resources alive. A timeout cannot wake
// another submission or leave a pointer to a frame or stack variable behind.
@interface PreviewFence : NSObject {
@public
    dispatch_semaphore_t done;
    id session, payload;
    id<MTLRenderPipelineState> compiled;
}
- (PreviewStatus)waitUntil:(double)end allowed:(CheckAllowed)allowed;
- (void)complete;
@end

@implementation PreviewFence
- (instancetype)init {
    if (!(self = [super init])) return nil;
    done = dispatch_semaphore_create(0);
    return done ? self : nil;
}

- (void)complete {
    // The driver may retain its handler beyond completion. Drop these holds now.
    session = nil;
    payload = nil;
    dispatch_semaphore_signal(done);
}

- (PreviewStatus)waitUntil:(double)end allowed:(CheckAllowed)allowed {
    for (;;) {
        if (!allowed()) return PreviewStopped;
        double left = end - CACurrentMediaTime();
        if (!(left > 0)) return PreviewMetalTimeout;
        int64_t ns = (int64_t)(fmin(left, .002) * NSEC_PER_SEC);
        if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, ns)) == 0) {
            if (!allowed()) return PreviewStopped;
            return CACurrentMediaTime() < end ? PreviewOK : PreviewMetalTimeout;
        }
    }
}
@end

@implementation PreviewMetal {
    id<MTLDevice> _device;
    id<MTLCommandQueue> _queue;
    id<MTLRenderPipelineState> _pipeline;
    id<MTLTexture> _upload, _target;
    id<MTLBuffer> _result;
    double _deadline;
    BOOL _ready, _started;
}

- (PreviewStatus)prepareUntil:(double)deadline allowed:(CheckAllowed)allowed {
    if (_started || NSThread.isMainThread) return PreviewMetalUnavailable;
    _started = YES;
    if (!allowed()) return PreviewStopped;
    double now = CACurrentMediaTime();
    if (!(deadline > now)) return PreviewMetalTimeout;
    _deadline = fmin(deadline, now + PreviewSeconds);
    double end = fmin(_deadline, now + 1.);
    @try {
        _device = MTLCreateSystemDefaultDevice();
        if (!_device) return PreviewMetalUnavailable;
        dispatch_data_t data = dispatch_data_create(frameShader, sizeof frameShader, NULL,
                                                     DISPATCH_DATA_DESTRUCTOR_DEFAULT);
        if (!data) return PreviewMetalUnavailable;
        id<MTLLibrary> lib = [_device newLibraryWithData:data error:NULL];
        if (!lib) return PreviewMetalUnavailable;
        MTLRenderPipelineDescriptor *pd = [MTLRenderPipelineDescriptor new];
        pd.vertexFunction = [lib newFunctionWithName:@"tb_video_vertex"];
        pd.fragmentFunction = [lib newFunctionWithName:@"tb_video_fragment"];
        if (!pd.vertexFunction || !pd.fragmentFunction) return PreviewMetalUnavailable;
        pd.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
        PreviewFence *fence = [PreviewFence new];
        if (!fence) return PreviewMetalUnavailable;
        fence->session = self;
        fence->payload = @[lib, pd];
        if (!allowed()) return PreviewStopped;
        if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
        [_device newRenderPipelineStateWithDescriptor:pd completionHandler:
            ^(id<MTLRenderPipelineState> state, NSError *error) {
                if (!error) fence->compiled = state;
                [fence complete];
            }];
        PreviewStatus status = [fence waitUntil:end allowed:allowed];
        if (status != PreviewOK) return status;
        _pipeline = fence->compiled;
        if (!_pipeline) return PreviewMetalUnavailable;
        _queue = [_device newCommandQueue];
        MTLTextureDescriptor *src = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
            width:W/4 height:H+H/2 mipmapped:NO];
        src.storageMode = MTLStorageModeShared;
        src.usage = MTLTextureUsageShaderRead;
        _upload = [_device newTextureWithDescriptor:src];
        MTLTextureDescriptor *dst = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
            width:W height:H mipmapped:NO];
        dst.storageMode = MTLStorageModePrivate;
        dst.usage = MTLTextureUsageRenderTarget;
        _target = [_device newTextureWithDescriptor:dst];
        _result = [_device newBufferWithLength:Stripe options:MTLResourceStorageModeShared];
        if (!_queue || !_upload || !_target || !_result.contents || _result.length < Stripe)
            return PreviewMetalUnavailable;
        if (!allowed()) return PreviewStopped;
        if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
        _ready = YES;
        return PreviewOK;
    } @catch (NSException *exception) {
        return PreviewMetalUnavailable;
    }
}

- (PreviewStatus)draw:(NSMutableData *)image offset:(size_t)start until:(double)end allowed:(CheckAllowed)allowed {
    // replaceRegion copies synchronously. The same storage later receives verified command output.
    uint8_t *dst = (uint8_t *)image.mutableBytes + start;
    [_upload replaceRegion:MTLRegionMake2D(0, 0, W/4, H+H/2) mipmapLevel:0 withBytes:dst bytesPerRow:W];
    void *shared = _result.contents;
    if (!shared || _result.length < Stripe) return PreviewMetalError;
    memset(shared, 0x5a, Stripe);
    id<MTLCommandBuffer> cmd = [_queue commandBuffer];
    if (!cmd) return PreviewMetalError;
    MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture = _target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 0);
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> render = [cmd renderCommandEncoderWithDescriptor:pass];
    if (!render) return PreviewMetalError;
    [render setRenderPipelineState:_pipeline];
    [render setViewport:(MTLViewport){0,0,W,H,0,1}];
    [render setScissorRect:(MTLScissorRect){0,0,W,H}];
    [render setFragmentTexture:_upload atIndex:0];
    [render drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [render endEncoding];
    id<MTLBlitCommandEncoder> copy = [cmd blitCommandEncoder];
    if (!copy) return PreviewMetalError;
    [copy copyFromTexture:_target sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
        sourceSize:MTLSizeMake(W,H,1) toBuffer:_result destinationOffset:0
        destinationBytesPerRow:Row destinationBytesPerImage:Stripe];
    [copy endEncoding];
    if (!allowed()) return PreviewStopped;
    if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
    PreviewFence *fence = [PreviewFence new];
    if (!fence) return PreviewMetalError;
    fence->session = self;
    fence->payload = image;
    [cmd addCompletedHandler:^(id<MTLCommandBuffer> finished) {
        (void)finished;
        [fence complete];
    }];
    if (!allowed()) return PreviewStopped;
    if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
    [cmd commit];
    PreviewStatus status = [fence waitUntil:end allowed:allowed];
    if (status != PreviewOK) return status;
    if (cmd.status != MTLCommandBufferStatusCompleted || cmd.error ||
        shared != _result.contents || _result.length < Stripe) return PreviewMetalError;
    memcpy(dst, shared, Stripe);
    return PreviewOK;
}

- (PreviewStatus)convert:(NSMutableData *)image planes:(uint8_t *const *)planes
                 strides:(const int *)strides allowed:(CheckAllowed)allowed {
    if (!_ready || NSThread.isMainThread) return PreviewMetalUnavailable;
    _ready = NO;
    if (image.length != PreviewBytes || !image.mutableBytes || !planes || !strides) return PreviewMetalError;
    for (int i=0; i<3; ++i)
        if (!planes[i] || strides[i] < (i ? W/2 : W) || strides[i] > 16384) return PreviewFrameError;
    double end = fmin(_deadline, CACurrentMediaTime() + .250);
    @try {
        for (int top=0; top<PreviewHeight; top+=H) @autoreleasepool {
            if (!allowed()) return PreviewStopped;
            if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
            // Pack a stripe into its unexposed RGBA destination. No second frame-sized staging buffer.
            uint8_t *dst = (uint8_t *)image.mutableBytes + top*Row;
            if (strides[0] == W) {
                memcpy(dst, planes[0]+top*W, W*H);
            } else {
                for (int y=0; y<H; ++y)
                    memcpy(dst+y*W, planes[0]+(top+y)*strides[0], W);
            }
            for (int y=0; y<H/2; ++y) {
                const uint8_t *u = planes[1]+(top/2+y)*strides[1];
                const uint8_t *v = planes[2]+(top/2+y)*strides[2];
                uint8_t *uv = dst+(H+y)*W;
#if defined(__aarch64__) && defined(__ARM_NEON)
                _Static_assert(W % 32 == 0, "Expected complete chroma vectors");
                for (int x=0; x<W/2; x+=16) {
                    uint8x16x2_t pair = {{vld1q_u8(u+x), vld1q_u8(v+x)}};
                    vst2q_u8(uv+2*x, pair);
                }
#else
                for (int x=0; x<W/2; ++x) {
                    uv[2*x] = u[x];
                    uv[2*x+1] = v[x];
                }
#endif
            }
            PreviewStatus status = [self draw:image offset:top*Row until:end allowed:allowed];
            if (status != PreviewOK) return status;
        }
        if (!allowed()) return PreviewStopped;
        if (CACurrentMediaTime() >= end) return PreviewMetalTimeout;
        _ready = YES;
        return PreviewOK;
    } @catch (NSException *exception) {
        return PreviewMetalError;
    }
}
@end
#endif
