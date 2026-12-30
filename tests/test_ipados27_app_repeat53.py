# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the real App27 qualify() and Thermal27.h on purely synthetic snapshots."""
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
POLL = 250_000_000
REJECT = ('snapshot', 0, 0)
COOL = ('ok', 55, 62000)


def sample(t, *, ms=None, cpu=62000, gpu=51000, battery=29000, valid=7, limit=0,
           critical=0, speed=100, count=None, change=None):
    """Three blank blocks with only the fields needed by the production gate."""
    blocks = []
    for i, magic in enumerate((b'TBG2SUM4', b'TBG2AUX5', b'TBG2RAD1')):
        b = bytearray(256)
        struct.pack_into('<8sII', b, 0, magic, t, t*1000 if ms is None else ms)
        if i == 0:
            struct.pack_into('<I', b, 20, t//5)
            struct.pack_into('<Iiii', b, 136, valid, cpu, gpu, battery)
        else:
            b[248:252] = blocks[0][252:]
            if i == 1:
                struct.pack_into('<IIIII', b, 192, 2, t*10 if count is None else count, limit, critical, speed)
        if change and change[0] == i:
            struct.pack_into('<I', b, 4*change[1], change[2])
        struct.pack_into('<I', b, 252, zlib.crc32(b[:252]))
        blocks.append(b)
    return b''.join(blocks)


STUB = r"""
#include <assert.h>
#include <stdio.h>
#include "Thermal27.h"
struct Observation { unsigned t, cpu; };
struct Input { uint32_t size, words[3][64]; };
static struct Input rows[262];
static unsigned count, reads;
static uint64_t now;
static int read_sample(const char *key, void *p, size_t *size, const void *write, size_t n) {
    assert(key && p && *size == 768 && !write && !n && reads < 260);
    unsigned i = reads++;
    if (i >= count || !rows[i].size) return -1;
    memcpy(p, rows[i].words, 768);
    *size = rows[i].size;
    return 0;
}
static void advance(unsigned us) { assert(us==250000); now += (uint64_t)us*1000; }
#define sysctlbyname read_sample
#define usleep advance
#define clock_gettime_nsec_np(clock) (now)
"""
MAIN = r"""
int main(void) {
    uint32_t header[4];
    while (fread(header,sizeof header,1,stdin)==1) {
        count=header[1]; reads=0; now=0;
        assert(count<=262 && fread(rows,sizeof rows[0],count,stdin)==count);
        uint64_t deadline=((uint64_t)header[3]<<32) | header[2];
        struct Observation r={0};
        const char *result=qualify(&r,header[0]!=0,deadline);
        printf("%s %u %u %u\n",result ? result : "ok",r.t,r.cpu,reads);
    }
    return 0;
}
"""


def build_gate(work, version, source):
    # Select the actual preprocessor branch before matching braces. No Apple
    # framework declarations, device routine or transport is linked.
    cc = shutil.which('clang') or shutil.which('cc')
    if not cc or sys.byteorder != 'little':
        raise unittest.SkipTest('requires a little-endian host C compiler and zlib')
    env = dict(os.environ, TMPDIR=str(work), HOME=str(work), CLANG_MODULE_CACHE_PATH=str(work/'cache'))
    env.pop('SDKROOT', None)
    flags = ['-DTARGET_OS_IOS=1', '-DTARGET_OS_SIMULATOR=0', '-DTARGET_OS_OSX=0']
    if version >= 14:
        flags += ['-DTB_APP_' + key + '=1' for key in ('SUITE','PHASES','MTU','TEXT_STEPS','ORIENTATION')]
    if version == 15:
        flags.append('-DTB_APP_EARLY_REPEAT=1')
    text = re.sub(r'(?m)^[ \t]*#[ \t]*(?:include|import)\b[^\n]*', '', source)
    expanded = subprocess.run([cc, '-E', '-P', '-x', 'c', *flags, '-'], input=text,
                              text=True, capture_output=True, check=True, timeout=20, env=env).stdout
    header = re.search(r'\bstatic\s+const\s+char\s*\*\s*qualify\s*\([^;{}]*\)\s*\{', expanded)
    if not header:
        raise AssertionError('missing qualify definition')
    level = 1
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[{}]', expanded[header.end():]):
        level += (token[0]=='{') - (token[0]=='}')
        if not level:
            function = expanded[header.start():header.end()+token.end()]
            break
    else:
        raise AssertionError('incomplete qualify definition')
    path = work / f'gate-{version}'
    subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-I', TOOLS/'tb321fu-gpu27',
                    '-x', 'c', '-', '-lz', '-o', path], input=STUB+function+MAIN, text=True,
                   env=env, check=True, timeout=30)
    return path


