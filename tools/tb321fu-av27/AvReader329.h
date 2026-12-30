// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included only by HD97Reader.m after its fixed file, track and timing helpers.
// Reader outputs may omit DTS and duration. Never synthesize those values.
#pragma once
#if TB_AV_READER329 != 1
#error "This is the independent decoded Reader"
#endif

// A latched pixel or Reader stop discards the row. Do not query counters
// or call the application gate again after this condition has been observed.
static BOOL halted329(const struct Read97 *r) {
    return !strcmp(r->status,"deadline") || !strcmp(r->status,"thermal") ||
           !strcmp(r->status,"cancelled") || !strcmp(r->status,"exception");
}

static NSString *time329(CMTime value, int index) {
    return CMTIME_IS_INVALID(value) ? @"absent" : exact(value,index) ? @"match" : @"other";
}

static void image329(struct Read97 *r, CMSampleBufferRef sample, CVImageBufferRef image, HD97Gate gate) {
    NSDictionary *pixels = nil;
#if defined(TB_AV_PLAIN377)
    BOOL match = r->plain377 ? HD97CheckPlain377(image,r->deadline,gate,&pixels) :
                               HD97Check420(image,r->deadline,gate,&pixels);
#else
    BOOL match = HD97Check420(image,r->deadline,gate,&pixels);
#endif
    NSString *stage = pixels[@"status"];
    if ([stage isEqual:@"deadline"] || [stage isEqual:@"thermal"] || [stage isEqual:@"cancelled"] ||
        [stage isEqual:@"exception"] || [stage isEqual:@"worker"] || [stage isEqual:@"missing"]) {
        r->status = [stage isEqual:@"deadline"] ? "deadline" : [stage isEqual:@"thermal"] ? "thermal" :
                    [stage isEqual:@"cancelled"] ? "cancelled" : "exception";
        return;
    }
    if (!stage || !pixels[@"matched"] || match != [pixels[@"matched"] boolValue] ||
        match != [stage isEqual:@"ok"]) { r->status = "exception"; return; }
    if (!proceed(r,gate)) return;
    NSMutableDictionary *info = [pixels mutableCopy];
    info[@"pixel_status"] = stage;
    [info removeObjectForKey:@"status"];
    if (CFGetTypeID(image) == CVPixelBufferGetTypeID()) {
        CMFormatDescriptionRef desc = CMSampleBufferGetFormatDescription(sample);
        info[@"has_surface"] = @((BOOL)(CVPixelBufferGetIOSurface(image) != NULL));
        info[@"description_matches"] = @((BOOL)(desc && CMFormatDescriptionGetMediaType(desc) == kCMMediaType_Video &&
                                                  CMVideoFormatDescriptionMatchesImageBuffer(desc,image)));
    }
    info[@"pts"] = time329(CMSampleBufferGetPresentationTimeStamp(sample),0);
    info[@"output_pts"] = time329(CMSampleBufferGetOutputPresentationTimeStamp(sample),0);
    info[@"dts"] = time329(CMSampleBufferGetDecodeTimeStamp(sample),0);
    info[@"duration"] = time329(CMSampleBufferGetDuration(sample),1);
    info[@"output_duration"] = time329(CMSampleBufferGetOutputDuration(sample),1);
    r->image = [info copy];
}

static const char *eof329(struct Read97 *r) {
    NSDictionary *f = r->image;
    if (!f) return "count";
    if (![f[@"matched"] boolValue]) return "pixels";
    if (![f[@"description_matches"] boolValue]) return "description";
#if defined(TB_AV_PLAIN377)
    if (r->plain377 && (![f[@"matrix"] isEqual:@"709"] || ![f[@"primaries"] isEqual:@"709"] ||
                        ![f[@"transfer"] isEqual:@"709"])) return "color";
#endif
    if (![f[@"pts"] isEqual:@"match"] || ![f[@"output_pts"] isEqual:@"match"]) return "timing";
    BOOL partial = NO;
    for (NSString *key in @[@"dts", @"duration", @"output_duration"]) {
        if ([f[key] isEqual:@"other"]) return "timing";
        if ([f[key] isEqual:@"absent"]) partial = YES;
    }
    return partial ? "decoded_pts" : "ok";
}

