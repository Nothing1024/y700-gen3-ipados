# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One-shot worker with synthetic handles and time. Never opens media or a decoder."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
AV = TOOLS / 'tb321fu-av27'
CHECK = TOOLS / 'tb321fu-check27'
COMMON = ['-fobjc-arc', '-fobjc-arc-exceptions', '-fblocks', '-O2', '-Wall', '-Wextra', '-Werror',
          '-DTB_AV_LOCAL=1', '-DTB_AV_HD89=1', '-DTB_AV_HEVC90=1', '-DTB_AV_IDR101=1']

HARNESS = r'''
#import "HD97.h"
#include <stdatomic.h>

enum Trial {
    Good, HardwareUnknown, BadPacket, EmptyImage, FailedCRC, Grouped,
    ReadDeadline, ReadHeat, ReadCancelled, ReadException, ReadInvalid, ReadNoObject,
    GateBeforeVT, AfterVT, Expired, Backwards, ZeroDuration, LastTick,
    VTClock, VTException, WorkerThread, PixelHeat, PixelDeadline, PixelCancelled,
    PixelException, PixelMissing, VTNoObject, VTEarlyReturn, AfterRelease, ThrowVT
};
static enum Trial trial;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"case %d line %d: %s\n",trial,__LINE__,#x); exit(2); } } while (0)
static _Atomic uint64_t tick;
static uint64_t limit;
static unsigned reads, calls, drops;
static CMSampleBufferRef borrowed;
static uint64_t fake_clock(clockid_t id) {
    CHECK(id == CLOCK_MONOTONIC_RAW);
    return tick;
}
static void drop(CFTypeRef p) {
    ++drops;
    if (trial == AfterRelease) tick = limit;
    CFRelease(p);
}
#define main unused_cli
#define CFRelease drop
#define clock_gettime_nsec_np fake_clock
#import "TbAvHD89.m"
#undef clock_gettime_nsec_np
#undef CFRelease
#undef main

static CMSampleBufferRef token(void) {
    // A retained token with no payload. The worker may only pass it through and release it.
    return (CMSampleBufferRef)CFDataCreate(NULL,NULL,0);
}
CMSampleBufferRef HD97CopyIDR(uint64_t deadline, HD97Gate gate, NSDictionary **facts) {
    CHECK(!NSThread.isMainThread && deadline == limit && !reads++ && gate());
    tick += trial == ZeroDuration ? 99 : 1234999;
    NSString *stage = @"ok";
    switch (trial) {
        case BadPacket: stage = @"packet"; break;
        case Grouped: stage = @"grouped"; break;
        case ReadDeadline: stage = @"deadline"; break;
        case ReadHeat: stage = @"thermal"; break;
        case ReadCancelled: stage = @"cancelled"; break;
        case ReadException: stage = @"exception"; break;
        case ReadInvalid: stage = @"invalid_call"; break;
        default: break;
    }
    BOOL ready = [stage isEqual:@"ok"];
    *facts = @{@"status":stage,@"error":@0,@"file_bytes":@92580,@"markers":@1,@"tracks":@YES,
               @"timing":trial != Grouped ? @YES : @NO,@"packet_bytes":@(ready ? 12095 : 0),
               @"samples":@(trial == Grouped ? 2 : 1)};
    borrowed = ready && trial != ReadNoObject ? token() : NULL;
    return borrowed;
}

CMSampleBufferRef HD97CopyVTImage(CMSampleBufferRef idr, uint64_t deadline, HD97Gate gate, NSDictionary **facts) {
    CHECK(!NSThread.isMainThread && idr && idr == borrowed && !drops && reads == 1 &&
           !calls++ && gate() && limit == deadline);
    if (trial == ThrowVT) @throw [NSException exceptionWithName:@"synthetic" reason:nil userInfo:nil];
    if (trial == Expired) tick = limit;
    else if (trial == Backwards) --tick;
    else if (trial == LastTick) tick = limit-1;
    else tick += trial == ZeroDuration ? 99 : 2745001;
    BOOL failed = trial == EmptyImage;
    NSMutableDictionary *r = [@{@"status":failed ? @"callback" : @"ok", @"hardware":@"hardware",
        @"hardware_status":@0, @"submit":@0, @"submit_flags":@0, @"callback_flags":@0,
        @"callbacks":@1, @"images":@(failed ? 0 : 1), @"late":@0, @"error":@(failed ? -12911 : 0),
        @"callback":@(failed ? -12911 : 0), @"pts":@YES, @"duration":@YES, @"timing":@YES} mutableCopy];
    if (!failed) [r addEntriesFromDictionary:@{@"pixel_status":@"ok",@"checked":@3110400,
        @"matched":@YES,@"crc":@(0x848353e4u),@"format":@875704438,@"matrix":@"709",
        @"primaries":@"709",@"transfer":@"709"}];
    switch (trial) {
        case HardwareUnknown: r[@"hardware"] = @"unknown"; r[@"hardware_status"] = @(-1); break;
        case FailedCRC: r[@"crc"] = @1; r[@"matched"] = @NO;
                        r[@"pixel_status"] = @"pixels"; r[@"status"] = @"pixels"; break;
        case VTClock: r[@"status"] = @"clock"; break;
        case VTException: r[@"status"] = @"exception"; break;
        case WorkerThread: r[@"status"] = @"thread"; break;
        case PixelHeat: r[@"pixel_status"] = @"thermal"; break;
        case PixelDeadline: r[@"pixel_status"] = @"deadline"; break;
        case PixelCancelled: r[@"pixel_status"] = @"cancelled"; break;
        case PixelException: r[@"pixel_status"] = @"exception"; break;
        case PixelMissing: r[@"pixel_status"] = @"missing"; break;
        case VTEarlyReturn: r[@"status"] = @"input"; break;
        default: break;
    }
    if (trial >= PixelHeat && trial <= PixelMissing) r[@"status"] = @"pixels";
    *facts = [r copy];
    return ([r[@"status"] isEqual:@"ok"] && trial != VTNoObject) || trial == VTEarlyReturn ? token() : NULL;
}

static void one(enum Trial next, const char *expected) {
    trial = next;
    borrowed = NULL;
    reads = calls = drops = 0;
    tick = 23456789;
    limit = tick + 6000000000ull;
    NSDictionary *row = nil;
    const char *status;
    struct Gate initial = {45,61500};
    if (trial == GateBeforeVT || trial == AfterVT) {
        status = read_idr(limit,^BOOL{
            return trial == GateBeforeVT ? !reads || !borrowed : !calls || !drops;
        },&row);
    } else if (trial == ThrowVT) {
        CHECK(NSThread.isMainThread);
        status = attempt(initial, (limit + 999999)/1000000, &row);
    } else status = read_one(initial,limit,&row);
    CHECK(!strcmp(status,expected));
    CHECK(reads == 1 && calls == (next == Good || next == HardwareUnknown || next == EmptyImage ||
                                   next == FailedCRC || next > GateBeforeVT));
    unsigned images = next == Good || next == HardwareUnknown || next == AfterVT || next == Expired ||
                      next == Backwards || next == ZeroDuration || next == LastTick || next == AfterRelease ||
                      next == VTEarlyReturn;
    CHECK(drops == !!borrowed + images);
    NSData *line = encode(initial,status,row);
    CHECK(line.length && line.length < 4096 && ((const char *)line.bytes)[line.length-1] == '\n');
    CHECK(fwrite(line.bytes,1,line.length,stdout) == line.length);
}

int main(void) { @autoreleasepool {
    const char *expected[] = {"ok","ok","reader","vt","vt","reader","timeout","thermal","snapshot",
        "reader_exception","reader_exception","reader_exception","snapshot","snapshot","timeout",
        "timeout","ok","ok","timeout","reader_exception","reader_exception","thermal","timeout",
        "snapshot","reader_exception","reader_exception","reader_exception","reader_exception","timeout"};
    _Static_assert(sizeof expected / sizeof *expected == ThrowVT,"case count");
    // Run normal cases on a background queue. The throw case exercises the outer catcher.
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    const char **list = expected;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        for (unsigned i=0;i<ThrowVT;++i) @autoreleasepool { one(i,list[i]); }
        dispatch_semaphore_signal(done);
    });
    CHECK(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,5*NSEC_PER_SEC)));
    one(ThrowVT,"reader_exception");
    return 0;
}}
'''


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires Apple SDKs')
class IDRWorker101(unittest.TestCase):
    def setUp(self):
        self.env = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}

    def test_worker(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp)/'worker'
            subprocess.run(['xcrun','--sdk','macosx','clang',*COMMON,'-I', AV, '-I',CHECK,
                            '-x','objective-c','-','-framework','Foundation','-framework','CoreFoundation',
                            '-o',binary],env=self.env,check=True,input=HARNESS,text=True,timeout=45)
            data = subprocess.check_output([binary],env=self.env,timeout=12)
        lines = data.splitlines(keepends=True)
        self.assertEqual(len(lines),30)
        rows = list(map(json.loads,lines))
        for line,r in zip(lines,rows):
            self.assertLess(len(line),4096)
            self.assertEqual((r['platform'],r['version'],r['t'],r['cpu_mc']),('macos',11,45,61500))
            self.assertIs(r['ok'],r['status']=='ok')
            if r['status'] not in ('ok','reader','vt'):
                self.assertEqual(r['results'],[])
                continue
            item, = r['results']
            self.assertEqual(set(item),{'reader','vt','reader_us','vt_us'})
            self.assertLess(item['reader_us']+item['vt_us'],6000000)
            if r['status']=='reader':
                self.assertIsNone(item['vt'])
                self.assertEqual(item['vt_us'],0)
            else:
                self.assertEqual(item['reader']['status'],'ok')
                self.assertEqual(item['vt']['status']=='ok',r['ok'])
        first=rows[0]['results'][0]
        self.assertEqual((first['reader_us'],first['vt_us']),(1234,2745))
        self.assertEqual(rows[1]['results'][0]['vt']['hardware'],'unknown')
        self.assertEqual(rows[3]['results'][0]['vt']['callback'],-12911)
        self.assertEqual(rows[4]['results'][0]['vt']['pixel_status'],'pixels')
        self.assertEqual(rows[5]['results'][0]['reader']['samples'],2)
        self.assertEqual(rows[16]['results'][0]['vt_us'],0)

    def test_build_guards_and_device_syntax(self):
        cmd=['xcrun','--sdk','iphoneos','clang','-target','arm64e-apple-ios27.0',*COMMON,'-fsyntax-only']
        source=AV/'TbAvHD89.m'
        subprocess.run([*cmd,source,CHECK/'HD97Reader.m'],env=self.env,check=True,timeout=45)
        for macro in ('-UTB_AV_HEVC90','-UTB_AV_HD89','-DTB_AV_DELIVERY92=1'):
            result=subprocess.run([*cmd,macro,source],env=self.env,capture_output=True,timeout=45)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'The single IDR requires',result.stderr)


if __name__=='__main__':
    unittest.main()
