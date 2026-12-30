// SPDX-License-Identifier: BSD-2-Clause-Patent
// One verified HEVC IDR from HD97CopyIDR. This step never requests display.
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
#import "HD97.h"
#import <VideoToolbox/VideoToolbox.h>
#if defined(TB_AV_PORT227)
#import "HD168Port.h"
#endif

typedef struct {
    unsigned calls, images;
    OSStatus error;
    VTDecodeInfoFlags flags;
    CMTime pts, duration;
    CVImageBufferRef image;
} HD97Output;

// A copied output block owns only its receipt, never a gate, UI or caller address.
@interface HD97Receipt : NSObject {
@public
    BOOL closed;
#if defined(TB_AV_PORT227)
    BOOL retiredClean227;
#endif
    unsigned late;
#if defined(CHECK27_DELIVERY_ACCESS168)
    uint64_t firstAt;
#endif
    HD97Output output;
}
@end

@implementation HD97Receipt
- (void)dealloc {
    if (output.image) CFRelease(output.image);
}
@end

#if defined(TB_AV_PORT227)
BOOL HD97PortCanPublish227(void) {
    unsigned detached = 0;
    return HD168Final(HD168Single(), &detached);
}

// Read the closed receipt and the retired port separately. Each callback
// contributes to at most one counter. A receiver still executing at retirement
// vetoes publication even if it later finishes without a late callback.
static NSString *late227(HD97Receipt *receipt, unsigned *late) {
    unsigned closed, detached = 0;
    @synchronized (receipt) { closed = receipt->late; }
    BOOL clean = HD168Final(HD168Single(), &detached);
    *late = detached > UINT_MAX - closed ? UINT_MAX : closed + detached;
    if (!receipt->retiredClean227 || (!clean && !detached)) return @"worker";
    return *late ? @"late" : nil;
}
#endif

static NSString *stopReason(uint64_t end, HD97Gate gate, uint64_t *last) {
    BOOL active = gate && gate();
    NSProcessInfoThermalState heat = NSProcessInfo.processInfo.thermalState;
    uint64_t now = HD97NowNS();
    if (!now || now < *last) return @"clock";
    *last = now;
    if (now >= end) return @"deadline";
    if (end - now > 6000000000ull) return @"clock";
    if (heat != NSProcessInfoThermalStateNominal && heat != NSProcessInfoThermalStateFair)
        return @"thermal";
    return active ? nil : @"cancelled";
}

#if defined(TB_AV_SHARED126)
#if TB_AV_SHARED126 != 1 || TB_AV_HANDOFF109 != 1 || TB_AV_IDR101 != 1 || defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_VIDEO_HUB)
#error "The timed pool observation needs the single IDR and handoff counters"
#endif
#endif
#if defined(CHECK27_DELIVERY_SHARED120)
#if CHECK27_DELIVERY_SHARED120 != 1 || defined(TB_AV_IDR101) || defined(CHECK27_VIDEO_HUB)
#error "The optional pool flag is for the standalone delivery app only"
#endif
#endif
#if defined(CHECK27_DELIVERY_SHARED120) || defined(TB_AV_SHARED126)
// No buffer allocation or session mutation. A failed observation never
// replaces the original callback error. Never hold a receipt lock across VT.
static void observeShared120(VTDecompressionSessionRef session, HD97Receipt *receipt,
                             uint64_t end, HD97Gate gate, uint64_t *last, NSMutableDictionary *info) {
    CFTypeRef value = NULL;
    @try {
        if (stopReason(end, gate, last)) return;
        @synchronized (receipt) { if (receipt->late) return; }
        OSStatus code = VTSessionCopyProperty(session,
            kVTDecompressionPropertyKey_PixelBufferPoolIsShared, NULL, &value);
        if (stopReason(end, gate, last)) return;
        info[@"shared_status"] = @(code);
        if (!code && value && CFGetTypeID(value) == CFBooleanGetTypeID())
            info[@"shared"] = @((BOOL)CFBooleanGetValue(value));
    } @catch (__unused NSException *exception) {
        // No observation when the public getter raises an exception.
    } @finally {
        if (value) CFRelease(value);
    }
}
#endif

