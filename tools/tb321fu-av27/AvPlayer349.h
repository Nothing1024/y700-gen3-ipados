// SPDX-License-Identifier: BSD-2-Clause-Patent
// Single paused 720p file. No display layer, playback, audio session or pre-roll.
#pragma once
#import <AVFoundation/AVPlayer.h>
#import <AVFoundation/AVPlayerItem.h>
#import <AVFoundation/AVPlayerItemOutput.h>
#if TB_AV_PLAYER349 != 1 || defined(TB_AV_READER329)
#error "Independent paused player only"
#endif

static const char marker349[] __attribute__((used)) = "TB321FU_AV_PLAYER_349";

// The only object visible to callbacks. Neither callback receives a worker
// pointer, mutates the result, queries the device gate or retains the player.
@interface TBSeek349 : NSObject <AVPlayerItemOutputPullDelegate> {
@public
    dispatch_semaphore_t wake;
    BOOL closed, finished;
    unsigned calls;
    uint64_t at;
}
@end
@implementation TBSeek349
- (void)outputMediaDataWillChange:(AVPlayerItemOutput *)sender {
    (void)sender;
    dispatch_semaphore_signal(wake); // Hint only. Never authorizes a copy.
}
@end

struct Player349 {
    struct Read97 input;
    BOOL ready;
    NSNumber *__strong seek, *__strong fresh;
};

static BOOL paused349(AVPlayer *p, AVPlayerItemVideoOutput *out) {
    return p && out && out.suppressesPlayerRendering && p.muted && p.volume == 0 &&
           !p.allowsExternalPlayback && !p.externalPlaybackActive &&
           p.audiovisualBackgroundPlaybackPolicy == AVPlayerAudiovisualBackgroundPlaybackPolicyPauses &&
           !p.preventsDisplaySleepDuringVideoPlayback && p.rate == 0 &&
           p.timeControlStatus == AVPlayerTimeControlStatusPaused;
}

static BOOL active349(struct Player349 *s, HD97Gate gate, AVPlayer *p, AVPlayerItem *item,
                      AVPlayerItemVideoOutput *out) {
    struct Read97 *r = &s->input;
    if (!proceed(r,gate)) return NO;
    if (!paused349(p,out) || p.currentItem != item || item.outputs.count != 1 || item.outputs.firstObject != out) {
        r->status = "exception";
        return NO;
    }
    NSError *error = item.error ?: p.error;
    if (error || item.status == AVPlayerItemStatusFailed || p.status == AVPlayerStatusFailed) {
        r->error = error.code;
        if (r->image) r->status = "exception";
        return NO;
    }
    if (s->ready && (item.status != AVPlayerItemStatusReadyToPlay || p.status != AVPlayerStatusReadyToPlay)) {
        r->status = "exception";
        return NO;
    }
    return proceed(r,gate);
}

// The main thread continues servicing the existing run loop. Only the worker
// waits, and it regularly rechecks the gate even when no callback arrives.
static BOOL step349(TBSeek349 *receipt, uint64_t until) {
    uint64_t now = now_ns();
    if (!now || now >= until) return NO;
    uint64_t slice = MIN(until-now, 20ull*NSEC_PER_MSEC);
    dispatch_semaphore_wait(receipt->wake,dispatch_time(DISPATCH_TIME_NOW,(int64_t)slice));
    return YES;
}

static void pixels349(struct Read97 *r, CVPixelBufferRef image, CMTime display, HD97Gate gate) {
    NSDictionary *facts = nil;
    BOOL match = HD97Check420(image,r->deadline,gate,&facts);
    NSString *stage = facts[@"status"];
    const char *stop = idr_stop(stage);
    if (stop) {
        r->status = [stage isEqual:@"deadline"] ? "deadline" : [stage isEqual:@"thermal"] ? "thermal" :
                    [stage isEqual:@"cancelled"] ? "cancelled" : "exception";
        return;
    }
    if (!facts[@"matched"] || match != [facts[@"matched"] boolValue] || match != [stage isEqual:@"ok"]) {
        r->status = "exception";
        return;
    }
    if (!proceed(r,gate)) return;
    NSMutableDictionary *imageFacts = [facts mutableCopy];
    [imageFacts removeObjectForKey:@"status"];
    imageFacts[@"pixel_status"] = stage;
    imageFacts[@"display"] = CMTIME_IS_INVALID(display) ? @"absent" : exact(display,0) ? @"match" : @"other";
    r->image = [imageFacts copy];
    if (!match) r->status = "pixels";
    else if (![facts[@"matrix"] isEqual:@"709"] || ![facts[@"primaries"] isEqual:@"709"] ||
             ![facts[@"transfer"] isEqual:@"709"]) r->status = "color";
    else r->status = exact(display,0) ? "ok" : "timing";
}

