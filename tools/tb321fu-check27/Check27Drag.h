// SPDX-License-Identifier: BSD-2-Clause-Patent
// Main-thread CADisplayLink observations only. No per-callback storage or rate request.
#pragma once
#import "Checks.h"
#include <math.h>

typedef struct {
    NSInteger maximum;
    double start, lastEntry, minSlot, maxSlot, worstLate;
    unsigned targets, late, over10, over50, ignored, invalidTarget;
    double longestEntryMs;
    unsigned entryPairs, entryOver10, entryOver20, entryOver50;
    BOOL entryReady;
} Check27Drag;

static inline void checkDragRecord(Check27Drag *d, Frames *f, double stamp, double target, double entry) {
    // Entry gaps require consecutive valid callbacks. Keep the original
    // timestamp and target accounting independent of this extra measurement.
    BOOL adjacent = d->entryReady;
    d->entryReady = NO;
    // The first display link can reference a frame from before the drag.
    if (!isfinite(d->start) || d->start < 0 || !isfinite(entry) || entry < d->start ||
        entry - d->start >= 8. || entry < d->lastEntry || !isfinite(stamp) ||
        stamp < d->start || stamp <= f->last || stamp > entry || entry - stamp > 8. ||
        (f->last && stamp - f->last > 8.)) {
        ++d->ignored;
        return;
    }
    if (f->last) {
        // Round to nanoseconds before comparing exact 10, 20 and 50 ms boundaries.
        double ns = round((stamp - f->last) * 1e9);
        double ms = ns / 1e6;
        ++f->intervals;
        f->totalMs += ms;
        if (ms > f->maxMs) f->maxMs = ms;
        if (ns > 10000000.) ++d->over10;
        if (ns > 20000000.) ++f->over20;
        if (ns > 50000000.) ++d->over50;
    }
    f->last = stamp;
    double previousEntry = d->lastEntry;
    d->lastEntry = entry;
    double slot = target - stamp;
    if (!isfinite(slot) || slot <= 0 || slot > 8.) {
        ++d->invalidTarget;
        return; // Still a usable timestamp for the adjacent-interval count.
    }
    if (!previousEntry) d->entryReady = YES;
    else {
        double ns = round((entry - previousEntry) * 1e9);
        d->entryReady = ns > 0;
        if (adjacent && d->entryReady) {
            ++d->entryPairs;
            if (ns / 1e6 > d->longestEntryMs) d->longestEntryMs = ns / 1e6;
            if (ns > 10000000.) ++d->entryOver10;
            if (ns > 20000000.) ++d->entryOver20;
            if (ns > 50000000.) ++d->entryOver50;
        }
    }
    if (!d->targets || slot < d->minSlot) d->minSlot = slot;
    if (slot > d->maxSlot) d->maxSlot = slot;
    ++d->targets;
    if (entry > target) {
        ++d->late;
        if (entry - target > d->worstLate) d->worstLate = entry - target;
    }
}

static inline NSString *checkDragReport(NSString *reason, Check27Drag d, Frames f) {
    NSMutableString *text = [NSMutableString stringWithFormat:@"%@ · 仅计回调", reason];
    if (d.maximum > 0) [text appendFormat:@" · 本屏上限 %ld Hz", (long)d.maximum];
    else [text appendString:@" · 本屏上限未知"];
    if (d.targets) {
        [text appendFormat:@"\n目标间隔 %.1f", d.minSlot * 1000.];
        if (round(d.minSlot * 10000.) != round(d.maxSlot * 10000.))
            [text appendFormat:@"–%.1f", d.maxSlot * 1000.];
        [text appendFormat:@" ms · 迟到 %u/%u", d.late, d.targets];
        if (d.late) [text appendFormat:@" · 最迟 %.2f ms", d.worstLate * 1000.];
    } else [text appendString:@"\n目标间隔与迟到次数缺测"];
    if (!f.intervals) [text appendString:@" · 间隔样本不足"];
    else [text appendFormat:@"\n相邻时间戳 %u 段 · 平均 %.1f ms · 最长 %.1f ms"
                            @" · 超过 10/20/50 ms 各 %u/%u/%u 次",
          f.intervals, f.totalMs / f.intervals, f.maxMs, d.over10, f.over20, d.over50];
    if (d.ignored || d.invalidTarget)
        [text appendFormat:@" · 跳过 %u 次，目标无效 %u 次", d.ignored, d.invalidTarget];
    if (d.entryPairs)
        [text appendFormat:@"\n主线程入口 %u 段 · 最长 %.2f ms · 超 10/20/50 ms 各 %u/%u/%u 次",
         d.entryPairs, d.longestEntryMs, d.entryOver10, d.entryOver20, d.entryOver50];
    else [text appendString:@"\n主线程入口间隔缺测"];
    return text;
}
