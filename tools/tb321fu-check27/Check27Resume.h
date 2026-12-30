// SPDX-License-Identifier: BSD-2-Clause-Patent
// Main-thread reducer, one instance per window. No timers, callbacks or I/O.
#pragma once
#include <math.h>
#include <stdbool.h>
#include <stdint.h>

typedef enum {
    C63Idle, C63Armed, C63Inactive, C63Background, C63Returning, C63Window,
    C63Link, C63Measured, C63Discarded
} C63Phase;

typedef enum {
    C63OK, C63Manual, C63Busy, C63Heat, C63Memory, C63Disconnected,
    C63WindowChanged, C63Interrupted, C63BadOrder, C63Clock, C63NoLink,
    C63SetupTimeout, C63WindowTimeout, C63LinkTimeout
} C63Reason;

typedef enum { C63Resign, C63EnterBackground, C63EnterForeground } C63Edge;

typedef struct {
    uint64_t token;
    C63Phase phase, stoppedAt;
    C63Reason reason;
    bool viaBackground, slotValid, crossesActive;
    double active, restored, linked; // transient, cleared on every terminal path
    double foreground, lead; // returning callback entry, then only the elapsed seconds until activation
    uint32_t totalNS, restoreNS, setupNS, waitNS, slotNS, lateNS;
} Check27Resume;

static inline bool C63Live(const Check27Resume *s, uint64_t token) {
    return token && token == s->token && s->phase >= C63Armed && s->phase <= C63Link;
}

// Call only on an explicit user action. A rejected start retains the last result.
static inline uint64_t C63Arm(Check27Resume *s, bool eligible) {
    if (!eligible || C63Live(s, s->token) || s->token == UINT64_MAX) return 0;
    *s = (Check27Resume){.token = s->token + 1, .phase = C63Armed};
    return s->token;
}

static inline void C63Stop(Check27Resume *s, uint64_t token, C63Reason reason) {
    if (!C63Live(s, token) || reason == C63OK) return;
    // Keep only the last accepted stage and route. Discard every clock and interval.
    *s = (Check27Resume){.token = token, .phase = C63Discarded, .reason = reason,
                         .stoppedAt = s->phase, .viaBackground = s->viaBackground};
}

// Caller forwards only the original scene's edges. A key-window change alone
// neither establishes an interruption nor proves that the scene was backgrounded.
static inline void C63Observe(Check27Resume *s, uint64_t token, C63Edge edge) {
    if (!C63Live(s, token)) return;
    if (edge == C63Resign && s->phase == C63Armed) s->phase = C63Inactive;
    else if (edge == C63EnterBackground && s->phase == C63Inactive) s->phase = C63Background;
    else if (edge == C63EnterForeground && s->phase == C63Background) {
        s->phase = C63Returning;
        s->foreground = NAN; // Untimed event callers cannot imply a zero-length return.
    } else C63Stop(s, token, s->phase >= C63Window ? C63Interrupted : C63BadOrder);
}

// Strict one-second window from the delegate's entry. The watchdog calls
// this too. Never accept a late tick just because the main timer ran late.
static inline bool C63Within(Check27Resume *s, uint64_t token, double now) {
    if (!C63Live(s,token) || s->phase < C63Window) return false;
    double last = s->phase == C63Link ? s->linked : s->restored;
    if (!isfinite(now) || now < last) C63Stop(s, token, C63Clock);
    else if (now - s->active >= 1.)
        C63Stop(s, token, s->phase == C63Window ? C63WindowTimeout : C63LinkTimeout);
    return C63Live(s,token);
}

