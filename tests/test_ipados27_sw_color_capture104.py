# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Link the actual v6 decode loop to synthetic clocks, first-image and codec calls."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

V4 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_sw_cost_worker94.py')))
STUB = r'''
static struct SWColor104 color104(const AVFrame *f, unsigned index,
                                 const struct Gate *initial, uint64_t end) {
    assert(initial && end == LIMIT / 1000000 && f->pts == 0 && ctx.n == 1);
    assert(index == called && index < 2);
    assert(stream_markers == (index ? (fault == 1 ? 16 : 19) : 11));
    assert(released == (index && fault != 1 ? 30 : 0));
    called++;
    tick += (uint64_t)extra * 1000;
    if (fault == 1 && !index) return (struct SWColor104){"guard", 0, extra, -1};
    if (fault == 2 && index) return (struct SWColor104){"pixels", 42, extra, -1};
    if (fault >= 3 && fault <= 5) {
        const char *stops[] = {"timeout", "thermal", "snapshot"};
        return (struct SWColor104){stops[fault-3], 0, 0, -1};
    }
    return (struct SWColor104){"ok", index ? 0x39f46def : 0x96f3bfd6, extra, 20480};
}
#undef av_frame_unref
#define av_frame_unref(x) (++released, tick+=7000)
'''


def setup_worker(d):
    V4['materialize'](d)
    (d/'Color104.h').write_text(STUB)
    f = d/'worker.c'
    data = f.read_text()
    for src, dst in (
        ('mode=atoi(argv[1]);', '''mode=atoi(argv[1]);
    extra=atoi(getenv("EXTRA")); fault=atoi(getenv("FAULT"));'''),
        ('r[i].stage="snapshot";', '''r[i].stage="snapshot";
            memcpy(r[i].cores, "777777", 6);
            r[i].rgba=(struct SWColor104){"snapshot", UINT32_MAX, 39999999, INT32_MAX};'''),
        ('assert(rc==(mode>=8));', 'assert(rc==(mode>=8 || fault));'),
        ('if (mode<8) assert(cpu_calls==6);',
         'if (mode<8 && !fault) assert(cpu_calls==6 && called==2 && released==60);'),
    ):
        if data.count(src) != 1:
            raise ValueError("Review the v4 test driver")
        data = data.replace(src, dst)
    f.write_text(r'''
#define _DARWIN_C_SOURCE
#include <pthread.h>
static int fault;
static unsigned called, released, extra;
static int cpu_query(size_t *out) { *out=2; return 0; }
#define pthread_cpu_number_np cpu_query
''' + data)


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'requires arm64 macOS')
class ColorLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        d = cls.folder = Path(tmp.name)
        setup_worker(d)
        cls.env = dict(os.environ, HOME=str(d), TMPDIR=str(d), CLANG_MODULE_CACHE_PATH=str(d/'modules'))
        cls.env.pop('SDKROOT', None)
        flags = ['-DTB_SWDECODE_'+k+'=1' for k in (*V4['FEATURES'], 'CORES95', 'COLOR104')]
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        '-O2', '-fno-modules', '-mcpu=generic', '-march=armv8-a+nolse', '-I', str(d),
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all', *flags,
                        'worker.c', '-o', d/'worker'], cwd=d, check=True, env=cls.env, timeout=25)

    def collect(self, mode=0, *, fault=0, extra=800):
        raw = subprocess.check_output([self.folder/'worker', str(mode)], timeout=8, cwd=self.folder,
                                      env=dict(self.env, FAULT=str(fault), EXTRA=str(extra)))
        self.assertLessEqual(len(raw), 4096)
        lines = raw.splitlines(keepends=True)
        self.assertLess(len(lines[-1]), 1200)
        rows = list(map(json.loads, lines))
        if mode != 19:
            self.assertEqual(rows[0]['step'], 'color')
        final = rows.pop()
        self.assertEqual(final['version'], 6)
        for c in final['clips']:
            s = c.pop('frame_end_hex')
            self.assertEqual(len(s), 7*c['frames'])
            self.assertNotIn('frame_end_us', c)
            c['times'] = [int(s[i:i+7], 16) for i in range(0, len(s), 7)]
        return rows, final

    def test_color_outside_first_marker_and_verification(self):
        earlier, a = self.collect(extra=100)
        later, b = self.collect(extra=2100)
        self.assertEqual(len(later), 23)
        self.assertEqual(a['status'], 'ok')
        self.assertEqual(b['cores'], '2'*12)
        self.assertEqual([y['us'] - x['us'] for x,y in zip(earlier, later, strict=True)],
                         [0]*11 + [2000]*8 + [4000]*4)
        for x, y in zip(a['clips'], b['clips'], strict=True):
            self.assertEqual([v-u for u,v in zip(x['times'], y['times'], strict=True)], [0]+[2000]*29)
            self.assertEqual(y['elapsed_us'] - x['elapsed_us'], 2000)
            for key in ('prefix16_us', 'cost_us'):
                self.assertEqual(x[key][:3], y[key][:3])
                self.assertEqual(y[key][3] - x[key][3], 1000)
            self.assertEqual(y['rgba'][2:], [2100, 20480])

    def test_failed_picture_is_never_reported_as_decoded_success(self):
        for fault, stage in ((1, 'guard'), (2, 'pixels')):
            rows, data = self.collect(fault=fault)
            self.assertEqual(data['status'], 'decode')
            bad = data['clips'][fault-1]
            self.assertEqual((bad['frames'], bad['stage'], bad['rgba'][0]), (1, 'rgba', stage))
            self.assertEqual(data['clips'][2-fault]['stage'], 'ok')
            self.assertEqual([r['n'] for r in rows if r['step']=='done'], [1,30] if fault==1 else [30,1])

    def test_interrupts_stop_before_second_clip(self):
        for fault, reason in enumerate(('timeout', 'thermal', 'snapshot'), 3):
            rows, data = self.collect(fault=fault)
            self.assertEqual(data['status'], reason)
            first, second = data['clips']
            self.assertEqual(first['rgba'], [reason, 0, 0, -1])
            self.assertEqual((first['stage'], first['frames']), (reason, 1))
            self.assertIsNone(second['rgba'])
            self.assertFalse(any(r['codec']==265 for r in rows))

    def test_absent_frames_and_largest_terminal_fields(self):
        for mode in (8, 9, 10, 11, 15, 16, 17):
            _, data = self.collect(mode)
            self.assertEqual([c['rgba'] for c in data['clips']], [None]*2)
        _, data = self.collect(19)
        for c in data['clips']:
            self.assertEqual(c['times'], [39999999]*30)
            self.assertEqual(c['rgba'][1:], [2**32-1, 39999999, 2**31-1])