static BOOL validTime(CMTime t, BOOL duration) {
    return CMTIME_IS_NUMERIC(t) && t.timescale > 0 && !t.epoch && !CMTIME_HAS_BEEN_ROUNDED(t) &&
        (duration ? t.timescale % 30 == 0 && t.value == t.timescale / 30 : t.value == 0);
}

#if defined(CHECK27_DELIVERY_ACCESS168)
#import "HD168Receive.h"
#endif

static NSString *receive(CMSampleBufferRef idr, uint64_t end, HD97Gate gate, uint64_t *last,
                         NSMutableDictionary *info, HD97Output *r, HD97Receipt *receipt) {
    NSString *stop = stopReason(end, gate, last);
    if (stop) return stop;
    // The reader owns the file, parameter-set and byte-for-byte checks.
    if (!idr || !CMSampleBufferIsValid(idr) || !CMSampleBufferDataIsReady(idr) ||
        CMSampleBufferGetNumSamples(idr) != 1 || !CMSampleBufferGetDataBuffer(idr) ||
        CMSampleBufferGetImageBuffer(idr) || CMSampleBufferGetTotalSampleSize(idr) != HD97PacketBytes ||
        !validTime(CMSampleBufferGetPresentationTimeStamp(idr), NO) ||
        !validTime(CMSampleBufferGetDecodeTimeStamp(idr), NO) ||
        !validTime(CMSampleBufferGetDuration(idr), YES)) return @"input";
    CMVideoFormatDescriptionRef format = CMSampleBufferGetFormatDescription(idr);
    if (!format || CMFormatDescriptionGetMediaType(format) != kCMMediaType_Video ||
        CMFormatDescriptionGetMediaSubType(format) != kCMVideoCodecType_HEVC) return @"input";
    CMVideoDimensions size = CMVideoFormatDescriptionGetDimensions(format);
    if (size.width != HD97Width || size.height != HD97Height) return @"input";
#if defined(TB_AV_SURFACE185)
    // A failed local receiver allocation never attempted a VT session.
    if (!receipt) return @"worker";
#else
    if (!receipt) return @"session";
#endif
    VTDecompressionOutputHandler handler = ^(OSStatus status, VTDecodeInfoFlags flags,
                                             CVImageBufferRef image, CMTime pts, CMTime duration) {
        @synchronized (receipt) {
            if (receipt->closed) {
                if (receipt->late < UINT_MAX) ++receipt->late;
                return;
            }
            HD97Output *out = &receipt->output;
            if (out->calls < UINT_MAX) ++out->calls;
            if (image && out->images < UINT_MAX) ++out->images;
            if (!out->error) out->error = status;
            out->flags |= flags;
            if (out->calls == 1) {
#if defined(CHECK27_DELIVERY_ACCESS168)
                receipt->firstAt = HD97NowNS();
#endif
                out->pts = pts;
                out->duration = duration;
                if (image) out->image = (CVImageBufferRef)CFRetain(image);
            }
        }
    };
#if defined(CHECK27_DELIVERY_ACCESS168)
    return HD168Decode(idr, end, gate, last, info, r, receipt, handler);
#else
#if defined(TB_AV_SURFACE185)
    static const char marker185[] __attribute__((used)) = "TB321FU_AV_SURFACE_185";
    NSDictionary *attributes = @{
        (__bridge NSString *)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange),
        (__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey: [NSDictionary dictionary]};
#else
    NSDictionary *attributes = @{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:
                                    @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)};
#endif
    VTDecompressionSessionRef session = NULL;
    CFTypeRef hw = NULL;
#if defined(TB_AV_PORT227)
    static const char markerPort227[] __attribute__((used)) = "TB321FU_AV_PORT_227";
    HD168Port *port = HD168Single();
    VTDecompressionOutputCallbackRecord receiver = {0};
    BOOL attached = NO;