// Capture both instants on entry and immediately after the existing synchronous
// setTouchForeground:YES. Do not include time spent in the background.
static inline bool C63Activate(Check27Resume *s, uint64_t token, double entry, double restored) {
    if (!C63Live(s,token)) return false;
    if (s->phase != C63Inactive && s->phase != C63Returning)
        C63Stop(s,token,C63BadOrder);
    else if (!isfinite(entry) || entry < 0 || !(entry + 1. > entry) ||
             !isfinite(restored) || restored < entry)
        C63Stop(s,token,C63Clock);
    else if (restored - entry >= 1.) C63Stop(s,token,C63SetupTimeout);
    else {
        s->viaBackground = s->phase == C63Returning;
        // The optional pre-activation interval cannot change eligibility or the one-second limit.
        s->lead = s->viaBackground && isfinite(s->foreground) && s->foreground >= 0. &&
            s->foreground <= entry ? entry - s->foreground : NAN;
        s->foreground = 0.;
        s->phase = C63Window;
        s->active = entry;
        s->restored = restored;
        return true;
    }
    return false;
}

// Only after the original window is key, visible, foreground-active and the
// fresh scene-bound link has actually been added to the main run loop.
static inline bool C63Registered(Check27Resume *s, uint64_t token, double now) {
    if (s->phase != C63Window || !C63Within(s,token,now)) return false;
    s->linked = now;
    s->phase = C63Link;
    return true;
}

// Only called for finite durations already bounded to [0,1] second.
static inline uint32_t C63NS(double duration) {
    return (uint32_t)(duration * 1000000000. + .5);
}

// Verify link identity in the owner before calling. 'entry' is sampled before
// any checks. Never replace a first callback because its slot metadata is bad.
static inline bool C63First(Check27Resume *s, uint64_t token, C63Reason guard,
                            double entry, double stamp, double target) {
    if (!C63Live(s,token) || s->phase != C63Link) return false;
    if (guard != C63OK) { C63Stop(s,token,guard); return false; }
    if (!C63Within(s,token,entry)) return false;
    uint32_t ready = C63NS(s->linked - s->active);
    s->restoreNS = C63NS(s->restored - s->active);
    s->totalNS = C63NS(entry - s->active);
    s->setupNS = ready - s->restoreNS;
    s->waitNS = s->totalNS - ready;
    if (isfinite(stamp) && isfinite(target) && stamp > 0 && stamp <= entry &&
        entry - stamp <= 1. && target > stamp && target > s->active && target - stamp <= 1.) {
        s->slotNS = C63NS(target - stamp);
        s->slotValid = s->slotNS > 0;
        s->crossesActive = s->slotValid && stamp < s->active;
        if (s->slotValid && entry > target) s->lateNS = C63NS(entry - target);
    }
    s->phase = C63Measured;
    s->active = s->restored = s->linked = 0.;
    return true;
}

#ifdef TB_CHECK_RESUME_IMPLEMENTATION
// Import once from Main.m, as for CheckPath27.h. One object per manual tap.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#include <stdatomic.h>

static NSString *C63Report(Check27Resume s) {
    if (s.phase == C63Measured) {
        NSString *slot = s.slotValid ?
            [NSString stringWithFormat:@"目标间隔 %.2f ms，迟于目标 %.2f ms%@",
             s.slotNS / 1e6, s.lateNS / 1e6, s.crossesActive ? @"（周期跨激活）" : @""] :
            @"目标间隔缺测";
        NSString *returning = @"";
        if (s.viaBackground) returning = isfinite(s.lead) ?
            [NSString stringWithFormat:@"\n回前台通知到激活 %.2f ms，通知到首拍 %.2f ms",
             s.lead * 1e3, s.lead * 1e3 + s.totalNS / 1e6] : @"\n回前台通知计时缺测";
        return [NSString stringWithFormat:@"%@ · 激活到首次回调 %.2f ms\n"
                "恢复触点 %.2f，等窗及注册 %.2f，等回调 %.2f ms\n%@%@",
                s.viaBackground ? @"经后台" : @"仅失活", s.totalNS / 1e6,
                s.restoreNS / 1e6, s.setupNS / 1e6, s.waitNS / 1e6, slot, returning];
    }
    NSString *why;
    switch (s.reason) {
        case C63Manual: why = @"手动取消"; break;
        case C63Busy: why = @"滚动或其他检查"; break;
        case C63Heat: why = @"温控中止"; break;
        case C63Memory: why = @"内存压力"; break;
        case C63Disconnected: why = @"页面或场景已离开"; break;
        case C63WindowChanged: why = @"窗口、屏幕或焦点变化"; break;
        case C63Interrupted: why = @"再次失活"; break;
        case C63Clock: why = @"时钟异常"; break;
        case C63NoLink: why = @"无法创建显示回调"; break;
        case C63SetupTimeout: why = @"触点恢复超时"; break;
        case C63WindowTimeout: why = @"窗口就绪或注册超时"; break;
        case C63LinkTimeout: why = @"首拍超时"; break;
        default: why = @"场景事件未配对"; break;
    }
    NSString *last;
    switch (s.stoppedAt) {
        case C63Armed:      last = @"已开启观察"; break;
        case C63Inactive:   last = @"场景已失活"; break;
        case C63Background: last = @"已进入后台"; break;
        case C63Returning:  last = @"已收到回前台通知"; break;
        case C63Window:
        case C63Link:       last = s.viaBackground ? @"经后台重新激活" : @"仅失活后重新激活"; break;
        default:            return [why stringByAppendingString:@"，首拍缺测。"];
    }
    return [NSString stringWithFormat:@"%@，首拍缺测。\n最后确认 · %@", why, last];
}

