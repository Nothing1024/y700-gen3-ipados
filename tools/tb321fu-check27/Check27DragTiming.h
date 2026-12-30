// SPDX-License-Identifier: BSD-2-Clause-Patent
// A single foreground stroke. Main-thread state. No touch objects or coordinates.
#pragma once
#if !CHECK27_DRAG_TIMING
#error Only include this header in the opt-in drag build.
#endif
#include "Check27GestureStats.h"
#include <stdlib.h>

typedef struct {
    bool begun, ended, sparse, queuedSparse;
    unsigned moves, valid, replaced, expired, discarded;
    double lastEntry, queuedEntry;
    unsigned queuedAgeUS;
} G184Stroke;

static inline bool G184Begin(G184Stroke *d, Check27GestureStats *s, double entry,
                              double uptime, double stamp) {
    if (d->begun || d->ended || !G81Observe(s, entry, uptime, stamp)) return false;
    d->begun = true;
    return true;
}

// One overwriteable slot. Never dispatch a backlog after the finger lifts.
// A candidate that waited at least 50 ms in this slot counts as expired
// instead of replaced/discarded. This is a local policy, not a device verdict.
static inline void G184Drop(G184Stroke *d, double now, bool replaced) {
    if (!d->queuedEntry) return;
    if (isfinite(now) && now >= d->queuedEntry + .050) {
        G81Count(&d->expired);
        d->sparse = true;
    } else {
        G81Count(replaced ? &d->replaced : &d->discarded);
    }
    // A discarded candidate never divided the interval between selected moves.
    d->sparse |= d->queuedSparse;
    d->queuedSparse = false;
    d->queuedEntry = 0;
    d->queuedAgeUS = 0;
}

static inline void G184End(G184Stroke *d, double now) {
    d->ended = true;
    G184Drop(d, now, false);
    d->lastEntry = 0;
}

static inline void G184Move(G184Stroke *d, Check27GestureStats *s, double entry,
                            double uptime, double stamp) {
    if (!d->begun || d->ended || s->stopped) return;
    G81Count(&d->moves);
    if (!G81Observe(s, entry, uptime, stamp)) {
        d->sparse = true;
        return;
    }
    G81Count(&d->valid);
    // Diagnostic subset for a roughly 120 Hz input stream. A pause, an
    // invalid event or a stale pending move breaks this subset only.
    if (d->lastEntry && G81US(entry - d->lastEntry) > 12500) d->sparse = true;
    d->lastEntry = entry;
    G184Drop(d, entry, true);
    // Split at this input's arrival. A rejection while it waits belongs
    // to the following interval if this candidate is eventually selected.
    d->queuedSparse = d->sparse;
    d->sparse = false;
    d->queuedEntry = entry;
    d->queuedAgeUS = G81US(uptime - stamp);
}

static inline unsigned G184Next(G184Stroke *d, Check27GestureStats *s, double now) {
    if (!d->begun || d->ended || !d->queuedEntry || s->pending || s->accepted >= G81Limit ||
        !G81Current(s, now, true)) return 0;
    if (now >= d->queuedEntry + .050) {
        G184Drop(d, now, false);
        return 0;
    }
    // Keep the window entry of this exact candidate, not the time the
    // previous request settled, and check encoding against its selection.
    if (!G81Clock(d->queuedEntry) || d->queuedEntry < s->windowCA || d->queuedEntry > now) {
        G81Count(&s->clockFault);
        G81Close(s);
        return 0;
    }
    unsigned token = ++s->accepted;
    s->pending = token;
    s->windowCA = d->queuedEntry;
    s->selectedCA = now;
    G81Sample *p = &s->samples[token-1];
    p->ageUS = d->queuedAgeUS;
    p->selectedUS = G81US(now - d->queuedEntry);
    p->sparse = d->queuedSparse || p->selectedUS > 12500;
    d->queuedSparse = false;
    d->queuedEntry = 0;
    d->queuedAgeUS = 0;
    return token;
}

