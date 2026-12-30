// SPDX-License-Identifier: BSD-2-Clause-Patent
// Define TB_CHECK_PATH_IMPLEMENTATION before importing in exactly one .m file.
#ifndef TB_CHECK_PATH_27_H
#define TB_CHECK_PATH_27_H

#import <UIKit/UIKit.h>
#ifdef TB_CHECK_PATH_IMPLEMENTATION
#import <Network/Network.h>
#endif

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, TBPathState27) {
    TBPathInvalid27 = 0,    // Invalid or unknown path status.
    TBPathSatisfied27,      // A route is available. Internet access is untested.
    TBPathUnsatisfied27,    // No usable route.
    TBPathOnDemand27,       // A connection could activate a route. None is requested.
    TBPathUnavailable27,    // Monitor creation failed or it stopped unexpectedly.
    TBPathTimeout27,        // No usable callback before the two-second limit.
    TBPathInactive27,       // The owning scene or app ceased to be active.
};

typedef struct {
    TBPathState27 state;
    bool usesWiFi;
    bool ipv4;
    bool ipv6;
    bool dns;
} TBPathResult27;

static inline bool TBPathHasSnapshot27(TBPathResult27 value) {
    return value.state == TBPathSatisfied27 || value.state == TBPathUnsatisfied27 ||
           value.state == TBPathOnDemand27;
}

typedef void (^TBPathCompletion27)(TBPathResult27);

// iOS 13+, ARC. Own and use on the main thread. Keep the instance alive until
// completion. Use a weak view/controller capture. Startup failures can be inline.
@interface TBCheckPath27 : NSObject
- (instancetype)initWithScene:(UIWindowScene *)scene NS_DESIGNATED_INITIALIZER;
- (instancetype)init NS_UNAVAILABLE;
+ (instancetype)new NS_UNAVAILABLE;
- (void)start:(TBPathCompletion27)completion;  // Silently replaces a prior request.
- (void)cancel;                                // Silent, synchronous and idempotent.
@end

#ifdef TB_CHECK_PATH_IMPLEMENTATION
#if !__has_feature(objc_arc)
#error CheckPath27 requires Objective-C ARC.
#endif
static inline TBPathState27 TBPathStatus27(nw_path_t path) {
    switch (nw_path_get_status(path)) {
        case nw_path_status_satisfied:   return TBPathSatisfied27;
        case nw_path_status_unsatisfied: return TBPathUnsatisfied27;
        case nw_path_status_satisfiable: return TBPathOnDemand27;
        default:                         return TBPathInvalid27;
    }
}

@implementation TBCheckPath27 {
    __weak UIWindowScene *_scene;
    nw_path_monitor_t _monitor;
    NSTimer *_timer;
    NSObject *_ticket;
    TBPathCompletion27 _completion;
}

- (instancetype)initWithScene:(UIWindowScene *)scene {
    self = [super init];
    if (self) _scene = scene;
    return self;
}

- (BOOL)isActive {
    UIWindowScene *scene = _scene;
    return scene && scene.activationState == UISceneActivationStateForegroundActive &&
           UIApplication.sharedApplication.applicationState == UIApplicationStateActive;
}

- (void)cancel {
    NSParameterAssert(NSThread.isMainThread);
    if (!_ticket) return;
    _ticket = nil;  // Invalidate queued callbacks before cancelling the monitor.
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [_timer invalidate];
    _timer = nil;
    if (_monitor) nw_path_monitor_cancel(_monitor);
    _monitor = nil;
    _completion = nil;
}

- (void)dealloc {
    [_timer invalidate];
    if (_monitor) nw_path_monitor_cancel(_monitor);
}

- (void)finish:(TBPathResult27)result {
    TBPathCompletion27 completion = _completion;
    [self cancel];
    if (completion) completion(result);
}

- (void)inactive:(NSNotification *)notification {
    (void)notification;
    if (_ticket) [self finish:(TBPathResult27){ .state = TBPathInactive27 }];
}

- (void)receive:(nullable nw_path_t)path ticket:(NSObject *)ticket fallback:(TBPathState27)fallback {
    if (_ticket != ticket) return;
    TBPathResult27 result = { .state = fallback };
    if (![self isActive]) {
        result.state = TBPathInactive27;
    } else if (fallback == TBPathTimeout27 || _timer.fireDate.timeIntervalSinceNow <= 0) {
        // A busy main queue can delay the timer beyond the deadline.
        result.state = TBPathTimeout27;
    } else if (path) {
        result.state = TBPathStatus27(path);
        if (TBPathHasSnapshot27(result)) {
            result.usesWiFi = nw_path_uses_interface_type(path, nw_interface_type_wifi);
            result.ipv4 = nw_path_has_ipv4(path);
            result.ipv6 = nw_path_has_ipv6(path);
            result.dns = nw_path_has_dns(path);
        }
    }
    [self finish:result];
}

- (void)start:(TBPathCompletion27)completion {
    NSParameterAssert(NSThread.isMainThread);
    [self cancel];
    if (![self isActive]) {
        completion((TBPathResult27){ .state = TBPathInactive27 });
        return;
    }
    _monitor = nw_path_monitor_create();
    if (!_monitor) {
        completion((TBPathResult27){ .state = TBPathUnavailable27 });
        return;
    }
    _completion = [completion copy];
    NSObject *ticket = _ticket = [NSObject new];
    __weak TBCheckPath27 *weakSelf = self;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserver:self selector:@selector(inactive:) name:UISceneWillDeactivateNotification object:_scene];
    [center addObserver:self selector:@selector(inactive:) name:UISceneDidEnterBackgroundNotification object:_scene];
    [center addObserver:self selector:@selector(inactive:) name:UISceneDidDisconnectNotification object:_scene];
    [center addObserver:self selector:@selector(inactive:) name:UIApplicationWillResignActiveNotification object:nil];
    [center addObserver:self selector:@selector(inactive:) name:UIApplicationDidEnterBackgroundNotification object:nil];
    _timer = [NSTimer timerWithTimeInterval:2.0 repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        [weakSelf receive:nil ticket:ticket fallback:TBPathTimeout27];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    nw_path_monitor_set_queue(_monitor, dispatch_get_main_queue());
    nw_path_monitor_set_cancel_handler(_monitor, ^{
        [weakSelf receive:nil ticket:ticket fallback:TBPathUnavailable27];
    });
    nw_path_monitor_set_update_handler(_monitor, ^(nw_path_t path) {
        [weakSelf receive:path ticket:ticket fallback:TBPathInvalid27];
    });
    nw_path_monitor_start(_monitor);
}
@end
#endif

NS_ASSUME_NONNULL_END
#endif
