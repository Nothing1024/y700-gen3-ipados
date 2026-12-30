// SPDX-License-Identifier: BSD-2-Clause-Patent
// One zero-initialized record per manual run. Main thread only. The caller
// checks run identity before each call, including replies from old workers.
// No touch objects, identifiers, coordinates, image data or wall-clock dates.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <limits.h>
#include <math.h>

#ifndef CHECK27_DRAG_TIMING
#define CHECK27_DRAG_TIMING 0
#endif
#if CHECK27_DRAG_TIMING
enum { G81Limit = 1024 }; // Can cover the full six seconds at 165 callbacks/s.
#else
enum { G81Limit = 12 };
#endif
enum { G81Sent = 1, G81GPU = 2, G81Shown = 4, G81All = 7 };

typedef struct {
    unsigned signals, ageUS, handlerUS;
    bool invalid;
#if CHECK27_DRAG_TIMING
    unsigned selectedUS, encodedUS, gapUS;
    bool sparse;
#endif
} G81Sample;

typedef struct {
    unsigned accepted, pending, paired;
    unsigned busy, tooSoon, stale, duplicate, reordered;
    unsigned submitFailed, gpuFailed, noTime, outside, clockFault;
    unsigned missingSubmit, missingGPU, missingShown, expired, lostFocus, interrupted;
    bool started, stopped;
    G81Sample samples[G81Limit];
    // Absolute seconds are temporary guards. Never subtract between domains.
    double startCA, lastCA, windowCA;
    double startUp, lastUp, lastTouch;
    double lastShown;
#if CHECK27_DRAG_TIMING
    double selectedCA;
#endif
} Check27GestureStats;

static inline void G81Count(unsigned *n) {
    if (*n < UINT_MAX) ++*n;
}

static inline bool G81Clock(double v) {
    return isfinite(v) && v > 0.0 && v + 1e-6 > v;
}

// Called only after the same-domain timestamps are ordered and bounded to 6 s.
static inline unsigned G81US(double delta) {
    return (unsigned)(delta * 1000000.0 + 0.5);
}

static inline void G81Close(Check27GestureStats *s) {
    if (s->pending) {
        G81Sample *p = &s->samples[s->pending - 1];
        p->invalid = true;
        if (!s->submitFailed && !s->gpuFailed) {
            s->missingSubmit = !(p->signals & G81Sent);
            s->missingGPU = !(p->signals & G81GPU);
            s->missingShown = !(p->signals & G81Shown);
        }
    }
    s->pending = 0; // Accounting only. Never use this as proof of GPU drainage.
    s->stopped = true;
    s->startCA = s->lastCA = s->windowCA = 0;
    s->startUp = s->lastUp = s->lastTouch = s->lastShown = 0;
#if CHECK27_DRAG_TIMING
    s->selectedCA = 0;
#endif
}

static inline bool G81Start(Check27GestureStats *s, double caStart, double uptimeStart) {
    if (s->started || s->stopped) return false;
    if (!G81Clock(caStart) || !G81Clock(uptimeStart)) {
        G81Count(&s->clockFault);
        G81Close(s);
        return false;
    }
    s->started = true;
    s->startCA = s->lastCA = s->windowCA = caStart;
    s->startUp = s->lastUp = uptimeStart;
    return true;
}

static inline bool G81Current(Check27GestureStats *s, double caNow, bool event) {
    if (!s->started || s->stopped) return false;
    if (!G81Clock(caNow) || caNow < s->lastCA) {
        G81Count(&s->clockFault);
        if (G81Clock(caNow)) G81Count(&s->reordered);
        G81Close(s);
        return false;
    }
    if (caNow >= s->startCA + 6.0) {
        if (event || s->pending) G81Count(&s->expired);
        G81Close(s);
        return false;
    }
    s->lastCA = caNow;
    return true;
}

static inline void G81Finish(Check27GestureStats *s, bool lost, double caNow) {
    if (!s->started || s->stopped) return;
    if (lost) G81Count(&s->lostFocus);
    if (!G81Current(s, caNow, false)) return;
    if (!lost && s->pending) G81Count(&s->interrupted);
    G81Close(s);
}