typedef enum { G184Age, G184Selected, G184Encoded, G184Handler, G184Gap, G184DenseGap } G184Metric;
typedef struct {
    unsigned n, p50, p95, max, over20, over50;
} G184Summary;

static inline bool G184Valid(const G81Sample *p) {
    return p->signals == G81All && !p->invalid;
}

static inline int G184Compare(const void *a, const void *b) {
    unsigned x = *(const unsigned *)a, y = *(const unsigned *)b;
    return (x > y) - (x < y);
}

// Only called when reporting, never on the input path. Nearest ranks, us.
static inline G184Summary G184Summarize(const Check27GestureStats *s, G184Metric metric) {
    unsigned v[G81Limit], n = 0;
    G184Summary r = {0};
    for (unsigned i = 0; i < s->accepted; ++i) {
        const G81Sample *p = &s->samples[i];
        if (!G184Valid(p)) continue;
        if (metric == G184Age) v[n++] = p->ageUS;
        else if (metric == G184Selected) v[n++] = p->selectedUS;
        else if (metric == G184Encoded) v[n++] = p->encodedUS;
        else if (metric == G184Handler) v[n++] = p->handlerUS;
        else if (i && G184Valid(p-1) && (metric == G184Gap || (metric == G184DenseGap && !p->sparse))) {
            v[n++] = p->gapUS;
            r.over20 += p->gapUS > 20000;
            r.over50 += p->gapUS > 50000;
        }
    }
    if (!n) return r;
    qsort(v, n, sizeof(*v), G184Compare);
    r.n = n;
    r.p50 = v[(n-1)/2];
    r.p95 = v[(95*n-1)/100];
    r.max = v[n-1];
    return r;
}

#ifdef __OBJC__
static inline NSString *G184Range(G184Summary r) {
    if (!r.n) return @"缺测";
    return [NSString stringWithFormat:@"%u 次 · %.3f / %.3f / %.3f ms",
            r.n, r.p50/1000., r.p95/1000., r.max/1000.];
}

static inline NSString *G184Long(G184Summary r) {
    if (!r.n) return @"缺测";
    return [NSString stringWithFormat:@"%u / %u", r.over20, r.over50];
}

static inline NSString *G184Report(const G184Stroke *d, const Check27GestureStats *s) {
    G184Summary all = G184Summarize(s, G184Gap), dense = G184Summarize(s, G184DenseGap);
    return [NSString stringWithFormat:
        @"有效移动 %u · 应用合并丢弃 %u · 排队超期 %u · 结束丢弃 %u\n"
         "派发 %u · 有效配对 %u\n"
         "仅有效配对 · 次数及 P50 / P95 / 最大\n"
         "触点时间戳 → 窗口  %@\n窗口 → 选中  %@\n选中 → 编码结束  %@\n窗口 → 呈现回调  %@\n"
         "相邻 Metal 呈现间隔  %@\n其中 >20 / >50 ms  %@\n"
         "输入连续子集  %@\n其中 >20 / >50 ms  %@\n"
         "未确认 · 提交 %u · GPU %u · 呈现回调 %u\n"
         "提交失败 %u · GPU 失败 %u · 呈现时间为零 %u\n"
         "时间窗不符 %u · 时钟异常 %u · 乱序 %u · 重复 %u · 旧输入 %u\n"
         "收件超期 %u · 失焦 %u · 在途中止 %u",
        d->valid, d->replaced, d->expired, d->discarded, s->accepted, s->paired,
        G184Range(G184Summarize(s, G184Age)), G184Range(G184Summarize(s, G184Selected)),
        G184Range(G184Summarize(s, G184Encoded)),
        G184Range(G184Summarize(s, G184Handler)), G184Range(all), G184Long(all),
        G184Range(dense), G184Long(dense), s->missingSubmit, s->missingGPU, s->missingShown,
        s->submitFailed, s->gpuFailed, s->noTime, s->outside, s->clockFault, s->reordered,
        s->duplicate, s->stale, s->expired, s->lostFocus, s->interrupted];
}
#endif
