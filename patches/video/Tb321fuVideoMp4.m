// SPDX-License-Identifier: BSD-2-Clause-Patent
// Immutable local movies. No file URLs, AVPlayer, network or audio endpoints.
#import <Foundation/Foundation.h>
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetReader.h>
#import <AVFoundation/AVAssetReaderOutput.h>
#import <AVFoundation/AVAssetResourceLoader.h>
#import <AVFoundation/AVAssetTrack.h>
#include <CoreMedia/CMSampleBuffer.h>
#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <time.h>
#include "Tb321fuVideoMp4.h"
#include "Tb321fuVideoMp4Files.h"
#if !__has_feature(objc_arc)
#error "The asynchronous track loader requires ARC for its captured objects"
#endif

@interface TB321fuVideoMp4Source : NSObject <AVAssetResourceLoaderDelegate>
@property(nonatomic, copy) NSURL *url;
@property(nonatomic, copy) NSData *data;
@property(atomic) unsigned requests;
@property(atomic) unsigned delivered;
@end

static BOOL tb_mp4_range(NSUInteger total, long long first, long long next, NSInteger count,
                         BOOL throughEnd, NSRange *out) {
    if (!out || !total || total > 8192 || first < 0 || next < first ||
        (uint64_t)next > total || (!throughEnd && count < 0)) return NO;
    const NSUInteger start = (NSUInteger)first;
    const NSUInteger end = throughEnd ? total : start + MIN(total - start, (NSUInteger)count);
    if ((NSUInteger)next > end) return NO;
    *out = NSMakeRange((NSUInteger)next, end - (NSUInteger)next);
    return YES;
}

@implementation TB321fuVideoMp4Source
- (BOOL)resourceLoader:(AVAssetResourceLoader *)loader
     shouldWaitForLoadingOfRequestedResource:(AVAssetResourceLoadingRequest *)request {
    (void)loader;
    if (![self.url isEqual:request.request.URL] || !self.data || self.requests >= 128) return NO;
    AVAssetResourceLoadingDataRequest *read = request.dataRequest;
    AVAssetResourceLoadingContentInformationRequest *info = request.contentInformationRequest;
    NSRange range = {0};
    if (!read && !info) return NO;
    if (read && !tb_mp4_range(self.data.length, read.requestedOffset, read.currentOffset,
                              read.requestedLength, read.requestsAllDataToEndOfResource,
                              &range)) return NO;
    self.requests++;
    if (info) {
        info.contentType = @"public.mpeg-4";
        info.contentLength = (long long)self.data.length;
        info.byteRangeAccessSupported = YES;
    }
    if (range.length) {
        [read respondWithData:[self.data subdataWithRange:range]];
        self.delivered += (unsigned)range.length;
    }
    [request finishLoading];
    return YES;
}
@end

struct tb_mp4_api {
    __typeof__(&CMSampleBufferGetPresentationTimeStamp) timestamp;
    __typeof__(&CMSampleBufferGetImageBuffer) image;
    __typeof__(&CMSampleBufferGetNumSamples) samples;
    __typeof__(&AVMediaTypeVideo) video;
};

static const struct tb_mp4_api *tb_mp4_open(void) {
    static dispatch_once_t once;
    static struct tb_mp4_api a = {0};
    dispatch_once(&once, ^{
        // Hold these two handles for deferred AVFoundation completion blocks.
        void *av = dlopen("/System/Library/Frameworks/AVFoundation.framework/AVFoundation",
                          RTLD_LOCAL | RTLD_LAZY);
        void *cm = dlopen("/System/Library/Frameworks/CoreMedia.framework/CoreMedia",
                          RTLD_LOCAL | RTLD_LAZY);
        if (!av || !cm) return;
        a.timestamp = (__typeof__(a.timestamp))dlsym(cm, "CMSampleBufferGetPresentationTimeStamp");
        a.image = (__typeof__(a.image))dlsym(cm, "CMSampleBufferGetImageBuffer");
        a.samples = (__typeof__(a.samples))dlsym(cm, "CMSampleBufferGetNumSamples");
        a.video = (__typeof__(a.video))dlsym(av, "AVMediaTypeVideo");
    });
    return a.timestamp && a.image && a.samples && a.video && *a.video ? &a : NULL;
}

static int32_t tb_mp4_status(NSError *error) {
    NSInteger code = error.code;
    return code >= INT32_MIN && code <= INT32_MAX ? (int32_t)code : INT32_MIN;
}