// The two entry clocks are read together at the start of this window's
// sendEvent:. The direct single touch supplies its own UITouch.timestamp.
#if CHECK27_DRAG_TIMING
// A valid movement may wait or be replaced before receiving a drawable.
static inline bool G81Observe(Check27GestureStats *s, double caAtBegan, double upAtBegan,
                              double touchTimestamp)
#else
// Return a nonzero, run-local submission token only on acceptance.
static inline unsigned G81Tap(Check27GestureStats *s, double caAtBegan, double upAtBegan,
                              double touchTimestamp)
#endif
{
    if (!G81Current(s, caAtBegan, true)) return 0;
    if (!G81Clock(upAtBegan) || upAtBegan < s->lastUp) {
        G81Count(&s->clockFault);
        G81Close(s);
        return 0;
    }
    s->lastUp = upAtBegan;
    if (!G81Clock(touchTimestamp) || touchTimestamp > upAtBegan) {
        G81Count(&s->clockFault);
        return 0;
    }
    if (touchTimestamp < s->startUp || upAtBegan - touchTimestamp > 1.0) {
        G81Count(&s->stale);
        return 0;
    }
    if (touchTimestamp <= s->lastTouch) {
        G81Count(touchTimestamp == s->lastTouch ? &s->duplicate : &s->reordered);
        return 0;
    }
    s->lastTouch = touchTimestamp;
#if CHECK27_DRAG_TIMING
    return true;
#else
    if (s->pending) {
        G81Count(&s->busy);
        return 0;
    }
    if (caAtBegan < s->windowCA + 0.100) {
        G81Count(&s->tooSoon);
        return 0;
    }
    if (s->accepted >= G81Limit) return 0;
    s->samples[s->accepted].ageUS = G81US(upAtBegan - touchTimestamp);
    s->windowCA = caAtBegan;
    s->pending = ++s->accepted;
    return s->pending;
#endif
}

// The three notifications may reach the main queue in any relative order.
// A callback for an old token must not advance a different touch. A duplicate
// for an accepted token excludes the ambiguous sample, even after completion.
static inline G81Sample *G81Signal(Check27GestureStats *s, unsigned token,
                                   unsigned kind, double caNow) {
    if (!G81Current(s, caNow, true)) return NULL;
    if (!token || token > s->accepted) {
        G81Count(&s->reordered);
        return NULL;
    }
    G81Sample *p = &s->samples[token - 1];
    if (token != s->pending) G81Count(&s->reordered);
    if (p->signals & kind) {
        G81Count(&s->duplicate);
        if (!p->invalid && p->signals == G81All) --s->paired;
        p->invalid = true;
        return NULL;
    }
    if (token != s->pending) return NULL;
    p->signals |= kind;
    return p;
}

static inline void G81Settle(Check27GestureStats *s, G81Sample *p) {
    if (p->signals != G81All) return;
    s->pending = 0;
#if CHECK27_DRAG_TIMING
    s->selectedCA = 0;
#endif
    if (!p->invalid) ++s->paired;
    if (s->accepted == G81Limit) G81Close(s);
}

static inline void G81Submit(Check27GestureStats *s, unsigned token, bool ok, double caNow) {
    G81Sample *p = G81Signal(s, token, G81Sent, caNow);
    if (!p) return;
    if (!ok) {
        G81Count(&s->submitFailed);
        G81Close(s);
        return;
    }
    G81Settle(s, p);
}

static inline void G81Completed(Check27GestureStats *s, unsigned token, bool ok, double caNow) {
    G81Sample *p = G81Signal(s, token, G81GPU, caNow);
    if (!p) return;
    if (!ok) {
        G81Count(&s->gpuFailed);
        G81Close(s);
        return;
    }
    G81Settle(s, p);
}