@interface Check27ResumeRun : NSObject
- (BOOL)armInView:(UIView *)view idle:(BOOL (^)(void))idle finish:(void (^)(NSString *))finish;
- (void)observe:(C63Edge)edge scene:(UIScene *)scene;
- (void)activated:(UIScene *)scene start:(double)entry restored:(double)restored;
- (void)geometry:(UIWindowScene *)scene;
- (void)lost:(UIWindow *)window;
- (void)stop:(C63Reason)reason;
@end

@implementation Check27ResumeRun {
    Check27Resume _state;
    __weak UIView *_view;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    __weak UIScreen *_screen;
    CADisplayLink *_link;
    BOOL (^_idle)(void);
    void (^_finish)(NSString *);
    atomic_bool _hot;
}

- (void)complete {
    if (!_finish || C63Live(&_state, _state.token)) return;
    void (^finish)(NSString *) = _finish;
    _finish = nil;
    _idle = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [_link invalidate];
    _link = nil;
    finish(C63Report(_state));
}

- (void)stop:(C63Reason)reason {
    C63Stop(&_state, _state.token, reason);
    [self complete];
}

- (void)heated:(NSNotification *)note {
    (void)note;
    if (NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious || atomic_load(&_hot)) return;
    // Latch even a brief off-main notification. A concurrent store may queue
    // a second stop. Only the main queue consumes _finish, exactly once.
    // Load/store also keep this observer within the baseline arm64 ISA.
    atomic_store(&_hot, true);
    __weak Check27ResumeRun *weakSelf = self;
    dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf stop:C63Heat]; });
}

- (C63Reason)guard {
    if (atomic_load(&_hot) || NSProcessInfo.processInfo.thermalState >= NSProcessInfoThermalStateSerious)
        return C63Heat;
    UIWindow *w = _window;
    UIWindowScene *scene = _scene;
    if (!w || !scene || !_screen || _view.window != w || _view.hidden || w.windowScene != scene || scene.screen != _screen ||
        scene.activationState != UISceneActivationStateForegroundActive ||
        scene.effectiveGeometry.isInteractivelyResizing) return C63WindowChanged;
    return _idle && _idle() ? C63OK : C63Busy;
}

- (BOOL)armInView:(UIView *)view idle:(BOOL (^)(void))idle finish:(void (^)(NSString *))finish {
    if (_state.token || !idle || !finish || !NSThread.isMainThread) return NO;
    atomic_init(&_hot, false);
    _view = view;
    _window = view.window;
    _scene = _window.windowScene;
    _screen = _scene.screen;
    _idle = [idle copy];
    if (!_window.isKeyWindow || _window.hidden || [self guard] != C63OK) return NO;
    // The guard reads thermalState before registering. No link or timer while waiting to leave.
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(heated:)
        name:NSProcessInfoThermalStateDidChangeNotification object:nil];
    if (!C63Arm(&_state, [self guard] == C63OK)) {
        [NSNotificationCenter.defaultCenter removeObserver:self];
        return NO;
    }
    _finish = [finish copy];
    return YES;
}

