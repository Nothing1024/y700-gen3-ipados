# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v21 retains v20 and adds two anonymous, non-atomic observations. No real media."""
from copy import deepcopy
from pathlib import Path
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
AV = TESTS.parent / "tools/tb321fu-av27"
PORT = runpy.run_path(str(TESTS/"test_ipados27_av_port_protocol229.py"))
PROTO = runpy.run_path(str(AV/"protocol.py"))
BUILD = runpy.run_path(str(AV/"build.py"))
OPTIONS = dict.fromkeys("local hd hd_hevc idr handoff shared eligibility main720 surface185 "
                        "wait215 async215 port227 record227".split(), True)
MAX = 2**32 - 1


def sample(stage="ok"):
    obj = dict(PORT["report"](stage), version=21)
    if obj["results"]:
        obj["results"][0]["sync271"] = ([None, None] if stage == "reader" else
                                         [[0]*12, [5, 3, 9, 4, 0, 1, 8, 7, 1, 1, 0, 0]])
    return obj


class Sync271(unittest.TestCase):
    def check(self, obj, valid=True):
        blob = PORT["line"](obj)
        if valid:
            self.assertEqual(PROTO["parse_av"](blob), obj)
        else:
            with self.assertRaises(ValueError):
                PROTO["parse_av"](blob)

    def classify(self, pair, handoff, valid):
        self.assertIs(PROTO["sync271_valid"](pair, handoff), valid)
        for stage in ("ok", "vt"):
            obj = sample(stage)
            obj["results"][0].update(sync271=pair, handoff=handoff)
            if not valid and stage == "ok":
                obj.update(status="counters", ok=False)
            self.check(obj)
            for other in {"ok", "vt", "counters"} - {obj["status"]}:
                self.check(dict(obj, status=other, ok=other == "ok"), False)

    def test_strict_build_options(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda path, **kw: kw):
            self.assertNotIn("sync271", build(".", **OPTIONS))
            self.assertIs(build(".", **OPTIONS, sync271=True)["sync271"], True)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/"check"
            with patch.object(subprocess, "run", side_effect=AssertionError("Unexpected compiler call")):
                for bad in (1, 0, None, "1", [], {}):
                    with self.assertRaises(ValueError):
                        build(out, **OPTIONS, sync271=bad)
                for key in OPTIONS:
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        build(out, **dict(OPTIONS, **{key: False}), sync271=True)
                for key in ("sequence", "delivery"):
                    with self.assertRaises(ValueError):
                        build(out, **OPTIONS, sync271=True, **{key: True})
            invalid = subprocess.run([sys.executable, "-B", AV/"build.py", "--host", "--sync271",
                                      "--output", out], capture_output=True, timeout=10)
            self.assertEqual(invalid.returncode, 2)
            self.assertIn(b"--sync271 requires --record227", invalid.stderr)
            self.assertFalse(out.exists())

            def capture(cmd, **kwargs):
                self.assertEqual(cmd[:4], ["xcrun", "--sdk", "macosx", "clang"])
                self.assertNotIn("SDKROOT", kwargs["env"])
                Path(cmd[-1]).touch()
            with patch.object(subprocess, "run", side_effect=capture) as mock:
                for on in (False, True):
                    BUILD["build_executable"](out, host=True, **OPTIONS, sync271=on)
                    args = mock.call_args[0][0]
                    self.assertEqual(args.count("-DTB_AV_SYNC271=1"), int(on))
                    self.assertIn("-DTB_AV_RECORD227=1", args)

    def test_version_isolation_no_work_and_reader(self):
        for status in ("ok", "vt", "reader", "counters", "timeout", "snapshot", "thermal", "reader_exception"):
            obj = sample(status)
            self.check(obj)
            self.check(dict(obj, sync271=[None, None]), False)
            if obj["results"]:
                for version in (18, 19, 20):
                    self.check(dict(obj, version=version), False)
                del obj["results"][0]["sync271"]
                self.check(obj, False)
                self.check(dict(obj, version=20))
        for key, value in (("sync271", [None, [0]*12]), ("sync271", [[0]*12, None]),
                           ("handoff", [[[0]*22, None], [None, None]])):
            obj = sample("reader")
            obj["results"][0][key] = value
            self.check(obj, False)
        obj = sample("ok")
        for field, value in (("async_requested", False), ("callback", -12911), ("images", 0),
                             ("wait", -1), ("matched", False), ("crc", 0)):
            bad = deepcopy(obj)
            bad["results"][0]["vt"][field] = value
            self.check(bad, False)
        raw = PORT["line"](obj)
        self.assertLess(len(raw), 4096)
        with self.assertRaises(ValueError):
            PROTO["parse_av"](raw.replace(b'"sync271":', b'"sync271":null,"sync271":'))

    def test_observation_independent_of_vt(self):
        row = sample()["results"][0]
        pair, handoff = row["sync271"], row["handoff"]
        for mask in range(64):
            p, h = deepcopy(pair), deepcopy(handoff)
            for i in range(6):
                if mask & (1 << i):
                    if i < 2:
                        p[i] = None
                    else:
                        h[(i-2)//2][i % 2] = None
            self.classify(p, h, not mask)
        for at in range(2):
            p = deepcopy(pair)
            p[at][11] += 1
            self.classify(p, handoff, False)
            h = deepcopy(handoff)
            h[at][1][1] += 1
            self.classify(pair, h, False)
        for at in (9, 10, 11):
            p = [[0]*12, [MAX]*9 + [0]*3]
            p[1][at] = 1
            self.classify(p, handoff, True)
        for index in range(12):
            p = [[2]*12, [2]*12]
            p[1][index] = 1
            if index >= 9:
                p[1][9+(index-8)%3] += 1  # keep the direct sum equal
            self.classify(p, [[[6]*22, [6]*8] for _ in range(2)], False)
        self.classify([[MAX]*9 + [MAX, 0, 0] for _ in range(2)],
                      [[[MAX]*22, [MAX]*8] for _ in range(2)], True)
        self.classify([[0]*12, [0]*9 + [MAX, 1, 1]], handoff, False)  # sum must not wrap
        self.classify([[0]*12, [0]*12], [[[0]*22, [0]*8] for _ in range(2)], True)

    def test_malformed_even_when_incomplete(self):
        for bad in [None, (), {}, True, [None], [None]*3, [[0]*11, None], [None, [0]*13],
                    *[[None, [0]*11 + [v]] for v in (True, False, -1, MAX+1, 0., None, "1", {}, [])]]:
            obj = sample("vt")
            row = obj["results"][0]
            row["handoff"][0][0] = None
            row["sync271"] = bad
            with self.assertRaises(ValueError):
                PROTO["sync271_valid"](bad, row["handoff"])
            self.check(obj, False)
        with self.assertRaises(ValueError):
            PROTO["sync271_valid"]([None, None], [[None, None], [None, [True]*8]])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "Apple SDK required")
    def test_synthetic_worker(self):
        old = runpy.run_path(str(TESTS/"test_ipados27_av_idr_worker101.py"))
        prefix = old["HARNESS"].split("#define main unused_cli", 1)[0]
        defs = ["-DTB_AV_" + m + "=1" for m in ("HANDOFF109", "SHARED126", "ELIGIBILITY136",
                "MAIN720145", "SURFACE185", "WAIT215", "ASYNC215", "PORT227", "RECORD227", "SYNC271")]
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=tmp+"/cache")
            env.pop("SDKROOT", None)
            out = Path(tmp)/"worker"
            cmd = ["xcrun", "--sdk", "macosx", "clang", *old["COMMON"], *defs, "-I", AV,
                   "-I", AV.parent/"tb321fu-check27", "-x", "objective-c", "-",
                   "-framework", "Foundation", "-framework", "CoreFoundation", "-o", out]
            subprocess.run(cmd, input=prefix+WORKER, text=True, cwd=tmp, env=env, timeout=30, check=True)
            cases = [sample(s)["results"][0] for s in ("ok", "vt", "reader")]
            lines = subprocess.check_output([out], input=json.dumps(cases).encode("ascii"),
                                            cwd=tmp, env=env, timeout=8).splitlines(keepends=True)
        self.assertEqual(len(lines), 70)
        for raw in lines:
            self.assertLess(len(raw), 4096)
            obj = json.loads(raw)
            self.assertEqual((obj["version"], obj["platform"]), (21, "macos"))
            # Feed the parser a separate simulated tablet envelope, never accept the Mac one.
            with self.assertRaises(ValueError):
                PROTO["parse_av"](raw)
            self.check(dict(obj, platform="ipados"))
        row = json.loads(lines[0])["results"][0]
        self.assertEqual(row["sync271"], [list(range(1+p, 10+p))+[p, 0, 0] for p in (0, 1)])
        self.assertEqual(json.loads(lines[1])["results"][0]["sync271"], [None, None])


