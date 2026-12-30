// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the optional preview uses these process-local counters.
#import "Preview.h"
#include <limits.h>
#include <math.h>
#include <mach/mach.h>
#include <time.h>

#ifndef CHECK27_PREVIEW_LOOP
#define CHECK27_PREVIEW_LOOP 0
#endif
#if CHECK27_PREVIEW_LOOP && !CHECK27_PREVIEW_REORDER
#error "Loop comparison requires the pinned local B-picture pair"
#endif
enum { PreviewRounds = CHECK27_PREVIEW_LOOP ? 5 : 1 };

typedef struct {
    uint64_t cpuNs, footprint;
} PreviewSample;

// Sample on the same worker thread as RunPreview. A failed reading is not a zero-cost frame.
static inline PreviewSample previewSample(uint64_t cpuStart, unsigned frame) {
    uint64_t cpu = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
    PreviewSample sample = {cpuStart && cpu > cpuStart ? cpu - cpuStart : 0, 0};
    if (frame == 0 || (frame + 1) % 5 == 0) {
        task_vm_info_data_t vm = {0};
        mach_msg_type_number_t count = TASK_VM_INFO_REV1_COUNT;
        if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) == KERN_SUCCESS &&
            count >= TASK_VM_INFO_REV1_COUNT) sample.footprint = vm.phys_footprint;
    }
    return sample;
}

typedef struct {
    double stamp, target, entry;
    unsigned valid, skipped, early, empty, late, peakUs, streak, longest;
    BOOL overflow;
} PreviewTicks;

// Main queue only. Use this callback's target, even when the cadence changes.
// Each round's first handoff seeds the clocks. Exclude startup and the final hold.
static inline void previewArrival(PreviewTicks *t, unsigned accepted, double stamp, double target,
                                  double entry, BOOL due, BOOL pending) {
    if (t->overflow || accepted >= PreviewFrames * PreviewClips) return;
    if (!accepted) {
        t->streak = 0;
        t->stamp = t->target = t->entry = 0;
        if (!due || !pending) return;
    }
    if (!isfinite(stamp) || !isfinite(target) || !isfinite(entry) ||
        stamp <= t->stamp || target <= t->target || entry <= t->entry ||
        target <= stamp || entry < stamp || target-stamp >= PreviewSeconds || entry-stamp >= PreviewSeconds ||
        (t->entry && entry-t->entry >= PreviewSeconds)) {
        t->streak = 0;
        if (accepted && t->skipped == UINT_MAX) t->overflow = YES;
        else if (accepted) ++t->skipped;
        return;
    }
    t->stamp = stamp;
    t->target = target;
    t->entry = entry;
    if (!accepted) return;
    // All other counts are subsets of valid, including the current streak.
    if (t->valid == UINT_MAX) { t->overflow = YES; return; }
    ++t->valid;
    if (!due) ++t->early;
    else if (!pending) ++t->empty;
    unsigned us = entry > target ? (unsigned)((entry-target)*1e6 + .5) : 0;
    if (us) {
        ++t->late;
        if (us > t->peakUs) t->peakUs = us;
        if (++t->streak > t->longest) t->longest = t->streak;
    } else t->streak = 0;
}

typedef struct {
    uint64_t start, first, last, longest, cpuNs, maxBytes;
    unsigned longGaps, readings;
    BOOL invalidTime;
    PreviewTicks ticks;
} PreviewMetrics;

// Main queue only. Count actual image assignments, never target timestamps or queued images.
static inline void previewAccepted(PreviewMetrics *m, unsigned count, uint64_t now, PreviewSample sample) {
    if (!now || (count > 1 && now <= m->last)) m->invalidTime = YES;
    if (count == 1) m->first = now;
    else if (!m->invalidTime) {
        uint64_t gap = now - m->last;
        if (gap > m->longest) m->longest = gap;
        if (gap >= 50000000) ++m->longGaps;
    }
    m->last = now;
    m->cpuNs = sample.cpuNs;
    if (sample.footprint) {
        ++m->readings;
        if (sample.footprint > m->maxBytes) m->maxBytes = sample.footprint;
    }
}

