# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the v12 worker with v11's in-memory IDR and VT doubles. No media, display or device."""
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
AV = HERE.parent / 'tools/tb321fu-av27'
CHECK = HERE.parent / 'tools/tb321fu-check27'


class HandoffSource109(unittest.TestCase):
    def test_fixed_reads_and_timing_boundaries(self):
        src = (AV/'TbAvHD89.m').read_text()
        header = (AV/'AvHandoff109.h').read_text()
        self.assertIn('TB_AV_HANDOFF109 != 1 || TB_AV_IDR101 != 1', src)
        self.assertEqual(src.count('HD97CopyIDR('), 1)
        self.assertEqual(src.count('HD97CopyVTImage('), 1)
        self.assertEqual(src.count('observe109('), 2)
        for text in ('reader_us = (finish - start)', 'observe109(&points[0]', 'start = now_ns();',
                     'HD97CopyVTImage(packet, deadline, eligible, &vt)', 'finish = now_ns();',
                     'vt_us = (finish - start)', 'observe109(&points[1]', 'CFRelease(image)',
                     'CFRelease(packet)', 'done < finish', '@"handoff":', 'consistent109(points)'):
            src = src[src.index(text) + len(text):]
        self.assertEqual(header.count('sysctlbyname('), 2)
        self.assertEqual(header.count('gate109(deadline, last, eligible)'), 4)
        for name in ('vtdelivery27', 'vtraster27'):
            self.assertRegex(header, r'sysctlbyname\("kern\.tb321fu\.'+name+r'", [\w>-]+, &size, NULL, 0\)')
        fields = re.search(r'fields\[\] = \{([\d,]+)\}',header)[1]
        self.assertEqual(list(map(int,fields.split(','))), [i for i in range(24) if i not in (11,14)])


# Pre-include just the optional counter helper using in-memory replacements. The
# rest of TbAvHD89.m stays on its Mac branch, including the absence of a listener.
DOUBLES = r'''
enum Fault109 { Regular, Zeros, Maximum, Missing, ShortRead, LongRead, Skew, Falling,
                Overrun, Rollback, Hot, Lost, LateGate, BackGate };
static enum Fault109 fault;
static unsigned where, query, gates;
#if SIM109
static uint64_t now_ns(void);
@interface Heat109 : NSObject
+ (instancetype)processInfo;
@property(readonly) NSProcessInfoThermalState thermalState;
@end
@implementation Heat109
+ (instancetype)processInfo { return [self new]; }
- (NSProcessInfoThermalState)thermalState {
    return fault == Hot && gates == where ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateFair;
}
@end
static uint32_t value109(unsigned p, unsigned raw) {
    if (fault == Zeros) return 0;
    if (fault == Maximum) return UINT32_MAX;
    // Last nonzero errors can decrease. Only the other 22 words are counters.
    if (raw == 11 || raw == 14) return 10 - p;
    if (fault == Falling && p && raw == where) return 0;
    return (p+1)*100 + raw;
}
static int fake109(const char *name, void *dst, size_t *len, const void *newp, size_t n) {
    static const unsigned pre[] = {3,5,8,10};
    static const unsigned rasterMap[] = {7,8,9,10,18,5,24,25};
    unsigned p = query/2, raster = query%2;
    CHECK(query<4 && gates == pre[query] && !drops && calls == p);
    CHECK(!newp && !n && *len == (raster ? 32u : 96u));
    CHECK(!strcmp(name,raster ? "kern.tb321fu.vtraster27" : "kern.tb321fu.vtdelivery27"));
    uint32_t *out = dst;
    for (unsigned i=0; i<*len/4; ++i) {
        out[i] = value109(p,raster ? rasterMap[i] : i);
        if (fault==Skew && raster && i<6 && where == p*6+i) ++out[i];
    }
    BOOL selected = query++ == where;
    if (selected && fault==Overrun) tick = limit;
    else if (selected && fault==Rollback) --tick;
    else tick += 1111111; // must not be included in reader_us or vt_us
    if (selected && fault==ShortRead) *len -= 4;
    if (selected && fault==LongRead) *len += 4;
    return selected && fault==Missing ? -1 : 0;
}
#pragma push_macro("TARGET_OS_IOS")
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define sysctlbyname fake109
#define NSProcessInfo Heat109
#include "AvHandoff109.h"
#undef NSProcessInfo
#undef sysctlbyname
#pragma pop_macro("TARGET_OS_IOS")
#endif
'''

