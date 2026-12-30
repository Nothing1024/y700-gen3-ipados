// SPDX-License-Identifier: BSD-2-Clause-Patent
// Self only. No sampling inside a decoder callback or across a queue hop.
#ifndef CHECK27_DELIVERY_COST186_H
#define CHECK27_DELIVERY_COST186_H
#if !defined(CHECK27_PROCESS_CPU186) || CHECK27_PROCESS_CPU186 != 1 || \
    defined(CHECK27_VIDEO_HUB) || defined(CHECK27_DELIVERY_ACCESS168) || \
    defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_DELIVERY_MAIN720147)
#error "CPU186 is for the opt-in standalone silent HD comparison only"
#endif

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/resource.h>
#include <time.h>

__attribute__((used)) static const char CPU186Stamp[] = "Check27Delivery/self-user-system/worker-total/186";

typedef struct {
    uint64_t lo, hi, threadNS, userUS, systemUS;
    bool ok, selfOK, threadOK;
} CPU186Point;

typedef struct {
    uint64_t wallNS, samplingNS, userUS, systemUS, threadNS;
    bool ok, selfOK, threadOK;
} CPU186Window;

static inline bool CPU186Scaled(int64_t seconds, int64_t part, uint64_t scale, uint64_t *out) {
    if (seconds < 0 || part < 0 || (uint64_t)part >= scale ||
        (uint64_t)seconds > (UINT64_MAX - (uint64_t)part) / scale) return false;
    *out = (uint64_t)seconds * scale + (uint64_t)part;
    return true;
}

static inline CPU186Point CPU186PointOf(int wallStatus, int selfStatus, int threadStatus,
                                       struct timespec lo, struct timespec hi,
                                       struct timespec thread, const struct rusage *r) {
    CPU186Point p = {0};
    p.ok = wallStatus == 0 &&
        CPU186Scaled(lo.tv_sec, lo.tv_nsec, 1000000000, &p.lo) &&
        CPU186Scaled(hi.tv_sec, hi.tv_nsec, 1000000000, &p.hi) && p.lo && p.hi >= p.lo;
    p.threadOK = p.ok && threadStatus == 0 &&
        CPU186Scaled(thread.tv_sec, thread.tv_nsec, 1000000000, &p.threadNS);
    p.selfOK = p.ok && selfStatus == 0 && r &&
        CPU186Scaled(r->ru_utime.tv_sec, r->ru_utime.tv_usec, 1000000, &p.userUS) &&
        CPU186Scaled(r->ru_stime.tv_sec, r->ru_stime.tv_usec, 1000000, &p.systemUS);
    return p;
}

static inline CPU186Point CPU186Now(void) {
    int saved = errno;
    struct timespec lo = {0}, hi = {0}, thread = {0};
    struct rusage r = {0};
    int begin = clock_gettime(CLOCK_MONOTONIC_RAW, &lo);
    int process = getrusage(RUSAGE_SELF, &r);
    int worker = clock_gettime(CLOCK_THREAD_CPUTIME_ID, &thread);
    int end = clock_gettime(CLOCK_MONOTONIC_RAW, &hi);
    errno = saved;
    return CPU186PointOf(begin || end, process, worker, lo, hi, thread, &r);
}

// Both points must surround the same synchronous call on the same worker.
// Report the inner wall gap and the extra boundary time separately. Process
// user + system can exceed wall. Never subtract thread from process time.
static inline CPU186Window CPU186Diff(CPU186Point a, CPU186Point b) {
    if (!a.ok || !b.ok || b.lo <= a.hi) return (CPU186Window){0};
    CPU186Window w = {.wallNS = b.lo - a.hi, .ok = true};
    w.samplingNS = (b.hi - a.lo) - w.wallNS;
    if (a.selfOK && b.selfOK && (b.userUS | b.systemUS) &&
        b.userUS >= a.userUS && b.systemUS >= a.systemUS) {
        w.userUS = b.userUS - a.userUS;
        w.systemUS = b.systemUS - a.systemUS;
        w.selfOK = true;
    }
    if (a.threadOK && b.threadOK && b.threadNS && b.threadNS >= a.threadNS) {
        w.threadNS = b.threadNS - a.threadNS;
        w.threadOK = true;
    }
    return w;
}

