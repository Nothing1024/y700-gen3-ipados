// SPDX-License-Identifier: BSD-2-Clause-Patent
// Single-use route B in the foreground delivery project. Serial worker only.
#pragma once
#import "HD168Port.h"
#import "HD168Input.h"
#if defined(CHECK27_DELIVERY_PAIR199)
__attribute__((used)) static const char HD199Build[] = "check27.pair199.1-3-7-15";
#else
#define HD168TokenInner(x) #x
#define HD168Token(x) HD168TokenInner(x)
__attribute__((used)) static const char HD168Build[] = "check27.access." HD168Token(CHECK27_DELIVERY_ACCESS168);
#endif

BOOL HD168CanSend(void) {
    unsigned late = 0;
    return HD168Final(HD168Single(), &late);
}

static NSString *HD168Room(uint64_t end, HD97Gate gate, uint64_t *last) {
    NSString *stop = stopReason(end, gate, last);
    if (stop) return stop;
    return end - *last > UINT64_C(1500000000) ? nil : @"room";
}

// A failed property query remains an observation. It cannot replace a decoder
// error or turn a successful image into evidence of hardware acceleration.
static BOOL HD168Query(VTDecompressionSessionRef session, NSMutableDictionary *facts,
                       BOOL early, uint64_t *last) {
    CFTypeRef value = NULL;
    @try {
        uint64_t begin = HD97NowNS();
        if (!begin || begin < *last) return NO;
        OSStatus rc = VTSessionCopyProperty(session,
                kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder, NULL, &value);
        uint64_t finish = HD97NowNS();
        NSString *answer = @"unknown";
        if (!rc && value && CFGetTypeID(value) == CFBooleanGetTypeID())
            answer = CFBooleanGetValue(value) ? @"hardware" : @"software";
        NSString *phase = early ? @"before_submit" : @"after_submit";
        facts[phase] = @{@"phase":phase, @"status":@(rc), @"answer":answer,
                         @"begin":@(begin), @"end":@(finish)};
        facts[@"hardware_status"] = @(rc);
        facts[@"hardware"] = answer;
        if (finish < begin) return NO;
        *last = finish;
        return YES;
    } @finally {
        if (value) CFRelease(value);
    }
}

static void HD168Close(HD97Receipt *receipt, HD97Output *r, NSMutableDictionary *facts) {
    @synchronized (receipt) {
        if (receipt->closed) return;
        receipt->closed = YES;
        *r = receipt->output;
        receipt->output.image = NULL;
    }
    facts[@"callbacks"] = @(r->calls);
    facts[@"images"] = @(r->images);
    facts[@"callback_flags"] = @(r->flags);
    if (r->calls) {
        facts[@"callback"] = @(r->error);
        BOOL pts = validTime(r->pts, NO), duration = validTime(r->duration, YES);
        facts[@"pts"] = @(pts);
        facts[@"duration"] = @(duration);
        facts[@"timing"] = @((BOOL)(pts && duration));
    }
}