static void acquire349(struct Player349 *s, AVURLAsset *asset, HD97Gate gate) {
    struct Read97 *r = &s->input;
    if (!proceed(r,gate)) return;
    // A bounded observation window leaves time for detachment and final counts.
    if (r->deadline - r->begin <= 450ull*NSEC_PER_MSEC) { r->status = "deadline"; return; }
    uint64_t until = r->deadline - 450ull*NSEC_PER_MSEC;
    if (now_ns() >= until) { r->status = "deadline"; return; }
    r->status = "setup";
    TBSeek349 *receipt = [TBSeek349 new];
    if (!receipt || !(receipt->wake = dispatch_semaphore_create(0))) return;
    AVPlayer *p = nil;
    AVPlayerItem *item = nil;
    AVPlayerItemVideoOutput *out = nil;
    BOOL attached = NO;
    @try {
        p = [AVPlayer new];
        p.muted = YES;
        p.volume = 0;
        p.allowsExternalPlayback = NO;
        p.audiovisualBackgroundPlaybackPolicy = AVPlayerAudiovisualBackgroundPlaybackPolicyPauses;
        p.preventsDisplaySleepDuringVideoPlayback = NO;
        [p pause];
        if (!proceed(r,gate)) return;
        out = [[AVPlayerItemVideoOutput alloc] initWithPixelBufferAttributes:@{
            (__bridge NSString *)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)}];
        out.suppressesPlayerRendering = YES;
        if (!paused349(p,out) || !proceed(r,gate)) return;
        [out setDelegate:receipt queue:dispatch_get_main_queue()];
        item = [AVPlayerItem playerItemWithAsset:asset];
        if (!item || !proceed(r,gate)) return;
        [item addOutput:out];
        attached = YES;
        if (!paused349(p,out) || item.outputs.count != 1 || item.outputs.firstObject != out ||
            !proceed(r,gate)) return;
        r->status = "ready";
        [p replaceCurrentItemWithPlayerItem:item];
        if (!active349(s,gate,p,item,out)) return;
        [out requestNotificationOfMediaDataChangeWithAdvanceInterval:0.0];
        for (;;) {
            if (!active349(s,gate,p,item,out) || now_ns() >= until) return;
            if (item.status == AVPlayerItemStatusReadyToPlay && p.status == AVPlayerStatusReadyToPlay) break;
            if (!step349(receipt,until)) return;
        }
        if (!active349(s,gate,p,item,out)) return;
        s->ready = YES;
        r->status = "seek";
        uint64_t issued = now_ns();
        if (issued >= until) { r->status = "deadline"; return; }
        [p seekToTime:kCMTimeZero toleranceBefore:kCMTimeZero toleranceAfter:kCMTimeZero
            completionHandler:^(BOOL finished) {
                uint64_t at = now_ns();
                @synchronized (receipt) {
                    if (receipt->closed) return;
                    if (!receipt->calls) { receipt->at = at; receipt->finished = finished; }
                    if (receipt->calls < 2) ++receipt->calls;
                }
                dispatch_semaphore_signal(receipt->wake);
            }];
        for (;;) {
            // If a player error and a completion coincide, keep a reported
            // interruption distinct from never receiving the seek callback.
            BOOL active = active349(s,gate,p,item,out);
            @synchronized (receipt) {
                if (!active && strcmp(r->status,"seek")) return;
                if (receipt->calls) {
                    if (receipt->calls != 1 || receipt->at < issued) { r->status = "exception"; return; }
                    if (receipt->at >= until) return;
                    s->seek = receipt->finished ? @YES : @NO;
                    if (!receipt->finished) return;
                    if (!active) { r->status = "position"; return; }
                    break;
                }
                if (!active || now_ns() >= until) return;
            }
            (void)step349(receipt,until);
        }
        r->status = "position";
        CMTime request = CMTimeMake(1,60), display = kCMTimeInvalid;
        for (;;) {
            if (!active349(s,gate,p,item,out)) return;
            if (!exact(p.currentTime,0) || !exact(item.currentTime,0)) {
                if (s->fresh) r->status = "exception";
                return;
            }
            if (now_ns() >= until) { if (!s->fresh) r->status = "deadline"; return; }
            if ([out hasNewPixelBufferForItemTime:request]) break;
            s->fresh = @NO;
            r->status = "no_new";
            if (!step349(receipt,until)) return;
        }
        // If the player fails between availability and acquisition, discard
        // this attempt. Never misreport the previous false poll or a NULL copy.
        r->status = "exception";
        if (!active349(s,gate,p,item,out)) return;
        if (now_ns() >= until) { r->status = "deadline"; return; }
        s->fresh = @YES;
        r->status = "copy_null";
        CVPixelBufferRef image = [out copyPixelBufferForItemTime:request itemTimeForDisplay:&display];
        @try {
            if (!active349(s,gate,p,item,out)) {
                if (image && !strcmp(r->status,"copy_null")) r->status = "exception";
                return;
            }
            if (!image) return;
            if (!exact(p.currentTime,0) || !exact(item.currentTime,0)) { r->status = "exception"; return; }
            pixels349(r,image,display,gate);
            if (!r->image || !active349(s,gate,p,item,out)) return;
            if (!exact(p.currentTime,0) || !exact(item.currentTime,0)) r->status = "exception";
        } @finally {
            if (image) CVPixelBufferRelease(image);
        }
    } @finally {
        @synchronized (receipt) {
            receipt->closed = YES;
            if (receipt->calls > 1 && !idr_stop(@(r->status))) r->status = "exception";
        }
        @try {
            @try { [out setDelegate:nil queue:NULL]; }
            @finally { [item cancelPendingSeeks]; }
        } @finally {
            @try { if (attached) [item removeOutput:out]; }
            @finally { [p replaceCurrentItemWithPlayerItem:nil]; }
        }
        if (p.currentItem || item.outputs.count || out.delegate) r->status = "exception";
    }
}

