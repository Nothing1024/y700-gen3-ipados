// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included after Tb321fuVideoScrubEngine.inc. At most one full-frame request
// across the foreground process, including work awaiting main-queue delivery.
#define TB_FULL_DECLARE
#include "Tb321fuVideoFullImage.h"
#undef TB_FULL_DECLARE
#include <stdatomic.h>

typedef void (^TBStillCompletion)(NSDictionary *record,CGImageRef borrowed);

@interface TBFullRequest : NSObject {
    atomic_bool _cancelled;
    BOOL _issued;
}
- (BOOL)startMovie:(unsigned)movie position:(unsigned)position completion:(TBStillCompletion)completion;
- (BOOL)cancelled;
- (void)cancel;
@end

static bool tb_full_stop(void *context) {
    return [(__bridge TBFullRequest *)context cancelled];
}

@implementation TBFullRequest
- (instancetype)init {
    self=[super init];
    if (self) atomic_init(&_cancelled,false);
    return self;
}
- (BOOL)cancelled { return atomic_load(&_cancelled); }
- (void)cancel { atomic_store(&_cancelled,true); }
- (BOOL)startMovie:(unsigned)movie position:(unsigned)position completion:(TBStillCompletion)completion {
    if (![NSThread isMainThread] || _issued || self.cancelled || !completion || movie>=4 || position>=30)
        return NO;
    static BOOL occupied=NO; // Access restricted to the main thread.
    if (occupied) return NO;
    _issued=occupied=YES;
    uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            struct tb_scrub_limit limit={.context=(__bridge void *)self,.cancelled=tb_full_stop,
                                         .deadline=start+2000000000ull};
            struct tb_full_result r={0};
            if (NSProcessInfo.processInfo.thermalState>=NSProcessInfoThermalStateSerious) r.stage=38;
            else r=tb_full_create(movie,position,false,limit);
            id owned=(__bridge_transfer id)r.image;
            uint64_t end=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            if (!r.stage && end>=limit.deadline) r.stage=17;
            NSDictionary *record=@{@"engine":@"VideoStill",@"runtime":TBPreviewRuntime(),
                @"schema":@1,@"mode":@"still",@"run":@(10000000u+arc4random_uniform(90000000u)),
                @"movie":@(movie),@"position":@(position),@"stage":@(r.stage),@"status":@(r.status),
                @"width":@(r.stage?0:CGImageGetWidth(r.image)),@"height":@(r.stage?0:CGImageGetHeight(r.image)),
                @"submitted":@(r.submitted),@"callbacks":@(r.callbacks),@"profile":@(r.stage?0:1),
                @"crc":@(r.crc),@"elapsed_us":@((end-start+999)/1000)};
            dispatch_async(dispatch_get_main_queue(),^{
                occupied=NO;
                if (!self.cancelled) completion(record,r.stage?NULL:(__bridge CGImageRef)owned);
            });
        }
    });
    return YES;
}
@end
