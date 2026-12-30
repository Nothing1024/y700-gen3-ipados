# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App27 v16. Only the gate, sampler and JSON formatter run, with in-memory substitutes."""
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TOOLS = Path(__file__).resolve().parents[1]/'tools'
APP = TOOLS/'tb321fu-app27'
sample = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_repeat53.py')))['sample']
BUILD = runpy.run_path(str(APP/'build.py'))
OPTS = dict(suite=True, phases=True, mtu=True, text_steps=True, orientation=True, early_repeat=True)
EMPTY = [None]*5

# No I/O beyond stdin and stdout. The mock process clock and primary elapsed
# times have deliberately different origins.
HOST = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include "Thermal27.h"
#undef TARGET_OS_IOS
#define TARGET_OS_IOS MOCK_IOS
#define TB_APP_POWER_STATE 1
#define TB_APP_EARLY_REPEAT 1
#define TB_APP_TEXT_STEPS 1
struct Input {
    uint32_t length, delay, duration;
    int32_t thermal;
    uint32_t low, fault;
    uint8_t data[768];
};
static struct Input rows[114], *current;
static uint32_t count, reads, infos, thermals, lows, sleepFault;
static uint64_t now, previous;
#if MOCK_IOS
static uint64_t app_clock(clockid_t id) {
    assert(id==CLOCK_MONOTONIC);
    return now;
}
static int advance(unsigned us) {
    assert(us==250000);
    if (sleepFault==1) return -1;
    if (sleepFault==2) --now;
    else now += (uint64_t)us*1000-(sleepFault==3);
    return 0;
}
static int get_sample(const char *name, void *out, size_t *size, const void *change, size_t n) {
    assert(!strcmp(name,"kern.tb321fu.snapshot27") && out && size && *size==768 && !change && !n);
    assert(!previous || (now>=previous && now-previous>=250000000));
    previous=now;
    assert(reads < 114);
    current = reads < count ? rows+reads : NULL;
    ++reads;
    if (!current || !current->length) return -1;
    if (current->fault==4) --now;
    else now += current->delay;
    memcpy(out,current->data,768);
    *size=current->length;
    return 0;
}
@interface FakeInfo : NSObject
+ (instancetype)processInfo;
- (NSProcessInfoThermalState)thermalState;
- (BOOL)isLowPowerModeEnabled;
@end
@implementation FakeInfo
+ (instancetype)processInfo {
    ++infos;
    return current->fault==1 ? nil : [FakeInfo new];
}
- (NSProcessInfoThermalState)thermalState {
    ++thermals;
    if (current->fault==2) @throw [NSException exceptionWithName:@"thermal" reason:nil userInfo:nil];
    return (NSProcessInfoThermalState)current->thermal;
}
- (BOOL)isLowPowerModeEnabled {
    ++lows;
    if (current->fault==3) @throw [NSException exceptionWithName:@"low" reason:nil userInfo:nil];
    if (current->fault==5) --now;
    else now += current->duration;
    return current->low != 0;
}
@end
#define NSProcessInfo FakeInfo
#define sysctlbyname get_sample
#define clock_gettime_nsec_np app_clock
#define usleep advance
#define dispatch_group_wait(workers, timeout) (workers)
struct Observation { unsigned t,cpu; struct TbSample anchor; };
// QUALIFY
#endif
#include "AppPowerState56.h"
int main(void) {
    (void)tb_sample; (void)tb_fresh; (void)tb_cool;
    (void)current; (void)sleepFault; (void)now; (void)previous;
    uint32_t args[6];
    while (fread(args,sizeof args,1,stdin)==1) @autoreleasepool {
        count=args[0]+2;
        assert(count<=114 && fread(rows,sizeof *rows,count,stdin)==count);
        reads=infos=thermals=lows=0;
#if MOCK_IOS
        previous=0; sleepFault=0;
        now=120000000000000ull;
        struct { struct Observation late; } r={0};
        assert(!qualify(&r.late,true,now+65000000000ull));
        assert(reads==2 && r.late.t==55 && r.late.anchor.t==55 &&
               r.late.anchor.samples==550 && r.late.anchor.elapsed==55000);
        r.late.t=args[2];
        const unsigned workers=args[3];
        sleepFault=args[4];
        const uint64_t deadline=now+args[5]*1000000ull;
#endif
        const char *status=args[1] ? "repeat" : "ok";
        char suiteData[1024]=",\"original\":1";
        const char *extra=suiteData;
        // ACTUAL
        char tiny[12];
        assert(!app_power_fields(tiny,sizeof tiny,suiteData,power));
        assert(ok==!args[1] && infos<=5 && thermals<=infos && lows<=thermals);
        printf("{\"ok\":%d,\"reads\":%u,\"info\":%u,\"thermal\":%u,\"low\":%u%s}\n",
               ok,reads-2*MOCK_IOS,infos,thermals,lows,extra);
    }
}
"""


def packet(t, *, delay=0, duration=1001, thermal=0, low=0, fault=0, raw=None, **kwargs):
    if raw is None:
        raw = sample(t, **kwargs)
    return struct.pack('<IIIiII768s', len(raw),delay,duration,thermal,low,fault,raw)


def case(*rows, status=0, late=55, busy=0, sleep=0, ms=65000):
    return (struct.pack('<6I',len(rows),status,late,busy,sleep,ms) +
            packet(50)+packet(55)+b''.join(rows))


def compile_stub(folder, ios):
    src = (APP/'TbApp27.m').read_text()
    gate = src[src.index('static const char *qualify('):src.index('static bool publish_once(')]
    actual = src[src.index('const bool ok = !strcmp(status, "ok");'):src.index('char first[320]')]
    code = HOST.replace('// QUALIFY',gate).replace('// ACTUAL',actual)
    env = dict(os.environ, HOME=str(folder),TMPDIR=str(folder),CLANG_MODULE_CACHE_PATH=str(folder/'cache'))
    env.pop('SDKROOT',None)
    exe = folder/f'sampler-{ios}'
    subprocess.run(['xcrun','--sdk','macosx','clang','-std=gnu11','-x','objective-c','-',
                    '-Wall','-Wextra','-Werror','-fobjc-arc','-fno-modules','-O1',
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',
                    '-I',APP,'-I',TOOLS/'tb321fu-gpu27',f'-DMOCK_IOS={ios}',
                    '-framework','Foundation','-lz','-o',exe],
                   env=env, text=True,input=code,timeout=30,check=True)
    names = subprocess.check_output(['xcrun','nm','-uj',exe], env=env,timeout=10)
    libs = subprocess.check_output(['xcrun','otool','-L',exe], env=env,timeout=10)
    assert not any(tag in names for tag in (b'_sysctlbyname',b'$_NSProcessInfo',b'_nw_',b'_socket',
                                             b'_getifaddrs',b'_connect',b'_Audio'))
    assert not any(tag in libs for tag in (b'Network.framework', b'AudioToolbox.framework'))
    return exe


@unittest.skipUnless(sys.platform=='darwin','requires Mac Foundation for the local doubles')
class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.ios = compile_stub(Path(tmp.name),1)
        cls.mac = compile_stub(Path(tmp.name),0)

    def check(self, *cases, mac=False):
        exe = self.mac if mac else self.ios
        env = dict(os.environ, HOME=str(exe.parent),TMPDIR=str(exe.parent))
        data = subprocess.check_output([exe],input=b''.join(cases),env=env,cwd=exe.parent,timeout=10)
        reports = [json.loads(line) for line in data.splitlines()]
        self.assertEqual(len(reports),len(cases))
        for r in reports:
            self.assertEqual(r['original'],1)
            self.assertEqual(len(r['power_state']),5)
        return reports

    def test_full_clock_hot_and_throttled(self):
        rows = []
        want = []
        for i,t in enumerate(range(60,81,5)):
            # The test permits observation only. No workload gate is loosened.
            row = packet(t,ms=t*1000+2000,cpu=150000-i,gpu=100000+i,limit=1,critical=1,
                         speed=1+i,thermal=i%4,low=i%2,duration=1000+i)
            rows += [row]*20
            want.append([t,t*1000+2000,150000-i,100000+i,1+i,i%4,i%2,1+int(i>0)])
        r, = self.check(case(*rows))
        self.assertEqual(r['power_state'],want)
        self.assertEqual((r['info'],r['thermal'],r['low'],r['reads'],r['ok']),(5,5,5,82,1))

    def test_only_on_original_success(self):
        p = packet(60)
        cases = [case(p,p,status=1),case(p,p,late=0),case(p,p,late=75),case(p,p,busy=1)]
        for r in self.check(*cases)+self.check(case(p,p),mac=True):
            self.assertEqual((r['power_state'],r['reads'],r['info']),(EMPTY,0,0))

    def test_crossing_failed_confirmation_and_no_retry(self):
        a,b,c,end = packet(60),packet(65),packet(80),packet(85)
        corrupt = bytearray(sample(60))
        corrupt[252] ^= 1
        bad = [packet(60,raw=bytes(corrupt)),packet(60,raw=b''),packet(60,raw=sample(60)[:-1]),
               packet(60,raw=sample(60)+b'x'),packet(60,ms=60001),packet(60,change=(1,62,0)),
               packet(60,change=(2,62,0)),packet(60,change=(2,4,73)),packet(60,speed=99)]
        for r in self.check(*(case(a,x,a,a,end) for x in bad)):
            self.assertEqual((r['power_state'],r['info'],r['ok']),(EMPTY,1,1))
        r, = self.check(case(a,b,b,c,c))
        self.assertEqual([v[0] if v else None for v in r['power_state']],[None,65,None,None,80])
        self.assertEqual(r['info'],3)

    def test_snapshot_ranges(self):
        bad = [dict(cpu=0),dict(cpu=150001),dict(gpu=0),dict(gpu=-1),dict(gpu=150001),
               dict(speed=0),dict(speed=101),dict(valid=2),dict(ms=59999),dict(ms=62001),
               dict(count=550),dict(count=549),dict(change=(1,48,1)),dict(change=(1,14,2))]
        for r in self.check(*(case(packet(60,**x),packet(85)) for x in bad)):
            self.assertEqual((r['power_state'],r['info'],r['ok']),(EMPTY,0,1))
        p = packet(80,ms=82001)
        self.assertEqual(self.check(case(p,p))[0]['power_state'],EMPTY)
        p = packet(80,ms=82000,cpu=1,gpu=1,speed=100,duration=250000000)
        self.assertEqual(self.check(case(p,p))[0]['power_state'][-1],[80,82000,1,1,100,0,0,250000])

    def test_query_failures_and_deadline(self):
        end = packet(85)
        inputs = [dict(thermal=-1),dict(thermal=4),dict(duration=0),dict(duration=250000001)]
        inputs += [dict(fault=i) for i in range(1,6)]
        for r in self.check(*(case(packet(60,**x),packet(60),packet(60),end) for x in inputs)):
            self.assertEqual((r['power_state'],r['ok']),(EMPTY,1))
            self.assertLessEqual(r['info'],1)
        p = packet(60,duration=1000000)
        rows = self.check(*(case(p,p,ms=ms) for ms in (0,250,251,501,502)))
        self.assertEqual([r['reads'] for r in rows],[0,0,1,1,2])
        self.assertTrue(all(r['power_state']==EMPTY for r in rows[:4]))
        self.assertEqual(rows[-1]['power_state'][0][-1],1000)
        self.assertEqual(self.check(case(packet(60,delay=250000001),p,end))[0]['info'],0)
        for r in self.check(*(case(p,p,sleep=i) for i in (1,2,3))):
            self.assertEqual((r['power_state'],r['reads']),(EMPTY,0))

    def test_poll_limit_and_last_unconfirmed(self):
        idle = [packet(55)]*110
        a = packet(80)
        r,s = self.check(case(*idle,a,a),case(*idle,packet(55),a))
        self.assertEqual((r['reads'],s['reads']),(112,112))
        self.assertIsNotNone(r['power_state'][-1])
        self.assertEqual((s['info'],s['power_state']),(1,EMPTY))


class PowerBuild(unittest.TestCase):
    def test_only_v15_plus_explicit_power_flag(self):
        build = BUILD['build']
        with tempfile.TemporaryDirectory() as td:
            fn = Mock()
            with patch.dict(build.__globals__,build_executable=fn):
                dest = build(td,**OPTS,power_state=True)
            fn.assert_called_once_with(dest,**OPTS,power_state=True)
            bad = [{x:False} for x in OPTS]+[{x:1} for x in OPTS]
            bad += [{x:True} for x in ('pcm','rate','text_timing','planar','resume')]
            bad += [dict(power_state=1),dict(power_state=None)]
            for change in bad:
                opts = OPTS | dict(power_state=True) | change
                for f in (build,BUILD['build_executable']):
                    with self.subTest(change=change), self.assertRaises(ValueError), patch(
                            'subprocess.run',side_effect=AssertionError):
                        f(td,**opts)
            result = subprocess.run([sys.executable,'-B',APP/'build.py','--power-state','--host',
                                     '--output',Path(td)/'unused'], capture_output=True,timeout=5)
            self.assertEqual(result.returncode,2)
            self.assertIn(b'--power-state requires --early-repeat',result.stderr)


if __name__ == '__main__':
    unittest.main()
