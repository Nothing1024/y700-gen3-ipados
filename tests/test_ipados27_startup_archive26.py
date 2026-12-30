# SPDX-License-Identifier: BSD-2-Clause-Patent
"""C producer, wire size, cancellation of incomplete groups, and prefix publication."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]

PROGRAM = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"
static struct tb_load_history h;
static uint32_t out[TB_LOAD_ARCHIVE_WORDS + 1];
int main(void) {
    uint32_t sum[64] = {};
    uint64_t values[] = {1,2,3,4,5,6,7,8};
    uint32_t scratch[TB_STARTUP_WORDS] = {};
    tb_startup_group(scratch, 5, values, 8);
    tb_startup_group(scratch, 0, values, 7);
    values[0] = INT32_MAX;
    tb_startup_group(scratch, 0, values, 8);
    values[0] = (uint64_t)UINT32_MAX + 1u;
    tb_startup_group(scratch, 2, values, 6);
    for (unsigned i = 0; i < TB_STARTUP_WORDS; ++i) assert(!scratch[i]);
    values[0] = 1;
    for (unsigned enabled = 0; enabled < 2; ++enabled) {
        memset(&h, 0, sizeof h);
        h.startup_enabled = enabled;
        assert(!tb_load_archive(&h, out));
        unsigned length = enabled ? 5760 : 3456;
        for (unsigned t = 5; t <= 90; t += 5) {
            if (t == 15) continue; // A hole must stay empty in both arrays.
            sum[2] = t;
            sum[3] = 1000*t;
            sum[63] = 0x77880000 + t;
            uint32_t *r = tb_load_begin(&h, sum, 0);
            assert(r);
            tb_load_kernel_task(r, t);
            if (enabled) {
                uint32_t *s = tb_startup_begin(&h, r);
                assert(s);
                tb_startup_group(s, 0, values, 8);
                tb_startup_group(s, 1, values, 2);
                tb_startup_group(s, 2, values, 6);
                tb_startup_group(s, 3, values, 2);
                tb_startup_group(s, 4, values, 7);
            }
            memset(out, 0xaf, sizeof out);
            if (t > 5) {
                assert(tb_load_archive(&h, out) == length);
                for (unsigned i = 48*(t/5-1); i < 18*48; ++i) assert(!out[i]);
                for (unsigned i = 18*48 + 32*(t/5-1); i < length/4; ++i) assert(!out[i]);
            }
            tb_load_commit(&h, r);
            assert(tb_load_archive(&h, out) == length);
            assert(out[length/4] == 0xafafafaf);
        }
        assert(fwrite(out, 1, length, stdout) == length);
    }
}
'''


class Archive(unittest.TestCase):
    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_only_init_contributes_launchd(self):
        source = (ROOT / 'package/Tb321fuIpados27Progress.c').read_text()
        program = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "Tb321fuLoad27.h"
struct proc { const char *p_name; int pid; };
typedef struct proc *proc_t;
enum { PROC_RETURNED = 1 };
static int load_enabled;
static unsigned calls[6];
static int proc_getpid(proc_t p) { return p->pid; }
static void observe_cpu_service(proc_t p, unsigned index) {
    assert(index < 6);
    if (!index) assert(p->pid == 1);
    ++calls[index];
}
''' + source[source.index('struct services {'):source.index('static struct services observed;')]
        program += source[source.index('static int observe_service('):source.index('static unsigned progress_option(')]
        program += r'''
int main(void) {
    struct proc init = {"launchd",1}, same = {"launchd",12}, other = {"SpringBoard",33};
    for (load_enabled = 0; load_enabled <= 1; ++load_enabled) {
        for (unsigned order = 0; order < 2; ++order) {
            struct services s = {};
            memset(calls, 0, sizeof calls);
            assert(observe_service(order ? &init : &same, &s) == PROC_RETURNED);
            assert(observe_service(&other, &s) == PROC_RETURNED);
            assert(observe_service(order ? &same : &init, &s) == PROC_RETURNED);
            assert(s.launchd == 1 && s.spring == 33 && s.count == 3);
            assert(calls[0] == (unsigned)load_enabled && calls[2] == (unsigned)load_enabled);
        }
        struct services s = {};
        memset(calls, 0, sizeof calls);
        assert(observe_service(&same, &s) == PROC_RETURNED);
        assert(!s.launchd && !calls[0] && s.count == 1);
    }
}
'''
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'observe'
            subprocess.run(['clang', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-',
                            '-I', ROOT / 'package', '-o', path], input=program, text=True, check=True)
            subprocess.run([path], check=True)

    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_optional_startup_tail(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'capture'
            subprocess.run(['clang', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-',
                            '-I', ROOT / 'package', '-o', path], input=PROGRAM, text=True, check=True)
            data = subprocess.check_output([path])
        self.assertEqual(len(data), 3456 + 5760)
        self.assertEqual(data[:3456], data[3456:6912])
        for n in range(18):
            t = 5 * (n + 1)
            raw = data[6912 + n*128:6912 + (n+1)*128]
            if t == 15:
                self.assertFalse(any(raw))
                continue
            self.assertEqual(raw[:8], b'TBG2SYS1')
            words = struct.unpack('<32I', raw)
            self.assertEqual(words[2:5], (t, 1000*t, 31))
            self.assertEqual(words[5:30], tuple(i for count in (8, 2, 6, 2, 7) for i in range(1, count+1)))
            self.assertEqual(words[30], 0x77880000 + t)
            self.assertEqual(words[31], zlib.crc32(raw[:124]))