#endif
    @try {
        stop = stopReason(end, gate, last);
        if (stop) return stop;
#if defined(TB_AV_PORT227)
        attached = HD168Attach(port, handler, &receiver);
        if (!attached) return @"worker";
#endif
#if defined(TB_AV_SURFACE185)
        info[@"surface_requested"] = @YES;
#endif
#if defined(TB_AV_RECORD227)
        static const char markerRecord227[] __attribute__((used)) = "TB321FU_AV_RECORD_227";
        OSStatus rc = VTDecompressionSessionCreate(NULL, format, NULL,
                          (__bridge CFDictionaryRef)attributes, &receiver, &session);
#else
        OSStatus rc = VTDecompressionSessionCreate(NULL, format, NULL,
                          (__bridge CFDictionaryRef)attributes, NULL, &session);
#endif
        if (rc || !session) { info[@"error"] = @(rc); return @"session"; }
        stop = stopReason(end, gate, last);
        if (stop) return stop;
        VTDecodeInfoFlags flags = 0;
#if defined(TB_AV_WAIT215)
        static const char markerWait215[] __attribute__((used)) = "TB321FU_AV_WAIT_215";
#if defined(TB_AV_ASYNC215)
        static const char markerAsync215[] __attribute__((used)) = "TB321FU_AV_ASYNC_215";
        const VTDecodeFrameFlags options = kVTDecodeFrame_EnableAsynchronousDecompression;
#else
        const VTDecodeFrameFlags options = 0;
#endif
        OSStatus waitStatus = 0;
        unsigned seenAtReturn = 0;
#endif
#if defined(TB_AV_PORT227)
        if (!HD168Arm(port)) return @"worker";
#endif
        @try {
#if defined(TB_AV_WAIT215)
#if defined(TB_AV_RECORD227)
            rc = VTDecompressionSessionDecodeFrame(session, idr, options, NULL, &flags);
#elif defined(TB_AV_PORT227)
            // Capture the callback record by value. Its context is the
            // process-lifetime port, never a caller or stack address.
            rc = VTDecompressionSessionDecodeFrameWithOutputHandler(session, idr, options, &flags,
                ^(OSStatus status, VTDecodeInfoFlags raw, CVImageBufferRef image, CMTime pts, CMTime duration) {
                    receiver.decompressionOutputCallback(receiver.decompressionOutputRefCon, NULL,
                                                          status, raw, image, pts, duration);
                });
#else
            rc = VTDecompressionSessionDecodeFrameWithOutputHandler(session, idr, options, &flags, handler);
#endif
            // First acquisition after submission. Do not hold the receipt lock across VT calls.
            @synchronized (receipt) { seenAtReturn = receipt->output.calls; }
            if (!rc) {
                stop = stopReason(end, gate, last);
                if (stop) return stop;
                // The independent six-second outer deadline remains in effect while this worker drains.
                waitStatus = VTDecompressionSessionWaitForAsynchronousFrames(session);
            }
#else
            rc = VTDecompressionSessionDecodeFrameWithOutputHandler(session, idr, 0, &flags, handler);
#endif
        } @finally {
            @synchronized (receipt) {
                receipt->closed = YES;
                *r = receipt->output;
                receipt->output.image = NULL;
            }
            info[@"callbacks"] = @(r->calls);
            info[@"images"] = @(r->images);
            info[@"callback_flags"] = @(r->flags);
            if (r->calls) {
                info[@"callback"] = @(r->error);
                BOOL pts = validTime(r->pts, NO), duration = validTime(r->duration, YES);
                info[@"pts"] = @(pts);
                info[@"duration"] = @(duration);
                info[@"timing"] = @((BOOL)(pts && duration));
            }
        }
        info[@"submit"] = @(rc);
        info[@"submit_flags"] = @(flags);
#if defined(TB_AV_WAIT215)
        info[@"callbacks_at_return"] = @(seenAtReturn);
        info[@"async_requested"] = @((BOOL)(options != 0));
        if (!rc) info[@"wait"] = @(waitStatus);
        info[@"error"] = @(rc ? rc : r->error ? r->error : waitStatus);
#else
        info[@"error"] = @(rc ? rc : r->error);
#endif
        stop = stopReason(end, gate, last);
        if (stop) return stop;
        OSStatus query = VTSessionCopyProperty(session,
            kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, NULL, &hw);
        info[@"hardware_status"] = @(query);
        if (!query && hw && CFGetTypeID(hw) == CFBooleanGetTypeID())
            info[@"hardware"] = CFBooleanGetValue(hw) ? @"hardware" : @"software";
        if (rc) return @"submit";
#if defined(CHECK27_DELIVERY_SHARED120) || defined(TB_AV_SHARED126)
        if (r->error == kVTVideoDecoderMalfunctionErr && !flags && !r->flags && r->calls == 1 &&
#if defined(TB_AV_WAIT215)
            !waitStatus &&
#endif
            !r->images && !r->image && [info[@"timing"] boolValue] && [info[@"hardware"] isEqual:@"hardware"])
            observeShared120(session, receipt, end, gate, last, info);
#endif
        if (r->error) return @"callback";
#if defined(TB_AV_WAIT215)
        if (waitStatus) return @"wait";
        if (!options && r->calls && !seenAtReturn) return @"late";
#endif
        flags |= r->flags;
#if defined(TB_AV_ASYNC215)
        // Preserve both raw flag words. Only a completed, successful wait accepts this bit.
        flags &= ~kVTDecodeInfo_Asynchronous;
#endif
        if (flags & kVTDecodeInfo_Asynchronous) return @"async";
        if (flags & (kVTDecodeInfo_FrameDropped | kVTDecodeInfo_SkippedLeadingFrameDropped)) return @"dropped";
        if (flags & kVTDecodeInfo_FrameInterrupted) return @"interrupted";
        if (flags & ~kVTDecodeInfo_ImageBufferModifiable) return @"flags";
        return nil;
    } @finally {
#if defined(TB_AV_PORT227)
        @try {
#endif
            if (hw) CFRelease(hw);
            if (session) {
                @try { VTDecompressionSessionInvalidate(session); }
                @finally { CFRelease(session); }
            }
#if defined(TB_AV_PORT227)
        } @finally {
            if (attached) receipt->retiredClean227 = HD168Retire(port);
        }
#endif
    }