static inline NSString *previewReport(PreviewMetrics m, unsigned count, NSString *reason) {
    NSMutableString *text = [NSMutableString stringWithFormat:@"%@ 已校验并交给界面 %u / %u 帧（%d × %d）。",
                             reason, count, PreviewFrames * PreviewClips * PreviewRounds, PreviewWidth, PreviewHeight];
    if (!count) return text;
    if (m.start && m.first >= m.start)
        [text appendFormat:@"\n首张 %.1f ms", (m.first - m.start) / 1e6];
    if (count < 2) [text appendString:@"\n交接间隔样本不足。"];
    else if (m.invalidTime || m.last <= m.first) [text appendString:@"\n交接计时不可用。"];
    else [text appendFormat:@"\n目标 30 帧/秒 · 平均 %.1f 帧/秒\n最长间隔 %.1f ms · ≥ 50 ms 共 %u 次",
          (count - 1) * 1e9 / (m.last - m.first), m.longest / 1e6, m.longGaps];
    if (m.cpuNs) [text appendFormat:@"\n解码线程 CPU 累计 %.1f ms", m.cpuNs / 1e6];
    else [text appendString:@"\n解码线程 CPU 计时不可用"];
    if (m.readings) [text appendFormat:@"\n应用内存采样最高 %.1f MiB（%u 次）",
                     m.maxBytes / 1048576., m.readings];
    else [text appendString:@"\n应用内存采样不可用"];
    PreviewTicks t = m.ticks;
    if (t.overflow) [text appendString:@"\n显示回调计数超限，统计不可用。"];
    else if (!t.valid) [text appendFormat:@"\n首图后显示回调样本不足 · 跳过 %u 次", t.skipped];
    else {
        [text appendFormat:@"\n首图后累计 · 有效显示回调 %u 次 · 跳过 %u 次"
                            "\n到达时已过显示目标 %u 次", t.valid, t.skipped, t.late];
        if (t.late) [text appendFormat:@" · 最多晚 %u µs · 最长连续 %u 次", t.peakUs, t.longest];
        [text appendFormat:@"\n未到交接时点 %u 次 · 到点无待交图 %u 次（按回调计）", t.early, t.empty];
    }
    [text appendString:@"\n界面交接速度不代表屏幕实际刷新率。回调次数无法推算丢帧。"];
    return text;
}

#if CHECK27_PREVIEW_LOOP
typedef struct {
    double deadline;
    unsigned completed, delivered;
    uint64_t previousStart, startBytes, endBytes[PreviewRounds];
    uint64_t longestJoin, priorCPU;
    BOOL missingCPU;
} PreviewSeries;

// Jobs may use different worker threads. Add their elapsed CPU times, never raw counters.
static inline void seriesAccepted(PreviewSeries *s, PreviewMetrics *m, unsigned count,
                                  uint64_t now, PreviewSample sample) {
    if (count == 1 && s->delivered) {
        if (now > m->last && now - m->last > s->longestJoin) s->longestJoin = now - m->last;
        if (!m->cpuNs) s->missingCPU = YES;
        s->priorCPU = m->cpuNs;
    }
    sample.cpuNs = s->missingCPU || !sample.cpuNs ? 0 : s->priorCPU + sample.cpuNs;
    previewAccepted(m, ++s->delivered, now, sample);
}

static inline NSString *seriesReport(PreviewSeries s, PreviewMetrics m, NSString *reason) {
    NSMutableString *text = [previewReport(m, s.delivered, reason) mutableCopy];
    [text appendFormat:@"\n完整通过 %u / %u 轮", s.completed, PreviewRounds];
    if (s.longestJoin && !m.invalidTime)
        [text appendFormat:@" · 轮间最长 %.1f ms", s.longestJoin / 1e6];
    if (s.startBytes) [text appendFormat:@"\n启动前应用内存 %.1f MiB", s.startBytes / 1048576.];
    else [text appendString:@"\n启动前应用内存缺测"];
    if (s.previousStart) [text appendFormat:@"\n上次启动前 %.1f MiB", s.previousStart / 1048576.];
    if (s.completed) {
        [text appendString:@"\n各轮解码结束时（保留末图，MiB）"];
        for (unsigned i = 0; i < s.completed; ++i) {
            if (s.endBytes[i]) [text appendFormat:@" %.1f", s.endBytes[i] / 1048576.];
            else [text appendString:@" 缺测"];
        }
    }
    return text;
}
#endif
