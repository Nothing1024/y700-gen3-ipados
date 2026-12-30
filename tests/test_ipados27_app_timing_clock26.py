# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the CoreText accounting code with synthetic clocks, without starting CoreText."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'tb321fu-app27'
SOURCE = r"""
#include <assert.h>
#include <stdint.h>
#include <time.h>
static uint64_t now;
static struct timespec cpu;
static int unavailable;
static int thread_time(clockid_t clock, struct timespec *out) {
    assert(clock == CLOCK_THREAD_CPUTIME_ID);
    *out = cpu;
    return unavailable;
}
static uint64_t wall_time(clockid_t clock) {
    assert(clock == CLOCK_MONOTONIC);
    return now;
}
#define clock_gettime thread_time
#define clock_gettime_nsec_np wall_time
#include "AppTextTiming26.h"

int main(void) {
    const unsigned paths[] = {17, 19, 23, 31};
    for (size_t p = 0; p < sizeof paths / sizeof paths[0]; ++p) {
        const unsigned mask = paths[p];
        struct TextTiming worker = {0};
        unsigned entered = 0;
        now = 0;
        cpu = (struct timespec){0,0};
        for (unsigned bit = 1; bit <= 16; bit *= 2) {
            if (!(mask & bit)) continue;
            assert(text_timing_mark(&worker, bit, 10000));
            // A timeout in the gap before publishing this bit must not expose
            // the interval just written by the worker.
            struct TextTiming before = {0};
            text_timing_snapshot(&before, &worker, entered);
            for (unsigned j = 0; j < 5; ++j)
                assert(before.step[j].complete == !!((entered & (1u << j)) && (entered >> (j+1))));
            entered |= bit;
            now += 1999;
            cpu.tv_nsec += 1001;
        }
        assert(text_timing_mark(&worker, 0, 10000));
        struct TextTiming timed_out = {0};
        text_timing_snapshot(&timed_out, &worker, entered);
        for (unsigned i = 0; i < 5; ++i) {
            assert(worker.step[i].complete == !!(mask & (1u<<i)));
            assert(timed_out.step[i].complete == !!((mask & (1u<<i)) && i<4));
            if (worker.step[i].complete) {
                assert(worker.step[i].wall_us == 1 && worker.step[i].cpu_us == 1);
            }
        }
        char big[256] = "{", small[8] = "{";
        assert(!append_text_timing(small, sizeof small, &worker));
        assert(append_text_timing(big, sizeof big, &worker));
        puts(big+1);
    }
    struct TextTiming t = {0};
    now = 10000;
    assert(text_timing_mark(&t, 1, 10000));
    now += 1000;
    assert(!text_timing_mark(&t, 2, 10999));
    assert(!t.step[0].complete && t.active == 1);
    unavailable = -1;
    assert(text_timing_mark(&t, 2, 11000));
    unavailable = 0;
    cpu.tv_nsec = 100;
    now += 1000;
    assert(text_timing_mark(&t, 4, now));
    cpu.tv_nsec = 99;
    now += 1000;
    assert(text_timing_mark(&t, 8, now));
    cpu.tv_nsec = 1000000000;
    now += 1000;
    assert(text_timing_mark(&t, 16, now));
    cpu.tv_nsec = 0;
    now += 1000;
    assert(text_timing_mark(&t, 0, now));
    for (unsigned i = 0; i < 5; ++i)
        assert(t.step[i].complete && t.step[i].cpu_us == -1 && t.step[i].wall_us == 1);
    char buffer[256] = "{";
    assert(append_text_timing(buffer, sizeof buffer, &t));
    puts(buffer+1);
    return 0;
}
"""


class StageTiming(unittest.TestCase):
    def test_clocks_cutoff_and_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'timing'
            env = dict(os.environ)
            env.pop('SDKROOT', None)
            subprocess.run([env.get('CC', 'clang'), '-std=gnu11', '-O2', '-Wall', '-Wextra',
                            '-Werror', '-I', TOOL, '-x', 'c', '-', '-o', exe],
                           input=SOURCE, env=env, text=True, check=True, timeout=25)
            lines = subprocess.check_output([exe], env=env, text=True, timeout=5).splitlines()
            self.assertEqual(len(lines), 5)
            paths = [(17, 1), (19, 1), (23, 1), (31, 1), (31, None)]
            for (mask, cpu), line in zip(paths, lines, strict=True):
                self.assertTrue(line.startswith(',"text_timing":'))
                sample = json.loads('{"start":0' + line + '}')
                self.assertEqual(sample['text_timing'],
                                 [[1, cpu] if mask & (1 << i) else None for i in range(5)])


if __name__ == '__main__':
    unittest.main()