// Capture caAtHandler at presented-handler entry, before reading presentedTime.
// The request to present follows encoding. Match the host time against
// that narrower bracket for consistency only, without mixing clock epochs.
// The measured interval uses CACurrentMediaTime at both endpoints.
static inline void G81Presented(Check27GestureStats *s, unsigned token, double presentedTime,
                                double caEncoded, double caAtHandler, double caNow) {
    G81Sample *p = G81Signal(s, token, G81Shown, caNow);
    if (!p) return;
    if (presentedTime == 0.0) {
        G81Count(&s->noTime);
        p->invalid = true;
    } else if (!G81Clock(presentedTime)) {
        G81Count(&s->clockFault);
        p->invalid = true;
    } else if (presentedTime <= s->lastShown) {
        G81Count(presentedTime == s->lastShown ? &s->duplicate : &s->reordered);
        p->invalid = true;
    }
    if (!G81Clock(caEncoded) || !G81Clock(caAtHandler) ||
#if CHECK27_DRAG_TIMING
        caEncoded < s->selectedCA ||
#endif
        caEncoded < s->windowCA || caAtHandler < caEncoded || caAtHandler > caNow) {
        G81Count(&s->clockFault);
        p->invalid = true;
    } else if (G81Clock(presentedTime) &&
               (presentedTime < caEncoded || presentedTime > caAtHandler)) {
        G81Count(&s->outside);
        p->invalid = true;
    }
    if (!p->invalid) {
#if CHECK27_DRAG_TIMING
        p->encodedUS = G81US(caEncoded - s->selectedCA);
        // Metal to Metal only. Consumers also require a valid immediate predecessor.
        if (s->lastShown) p->gapUS = G81US(presentedTime - s->lastShown);
#endif
        s->lastShown = presentedTime;
        p->handlerUS = G81US(caAtHandler - s->windowCA);
    }
    G81Settle(s, p);
}

typedef struct {
    unsigned n, minimumUS, maximumUS;
    double medianUS;
} G81Distribution;

static inline G81Distribution G81Delays(const Check27GestureStats *s, bool handler) {
    unsigned values[G81Limit], n = 0;
    for (unsigned i = 0; i < s->accepted; ++i) {
        const G81Sample *p = &s->samples[i];
        if (handler && (p->invalid || p->signals != G81All)) continue;
        unsigned x = handler ? p->handlerUS : p->ageUS;
        unsigned j = n++;
        while (j && values[j-1] > x) {
            values[j] = values[j-1];
            --j;
        }
        values[j] = x;
    }
    if (!n) return (G81Distribution){0};
    double median = 0.5 * ((double)values[(n-1)/2] + values[n/2]);
    return (G81Distribution){n, values[0], values[n-1], median};
}

#ifdef __OBJC__
#import <Foundation/Foundation.h>
static inline NSString *G81Range(G81Distribution d) {
    if (!d.n) return @"缺测";
    return [NSString stringWithFormat:@"%u 次 · %.2f / %.2f / %.2f ms",
            d.n, d.minimumUS / 1000., d.medianUS / 1000., d.maximumUS / 1000.];
}

static inline NSString *G81Report(const Check27GestureStats *s) {
    return [NSString stringWithFormat:
            @"受理 %u / %u · 有效配对 %u · 在途 %u\n"
             "最小 / 中位 / 最大\n"
             "触点时间戳 → 窗口收到  %@\n"
             "窗口收到 → 呈现回调  %@\n"
             "未确认 · 提交 %u · GPU 完成 %u · 呈现回调 %u\n"
             "提交失败 %u · GPU 失败 %u · 呈现时间为零 %u\n"
             "时间窗不符 %u · 时钟异常 %u · 乱序 %u · 重复 %u\n"
             "超时 %u · 失焦 %u · 在途中止 %u\n"
             "忽略 · 旧触点 %u · 繁忙 %u · 过密 %u",
            s->accepted, (unsigned)G81Limit, s->paired, (unsigned)(s->pending != 0),
            G81Range(G81Delays(s, false)), G81Range(G81Delays(s, true)),
            s->missingSubmit, s->missingGPU, s->missingShown,
            s->submitFailed, s->gpuFailed, s->noTime,
            s->outside, s->clockFault, s->reordered, s->duplicate,
            s->expired, s->lostFocus, s->interrupted,
            s->stale, s->busy, s->tooSoon];
}
#endif
