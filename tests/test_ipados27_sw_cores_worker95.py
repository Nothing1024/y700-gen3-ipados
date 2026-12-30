# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run v4/v5 against synthetic clocks, codec, planes and CPU observations only."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

V4 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_sw_cost_worker94.py')))
PICKS = (1,4,8,16,24,30)


def fixture(td):
    V4['materialize'](td)
    driver = td/'worker.c'
    source = driver.read_text()
    for old,new in (
        ('mode=atoi(argv[1]);', '''mode=atoi(argv[1]);
    stop=atoi(getenv("STOP")); mixed=atoi(getenv("MIXED"));
    delay16=atoi(getenv("DELAY16"));'''),
        ('r[i].stage="snapshot";', '''r[i].stage="snapshot";
#if TB_SWDECODE_CORES95
            memcpy(r[i].cores,"777777",6);
#endif
            '''),
        ('assert(rc==(mode>=8));','assert(rc==(mode>=8 || stop));'),
        ('if (mode<8) assert(cpu_calls==6);','if (!stop && mode<8) assert(cpu_calls==6);'),
    ):
        if source.count(old)!=1:
            raise ValueError('Update the synthetic v4 driver replacement')
        source=source.replace(old,new)
    driver.write_text(r'''
#define _DARWIN_C_SOURCE
#include <pthread.h>
static int stop, mixed, delay16;
#if TB_SWDECODE_CORES95
static int query(size_t *);
#define pthread_cpu_number_np query
#endif
''' + source + r'''
#if TB_SWDECODE_CORES95
static int query(size_t *out) {
    static const unsigned checkpoint[]={1,4,8,16,24,30};
    static unsigned calls;
    const unsigned i=calls++;
    assert(i<12 && ctx.n==checkpoint[i%6]);
    // Before unref, but after the prefix's CPU clock on the sixteenth frame.
    assert(cpu_calls==(i<6 ? 1 : 4)+(ctx.n>=16));
    if (!delay16 || ctx.n==16) tick+=100000;
    if (calls==(unsigned)stop) tick=LIMIT;
    if (mixed) {
        if (i==0) { *out=2; return EINVAL; }
        if (i==1) { *out=8; return 0; }
        if (i==2) { *out=SIZE_MAX; return 0; }
        if (i==3) return 0;  // no output
        if (i==9) return EPERM;
    }
    *out=i%8;
    return 0;
}
#endif
''')