typedef enum {
    CPU186NoSample, CPU186Prepared, CPU186Submitted,
    CPU186Empty, CPU186Unverified, CPU186Verified
} CPU186Result;

typedef struct {
    CPU186Window windows[3];
    CPU186Result results[3];
    unsigned count;
    bool disordered;
} CPU186Run;

// A single main-thread owner appends accepted facts in original order.
static inline void CPU186Put(CPU186Run *run, unsigned stage, CPU186Window cost, CPU186Result result) {
    if (run->disordered || stage >= 3 || stage != run->count ||
        (stage == 0 && result != CPU186NoSample && result != CPU186Prepared) ||
        (stage == 1 && (run->results[0] != CPU186Prepared || result != CPU186Submitted)) ||
        (stage == 2 && (run->results[1] != CPU186Submitted ||
                        (result != CPU186Empty && result != CPU186Unverified && result != CPU186Verified)))) {
        *run = (CPU186Run){.disordered = true};
        return;
    }
    run->windows[stage] = cost;
    run->results[stage] = result;
    run->count++;
}

static inline CPU186Run CPU186Close(CPU186Run run, bool keepRead) {
    if (run.disordered || run.count > 3) return (CPU186Run){.disordered = true};
    if (!keepRead && run.count == 3) {
        run.windows[2] = (CPU186Window){0};
        run.results[2] = CPU186NoSample;
        run.count = 2;
    }
    return run;
}

#ifdef __OBJC__
#import <Foundation/Foundation.h>

static NSString *CPU186Micros(uint64_t ns) {
    if (!ns) return @"0";
    if (ns < 1000) return @"<1";
    return [NSString stringWithFormat:@"%llu", (unsigned long long)(ns / 1000)];
}

// selfOK covers both returned slots. Some kernels charge both modes to ru_utime.
static NSString *CPU186Total(CPU186Window w) {
    if (!w.ok || !w.selfOK || w.userUS > UINT64_MAX - w.systemUS) return @"—";
    return [NSString stringWithFormat:@"%llu", (unsigned long long)(w.userUS + w.systemUS)];
}

// Format after the observation on the existing serial cleanup queue.
static NSString *CPU186Text(CPU186Run run, BOOL decoded) {
    if (run.disordered || !run.count || run.count > 3) return @"CPU 诊断 · 本路缺测";
    NSMutableString *text = [NSMutableString stringWithFormat:
        @"CPU 诊断 · 本路 %@ · 微秒\n本进程 CPU 合计 / 当前工作线程合计 / 经过 / 两端采样跨度之和",
        decoded ? @"B" : @"A"];
    for (unsigned i = 0; i < run.count; ++i) {
        NSString *label = nil;
        switch (run.results[i]) {
            case CPU186NoSample: label = @"准备未通过"; break;
            case CPU186Prepared: label = @"准备 1 份"; break;
            case CPU186Submitted: label = @"入层返回 1 次"; break;
            case CPU186Empty: label = @"回读 1 次 · 空"; break;
            case CPU186Unverified: label = @"回读 1 张 · 未核准"; break;
            case CPU186Verified: label = @"回读 1 张 · 已核准"; break;
        }
        CPU186Window w = run.windows[i];
        if (label && w.ok) {
            NSString *pair = w.selfOK ? [NSString stringWithFormat:@"%llu / %llu",
                (unsigned long long)w.userUS, (unsigned long long)w.systemUS] : @"— / —";
            [text appendFormat:@"\n%@　%@ / %@ / %@ / %@\nAPI 返回槽（用户 / 内核）　%@",
                label, CPU186Total(w), w.threadOK ? CPU186Micros(w.threadNS) : @"—",
                CPU186Micros(w.wallNS), CPU186Micros(w.samplingNS), pair];
        } else [text appendFormat:@"\n%@　缺测", label ?: @"未知阶段"];
    }
    [text appendString:@"\n未确认分开计账。系统时间可能并入用户槽，内核槽为 0 仍可能有系统活动。"
        @"\n仅列已采信的分段结果。横线为缺测，0 表示该读数未见增量。进程含其他线程，勿与工作线程相加。"
        @"准备含首包，B 路在首包合格后尝试解码。样本、回调、像素量见上方。未计整机或其他进程。下次开始即清除。"];
    return text;
}
#endif
#endif
