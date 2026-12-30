# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check normal app preview statistics using an in-memory clock and task samples only."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

MODEL = r"""
#import "Preview.h"
#include <mach/mach.h>
#include <time.h>
#include <assert.h>

static uint64_t cpu, footprint;
static unsigned calls, bad;
static uint64_t workerTime(clockid_t clock) {
    assert(clock == CLOCK_THREAD_CPUTIME_ID);
    return cpu;
}
static kern_return_t selfInfo(task_name_t task, task_flavor_t flavor, task_info_t data,
                              mach_msg_type_number_t *count) {
    assert(task == mach_task_self() && flavor == TASK_VM_INFO && *count == TASK_VM_INFO_REV1_COUNT);
    ++calls;
    if (bad == 1) return KERN_FAILURE;
    if (bad == 2) *count = TASK_VM_INFO_REV0_COUNT;
    ((task_vm_info_t)data)->phys_footprint = footprint;
    return KERN_SUCCESS;
}
#define clock_gettime_nsec_np workerTime
#define task_info selfInfo
#import "PreviewMetrics.h"
#undef task_info
#undef clock_gettime_nsec_np

static void arrivals(void) {
    // Identical 66 ms handoff gaps. Only the callback history distinguishes them.
    for (unsigned empty=0; empty<2; ++empty) {
        PreviewMetrics pair = {.start=1000000000};
        previewArrival(&pair.ticks, 0, 1., 1.010, 1.002, YES, YES);
        previewAccepted(&pair, 1, 1002000000, (PreviewSample){0});
        if (empty) {
            previewArrival(&pair.ticks, 1, 1.033, 1.043, 1.035, YES, NO);
            previewArrival(&pair.ticks, 1, 1.066, 1.076, 1.068, YES, YES);
        } else previewArrival(&pair.ticks, 1, 1.033, 1.043, 1.068, YES, YES);
        previewAccepted(&pair, 2, 1068000000, (PreviewSample){0});
        assert(pair.longest==66000000 && pair.longGaps==1 && pair.ticks.empty==empty);
        assert(pair.ticks.late==1-empty && pair.ticks.peakUs==(empty ? 0u : 25000u));
    }
    PreviewMetrics m = {0};
    PreviewTicks *t = &m.ticks;
    previewArrival(t, 0, .1, .2, .3, YES, NO); // file preparation
    previewArrival(t, 0, 1., 1.03, 1.04, YES, YES); // seed, even if late
    assert(!t->valid && !t->late && !t->empty);
    previewArrival(t, 1, 1.04, 1.048, 1.048, NO, YES);
    previewArrival(t, 1, 1.06, 1.077, 1.080, YES, NO);
    previewArrival(t, 1, 1.10, 1.133, 1.137, YES, YES);
    assert(t->valid==3 && t->late==2 && t->peakUs==4000 && t->longest==2 && t->early==1 && t->empty==1);
    double invalid[][3] = {{1.10,1.133,1.137}, {1.08,1.15,1.16}, {1.11,1.13,1.16}, {1.11,1.15,1.12},
        {NAN,1.16,1.16}, {1.14,INFINITY,1.16}, {1.14,1.16,NAN}, {1.14,1.14,1.16},
        {1.17,1.18,1.16}, {1.14,1.16,1e200}, {1.14,1e200,1.16}, {6.,6.01,6.02}};
    for (unsigned i=0; i<sizeof(invalid)/sizeof(*invalid); ++i) {
        previewArrival(t, 2, invalid[i][0], invalid[i][1], invalid[i][2], YES, NO);
        assert(!t->streak && t->skipped==i+1 && t->valid==3 && t->empty==1);
    }
    previewArrival(t, 2, 1.14, 1.16, 1.1600004, YES, YES); // rounds to zero
    previewArrival(t, 59, 1.18, 1.20, 1.200001, YES, YES);
    previewArrival(t, 60, 1.21, 1.22, 1.24, YES, NO); // final hold
    assert(t->valid==5 && t->late==3 && t->streak==1 && t->peakUs==4000);
    previewArrival(t, 0, 8., 8.01, 8.02, YES, YES);
    previewArrival(t, 1, 8.03, 8.04, 8.05, YES, YES);
    assert(t->valid==6 && t->late==4 && t->streak==1 && t->longest==2 && t->peakUs==10000);
    t->valid = UINT_MAX;
    previewArrival(t, 2, 8.06, 8.07, 8.08, YES, NO);
    assert(t->valid==UINT_MAX && t->overflow);
    assert([previewReport(m, 2, @"停止") containsString:@"计数超限"]);
    *t = (PreviewTicks){.skipped=UINT_MAX};
    previewArrival(t, 1, 0, 0, 0, NO, NO);
    assert(t->overflow && t->skipped==UINT_MAX);
}

int main(void) {
    @autoreleasepool {
        arrivals();
        PreviewMetrics m = {.start=1000000000};
        NSString *empty = previewReport(m, 0, @"播放超时。");
        assert([empty containsString:@"播放超时。"] && [empty containsString:@"0 / 60 帧"]);
        assert(![empty containsString:@"平均"] && ![empty containsString:@"CPU"]);
        assert([empty containsString:CHECK27_PREVIEW_FULL_RES ? @"1280 × 720" : @"640 × 360"]);
        for (unsigned n=0; n<60; ++n) {
            cpu = 1000 + (n+1) * 1500000;
            footprint = (n == 14 ? 88 : 20) * 1048576;
            PreviewSample sample = previewSample(1000, n % 30);
            assert((sample.footprint > 0) == (n % 30 == 0 || (n+1) % 5 == 0));
            previewAccepted(&m, n+1, m.start + 18000000 + (uint64_t)n * 1000000000 / 30, sample);
            if (!n) {
                NSString *first = previewReport(m, 1, @"已停止。");
                assert([first containsString:@"首张 18.0 ms"] && [first containsString:@"样本不足"]);
                assert(![first containsString:@"平均"] && ![first containsString:@"最长间隔"]);
            }
        }
        assert(m.readings == 14 && calls == 14 && !m.invalidTime);
        assert(m.longest == 33333334 && !m.longGaps);
        NSString *ok = previewReport(m, 60, @"逐帧校验完成。");
        assert([ok containsString:@"平均 30.0 帧/秒"] && [ok containsString:@"最长间隔 33.3 ms"]);
        assert([ok containsString:@"≥ 50 ms 共 0 次"] && [ok containsString:@"CPU 累计 90.0 ms"]);
        assert([ok containsString:@"采样最高 88.0 MiB（14 次）"]);
        assert([ok containsString:@"不代表屏幕实际刷新率"]);
        m = (PreviewMetrics){.start=1000};
        cpu = 0;
        for (bad=1; bad<=2; ++bad) {
            PreviewSample sample = previewSample(1000, 0);
            assert(!sample.cpuNs && !sample.footprint);
        }
        cpu = 100000;
        assert(!previewSample(0, 3).cpuNs && !previewSample(cpu + 1, 3).cpuNs);
        uint64_t now = 1001000;
        PreviewSample missing = {0};
        previewAccepted(&m, 1, now, missing);
        previewAccepted(&m, 2, now += 49999999, missing);
        assert(m.longest == 49999999 && !m.longGaps);
        previewAccepted(&m, 3, now += 50000000, missing);
        assert(m.longest == 50000000 && m.longGaps == 1);
        previewAccepted(&m, 4, now += 162000000, missing);
        NSString *partial = previewReport(m, 4, @"温控中止。");
        assert(m.longest == 162000000 && m.longGaps == 2);
        assert([partial containsString:@"温控中止。"] && [partial containsString:@"4 / 60 帧"]);
        assert([partial containsString:@"最长间隔 162.0 ms"] && [partial containsString:@"≥ 50 ms 共 2 次"]);
        assert([partial containsString:@"CPU 计时不可用"] && [partial containsString:@"内存采样不可用"]);
        previewAccepted(&m, 5, now, missing);
        previewAccepted(&m, 6, now - 1, missing);
        NSString *clock = previewReport(m, 6, @"已停止。");
        assert([clock containsString:@"交接计时不可用"] && ![clock containsString:@"平均"]);
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires a macOS SDK")
class PreviewMetrics(unittest.TestCase):
    def test_synthetic_clock_and_samples(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            for full in (0, 1):
                with self.subTest(full=full):
                    binary = Path(tmp) / "metrics"
                    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-",
                                    "-Os", "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-I", APP,
                                    "-DCHECK27_PREVIEW=1", f"-DCHECK27_PREVIEW_FULL_RES={full}",
                                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-framework", "Foundation", "-o", binary],
                                   input=MODEL, text=True, env=env, timeout=60, check=True)
                    subprocess.run([binary], env=env, timeout=5, check=True)


if __name__ == "__main__":
    unittest.main()