@unittest.skipUnless(sys.platform=='darwin' and os.uname().machine=='arm64','requires arm64 macOS')
class Cores95(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        cls.td=Path(d.name)
        cls.env=dict(os.environ,HOME=d.name,TMPDIR=d.name,CLANG_MODULE_CACHE_PATH=d.name+'/modules')
        cls.env.pop('SDKROOT',None)
        fixture(cls.td)
        cls.cc=['xcrun','--sdk','macosx','clang','-std=c17','-Wall','-Wextra','-Werror','-O2',
                '-fno-modules','-mcpu=generic','-march=armv8-a+nolse','-I',d.name,'worker.c']
        cls.flags=['-DTB_SWDECODE_'+k+'=1' for k in V4['FEATURES']]
        for version in (4,5):
            args=['-DTB_SWDECODE_CORES95=1','-fsanitize=address,undefined',
                  '-fno-sanitize-recover=all'] if version==5 else []
            exe=cls.td/str(version)
            subprocess.run([*cls.cc,*cls.flags,*args,'-o',exe],check=True,cwd=cls.td,env=cls.env,timeout=25)
            imports=subprocess.check_output(['nm','-u',exe],cwd=cls.td,env=cls.env,text=True,timeout=5)
            for symbol in ('_pthread_cpu_number_np','_task_info','_avcodec_','_sysctl','_socket','_alarm'):
                if symbol in imports:
                    raise AssertionError('unexpected import '+symbol)

    def run_worker(self,mode=0,*,stop=0,mixed=False,version=5,delay16=False):
        raw=subprocess.check_output([self.td/str(version),str(mode)],cwd=self.td,timeout=8,
                                    env=dict(self.env,STOP=str(stop),MIXED=str(int(mixed)),
                                             DELAY16=str(int(delay16))))
        self.assertLessEqual(len(raw),4096)
        lines=raw.splitlines(keepends=True)
        rows=list(map(json.loads,lines))
        if mode!=19:
            self.assertEqual(rows[0]['step'],'cores' if version==5 else 'cost')
        if mode==18:
            self.assertFalse(any('platform' in r or 'cores' in r for r in rows))
            return
        terminal=rows.pop()
        self.assertLess(len(lines[-1]),1200)
        self.assertEqual(terminal['version'],version)
        if version==5:
            self.assertEqual(list(terminal)[-2:],['prep_us','cores'])
            self.assertRegex(terminal['cores'],r'^[0-7?.]{12}\Z')
            for i,c in enumerate(terminal['clips']):
                for j,n in enumerate(PICKS):
                    self.assertEqual(terminal['cores'][6*i+j]=='.',c['frames']<n)
        else:
            self.assertNotIn('cores',terminal)
        return rows,terminal,len(raw)

    def test_positions_and_clock_scope(self):
        before,a,_=self.run_worker(version=4)
        after,b,_=self.run_worker()
        self.assertEqual(b['cores'],'012345670123')
        self.assertEqual([r['step'] for r in before[1:]], [r['step'] for r in after[1:]])
        self.assertEqual(a['prep_us'],b['prep_us'])
        for x,y in zip(a['clips'],b['clips'],strict=True):
            # Exactly 100 us per stub call, half of that on the synthetic thread clock.
            self.assertEqual([v-u for u,v in zip(x['frame_end_us'],y['frame_end_us'],strict=True)],
                             [100*sum(p<n for p in PICKS) for n in range(1,31)])
            self.assertEqual(y['elapsed_us']-x['elapsed_us'],600)
            for key,extra in [('prefix16_us',150),('cost_us',300)]:
                self.assertEqual(y[key][:3],x[key][:3])
                self.assertEqual(y[key][3]-x[key][3],extra)
        _,bad,_=self.run_worker(mixed=True)
        self.assertEqual(bad['cores'],'????45670?23')
        self.assertEqual(bad['clips'],b['clips'])

    def test_frame16_query_delay_is_outside_prefix(self):
        _,a,_=self.run_worker(version=4)
        _,b,_=self.run_worker(delay16=True)
        for x,y in zip(a['clips'],b['clips'],strict=True):
            self.assertEqual(x['prefix16_us'],y['prefix16_us'])
            self.assertEqual(x['frame_end_us'][:16],y['frame_end_us'][:16])
            self.assertEqual([t+100 for t in x['frame_end_us'][16:]],y['frame_end_us'][16:])
            self.assertEqual(y['elapsed_us']-x['elapsed_us'],100)
            self.assertEqual(x['cost_us'][:3],y['cost_us'][:3])
            self.assertEqual(y['cost_us'][3]-x['cost_us'][3],50)

    def test_all_shutdown_points(self):
        for n in range(1,13):
            with self.subTest(n=n):
                _,r,_=self.run_worker(stop=n)
                self.assertEqual(r['cores'],'012345670123'[:n]+'.'*(12-n))
                self.assertEqual(r['status'],'timeout')
                self.assertFalse(r['ok'])
                self.assertEqual(r['clips'][(n-1)//6]['frames'],PICKS[(n-1)%6])

    def test_skips_failed_checks_and_interruption(self):
        for mode in (8,9,10,11,12,13,14,15,16,17):
            with self.subTest(mode=mode):
                _,r,_=self.run_worker(mode)
                self.assertFalse(r['ok'])
                self.assertTrue(r['cores'].endswith('......'))
        self.run_worker(18)

    def test_maximal_independent_widths(self):
        _,r,n=self.run_worker(19)
        self.assertEqual(r['cores'],'7'*12)
        self.assertEqual(n+1,1196)  # macos -> ipados, LF included
        self.assertLess(n+1,1200)
        self.assertLessEqual(n+1+8*155+15*107,4096)

    def test_requires_cost(self):
        for flags in ([f for f in self.flags if 'COST94' not in f]+['-DTB_SWDECODE_CORES95=1'],
                      self.flags+['-DTB_SWDECODE_CORES95=2']):
            result=subprocess.run([*self.cc,*flags,'-fsyntax-only'],cwd=self.td,env=self.env,
                                  capture_output=True,timeout=15)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'Logical CPU observations require',result.stderr)


if __name__=='__main__':
    unittest.main()
