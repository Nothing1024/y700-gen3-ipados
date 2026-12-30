// SPDX-License-Identifier: BSD-2-Clause-Patent
// One explicit foreground observation. Both streams run on the main queue.
// Keep only the last state and evidence within this observation, never a path.
#ifndef TB_CHECK_PATH_183_H
#define TB_CHECK_PATH_183_H
#import "CheckPath27.h"

typedef struct {
    TBPathState27 state;
    bool received, wifi, gap, awaitingReturn;
    bool becameAvailable, lost, recovered;
} TBPathLane183;

static void TBPathUpdate183(TBPathLane183 *lane, bool restricted, nw_path_t path) {
    TBPathState27 next = path ? TBPathStatus27(path) : TBPathInvalid27;
    bool wifi = next == TBPathSatisfied27 && nw_path_uses_interface_type(path, nw_interface_type_wifi);
    if (restricted && next == TBPathSatisfied27 && !wifi) next = TBPathInvalid27;
    // Require adjacent, explicit states on the same monitor. Duplicate snapshots
    // do not create a transition. Unknown and on-demand states break the chain.
    if (next == TBPathUnsatisfied27 && lane->state == TBPathSatisfied27) {
        lane->lost = lane->awaitingReturn = true;
    } else if (next == TBPathSatisfied27 && lane->state == TBPathUnsatisfied27) {
        if (lane->awaitingReturn) lane->recovered = true;
        else lane->becameAvailable = true;
        lane->awaitingReturn = false;
    } else if (next != TBPathSatisfied27 && next != TBPathUnsatisfied27) {
        lane->awaitingReturn = false;
        lane->gap = true;
    }
    lane->received = true;
    lane->state = next;
    lane->wifi = wifi;
}

static NSString *TBPathLine183(TBPathLane183 lane, bool restricted) {
    NSString *status;
    switch (lane.state) {
        case TBPathSatisfied27: status = lane.wifi ? @"可用，使用 Wi-Fi" : @"可用，未使用 Wi-Fi"; break;
        case TBPathUnsatisfied27: status = @"无可用路径"; break;
        case TBPathOnDemand27: status = @"按需，未发起连接"; break;
        case TBPathTimeout27: status = @"首个回调超时，缺测"; break;
        case TBPathUnavailable27: status = @"观察不可用，缺测"; break;
        default: status = lane.received ? @"状态无效，缺测" : @"等待首个回调"; break;
    }
    return [NSString stringWithFormat:@"%@　%@%@%@%@%@", restricted ? @"限定 Wi-Fi" : @"默认路径",
        status, lane.gap ? @" · 状态不连续" : @"", lane.becameAvailable ? @" · 曾由无到有" : @"",
        lane.lost && !lane.recovered ? @" · 曾丢失" : @"", lane.recovered ? @" · 曾丢失后恢复" : @""];
}

typedef void (^TBPathReport183)(NSString *, BOOL);
@interface TBPathWatch183 : NSObject
- (void)start:(TBPathReport183)report;
- (void)cancel;
@end

@implementation TBPathWatch183 {
    TBPathLane183 _lane[2];
    nw_path_monitor_t _monitors[2];
    TBPathReport183 _report;
    NSTimer *_timer;
    double _start;
    BOOL _used;
}

- (void)close:(unsigned)i {
    nw_path_monitor_t monitor = _monitors[i];
    _monitors[i] = nil;  // Invalidate first, including synchronous cancel callbacks.
    if (monitor) nw_path_monitor_cancel(monitor);
}

- (void)cancel {
    _report = nil;
    [_timer invalidate];
    _timer = nil;
    [self close:0];
    [self close:1];
}

- (void)dealloc { [self cancel]; }

- (void)event:(unsigned)i path:(nw_path_t)path stopped:(BOOL)stopped {
    if (!_report || (i < 2 && !_monitors[i])) return;
    const double elapsed = CACurrentMediaTime() - _start;
    // A stopped monitor has already been cancelled, even at a deadline.
    if (i < 2 && stopped) {
        _monitors[i] = nil;
        if (!_lane[i].received && elapsed >= 2.) _lane[i].state = TBPathTimeout27;
        else if (elapsed < 12.) _lane[i].state = TBPathUnavailable27;
    }
    // Main-queue congestion can delay both callbacks and timer delivery.
    if (elapsed >= 2.) {
        for (unsigned j = 0; j < 2; ++j) {
            if (_monitors[j] && !_lane[j].received) {
                _lane[j].state = TBPathTimeout27;
                [self close:j];
            }
        }
    }
    if (elapsed < 12. && i < 2 && _monitors[i]) TBPathUpdate183(&_lane[i], i == 1, path);
    BOOL done = elapsed >= 12. || (!_monitors[0] && !_monitors[1]);
    TBPathReport183 report = _report;
    if (done) {
        [self cancel];
    } else if (!_timer) {
        __weak TBPathWatch183 *weakSelf = self;
        _timer = [NSTimer timerWithTimeInterval:(elapsed < 2. ? 2. : 12.) - elapsed repeats:NO
            block:^(NSTimer *timer) {
                TBPathWatch183 *owner = weakSelf;
                if (!owner || timer != owner->_timer) return;
                owner->_timer = nil;
                [owner event:2 path:nil stopped:NO];
            }];
        [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    }
    report([NSString stringWithFormat:@"%@\n%@\n%@", done ? @"本次路径观察已结束" : @"正在观察系统路径",
        TBPathLine183(_lane[0], false), TBPathLine183(_lane[1], true)], done);
}

- (void)start:(TBPathReport183)report {
    NSParameterAssert(NSThread.isMainThread);
    if (_used) return;
    _used = YES;
    _report = [report copy];
    _start = CACurrentMediaTime();
    _monitors[0] = nw_path_monitor_create();
    _monitors[1] = nw_path_monitor_create_with_type(nw_interface_type_wifi);
    __weak TBPathWatch183 *weakSelf = self;
    for (unsigned i = 0; i < 2; ++i) {
        nw_path_monitor_t monitor = _monitors[i];
        if (!monitor) {
            _lane[i].state = TBPathUnavailable27;
            continue;
        }
        nw_path_monitor_set_queue(monitor, dispatch_get_main_queue());
        nw_path_monitor_set_cancel_handler(monitor, ^{
            [weakSelf event:i path:nil stopped:YES];
        });
        nw_path_monitor_set_update_handler(monitor, ^(nw_path_t path) {
            [weakSelf event:i path:path stopped:NO];
        });
        nw_path_monitor_start(monitor);
    }
    [self event:2 path:nil stopped:NO];
}
@end
#endif
