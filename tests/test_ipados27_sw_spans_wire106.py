# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the actual bounded v7 writer with synthetic times and no media."""
from pathlib import Path
import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / 'tools/tb321fu-swdecode27'
WIRE = runpy.run_path(str(SRC/'protocol.py'))

PRELUDE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { Frames = 30 };
struct SWColor104 {
    const char *stage;
    unsigned crc, us;
    int kib;
    unsigned spans[7], thread_us;
};
struct Result {
    unsigned frames, frame_end_us[Frames];
    struct SWColor104 rgba;
};
'''

DRIVER = r'''
static void write_result(struct Result r) {
    char text[512] = {0};
    int n = emit_spans106(text, sizeof text, &r);
    assert(n > 0 && (size_t)n == strlen(text) && text[0] == ',');
    printf("{%s}\n", text+1);
    // As at the call site, there must also be space for the null terminator.
    memset(text, 0x55, sizeof text);
    int expected = emit_spans106(text, (size_t)n, &r);
    assert(expected == n && text[n-1] == 0 && text[n] == 0x55);
}
int main(void) {
    char line[512];
    struct Result r = {0};
    write_result(r);
    r.frames = 1;
    assert(emit_spans106(line, sizeof line, &r) < 0);
    r.frame_end_us[0] = 1;
    r.rgba = (struct SWColor104){.stage="input", .kib=-1};
    write_result(r);
    r.rgba = (struct SWColor104){.stage="timeout", .kib=-1};
    write_result(r);
    r.rgba = (struct SWColor104){.stage="pixels", .crc=1, .us=70, .kib=-1};
    write_result(r);
    const unsigned edges[] = {1,35,36,37,1295,1296,1297,46655,46656,46657,
                             1679615,1679616,1679617,39999998,39999999};
    for (unsigned j=0; j<15; ++j) r.frame_end_us[j] = edges[j];
    r.frames = 15;
    r.rgba = (struct SWColor104){.stage="ok", .crc=0x96f3bfd6u, .us=28, .kib=1,
                                .spans={1,2,3,4,5,6,7}, .thread_us=UINT32_MAX};
    write_result(r);
    for (unsigned rem=0; rem<=6; ++rem) {
        r.rgba.thread_us = r.rgba.us = 28 + rem;
        write_result(r);
    }
    for (unsigned j=0; j<30; ++j) r.frame_end_us[j] = 39999970 + j;
    r.frames = 30;
    r.rgba = (struct SWColor104){.stage="ok", .crc=0x39f46defu, .us=39999999,
        .kib=INT32_MAX, .spans={10000000,10000000,10000000,9000000,999000,990,9}, .thread_us=39999999};
    write_result(r);
    struct Result orig = r;
#define REJECT(assignment) do { r=orig; assignment; assert(emit_spans106(line,sizeof line,&r)<0); } while(0)
    REJECT(r.frames=31);
    REJECT(r.frames=0);
    REJECT(r.rgba.stage=NULL);
    REJECT(r.frame_end_us[0]=0);
    REJECT(r.frame_end_us[29]=40000000);
    REJECT(r.rgba.thread_us++);
    REJECT(r.rgba.spans[6]++);
    REJECT(r.rgba.spans[6]-=7);
    REJECT(r.rgba.spans[0]=UINT32_MAX);
    REJECT(r.rgba.us=40000000);
    REJECT(r.rgba.us=0);
    return 0;
}
'''


@unittest.skipUnless(shutil.which('clang'), 'requires host clang')
class SpanWire106(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (SRC/'TbSwDecode27.c').read_text()
        start = source.index('static int emit_spans106(')
        end = source.index('\n}\n', start)+3
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            env = dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp+'/cache')
            env.pop('SDKROOT', None)
            (d/'emit.c').write_text(PRELUDE + source[start:end] + DRIVER)
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O2','emit.c','-o','emit'],
                           cwd=d, env=env, check=True, timeout=20)
            raw = subprocess.check_output([d/'emit'], cwd=d, env=env, timeout=5)
        cls.data = list(map(json.loads, raw.splitlines()))

    def test_missing_and_incomplete_images(self):
        self.assertEqual(len(self.data), 13)
        self.assertEqual(self.data[0], {'ends36':'', 'rgba':None})
        self.assertEqual([x['ends36'] for x in self.data[1:4]], ['00001']*3)
        self.assertEqual([x['rgba'] for x in self.data[1:4]],
                         [['input',0,0,-1,None], ['timeout',0,0,-1,None], ['pixels',1,70,-1,None]])

    def test_roundtrip_each_digit_boundary_and_partition(self):
        for index, item in enumerate(self.data[4:]):
            xs = item['ends36']
            times = [int(xs[i:i+5],36) for i in range(0,len(xs),5)]
            self.assertEqual(times, list(range(39999970,40000000)) if index==8 else
                             [1,35,36,37,1295,1296,1297,46655,46656,46657,
                              1679615,1679616,1679617,39999998,39999999])
            compact = WIRE['color_to_wire'](dict(frames=len(times), frame_end_us=times,
                                                  rgba=item['rgba']), spans=True)
            self.assertEqual(compact, dict(item, frames=len(times)))
            dt, spans = item['rgba'][2], item['rgba'][4]
            self.assertEqual(spans[7], dt if index else None)
            self.assertEqual(dt-sum(spans[:7]), index-1 if 1 <= index <= 7 else 0)