#endif
}

static NSString *package(HD97Output r, uint64_t end, HD97Gate gate, uint64_t *last,
                         NSMutableDictionary *info, CMSampleBufferRef *result) {
    if (!r.calls) return @"no_callback";
    if (r.calls != 1) return @"duplicate";
    if (!r.image) return @"no_image";
    NSDictionary *pixels = nil;
    BOOL matched = HD97Check420(r.image, end, gate, &pixels);
    info[@"pixel_status"] = pixels[@"status"] ?: @"missing";
#if defined(TB_AV_SURFACE185)
    // Only record whether this very image has a surface. Never export it.
    if (CFGetTypeID(r.image) == CVPixelBufferGetTypeID())
        info[@"has_surface"] = @((BOOL)(CVPixelBufferGetIOSurface(r.image) != NULL));
#endif
    for (NSString *key in @[@"format", @"checked", @"crc", @"matched", @"matrix", @"primaries", @"transfer"])
        if (pixels[key]) info[key] = pixels[key];
    NSString *stop = stopReason(end, gate, last);
    if (stop) return stop;
    if (![info[@"timing"] boolValue]) return @"timing";
    if (!matched || ![pixels[@"matched"] boolValue] || ![pixels[@"status"] isEqual:@"ok"]) return @"pixels";

    CMVideoFormatDescriptionRef format = NULL;
    @try {
        OSStatus rc = CMVideoFormatDescriptionCreateForImageBuffer(NULL, r.image, &format);
        if (rc || !format) { info[@"error"] = @(rc); return @"format"; }
        stop = stopReason(end, gate, last);
        if (stop) return stop;
        CMSampleTimingInfo timing = {r.duration, r.pts, kCMTimeInvalid};
        rc = CMSampleBufferCreateReadyWithImageBuffer(NULL, r.image, format, &timing, result);
        if (rc || !*result) { info[@"error"] = @(rc); return @"wrap"; }
        if (!CMSampleBufferIsValid(*result) || !CMSampleBufferDataIsReady(*result) ||
            CMSampleBufferGetNumSamples(*result) != 1 || CMSampleBufferGetImageBuffer(*result) != r.image ||
            !validTime(CMSampleBufferGetPresentationTimeStamp(*result), NO) ||
            !validTime(CMSampleBufferGetDuration(*result), YES) ||
            !CMTIME_IS_INVALID(CMSampleBufferGetDecodeTimeStamp(*result))) return @"identity";
        return nil;
    } @finally {
        if (format) CFRelease(format);
    }
}