static const char *read_349(uint64_t deadline, HD97Gate gate, NSDictionary *__strong *row) {
    uint64_t start = now_ns();
    if (!start || start >= deadline || deadline-start > 6ull*NSEC_PER_SEC) return "timeout";
    struct Player349 state = { .input = { .begin=start, .deadline=deadline, .status="local_file" } };
    struct Read97 *r = &state.input;
    struct AvPoint109 points[2] = {0};
    struct AvSync271 sync[2] = {0};
    uint8_t bytes[FileBytes+1];
    uint64_t last = start;
    NSURL *url = checkedFile(bytes,r,gate);
    AVURLAsset *asset = nil;
    @try {
        if (url && proceed(r,gate)) {
            r->status = "asset";
            asset = [[AVURLAsset alloc] initWithURL:url options:@{
                AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
                AVURLAssetOverrideMIMETypeKey:@"video/mp4",
                AVURLAssetPreferPreciseDurationAndTimingKey:@YES,
                AVURLAssetAllowsCellularAccessKey:@NO, AVURLAssetAllowsExpensiveNetworkAccessKey:@NO,
                AVURLAssetAllowsConstrainedNetworkAccessKey:@NO,
#if TARGET_OS_OSX
                AVURLAssetShouldSupportAliasDataReferencesKey:@NO,
#endif
            }];
            if (asset && asset.referenceRestrictions == AVAssetReferenceRestrictionForbidAll && proceed(r,gate)) {
                r->status = "tracks";
                NSArray *v = load(asset,AVMediaTypeVideo,r,gate);
                if (v.count == 1 && proceed(r,gate)) {
                    NSArray *a = load(asset,AVMediaTypeAudio,r,gate);
                    if (a && !a.count && asset.tracks.count == 1 && proceed(r,gate)) {
                        r->status = "format";
                        AVAssetTrack *track = v.firstObject;
                        NSArray *f = track.formatDescriptions;
                        if (f.count == 1 && parameters((__bridge CMFormatDescriptionRef)f.firstObject,bytes) &&
                            proceed(r,gate)) r->tracks = YES;
                    }
                }
            }
        }
        if (r->tracks) {
            const char *stop = observe109(&points[0],deadline,&last,gate);
            if (!stop) stop = observeSync271(&sync[0],deadline,&last,gate);
            if (stop) return stop;
            acquire349(&state,asset,gate);
        }
    } @finally { [asset cancelLoading]; }
    const char *stop = idr_stop(@(r->status));
    if (stop) return stop;
    if (!proceed(r,gate)) return idr_stop(@(r->status));
    if (r->tracks) {
        stop = observe109(&points[1],deadline,&last,gate);
        if (!stop) stop = observeSync271(&sync[1],deadline,&last,gate);
        if (stop) return stop;
    }
    if (!proceed(r,gate)) return idr_stop(@(r->status));
    uint64_t end = now_ns();
    if (end < last || end >= deadline) return "timeout";
    NSDictionary *player = @{@"status":@(r->status), @"error":@(r->error), @"file_bytes":@(r->fileBytes),
        @"tracks":r->tracks ? @YES : @NO, @"ready":state.ready ? @YES : @NO,
        @"seek":state.seek ?: NSNull.null, @"has_new":state.fresh ?: NSNull.null, @"image":r->image ?: NSNull.null};
    *row = @{@"player":player, @"player_us":@((end-start)/1000),
             @"handoff":@[pair109(&points[0]),pair109(&points[1])],
             @"sync271":@[values109(sync[0].words,SyncWords271,sync[0].present),
                          values109(sync[1].words,SyncWords271,sync[1].present)],
             @"format305":@[values109(sync[0].words+SyncWords271,FormatWords305,sync[0].present),
                            values109(sync[1].words+SyncWords271,FormatWords305,sync[1].present)]};
    if (strcmp(r->status,"ok")) return "player";
    if (!consistent109(points) || !consistentSync271(sync,points) || !consistentFormat305(sync)) return "counters";
    return "ok";
}