static NSString *HD168Decode(CMSampleBufferRef idr, uint64_t end, HD97Gate gate, uint64_t *last,
                             NSMutableDictionary *info, HD97Output *r, HD97Receipt *receipt,
                             VTDecompressionOutputHandler handler) {
#if defined(CHECK27_DELIVERY_PAIR199)
    unsigned mode = HD199Mode();
    if (!mode) return @"input";
    info[@"mode"] = @(mode);
#else
    info[@"mode"] = @(CHECK27_DELIVERY_ACCESS168);
#endif
    NSString *stop = HD168Room(end, gate, last);
    if (stop) return stop;
    HD168Port *port = HD168Single();
    VTDecompressionOutputCallbackRecord cb = {0};
    VTDecompressionSessionRef session = NULL;
    CMSampleBufferRef packet = NULL;
    BOOL attached = NO;
    @try {
        packet = HD168CopyPacket(idr, info);
        if (!packet) return @"packet";
        stop = HD168Room(end, gate, last);
        if (stop) return stop;
        NSMutableDictionary *attrs = [@{(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:
                                           @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)} mutableCopy];
        if (HD168Has(HD168Surface))
            attrs[(__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey] = @{};
        NSDictionary *spec = HD168Has(HD168EmptySpec) ? @{} : nil;
#if !defined(CHECK27_DELIVERY_PAIR199)
        if (HD168Has(HD168Support)) {
            uint64_t begin = HD97NowNS();
            BOOL supported = VTIsHardwareDecodeSupported(kCMVideoCodecType_HEVC);
            uint64_t finish = HD97NowNS();
            info[@"support_query"] = @[@(begin), @(finish), @(supported)];
            if (begin < *last || finish < begin) return @"clock";
            *last = finish;
        }
#endif
        attached = HD168Attach(port, handler, &cb);
        if (!attached) return @"port";
        stop = HD168Room(end, gate, last);
        if (stop) return stop;
        info[@"create_ns"] = @(*last);
        OSStatus rc = VTDecompressionSessionCreate(kCFAllocatorDefault,
                CMSampleBufferGetFormatDescription(packet), (__bridge CFDictionaryRef)spec,
                (__bridge CFDictionaryRef)attrs, &cb, &session);
        info[@"created"] = @(rc);
        if (rc || !session) { info[@"error"] = @(rc); return @"session"; }
        stop = HD168Room(end, gate, last);
        if (stop) return stop;
        if (HD168Has(HD168Before)) {
            if (!HD168Query(session, info, YES, last)) return @"clock";
            stop = HD168Room(end, gate, last);
            if (stop) return stop;
        }
        VTDecodeInfoFlags submitFlags = 0;
        VTDecodeFrameFlags options = HD168Has(HD168AllowAsync) ? kVTDecodeFrame_EnableAsynchronousDecompression : 0;
        OSStatus wait = 0;
        BOOL waited = NO;
        if (!HD168Arm(port)) return @"port";
        unsigned seenAtReturn = 0;
        uint64_t before = HD97NowNS(), sent = 0, done = 0;
        if (before < *last) return @"clock";
        if (before >= end) return @"deadline";
        if (end - before <= UINT64_C(1500000000)) return @"room";
        *last = before;
        @try {
            rc = VTDecompressionSessionDecodeFrame(session, packet, options, NULL, &submitFlags);
            // Snapshot before sampling the clock, consulting the gate or waiting.
            // A callback during any of those steps may share the same clock tick.
            // This is an observation after the call, not a fence inside VT.
            @synchronized (receipt) { seenAtReturn = receipt->output.calls; }
            sent = HD97NowNS();
            info[@"submit"] = @(rc);
            info[@"submit_flags"] = @(submitFlags);
            if (sent < before) stop = @"clock";
            else {
                *last = sent;
                stop = HD168Room(end, gate, last);
            }
            // VT has no timed wait. The main-queue ticket still expires at the
            // original deadline. Never start a second job while this unwinds.
            if (!rc && !stop && HD168Has(HD168Wait)) {
                wait = VTDecompressionSessionWaitForAsynchronousFrames(session);
                waited = YES;
                info[@"wait"] = @(wait);
            }
            done = HD97NowNS();
        } @finally {
            HD168Close(receipt, r, info);
            if (info[@"submit"]) info[@"callbacks_at_return"] = @(seenAtReturn);
            info[@"timings_ns"] = @[@(before), @(sent), @(receipt->firstAt), @(done)];
            info[@"error"] = @(rc ? rc : r->error ? r->error : wait);
        }
        if (stop) return stop;
        if (done < *last) return @"clock";
        *last = done;
        stop = HD168Room(end, gate, last);
        if (stop) return stop;
        if (!HD168Has(HD168OnlyBefore) && !HD168Query(session, info, NO, last)) return @"clock";
        if (rc) return @"submit";
        if (r->error) return @"callback";
        if (wait || (HD168Has(HD168Wait) && !waited)) return @"wait";
        if (r->calls && (receipt->firstAt < before || receipt->firstAt > done)) return @"clock";
        if (r->calls && !HD168Has(HD168AllowAsync) &&
            (!seenAtReturn || receipt->firstAt > sent)) return @"late";
        VTDecodeInfoFlags flags = submitFlags | r->flags;
        if (HD168Has(HD168AllowAsync) && waited) flags &= ~kVTDecodeInfo_Asynchronous;
        if (flags & kVTDecodeInfo_Asynchronous) return @"async";
        if (flags & (kVTDecodeInfo_FrameDropped | kVTDecodeInfo_SkippedLeadingFrameDropped)) return @"dropped";
        if (flags & kVTDecodeInfo_FrameInterrupted) return @"interrupted";
        if (flags & ~kVTDecodeInfo_ImageBufferModifiable) return @"flags";
        return nil;
    } @finally {
        @try {
            @try {
                HD168Close(receipt, r, info);
            } @finally {
                if (session) {
                    @try { VTDecompressionSessionInvalidate(session); }
                    @finally { CFRelease(session); }
                }
            }
        } @finally {
            @try {
                if (packet) CFRelease(packet);
            } @finally {
                if (attached) info[@"retired_clean"] = @(HD168Retire(port));
            }
        }
    }
}

static BOOL HD168Ready(NSMutableDictionary *info) {
    unsigned detached = 0;
    BOOL safe = HD168Final(HD168Single(), &detached);
    info[@"detached_late"] = @(detached);
    return safe && [info[@"retired_clean"] boolValue];
}
