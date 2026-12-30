// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the optional, fixed HEVC reader. Do not import this into the foreground app.
#pragma once
#if TB_AV_ELIGIBILITY136 != 1 || TB_AV_SHARED126 != 1 || TB_AV_HANDOFF109 != 1 || \
    TB_AV_IDR101 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || TB_AV_LOCAL != 1 || \
    TB_AV_DELIVERY92 || TB_AV_SEQUENCE
#error "Eligibility requires the complete single-file shared HEVC IDR mode"
#endif
#import <VideoToolbox/VTDecompressionSession.h>

// A late completion holds only its own receipt and the wake signal. The worker
// owns the gate, file, AV objects and result; no borrowed pointer escapes.
@interface TBKey136 : NSObject
@property(atomic) uint64_t completed;
@end
@implementation TBKey136
@end

static AVKeyValueStatus status136(id<AVAsynchronousKeyValueLoading> owner, NSString *key) {
    @try { return [owner statusOfValueForKey:key error:NULL]; }
    @catch (__unused NSException *e) { return AVKeyValueStatusFailed; }
}

// A failed optional property is unknown. Only the existing stop conditions
// abort the read. Each initially unavailable key has one asynchronous request.
static BOOL observe136(struct Read97 *r, HD97Gate gate, AVURLAsset *asset, AVAssetTrack *track) {
    if (!proceed(r,gate)) return NO;
    uint64_t begin = HD97NowNS();
    if (begin < r->begin || begin >= r->deadline) { r->status = "deadline"; return NO; }
    BOOL hevc = VTIsHardwareDecodeSupported(kCMVideoCodecType_HEVC);
    if (!proceed(r,gate)) return NO;
    uint64_t start = HD97NowNS();
    if (start < begin || start >= r->deadline) { r->status = "deadline"; return NO; }
    const uint64_t until = start + MIN(r->deadline-start, 150ull*NSEC_PER_MSEC);
    id<AVAsynchronousKeyValueLoading> owners[] = {asset, track, track};
    NSString *keys[] = {@"playable", @"playable", @"decodable"};
    id values[] = {NSNull.null, NSNull.null, NSNull.null};
    TBKey136 *receipts[3] = {nil};
    dispatch_semaphore_t ready = dispatch_semaphore_create(0);
    unsigned pending = 0;
    for (unsigned i=0; i<3; ++i) {
        if (!proceed(r,gate)) return NO;
        AVKeyValueStatus state = status136(owners[i],keys[i]);
        if (!proceed(r,gate)) return NO;
        if (state == AVKeyValueStatusLoaded) continue;
        TBKey136 *receipt = [TBKey136 new];
        receipts[i] = receipt;
        if ((state != AVKeyValueStatusUnknown && state != AVKeyValueStatusLoading) ||
            HD97NowNS() >= until) continue;
        @try {
            [owners[i] loadValuesAsynchronouslyForKeys:@[keys[i]] completionHandler:^{
                receipt.completed = HD97NowNS();
                dispatch_semaphore_signal(ready);
            }];
            ++pending;
        } @catch (__unused NSException *e) {
            // Unavailable on this object. Do not retry or replace it.
        }
        if (!proceed(r,gate)) return NO;
    }
    while (pending) {
        if (!proceed(r,gate)) return NO;
        uint64_t now = HD97NowNS();
        if (now < start) { r->status = "deadline"; return NO; }
        if (now >= until) break;
        int64_t slice = (int64_t)MIN(until-now, 5ull*NSEC_PER_MSEC);
        if (!dispatch_semaphore_wait(ready,dispatch_time(DISPATCH_TIME_NOW,slice))) --pending;
    }
    for (unsigned i=0; i<3; ++i) {
        if (!proceed(r,gate)) return NO;
        uint64_t done = receipts[i].completed;
        if (receipts[i] && (done < start || done >= until)) continue;
        AVKeyValueStatus state = status136(owners[i],keys[i]);
        if (!proceed(r,gate)) return NO;
        if (state != AVKeyValueStatusLoaded) continue;
        @try {
            BOOL value = i == 0 ? [asset isPlayable] : i == 1 ? [track isPlayable] : [track isDecodable];
            values[i] = value ? @YES : @NO;
        } @catch (__unused NSException *e) {
            values[i] = NSNull.null;
        }
        if (!proceed(r,gate)) return NO;
    }
    uint64_t end = HD97NowNS();
    if (end < start || end >= r->deadline) { r->status = "deadline"; return NO; }
    NSDictionary *result = @{@"hevc":hevc ? @YES : @NO, @"asset":values[0], @"track":values[1],
                             @"decodable":values[2], @"us":@((end-begin)/1000)};
    if (!proceed(r,gate)) return NO;
    r->eligibility = result;
    return YES;
}
