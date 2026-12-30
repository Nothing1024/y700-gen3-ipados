// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the four pinned, unencrypted one-second MP4 fixtures. No application
// input, media delegate, file URL, network, playback command or audio output.
#import <Foundation/Foundation.h>
#import <AVFoundation/AVAsset.h>
#import <AVFoundation/AVAssetTrack.h>
#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <time.h>
#include "Tb321fuAppPlayer.h"
#include "Tb321fuVideoMp4Files.h"
#include "Tb321fuVideoMp4Memory.h"
#if !__has_feature(objc_arc)
#error "The asynchronous callbacks require ARC"
#endif

// The local SDK includes only a subset of iOS link stubs. Use the same
// public AVFoundation symbols declared in the SDK, fail if any is absent.
#define TB_INLINE_KEYS(X) \
    X(video,AVMediaTypeVideo,1) \
    X(audio,AVMediaTypeAudio,2) \
    X(mime,AVURLAssetOverrideMIMETypeKey,3) \
    X(references,AVURLAssetReferenceRestrictionsKey,4) \
    X(cellular,AVURLAssetAllowsCellularAccessKey,5) \
    X(expensive,AVURLAssetAllowsExpensiveNetworkAccessKey,6) \
    X(constrained,AVURLAssetAllowsConstrainedNetworkAccessKey,7)

struct tb_mp4_api {
#define TB_FIELD(field,symbol,number) __typeof__(&symbol) field;
    TB_INLINE_KEYS(TB_FIELD)
#undef TB_FIELD
};

static int32_t tb_inline_missing(const struct tb_mp4_api *a) {
    if (!a) return -5100;
#define TB_REQUIRE(field,symbol,number) if (!a->field || !*a->field) return -5100-number;
    TB_INLINE_KEYS(TB_REQUIRE)
#undef TB_REQUIRE
    return 0;
}

static const struct tb_mp4_api *tb_mp4_open(void) {
    static dispatch_once_t once;
    static struct tb_mp4_api api;
    dispatch_once(&once,^{
        // Retain the public framework for deferred seek or track completion.
        void *av=dlopen("/System/Library/Frameworks/AVFoundation.framework/AVFoundation",
                        RTLD_LOCAL | RTLD_LAZY);
        if (!av) return;
#define TB_RESOLVE(field,symbol,number) api.field=(__typeof__(api.field))dlsym(av,#symbol);
        TB_INLINE_KEYS(TB_RESOLVE)
#undef TB_RESOLVE
    });
    return &api;
}

static int32_t tb_mp4_status(NSError *error) {
    NSInteger code=error.code;
    return code>=INT32_MIN && code<=INT32_MAX?(int32_t)code:INT32_MIN;
}

// The checked copy contains the existing eight zero-tolerance seeks and
// pause guards. The asset is not attached until both track counts match.
#include "Tb321fuVideoInlinePlayer.inc"

static NSURL *tb_inline_url(const struct tb_mp4_file *file) {
    if (!file || !file->length || file->length>8192 || !file->bytes) return nil;
    NSData *bytes=[NSData dataWithBytes:file->bytes length:file->length];
    NSString *base64=[bytes base64EncodedStringWithOptions:0];
    if (!bytes || !base64 || base64.length!=4*((file->length+2)/3)) return nil;
    NSString *prefix=@"data:video/mp4;base64,";
    NSURL *url=[NSURL URLWithString:[prefix stringByAppendingString:base64]];
    if (!url || ![url.scheme isEqualToString:@"data"] || url.isFileURL || url.host ||
        url.query || url.fragment || ![url.absoluteString hasPrefix:prefix]) return nil;
    NSString *encoded=[url.absoluteString substringFromIndex:prefix.length];
    if (![encoded isEqualToString:base64]) return nil;
    NSData *restored=[[NSData alloc] initWithBase64EncodedString:encoded options:0];
    return [restored isEqualToData:bytes]?url:nil;
}

unsigned tb_app_player_read(unsigned index,CFStringRef key,tb_app_consumer consume,
                            void *context,struct tb_app_player_result *output) {
    if (!output || !key || !consume || !context || index>=4 ||
        index>=sizeof tb_mp4_files/sizeof *tb_mp4_files || [NSThread isMainThread]) return 31;
    *output=(struct tb_app_player_result){0};
    @autoreleasepool {
        @try {
            const uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            const struct tb_mp4_file *file=&tb_mp4_files[index];
            struct tb_movie_index movie;
            if (file->length>8192 || !tb_movie_index(file->bytes,file->length,&movie) ||
                movie.depth!=8 || movie.codec!=264+index%2 ||
                movie.width!=(index<2?1280u:1920u) || movie.height!=(index<2?720u:1080u))
                return 51;
            output->checks|=1u;
            output->bytes=(unsigned)file->length;
            NSURL *url=tb_inline_url(file);
            if (!url) return 52;
            output->checks|=2u;
            const struct tb_mp4_api *api=tb_mp4_open();
            output->status=tb_inline_missing(api);
            if (output->status) return 53;
            NSDictionary *options=@{*api->references:@(AVAssetReferenceRestrictionForbidAll),
                                    *api->mime:@"video/mp4",*api->cellular:@NO,
                                    *api->expensive:@NO,*api->constrained:@NO};
            if (options.count!=5) return 53;
            output->checks|=4u;
            Class type=NSClassFromString(@"AVURLAsset");
            if (!type || ![type instancesRespondToSelector:@selector(initWithURL:options:)]) return 54;
            AVURLAsset *asset=[(AVURLAsset *)[type alloc] initWithURL:url options:options];
            if (!asset || ![asset.URL isEqual:url]) return 55;
            output->checks|=8u;
            @try {
                if (tb_ap_deadline(start)) return 16;
                return tb_ap_run(asset,key,consume,context,output,start);
            } @finally {
                [asset cancelLoading];
            }
        } @catch (NSException *exception) {
            (void)exception;
            return 45;
        }
    }
}