static unsigned tb_mp4_decode(const struct tb_mp4_api *api, AVURLAsset *asset, CFStringRef pixel_key,
                              int (*consume)(void *, CVImageBufferRef, CMTime), void *context,
                              struct tb_mp4_result *result, uint64_t start) {
    dispatch_semaphore_t completed = dispatch_semaphore_create(0);
    __block NSArray<AVAssetTrack *> *list = nil;
    __block NSError *loadError = nil;
    // Capture no caller-owned pointers. On timeout the block can safely finish later.
    [asset loadTracksWithMediaType:*api->video completionHandler:^(NSArray<AVAssetTrack *> *tracks,
                                                                  NSError *error) {
        list = tracks;
        loadError = error;
        dispatch_semaphore_signal(completed);
    }];
    if (dispatch_semaphore_wait(completed, dispatch_time(DISPATCH_TIME_NOW, 3000000000ll))) {
        [asset cancelLoading];
        return 23;
    }
    if (loadError || list.count != 1) {
        result->status = tb_mp4_status(loadError);
        return 24;
    }
    NSError *error = nil;
    AVAssetReader *reader = [NSClassFromString(@"AVAssetReader") assetReaderWithAsset:asset error:&error];
    if (!reader || error) {
        result->status = tb_mp4_status(error);
        return 25;
    }
    NSDictionary *settings = @{(__bridge NSString *)pixel_key:
                               @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)};
    AVAssetReaderTrackOutput *output = [NSClassFromString(@"AVAssetReaderTrackOutput")
        assetReaderTrackOutputWithTrack:list[0] outputSettings:settings];
    if (!output || ![reader canAddOutput:output]) return 26;
    output.alwaysCopiesSampleData = NO;
    [reader addOutput:output];
    if (![reader startReading]) {
        result->status = tb_mp4_status(reader.error);
        return 27;
    }
    unsigned stage = 28;
    for (unsigned i = 0; i <= 30; ++i) {
        @autoreleasepool {
            if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) - start > 6000000000ull) {
                stage = 16;
                break;
            }
            CMSampleBufferRef frame = [output copyNextSampleBuffer];
            if (!frame) {
                if (i == 30 && reader.status == AVAssetReaderStatusCompleted) stage = 0;
                else result->status = tb_mp4_status(reader.error);
                break;
            }
            int valid = i < 30 && api->samples(frame) == 1 &&
                        consume(context, api->image(frame), api->timestamp(frame));
            CFRelease(frame);
            if (!valid) break;
        }
    }
    if (stage && reader.status == AVAssetReaderStatusReading) [reader cancelReading];
    return stage;
}

unsigned tb_mp4_read(unsigned index, CFStringRef pixel_key,
                     int (*consume)(void *, CVImageBufferRef, CMTime),
                     void *context, struct tb_mp4_result *result) {
    if (!pixel_key || !result || !consume || !context ||
        index >= sizeof tb_mp4_files / sizeof *tb_mp4_files) return 22;
    const struct tb_mp4_file file = tb_mp4_files[index];
    if (!file.bytes || !file.length || file.length > 8192) return 22;
    @autoreleasepool {
        @try {
            const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            const struct tb_mp4_api *api = tb_mp4_open();
            if (!api) return 22;
            TB321fuVideoMp4Source *source = [TB321fuVideoMp4Source new];
            source.data = [NSData dataWithBytes:file.bytes length:file.length];
            source.url = [NSURL URLWithString:[NSString stringWithFormat:@"tb321fu-fixture://clip/%u.mp4", index]];
            if (!source.data || !source.url) return 22;
            AVURLAsset *asset = [NSClassFromString(@"AVURLAsset") URLAssetWithURL:source.url options:nil];
            dispatch_queue_t queue = dispatch_queue_create("tb321fu.fixture", DISPATCH_QUEUE_SERIAL);
            if (!asset.resourceLoader || !queue) return 22;
            [asset.resourceLoader setDelegate:source queue:queue];
            unsigned stage = tb_mp4_decode(api, asset, pixel_key, consume, context, result, start);
            [asset.resourceLoader setDelegate:nil queue:nil];
            result->delivered = source.delivered;
            result->requests = source.requests;
            if (!stage && (!source.requests || source.delivered < file.length)) return 29;
            return stage;
        } @catch (NSException *exception) {
            (void)exception;
            return 30;
        }
    }
}