#if defined(TB_AV_NATIVE389)
#include "AvNative389.h"
#endif

#if defined(TB_AV_ERROR399)
#import <AVFoundation/AVError.h>
static const char marker399[] __attribute__((used)) = "TB321FU_AV_ERROR_399";

// Only the normal failure path calls this. Keep the original code. Never
// serialize an NSError, its description, a domain name or its userInfo.
static void recordFailure399(struct Read97 *r, NSError *error) {
    r->error = error.code;
    if (!error) return;
    enum { Depth399 = 4 };
    NSError *__strong seen[Depth399] = {};
    NSMutableArray *pairs = [NSMutableArray arrayWithCapacity:Depth399];
    for (unsigned i=0; i<Depth399 && error; ++i) {
        BOOL repeat = NO;
        for (unsigned j=0; j<i; ++j) repeat |= seen[j] == error;
        if (repeat) break;
        seen[i] = error;
        NSString *name = error.domain;
        NSString *domain = [name isEqual:AVFoundationErrorDomain] ? @"av" :
                           [name isEqual:NSOSStatusErrorDomain] ? @"osstatus" :
                           [name isEqual:NSPOSIXErrorDomain] ? @"posix" :
                           [name isEqual:NSCocoaErrorDomain] ? @"cocoa" : @"other";
        [pairs addObject:@[domain, @(i ? error.code : r->error)]];
        if (i+1 == Depth399) break;
        id child = error.userInfo[NSUnderlyingErrorKey];
        error = [child isKindOfClass:NSError.class] ? child : nil;
    }
    r->errors399 = [pairs copy];
}
#endif

static void decoded329(struct Read97 *r, AVAssetReader *reader, AVAssetReaderTrackOutput *out, HD97Gate gate) {
    r->status = "start";
    if (!proceed(r,gate)) return;
    BOOL started = [reader startReading];
    if (!proceed(r,gate)) return;
    r->terminal = reader.status;
#if defined(TB_AV_ERROR399)
    if (!started) { recordFailure399(r,reader.error); return; }
#else
    if (!started) { r->error = reader.error.code; return; }
#endif
    // At most eight empty markers, one image and the EOF read. Never retry.
    for (unsigned i=0; i<Markers+2; ++i) @autoreleasepool {
        if (!proceed(r,gate)) return;
        CMSampleBufferRef sample = [out copyNextSampleBuffer];
        @try {
            if (!proceed(r,gate)) return;
            r->terminal = reader.status; // Snapshot before cleanup can cancel a running reader.
            if (r->terminal != AVAssetReaderStatusCompleted &&
                (!sample || r->terminal != AVAssetReaderStatusReading)) {
                r->status = "read";
#if defined(TB_AV_ERROR399)
                recordFailure399(r,reader.error);
#else
                r->error = reader.error.code;
#endif
                return;
            }
#if defined(TB_AV_NATIVE389)
            if (!sample && r->plain377) { r->status = nativeEOF389(r); return; }
#endif
            if (!sample) { r->status = eof329(r); return; }
            r->status = "sample";
            if (!CMSampleBufferIsValid(sample)) return;
            CVImageBufferRef image = CMSampleBufferGetImageBuffer(sample);
            CMItemCount n = CMSampleBufferGetNumSamples(sample);
            if (!n && !image && !CMSampleBufferGetDataBuffer(sample) && !CMSampleBufferGetTotalSampleSize(sample)) {
                if (r->markers >= Markers) { r->status = "marker"; return; }
                ++r->markers;
                r->readyMarkers += CMSampleBufferDataIsReady(sample) != 0;
                r->pts0Markers += exact(CMSampleBufferGetPresentationTimeStamp(sample),0);
                continue;
            }
#if defined(TB_AV_NATIVE389)
            if (r->plain377) {
                if (++r->outputs389 != 1) { r->status = "extra"; return; }
                inspect389(r,sample,gate);
                if (halted329(r)) return;
                continue;
            }
#endif
            if (!image) return;
            if (++r->images != 1) { r->status = "extra"; return; }
            if (n != 1 || !CMSampleBufferDataIsReady(sample)) return;
            image329(r,sample,image,gate);
            if (!r->image) return;
        } @finally {
            if (sample) CFRelease(sample);
        }
    }
    r->status = "exception";
}