def run_gate(exe, cases, *, late=True, deadline=65_000_000_000):
    packet = bytearray()
    for rows in cases:
        packet.extend(struct.pack('<IIQ', int(late), len(rows), deadline))
        for row in rows:
            packet.extend(struct.pack('<I768s',len(row),row))
    result = subprocess.run([exe], input=packet, capture_output=True, check=True, timeout=5)
    lines = result.stdout.decode('ascii').splitlines()
    if len(lines) != len(cases):
        raise AssertionError('missing gate results')
    return [(status,int(t),int(cpu),int(reads)) for status,t,cpu,reads in (s.split() for s in lines)]


class Repeat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        source = (TOOLS/'tb321fu-app27/TbApp27.m').read_text()
        cls.v4,cls.v14,cls.v15 = (build_gate(Path(tmp.name),v,source) for v in (4,14,15))

    def check(self, pairs, *, version=15, late=True):
        result = run_gate(getattr(self, f'v{version}'), [rows for rows, _ in pairs], late=late)
        for i, ((_,want),got) in enumerate(zip(pairs,result,strict=True)):
            with self.subTest(version=version,late=late,case=i):
                self.assertEqual(got[:3],want)

    def test_safety_gates(self):
        # None of these failed repeats may fall through to an otherwise good 75/80.
        unsafe = ([dict(cpu=n) for n in (-1,0,80000,80001,150000,150001)]
                  + [dict(gpu=n) for n in (-40000,-1,0,80000,80001,150000)]
                  + [dict(battery=n) for n in (-1,0,43000,43001)]
                  + [dict(valid=n) for n in (2,6)]
                  + [dict(speed=n) for n in (0,50,99,101)]
                  + [dict(critical=1),dict(limit=1),dict(limit=2),dict(critical=2)])
        rows = [[sample(50),sample(55,**fields),sample(55),sample(75),sample(80)] for fields in unsafe]
        for fields, decision in zip(unsafe,run_gate(self.v15,rows),strict=True):
            with self.subTest(fields=fields):
                self.assertEqual(decision, REJECT+(2,))  # No retry after a valid hot t=55 row.
        # A malformed row is not a usable thermal reading. A subsequent
        # independently valid row can still qualify at t=55, never t=75/80.
        invalid = [dict(gpu=-40001),dict(gpu=150001),dict(valid=0),dict(valid=1),dict(valid=5),dict(count=0)]
        for fields in invalid:
            with self.subTest(fields=fields):
                pair = [sample(50), sample(55, **fields)]
                self.check([(pair, REJECT), (pair+[sample(55)], COOL), (pair+[sample(75),sample(80)], REJECT)])
        self.check([([sample(50),sample(55,cpu=79999,gpu=79999,battery=42999)],('ok',55,79999)),
                    ([sample(50),sample(55,valid=3,battery=50000)],COOL),
                    ([sample(50),sample(55,cpu=1,gpu=1,battery=1)],('ok',55,1))])

    def test_freshness_and_55_second_window(self):
        self.check([([sample(50),sample(55,ms=57000)], COOL),
                    ([sample(50,ms=50001),sample(55,ms=57001)], REJECT),
                    ([sample(50,ms=48000),sample(55)], COOL),
                    ([sample(50,ms=47999),sample(55)], REJECT),
                    ([sample(50),sample(55,ms=50000)], REJECT),
                    ([sample(50),sample(55,ms=49999)], REJECT),
                    ([sample(50),sample(55,count=500),sample(55)], REJECT),
                    ([sample(50),sample(55,count=499)], REJECT),
                    ([sample(50),sample(55,count=501)], COOL),
                    ([sample(50),sample(45),sample(50),sample(55)], REJECT),
                    ([sample(45,ms=49000),sample(55)], REJECT),
                    ([sample(45),sample(50),sample(50),sample(55)], COOL),
                    ([sample(50),b'',sample(55)], COOL),
                    ([sample(55),sample(55),sample(60)], REJECT),
                    ([sample(50),sample(60),sample(75),sample(80)], REJECT),
                    ([sample(70),sample(75),sample(80)], REJECT),
                    ([sample(50)], REJECT), ([sample(55)], REJECT), ([], REJECT)])

    def test_crc_length_and_cross_block_links(self):
        cases = []
        for t in (50,55):
            good = sample(t)
            bad = [good[:-1], good+b'x']
            for i in range(3):
                pos = 256*i+252
                bad.append(good[:pos]+bytes([good[pos]^1])+good[pos+1:])
                bad.append(sample(t,change=(i,0,0)))
            for change in ((0,5,1),(1,48,0),(1,14,2),(1,2,45),(2,3,1),(1,62,0),(2,62,0)):
                bad.append(sample(t,change=change))
            cases += [([frame,sample(55)] if t==50 else [sample(50),frame],REJECT) for frame in bad]
        corrupt = bytearray(sample(55))
        corrupt[0] ^= 1
        cases += [([sample(50),bytes(corrupt),sample(55)], COOL),
                  ([sample(50),bytes(corrupt),sample(55,critical=1),sample(55)], REJECT)]
        self.check(cases)

    def test_deadline_and_poll_limit(self):
        valid = [[sample(50), sample(55)]]
        for deadline,want in ((0,REJECT+(0,)),(POLL,REJECT+(1,)),(POLL+1,COOL+(2,))):
            self.assertEqual(run_gate(self.v15,valid,deadline=deadline),[want])
        rows = [[b'']*n+valid[0] for n in (258,259)]
        self.assertEqual(run_gate(self.v15,rows,deadline=70_000_000_000),[COOL+(260,),REJECT+(260,)])

    def test_first_window_and_legacy_follow_up(self):
        first = [([sample(30),sample(35),sample(40)], REJECT),
                 ([sample(40),sample(45)], ('ok',45,62000)),
                 ([sample(45),sample(50)], ('ok',50,62000)),
                 ([sample(50),sample(55)], COOL),
                 ([sample(50,ms=51000),sample(55,ms=57001)], COOL),
                 ([sample(55),sample(60),sample(65),sample(70)], REJECT),
                 ([sample(70),sample(75)], ('ok',75,62000)),
                 ([sample(75),sample(80)], ('ok',80,62000)),
                 ([sample(80),sample(85)], ('ok',85,62000)),
                 ([sample(80),sample(85,cpu=80000)], ('thermal',85,80000))]
        for version in (14,15):
            self.check(first,version=version,late=False)
        self.check([([sample(30),sample(35)],('ok',35,62000))],version=4,late=False)
        legacy = [([sample(50),sample(55)],REJECT),
                  ([sample(70),sample(75)],('ok',75,62000)),
                  ([sample(70),sample(75,cpu=80000),sample(80)],('ok',80,62000)),
                  ([sample(75),sample(80,ms=82000)],('ok',80,62000)),
                  ([sample(75,ms=75001),sample(80,ms=82001)],REJECT),
                  ([sample(75),sample(80,gpu=80000),sample(85)],REJECT)]
        for version in (4,14):
            self.check(legacy,version=version)