CASES = r'''
static void run109(enum Trial kind, enum Fault109 f, unsigned index, unsigned readsExpected, const char *expected) {
    trial=kind; fault=f; where=index;
    borrowed=NULL;
    gates=query=reads=calls=drops=0;
    tick=23456789;
    limit=tick+6000000000ull;
    NSDictionary *row=nil;
    const char *status=read_idr(limit,^BOOL {
        if (++gates==where) {
            if (fault==BackGate) --tick;
            if (fault==LateGate) tick=limit;
            if (fault==Lost) return NO;
        }
        return YES;
    },&row);
    CHECK(!strcmp(status,expected) && reads==1 && query==readsExpected && calls<=1);
    CHECK(drops == (unsigned)(!!borrowed) + (unsigned)(calls && (trial==Good || trial==AfterRelease)));
    BOOL kept = !strcmp(status,"ok") || !strcmp(status,"reader") || !strcmp(status,"vt") || !strcmp(status,"counters");
    CHECK((row!=nil)==kept);
    if (kept) {
        CHECK([row[@"reader_us"] unsignedIntValue]==1234);
        CHECK([row[@"vt_us"] unsignedIntValue]==(trial==BadPacket ? 0u : 2745u));
    }
    struct Gate initial={0};
    NSData *line=encode(initial,status,row);
    CHECK(line.length && line.length<4096 && ((const char *)line.bytes)[line.length-1]=='\n');
    CHECK(fwrite(line.bytes,1,line.length,stdout)==line.length);
}
int main(void) { @autoreleasepool {
    dispatch_semaphore_t done=dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        @autoreleasepool {
#if SIM109
            run109(Good,Regular,0,4,"ok");
            run109(Good,Zeros,0,4,"ok");
            run109(Good,Maximum,0,4,"ok");
            for (unsigned f=Missing;f<=LongRead;++f)
                for (unsigned i=0;i<4;++i) run109(Good,f,i,4,"counters");
            for (unsigned i=0;i<12;++i) run109(Good,Skew,i,4,"counters");
            for (unsigned i=0;i<26;++i)
                if (i!=11 && i!=14) run109(Good,Falling,i,4,"counters");
            for (unsigned i=0;i<4;++i) {
                run109(Good,Overrun,i,i+1,"timeout");
                run109(Good,Rollback,i,i+1,"timeout");
            }
            const unsigned marks[]={3,4,5,6,8,9,10,11};
            for (unsigned i=0;i<8;++i) {
                unsigned n=(i+1)/2;
                run109(Good,Hot,marks[i],n,"thermal");
                run109(Good,Lost,marks[i],n,"snapshot");
                run109(Good,LateGate,marks[i],n,"timeout");
                run109(Good,BackGate,marks[i],n,"timeout");
            }
            run109(PixelHeat,Regular,0,2,"thermal");
            run109(PixelDeadline,Regular,0,2,"timeout");
            run109(AfterRelease,Regular,0,4,"timeout");
            run109(EmptyImage,Missing,0,4,"vt");
            run109(FailedCRC,Skew,11,4,"vt");
#else
            run109(Good,Regular,0,0,"counters");
            run109(EmptyImage,Regular,0,0,"vt");
#endif
            run109(BadPacket,Regular,0,0,"reader");
        }
        dispatch_semaphore_signal(done);
    });
    CHECK(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,5*NSEC_PER_SEC)));
    return 0;
}}
'''


@unittest.skipUnless(sys.platform=='darwin' and shutil.which('xcrun'), 'requires Apple SDK')
class HandoffWorker109(unittest.TestCase):
    def replay(self, simulated):
        old = runpy.run_path(str(HERE/'test_ipados27_av_idr_worker101.py'))
        prefix, _ = old['HARNESS'].split('static void one(',1)
        marker = '#define main unused_cli'
        self.assertEqual(prefix.count(marker),1)
        harness = prefix.replace(marker,DOUBLES+'\n'+marker)+CASES
        env = {k:v for k,v in os.environ.items() if k!='SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/'synthetic'
            subprocess.run(['xcrun','--sdk','macosx','clang',*old['COMMON'],'-DTB_AV_HANDOFF109=1',
                            f'-DSIM109={int(simulated)}','-I',AV,'-I',CHECK,'-x','objective-c','-',
                            '-framework','Foundation','-framework','CoreFoundation','-o',binary],
                           input=harness, text=True, check=True, timeout=45, env=env)
            if not simulated:
                for key in (b'kern.tb321fu.vtdelivery27', b'kern.tb321fu.vtraster27'):
                    self.assertNotIn(key,binary.read_bytes())
            lines = subprocess.check_output([binary],env=env,timeout=12).splitlines(keepends=True)
        rows = list(map(json.loads,lines))
        for blob,r in zip(lines,rows):
            self.assertLess(len(blob),4096)
            self.assertEqual((r['platform'],r['version']),('macos',12))
            self.assertIs(r['ok'],r['status']=='ok')
            if r['status'] not in ('reader','vt','ok','counters'):
                self.assertEqual(r['results'],[])
                continue
            item, = r['results']
            self.assertEqual(set(item),{'reader','vt','reader_us','vt_us','handoff'})
            self.assertEqual(len(item['handoff']),2)
            for pair in item['handoff']:
                self.assertEqual(len(pair),2)
                for values,width in zip(pair,(22,8)):
                    if values is not None:
                        self.assertEqual(len(values),width)
                        self.assertTrue(all(type(x) is int and 0<=x<=0xffffffff for x in values))
        self.assertIsNone(rows[-1]['results'][0]['vt'])
        self.assertEqual(rows[-1]['results'][0]['handoff'],[[None,None],[None,None]])
        return rows

    def test_mac_control(self):
        rows = self.replay(False)
        self.assertEqual([r['status'] for r in rows],['counters','vt','reader'])
        for r in rows:
            self.assertEqual(r['results'][0]['handoff'],[[None,None],[None,None]])

    def test_synthetic_counts_and_halts(self):
        rows = self.replay(True)
        self.assertEqual(len(rows),97)
        counts = [r['results'][0]['handoff'] for r in rows[:15]]
        expected = [[[base+i for i in range(24) if i not in (11,14)],
                     [base+i for i in (7,8,9,10,18,5,24,25)]] for base in (100,200)]
        self.assertEqual(counts[0],expected)
        for pair,value in zip(counts[1:3],(0,0xffffffff)):
            self.assertEqual(pair,[[[value]*22,[value]*8]]*2)
        for i,pairs in enumerate(counts[3:]):
            for j,x in enumerate(pairs[0]+pairs[1]):
                self.assertEqual(x, None if i%4==j else expected[j//2][j%2])
        self.assertEqual(rows[-3]['results'][0]['vt']['callback'],-12911)
        self.assertEqual(rows[-2]['results'][0]['vt']['pixel_status'],'pixels')


if __name__=='__main__':
    unittest.main()
