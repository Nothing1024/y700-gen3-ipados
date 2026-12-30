# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the thermal history reader and the read-only sysctl with synthetic counters."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

PACKAGE = Path(__file__).resolve().parents[1] / 'package'


def section(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def compile_and_run(unit, cpp=False):
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / 'snapshot'
        compiler = ['clang++', '-std=c++20', '-x', 'c++'] if cpp else ['clang', '-std=c11', '-x', 'c']
        subprocess.run(compiler + ['-', '-I', PACKAGE, '-Wall', '-Wextra', '-Werror', '-O1',
                                   '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                   '-o', binary], text=True, input=unit, env=env, check=True, timeout=60)
        return subprocess.check_output([binary], env=env, timeout=15)


PROGRESS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"
static struct tb_load_history load_history;
static struct tb_peak_sample progress_peaks;
static unsigned stream_enabled, load_enabled, kernel_time_enabled, tb321fu_autoreset_deadline_sec;
static const char *keys[] = {"tb-g2","tb-live","tb-sn","tb-ld","tb-kt","tb-su","tb-go","tb-tp","tb-gi","tb-th"};
static unsigned exclude, replacement;
static bool PE_parse_boot_argn(const char *name, unsigned *v, size_t size) {
    assert(size == sizeof(*v));
    for (unsigned i=0; i<10; ++i) if (!strcmp(name,keys[i])) {
        if (i == exclude && replacement == 3) return false;
        *v = i == exclude ? replacement : i ? 1u : 2u;
        return true;
    }
    assert(false);
    return false;
}
int tb321fu_ipados27_gov2_enabled(void) { return 0; }
// OPTION
static void configure(void) {
    unsigned trace = 0;
    // GATE
}
static volatile uint32_t tb321fu_thermal_stage, tb321fu_thermal_sequence, tb321fu_thermal_samples;
static volatile uint32_t tb321fu_thermal_runs[10], tb321fu_thermal_over_crit, tb321fu_thermal_crit_active;
static volatile int32_t tb321fu_thermal_peak[8];
static unsigned calls, reads, split, changes;
static void publish(unsigned n) {
    ++tb321fu_thermal_sequence;
    for (unsigned i=0; i<8; ++i)
        tb321fu_thermal_peak[i] = (int32_t)((i == 5 ? 81000u : 96000u) + n + i);
    uint32_t values[10] = {n,n-30,2,n-35,n-35, n-2,n-18,3,n-23,n-23};
    for (unsigned i=0; i<10; ++i) tb321fu_thermal_runs[i] = values[i];
    tb321fu_thermal_samples = n;
    ++tb321fu_thermal_sequence;
}
static uint32_t probe(const volatile uint32_t *p, int order) {
    assert(order == __ATOMIC_ACQUIRE);
    uint32_t result = __atomic_load_n(p,order);
    if (p == &tb321fu_thermal_runs[reads%10]) {
        if (reads++%10 == split && changes) {
            --changes;
            tb321fu_thermal_over_crit = 2;
            tb321fu_thermal_crit_active = 1;
            publish(tb321fu_thermal_samples+1);
        }
    }
    return result;
}
static int32_t peak(const volatile int32_t *p, int order) {
    assert(order == __ATOMIC_ACQUIRE);
    return __atomic_load_n(p,order);
}
static void tb321fu_ipados27_power_stats(uint32_t out[12]) {
    assert(++calls <= 2);
    out[0] = 15u;
    out[1] = (uint32_t)tb321fu_thermal_peak[0];
    out[2] = (uint32_t)tb321fu_thermal_peak[5];
    out[3] = 123;
}
void tb321fu_ipados27_power_stats_timed(uint32_t out[12], struct tb_gov_window *w) {
    tb321fu_ipados27_power_stats(out);
    w->seq = calls;
}
#define __atomic_load_n(p,o) _Generic((p),volatile int32_t *:peak,default:probe)(p,o)
// POWER
#undef __atomic_load_n
static void read_epoch(unsigned n, unsigned races) {
    calls = reads = 0;
    changes = races;
    tb321fu_thermal_sequence = 0;
    publish(n);
    tb321fu_thermal_stage = 2;
    tb321fu_thermal_over_crit = 1;
    tb321fu_thermal_crit_active = 0;
    if (races == 3) ++tb321fu_thermal_sequence;
    if (races == 4) tb321fu_thermal_stage = 1;
    if (races == 5) tb321fu_thermal_samples = 0;
    uint32_t out[12] = {}, thermal[4] = {};
    struct tb_gov_window w = {};
    power_for_progress(out,&w,thermal);
    assert(w.seq == calls && calls == (races && races <= 3 ? 2u : 1u));
    assert(out[3] == 123 && thermal[2] == (races == 1 || races == 2 ? 3u : 1u));
    assert(thermal[3] == (races == 1 || races == 2));
    assert(reads == (load_history.runs_enabled && races < 3 ? calls*10u : 0u));
    if (races >= 2) {
        assert(!progress_peaks.samples);
        if (races < 4) assert(out[0] == 12 && !out[1] && !out[2]);
        return;
    }
    assert(thermal[1] == n + races && progress_peaks.samples == thermal[1]);
    assert(out[1] == 96000u+thermal[1] && out[2] == 81005u+thermal[1]);
    for (unsigned i=0; i<8; ++i) assert(progress_peaks.mc[i] == tb321fu_thermal_peak[i]);
    if (load_history.runs_enabled)
        for (unsigned i=0; i<10; ++i) assert(progress_peaks.runs[i] == tb321fu_thermal_runs[i]);
}
int main(void) {
    tb321fu_autoreset_deadline_sec = 95;
    for (exclude=0; exclude<10; ++exclude) for (replacement=0; replacement<=3; ++replacement) {
        configure();
        assert(load_history.runs_enabled == (replacement == (exclude ? 1u : 2u) ||
                                             (exclude == 8 && replacement == 2)));
        if (exclude == 8) assert(load_history.idle_enabled ==
            (replacement == 1 || replacement == 2 ? replacement : 0));
    }
    for (unsigned t=74; t<=96; ++t) {
        tb321fu_autoreset_deadline_sec = t;
        configure();
        assert(load_history.runs_enabled == (t == 95));
    }
    tb321fu_autoreset_deadline_sec = 95;
    configure();
    for (split=0; split<10; ++split) {
        read_epoch(40,0);
        read_epoch(40,1);
        read_epoch(40,2);
    }
    split = 4;
    static uint32_t guard[TB_LOAD_ARCHIVE_WORDS+2];
    uint32_t *out = guard+1;
    _Static_assert(TB_LOAD_ARCHIVE_WORDS * 4 == 10368, "archive length");
    for (unsigned t=5; t<=90; t+=5) {
        if (t == 15) continue;
        uint32_t sum[64] = {};
        sum[2]=t; sum[3]=t*1000+7; sum[63]=0x77330000u+t;
        uint32_t *r=tb_load_begin(&load_history,sum,1);
        assert(r);
        tb_startup_begin(&load_history,r);
        tb_governor_record(&load_history,r,NULL,0);
        read_epoch(40+t, t == 10 ? 1 : t >= 20 && t <= 35 ? t/5-2 : 0);
        tb_peaks_record(&load_history,r,&progress_peaks);
        memset(guard,0xad,sizeof(guard));
        assert(tb_load_archive(&load_history,out)==(t==5?0u:10368u));
        if (t==5) assert(out[0]==0xadadadadu);
        else for (unsigned i=2286+(t/5-1)*17; i<2592; ++i) assert(!out[i]);
        tb_load_commit(&load_history,r);
        assert(tb_load_archive(&load_history,out)==10368u);
        assert(guard[0]==0xadadadadu && guard[2593]==0xadadadadu);
        assert(!tb_load_begin(&load_history,sum,1));
    }
    assert(fwrite(out,1,10368,stdout)==10368);
    // Old IDL1 readers see precisely their old prefix with no extra bytes.
    load_history.runs_enabled=0;
    read_epoch(200,0);
    memset(guard,0xad,sizeof(guard));
    assert(tb_load_archive(&load_history,out)==9144 && out[2286]==0xadadadadu);
    assert(fwrite(out,1,9144,stdout)==9144);
}
'''

HANDLER = r'''
#include <cassert>
#include <cerrno>
#include "Tb321fuLoad27.h"
struct Request { void *newptr; unsigned sent; };
static unsigned calls, length;
static unsigned tb321fu_ipados27_load_history(uint32_t *) { ++calls; return length; }
#define SYSCTL_HANDLER_ARGS (void *oidp, void *arg1, unsigned arg2, Request *req)
#define SYSCTL_OUT(r, data, n) ((r)->sent=(n), 0)
// HANDLER
int main() {
    Request q = {&q,0};
    auto read = [&]{ return sysctl_tb321fu_load_history(nullptr,nullptr,0,&q); };
    assert(read()==EPERM && !q.sent && !calls);
    q.newptr=nullptr;
    assert(read()==ENOENT && !q.sent && calls==1);
    for (length=1; length<=10369; ++length) {
        q.sent=0;
        bool allowed = length==3456 || length==5760 || length==6912 || length==7992 ||
                       length==9144 || length==10368;
        assert(read()==(allowed ? 0 : EIO));
        assert(q.sent==(allowed ? length : 0) && calls==length+1);
    }
}
'''


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'clang required')
class ThermalSnapshot(unittest.TestCase):
    def test_handler_bounds(self):
        text = (PACKAGE / 'Tb321fuDiagSysctl.cpp').read_text()
        code = section(text, 'static int sysctl_tb321fu_load_history SYSCTL_HANDLER_ARGS', '\n}') + '\n}'
        compile_and_run(HANDLER.replace('// HANDLER', code), cpp=True)

    def test_shared_epoch_and_archive(self):
        text = (PACKAGE / 'Tb321fuIpados27Progress.c').read_text()
        gate = section(text, 'PE_parse_boot_argn("tb-g2", &trace', 'if (!daily) PE_parse_boot_argn("tb-ws"')
        power = section(text, 'static void power_for_progress(', '\n}') + '\n}'
        option = section(text, 'static unsigned progress_option(', 'static void progress_thread(')
        data = compile_and_run(PROGRESS.replace('// OPTION', option)
                               .replace('// GATE', gate).replace('// POWER', power))
        self.assertEqual(len(data), 10368 + 9144)
        self.assertEqual(data[:9144], data[10368:])
        for i, t in enumerate(range(5, 91, 5)):
            peak = data[6912 + 60*i:6972 + 60*i]
            run = data[9144 + 68*i:9212 + 68*i]
            if t == 15:
                self.assertFalse(any(peak + run))
                continue
            self.assertEqual(peak[:8], b'TBG2TMP1')
            self.assertEqual(run[:8], b'TBG2THR1')
            self.assertEqual(peak[8:20], run[8:20])
            for row in (peak, run):
                self.assertEqual(struct.unpack('<II', row[-8:]), (0x77330000 + t, zlib.crc32(row[:-4])))
            n = 0 if 20 <= t <= 35 else 40 + t + (t == 10)
            self.assertEqual(struct.unpack('<III', run[8:20]), (t, t*1000+7, n))
            if not n:
                self.assertFalse(any(peak[20:-8] + run[20:-8]))
            else:
                self.assertEqual(struct.unpack('<10I', run[20:-8]),
                                 (n, n-30, 2, n-35, n-35, n-2, n-18, 3, n-23, n-23))
