# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline reader gates, key-loading failures and opt-in flag checks. No playback."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT/"tools/tb321fu-check27"
APP = ROOT/"tools/tb321fu-av27"
BUILD = runpy.run_path(str(APP/"build.py"))
OPTIONS = {name:True for name in ("local","hd","hd_hevc","idr","handoff","shared")}
DEFS = ["-DTB_AV_"+s+"=1" for s in ("LOCAL","HD89","HEVC90","IDR101","HANDOFF109","SHARED126")]
ENABLE = "-DTB_AV_ELIGIBILITY136=1"
SDK = sys.platform=="darwin" and shutil.which("xcrun")


class Configure(unittest.TestCase):
    def test_strict_dependency(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/"out"
            bad=[{"eligibility":v} for v in (1,0,None,"true",[])]
            bad.extend({k:v} for k in OPTIONS for v in (1,False))
            bad.extend([dict(sequence=True),dict(delivery=True)])
            for change in bad:
                opts=OPTIONS | {"eligibility":True} | change
                for name in ("build","build_executable"):
                    with self.subTest(change=change,name=name), self.assertRaises(ValueError):
                        BUILD[name](out,**opts)
            self.assertFalse(out.exists())
            cmd=[sys.executable,"-B",str(APP/"build.py"),"--output",out,"--eligibility",
                 "--hd","--hd-hevc","--idr","--handoff"]
            p=subprocess.run(cmd,capture_output=True,timeout=10)
            self.assertEqual(p.returncode,2)
            self.assertIn(b"--eligibility requires --shared",p.stderr)
            self.assertFalse(out.exists())

    def test_forward_only_when_explicit(self):
        build=BUILD["build"]
        with patch.dict(build.__globals__,build_executable=lambda p,**kw:kw):
            self.assertEqual(build("out",**OPTIONS),OPTIONS | dict(sequence=False,delivery=False))
            self.assertIs(build("out",**OPTIONS,eligibility=True)["eligibility"],True)


MOCK = r'''
#import "HD97.h"
#import <VideoToolbox/VTDecompressionSession.h>
#import <AVFoundation/AVFoundation.h>
#import <dispatch/dispatch.h>
#include <assert.h>
#include <stdio.h>
#undef assert
#define assert(e) do { if (!(e)) { fprintf(stderr,"bad line %d trial=%d calls=%u\n",__LINE__,trial,gateCalls); exit(1); } } while (0)

enum Trial { Loaded, Mixed, Rejected, Async, Late, Timeout, Invalidated, GetterThrows,
             StatusThrows, LoadThrows, Cancel, Hot, Outer, Close };
static enum Trial trial;
static uint64_t now136;
static unsigned supportCalls,gateCalls,rejectAt,requests[3],reads[3];
static AVKeyValueStatus status[3];
static dispatch_block_t pending[3];
static NSProcessInfoThermalState heat;
static Boolean hint136(CMVideoCodecType type) {
    assert(++supportCalls==1 && type==kCMVideoCodecType_HEVC);
    if (trial==Hot) heat=NSProcessInfoThermalStateSerious;
    return trial!=Loaded;
}
static long wait136(dispatch_semaphore_t signal,dispatch_time_t ignored) {
    (void)ignored;
    if (!dispatch_semaphore_wait(signal,DISPATCH_TIME_NOW)) return 0;
    now136+=5000000;
    if (trial==Late && now136==1150000000) pending[2]();
    return 1;
}
@interface Info136 : NSObject
+ (instancetype)processInfo;
@property(readonly) NSProcessInfoThermalState thermalState;
@end
@implementation Info136
+ (instancetype)processInfo { return [self new]; }
- (NSProcessInfoThermalState)thermalState { return heat; }
@end
#define VTIsHardwareDecodeSupported hint136
#define HD97NowNS() (now136)
#define NSProcessInfo Info136
#define dispatch_semaphore_wait wait136
#import "HD97Reader.m"
#undef NSProcessInfo

@interface Owner136 : NSObject
@property BOOL track;
@end
@implementation Owner136
- (unsigned)slot:(NSString *)key {
    if ([key isEqual:@"playable"]) return self.track?1:0;
    assert(self.track && [key isEqual:@"decodable"]);
    return 2;
}
- (AVKeyValueStatus)statusOfValueForKey:(NSString *)key error:(NSError **)error {
    assert(!error);
    unsigned i=[self slot:key];
    if (trial==StatusThrows && i==0) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    return status[i];
}
- (void)loadValuesAsynchronouslyForKeys:(NSArray *)keys completionHandler:(dispatch_block_t)handler {
    assert(keys.count==1 && handler);
    unsigned i=[self slot:keys[0]];
    assert(++requests[i]==1);
    if (trial==LoadThrows && i==0) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    if (trial==Timeout || trial==Outer || (trial==Late && i>0)) {
        pending[i]=handler;
        status[i]=AVKeyValueStatusLoaded; // no receipt yet: getters must not run
        return;
    }
    status[i]=(trial==Invalidated && i==1)?AVKeyValueStatusCancelled:AVKeyValueStatusLoaded;
    handler();
}
- (BOOL)isPlayable {
    unsigned i=self.track?1:0;
    assert(status[i]==AVKeyValueStatusLoaded && ++reads[i]==1);
    if (trial==GetterThrows && i==0) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
    return !i;
}
- (BOOL)isDecodable {
    assert(self.track && status[2]==AVKeyValueStatusLoaded && ++reads[2]==1);
    if (trial==Close) now136+=6000000000ull;
    return NO;
}
@end

static unsigned test(enum Trial m,unsigned reject) {
    trial=m; gateCalls=supportCalls=0; rejectAt=reject;
    heat=NSProcessInfoThermalStateNominal;
    now136=1000000000;
    for (unsigned i=0;i<3;++i) {
        status[i]=m==Loaded?AVKeyValueStatusLoaded:AVKeyValueStatusUnknown;
        requests[i]=reads[i]=0;
        pending[i]=nil;
    }
    if (m==Mixed) {
        status[0]=AVKeyValueStatusLoaded;
        status[1]=AVKeyValueStatusLoading;
        status[2]=AVKeyValueStatusFailed;
    }
    if (m==Rejected) status[0]=status[1]=status[2]=AVKeyValueStatusCancelled;
    @autoreleasepool {
        struct Read97 r={.status="format",.begin=now136,.deadline=now136+(m==Outer?5000000:6000000000ull)};
        Owner136 *a=[Owner136 new],*t=[Owner136 new];
        t.track=YES;
        BOOL ok=observe136(&r,^BOOL {return ++gateCalls!=rejectAt;},(id)a,(id)t);
        if (m==Hot || m==Cancel || m==Outer || m==Close) {
            assert(!ok && !r.eligibility);
            assert(!strcmp(r.status,m==Hot?"thermal":m==Cancel?"cancelled":"deadline"));
            if (m==Cancel) assert(gateCalls==rejectAt);
        } else {
            NSDictionary *d=r.eligibility;
            assert(ok && d.count==5 && supportCalls==1);
            assert(d[@"hevc"]==(m==Loaded?@NO:@YES));
            assert(d[@"asset"]==((m==Rejected||m==Timeout||m==GetterThrows||
                                   m==StatusThrows||m==LoadThrows)?NSNull.null:@YES));
            assert(d[@"track"]==((m==Rejected||m==Timeout||m==Late||m==Invalidated)?NSNull.null:@NO));
            assert(d[@"decodable"]==((m==Mixed||m==Rejected||m==Timeout||m==Late)?NSNull.null:@NO));
            assert([d[@"us"] unsignedLongLongValue]==((m==Timeout||m==Late)?150000:0));
            if (m==Loaded || m==Rejected) assert(!requests[0]&&!requests[1]&&!requests[2]);
            if (m==Mixed) assert(!requests[0]&&requests[1]&&!requests[2]);
            if (m==Timeout || m==Late) assert(!reads[1]&&!reads[2]);
        }
    }
    // Complete after the receipt consumer and gate have been destroyed.
    unsigned last=gateCalls;
    for (unsigned i=0;i<3;++i) {
        if (pending[i] && !(m==Late && i==2)) pending[i]();
        pending[i]=nil;
    }
    assert(last==gateCalls);
    return last;
}
int main(void) {
    @autoreleasepool {
        for (unsigned i=Loaded;i<=Close;++i) if (i!=Cancel) test(i,0);
        unsigned n=test(Async,0);
        for (unsigned i=1;i<=n;++i) test(Cancel,i);
        printf("eligible gates=%u\n",n);
    }
    return 0;
}
'''


@unittest.skipUnless(SDK,"requires Apple SDK")
class Native(unittest.TestCase):
    def test_loaded_missing_late_and_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            (work/"test.m").write_text(MOCK)
            env=dict(os.environ,TMPDIR=tmp+"/",CLANG_MODULE_CACHE_PATH=str(work/"cache"))
            env.pop("SDKROOT",None)
            cmd=["xcrun","--sdk","macosx","clang","-O2","-fblocks","-fobjc-arc","-fno-modules",
                 "-Werror","-Wall","-Wextra","-I",CHECK,*DEFS,ENABLE,work/"test.m",
                 "-framework","Foundation","-framework","AVFoundation","-framework","CoreMedia",
                 "-framework","CoreVideo","-o",work/"test"]
            subprocess.run(cmd,check=True,env=env,timeout=25)
            subprocess.run([work/"test"],check=True,env=env,timeout=10)

    def test_conditional_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj=Path(tmp)/"reader.o"
            for enabled in (False, True):
                flags=[ENABLE] if enabled else []
                subprocess.run(["xcrun","--sdk","iphoneos","clang","-target","arm64e-apple-ios27.0",
                                "-O2","-fblocks","-fobjc-arc","-Wall","-Wextra","-Werror",*DEFS,*flags,
                                "-c",CHECK/"HD97Reader.m","-o",obj],check=True,timeout=25)
                names=subprocess.check_output(["xcrun","nm","-u",obj],timeout=10).splitlines()
                self.assertEqual(b"_VTIsHardwareDecodeSupported" in names,enabled)
                self.assertFalse(any(name.startswith(b"_VTDecompression") for name in names))
                for key in (b"eligibility",b"decodable"):
                    self.assertEqual(key+b"\0" in obj.read_bytes(),enabled)

    def test_host_missing_movie(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/"worker"
            cmd=[sys.executable,"-B",APP/"build.py","--host","--hd","--hd-hevc","--idr",
                 "--handoff","--shared","--eligibility","--output",exe]
            subprocess.run(cmd,check=True,timeout=35)
            p=subprocess.run([exe,"--host-test"],capture_output=True,timeout=12)
            self.assertEqual(p.returncode,1)
            self.assertLessEqual(len(p.stdout),4096)
            self.assertEqual(p.stdout.count(b"\n"),1)
            row=json.loads(p.stdout)
            self.assertEqual([row[k] for k in ("version","platform","ok","status")],[14,"macos",False,"reader"])
            entry,=row["results"]
            self.assertIsNone(entry["reader"]["eligibility"])
            self.assertIs(entry["reader"]["tracks"],False)
            self.assertIsNone(entry["vt"])


if __name__=="__main__":
    unittest.main()