- (BOOL)owns:(UIScene *)scene {
    if (!_finish) return NO;
    if (!_window || !_scene || _window.windowScene != _scene || !_screen || _scene.screen != _screen) {
        [self stop:C63WindowChanged];
        return NO;
    }
    return scene == _scene;
}

- (void)observe:(C63Edge)edge scene:(UIScene *)scene {
    double entry = edge == C63EnterForeground && _state.phase == C63Background &&
        scene == _scene ? CACurrentMediaTime() : NAN;
    if (![self owns:scene]) return;
    C63Observe(&_state, _state.token, edge);
    if (_state.phase == C63Returning) _state.foreground = entry;
    [self complete];
}

- (void)geometry:(UIWindowScene *)scene {
    if ([self owns:scene] && scene.effectiveGeometry.isInteractivelyResizing)
        [self stop:C63WindowChanged];
}

- (void)lost:(UIWindow *)window {
    // Losing key may precede a legitimate scene resignation. Only abort once
    // this activation has started, never treat a key change as a scene edge.
    if (window == _window && (_state.phase == C63Window || _state.phase == C63Link))
        [self stop:C63WindowChanged];
}

- (void)tick:(CADisplayLink *)link {
    double entry = CACurrentMediaTime();
    if (!link || link != _link || _state.phase != C63Link) return;
    C63Reason guard = [self guard];
    if (!_window.isKeyWindow || _window.hidden) guard = C63WindowChanged;
    double stamp = link.timestamp, target = link.targetTimestamp;
    if (atomic_load(&_hot)) guard = C63Heat;
    C63First(&_state, _state.token, guard, entry, stamp, target);
    [self complete];
}

- (void)attach:(NSNotification *)note {
    if (_state.phase != C63Window || _link || (note && note.object != _window)) return;
    C63Reason guard = [self guard];
    if (guard != C63OK) { [self stop:guard]; return; }
    if (!_window.isKeyWindow || _window.hidden) return;
    if (!C63Within(&_state, _state.token, CACurrentMediaTime())) { [self complete]; return; }
    CADisplayLink *link = [_scene displayLinkWithTarget:self selector:@selector(tick:)];
    if (!link) { [self stop:C63NoLink]; return; }
    if (_state.phase != C63Window) { [link invalidate]; return; }
    _link = link;
    [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    if (!C63Registered(&_state, _state.token, CACurrentMediaTime())) [self complete];
}

- (void)activated:(UIScene *)scene start:(double)entry restored:(double)restored {
    if (![self owns:scene]) return;
    if (!C63Activate(&_state, _state.token, entry, restored)) { [self complete]; return; }
    UIWindow *w = _window;
    if (!w) { [self stop:C63WindowChanged]; return; }
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserver:self selector:@selector(attach:) name:UIWindowDidBecomeKeyNotification object:w];
    [center addObserver:self selector:@selector(attach:) name:UIWindowDidBecomeVisibleNotification object:w];
    double now = CACurrentMediaTime();
    if (!C63Within(&_state, _state.token, now)) { [self complete]; return; }
    // One foreground-only watchdog. Measurements use the exact one-second limit
    // even if this block reaches the main queue late. Never reschedule it.
    int64_t delay = (int64_t)((1. - (now - entry)) * NSEC_PER_SEC) + NSEC_PER_MSEC;
    __weak Check27ResumeRun *weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, delay), dispatch_get_main_queue(), ^{
        Check27ResumeRun *run = weakSelf;
        if (!run || !run->_finish) return;
        if (C63Within(&run->_state, run->_state.token, CACurrentMediaTime())) [run stop:C63Clock];
        else [run complete];
    });
    [self attach:nil];
}
@end
#endif