CMSampleBufferRef HD97CopyVTImage(CMSampleBufferRef idr, uint64_t deadlineNS,
                                  HD97Gate gate, NSDictionary **facts) {
    if (!facts) return NULL;
    NSMutableDictionary *info = [@{@"hardware":@"unknown", @"error":@0} mutableCopy];
    NSString *status = nil;
    HD97Output r = {0};
    CMSampleBufferRef result = NULL;
    uint64_t last = 0;
    @try {
        if ([NSThread isMainThread]) status = @"thread";
        else {
            HD97Receipt *receipt = [HD97Receipt new];
            status = receive(idr, deadlineNS, gate, &last, info, &r, receipt);
            if (!status) status = stopReason(deadlineNS, gate, &last);
            if (!status) {
#if defined(TB_AV_PORT227)
                unsigned late;
                status = late227(receipt, &late);
#else
                @synchronized (receipt) { if (receipt->late) status = @"late"; }
#endif
            }
#if defined(CHECK27_DELIVERY_ACCESS168)
            if (!status && !HD168Ready(info)) status = @"port";
            if (!status) status = HD168Room(deadlineNS, gate, &last);
            if (!status && r.image && CFGetTypeID(r.image) == CVPixelBufferGetTypeID())
                info[@"has_surface"] = @((BOOL)(CVPixelBufferGetIOSurface(r.image) != NULL));
#endif
            if (!status) status = package(r, deadlineNS, gate, &last, info, &result);
            if (!status) status = stopReason(deadlineNS, gate, &last);
            if (info[@"submit"]) {
                unsigned late;
#if defined(TB_AV_PORT227)
                NSString *edge = late227(receipt, &late);
                info[@"late"] = @(late);
                if (!status) status = edge;
#else
                @synchronized (receipt) { late = receipt->late; }
                info[@"late"] = @(late);
                if (!status && late) status = @"late";
#endif
            }
#if defined(CHECK27_DELIVERY_ACCESS168)
            if (info[@"retired_clean"]) {
                if (!status) status = HD168Room(deadlineNS, gate, &last);
                if (!HD168Ready(info) && !status) status = @"port";
            }
#endif
        }
    } @catch (__unused NSException *exception) {
        status = @"exception";
    } @finally {
        if (r.image) CFRelease(r.image);
    }
#if defined(CHECK27_DELIVERY_SHARED120) || defined(TB_AV_SHARED126)
    // Reconcile any late callback observed during teardown before publishing.
    if (info[@"shared_status"] && (![status isEqual:@"callback"] || ![info[@"late"] isEqual:@0])) {
        [info removeObjectForKey:@"shared_status"];
        [info removeObjectForKey:@"shared"];
    }
#endif
    if (status && result) { CFRelease(result); result = NULL; }
    info[@"status"] = status ?: @"ok";
    *facts = [info copy];
    return result;
}