WORKER = r'''
enum Fault { Normal, Missing, Short, Long, Fall, Skew, Overflow, Hot, Lost, LateGate, Reverse };
static enum Fault fault;
static unsigned where, query, gates;
static NSArray *fixtures;
static uint64_t now_ns(void);
@interface Heat : NSObject
+ (instancetype)processInfo;
@property(readonly) NSProcessInfoThermalState thermalState;
@end
@implementation Heat
+ (instancetype)processInfo { return [self new]; }
- (NSProcessInfoThermalState)thermalState {
    return fault==Hot && gates==where ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateFair;
}
@end
static int sampleRead(const char *name, void *dst, size_t *size, const void *newp, size_t n) {
    static const char *const keys[]={"kern.tb321fu.vtdelivery27","kern.tb321fu.vtraster27","kern.tb321fu.vtsync27"};
    static const unsigned widths[]={96,32,48};
    unsigned p=query/3, col=query%3;
    CHECK(query<6 && gates==3+7*p+2*col && calls==p && !drops);
    CHECK(!newp && !n && !strcmp(name,keys[col]) && *size==widths[col]);
    uint32_t *v=dst;
    memset(v,0,*size);
    unsigned direct=fault==Fall && where>=9 ? 1 : p;
    if (col!=2) v[col ? 0 : 7]=direct;
    else {
        for (unsigned i=0;i<9;++i) v[i]=1+i+p;
        v[9]=direct;
        if (fault==Skew && p==where) ++v[10];
        if (fault==Fall && p && where<9) v[where]=0;
        if (fault==Fall && where>=9) {v[9]=0; v[9+(where-9+p)%3]=1;}
        if (fault==Overflow && p) {v[9]=UINT32_MAX; v[10]=v[11]=1;}
    }
    bool hit=query++==where;
    if (hit && fault==Short) *size-=4;
    if (hit && fault==Long) *size+=4;
    tick+=1111111;
    return hit && fault==Missing ? -1 : 0;
}
#pragma push_macro("TARGET_OS_IOS")
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define sysctlbyname sampleRead
#define NSProcessInfo Heat
#include "AvHandoff109.h"
#include "AvSync271.h"
#undef NSProcessInfo
#undef sysctlbyname
#pragma pop_macro("TARGET_OS_IOS")
#define main unused_cli
#define CFRelease drop
#define clock_gettime_nsec_np fake_clock
#include "TbAvHD89.m"
#undef clock_gettime_nsec_np
#undef CFRelease
#undef main
BOOL HD97PortCanPublish227(void) {return YES;}
static CMSampleBufferRef token(void) {return (CMSampleBufferRef)CFDataCreate(NULL,NULL,0);}
CMSampleBufferRef HD97CopyIDR(uint64_t end, HD97Gate gate, NSDictionary **facts) {
    CHECK(end==limit && !reads++ && gate());
    tick+=1234999;
    *facts=fixtures[trial==BadPacket ? 2 : 0][@"reader"];
    return borrowed=trial==BadPacket ? NULL : token();
}
CMSampleBufferRef HD97CopyVTImage(CMSampleBufferRef packet, uint64_t end, HD97Gate gate, NSDictionary **facts) {
    CHECK(packet && packet==borrowed && query==3 && !drops && !calls++ && end==limit && gate());
    tick+=2745001;
    *facts=fixtures[trial==Good ? 0 : 1][@"vt"];
    return trial==Good ? token() : NULL;
}
static void one(enum Trial kind, enum Fault f, unsigned at, unsigned count, const char *wanted) {
    trial=kind; fault=f; where=at; gates=query=drops=reads=calls=0; borrowed=NULL;
    tick=23456789; limit=tick+6000000000ull;
    NSDictionary *row=nil;
    const char *result=read_idr(limit,^BOOL {
        if (++gates==where) {
            if (fault==Lost) return NO;
            if (fault==LateGate) tick=limit;
            if (fault==Reverse) --tick;
        }
        return YES;
    },&row);
    CHECK(!strcmp(result,wanted) && query==count && reads==1 && calls<=1);
    CHECK(drops==(unsigned)(!!borrowed)+(unsigned)(calls && trial==Good));
    if (f>=Hot) CHECK(!row);
    else CHECK(row && [row[@"reader_us"] unsignedIntValue]==1234 &&
               [row[@"vt_us"] unsignedIntValue]==(trial==BadPacket ? 0u : 2745u));
    NSData *line=encode((struct Gate){45,65000},result,row);
    CHECK(line.length && line.length<4096 && fwrite(line.bytes,1,line.length,stdout)==line.length);
}
int main(void) { @autoreleasepool {
    char buf[8192]; size_t n=fread(buf,1,sizeof buf,stdin);
    fixtures=[NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:buf length:n] options:0 error:nil];
    CHECK(fixtures.count==3);
    one(Good,Normal,0,6,"ok");
    one(BadPacket,Normal,0,0,"reader");
    one(EmptyImage,Normal,0,6,"vt");
    for (unsigned f=Missing;f<=Long;f++) for (unsigned i=0;i<6;i++) {
        one(Good,f,i,6,"counters");
        one(EmptyImage,f,i,6,"vt");
    }
    for (unsigned i=0;i<12;i++) one(Good,Fall,i,6,"counters");
    for (unsigned i=0;i<2;i++) one(Good,Skew,i,6,"counters");
    one(Good,Overflow,0,6,"counters");
    for (unsigned p=0;p<2;p++) for (unsigned post=0;post<2;post++) {
        unsigned g=7+p*7+post, n=2+p*3+post;
        one(Good,Hot,g,n,"thermal"); one(Good,Lost,g,n,"snapshot");
        one(Good,LateGate,g,n,"timeout"); one(Good,Reverse,g,n,"timeout");
    }
    return 0;
}}
'''


if __name__ == "__main__":
    unittest.main()