CALL = r"""
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <assert.h>
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define TB_APP_PHASES 1
#define TB_APP_SUITE 1
#define TB_APP_MTU 1
#define TB_APP_ORIENTATION 1
#define DISPATCH_TIME_NOW 0
struct Observation {
    unsigned t;
    struct { const char *state; unsigned callbacks; } path;
    struct { const char *state; } en0;
};
struct Outcome { const char *status; };
struct Suite { struct Outcome orientation; bool pass; };
static unsigned mode, busy, polls, waits, calls;
static bool suite_ok(const struct Suite *s) { return s->pass; }
static const char *qualify(struct Observation *s, bool late, uint64_t deadline) {
    assert(!polls++ && late && deadline==100);
    if (!mode) return "snapshot";
    s->t = TB_APP_EARLY_REPEAT ? 55 : 75;
    return NULL;
}
static unsigned dispatch_group_wait(int workers, int timeout) {
    assert(workers==1 && !timeout && !waits++ && !calls);
    return busy;
}
static void observe(struct Observation *s) {
    assert(!busy && waits==1 && !calls++ && s->t);
    s->path.state = mode==2 ? "invalid" : "unsatisfied";
    s->path.callbacks = mode==3 ? 0 : 1;
    s->en0.state = mode==4 ? "unavailable" : "present";
}
int main(void) {
    for (unsigned first=45;first<=85;first+=5)
    for (busy=0;busy<=1;++busy)
    for (mode=0;mode<=4;++mode)
    for (unsigned faults=0;faults<16;++faults) {
        struct { struct Observation first, late; struct Outcome mtu; } r = {0};
        r.first.t=first;
        r.mtu.status = faults&4 ? "failed" : "ok";
        struct Suite suite={{faults&8 ? "budget" : "ok"}, !(faults&2)};
        const char *status = faults&1 ? "path" : "ok";
        int workers = 1;
        uint64_t deadline=100;
        polls=waits=calls=0;
        /* ACTUAL */
        const unsigned attempt = !(faults&1) && first <= (TB_APP_EARLY_REPEAT ? 50 : 70);
        const unsigned allowed = attempt && mode && !busy;
        const char *want = faults&1 ? "path" : faults&2 ? "suite" : faults&4 ? "mtu" :
            faults&8 ? "orientation" : TB_APP_EARLY_REPEAT && !(allowed && mode==1) ? "repeat" : "ok";
        assert(!strcmp(status,want) && ok==!strcmp(want,"ok"));
        assert(polls==attempt && waits==(attempt && mode) && calls==allowed);
        assert(r.late.t==(allowed ? (TB_APP_EARLY_REPEAT ? 55 : 75) : 0));
    }
}
"""


class FollowUpInvocation(unittest.TestCase):
    def test_only_after_workers_drain_and_never_mask_errors(self):
        source = (TOOLS/'tb321fu-app27/TbApp27.m').read_text()
        start = source.index('#if TARGET_OS_IOS\n', source.index('extra = suiteData;'))
        end = source.index('        char first[', start)
        actual = source[start:end]
        self.assertIn('dispatch_group_wait', actual)
        code = CALL.replace('/* ACTUAL */', actual)
        cc = shutil.which('clang') or shutil.which('cc')
        if not cc:
            raise unittest.SkipTest('requires a host C compiler')
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp)
            env.pop('SDKROOT', None)
            for flag in (0, 1):
                with self.subTest(early=flag):
                    exe = Path(tmp)/f'call-{flag}'
                    subprocess.run([cc,'-Wall','-Wextra','-Werror','-std=c11','-O2',
                                    f'-DTB_APP_EARLY_REPEAT={flag}','-x','c','-','-o',exe],
                                   input=code, text=True, env=env, check=True, timeout=30)
                    subprocess.run([exe], check=True, timeout=5, cwd=tmp)


if __name__ == '__main__':
    unittest.main()
