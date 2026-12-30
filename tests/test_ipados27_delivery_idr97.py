# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Verify the fixed HEVC first-packet reader, without decoding or displaying it."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT/'tools/tb321fu-check27'
MOVIE = ROOT/'tools/tb321fu-swdecode27/hd/tb321fu-av27-265-0be1a3eda669e1e8.mp4'
DIGEST = '0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f'
FLAGS = ['-fobjc-arc','-fblocks','-fno-modules','-Os','-Wall','-Wextra','-Werror']
LINK = ['-framework','Foundation','-framework','CoreMedia','-framework','AVFoundation','-framework','CoreVideo']


class Source(unittest.TestCase):
    def test_exact_input(self):
        data = MOVIE.read_bytes()
        self.assertEqual((len(data),sha256(data).hexdigest()),(92580,DIGEST))
        self.assertEqual(data[1013:1017],b'mdat')
        first = data[1017:13112]
        self.assertEqual((len(first),int.from_bytes(first[:4],'big'),first[4]>>1),(12095,12091,20))
        for i,(off,n) in enumerate(((575,24),(604,44),(653,6))):
            self.assertEqual((int.from_bytes(data[off-2:off],'big'),data[off]>>1),(n,32+i))
        source = (TOOL/'HD97Reader.m').read_text()
        self.assertIn('initWithTrack:track outputSettings:nil',source)
        self.assertEqual(source.count('[out copyNextSampleBuffer]'),1)
        self.assertIn('AVAssetReferenceRestrictionForbidAll',source)
        for token in ('VTDecompression','IOSurface','AVPlayer','AVAudio','NSURLSession','sysctl','AVCapture'):
            self.assertNotIn(token,source)


@unittest.skipUnless(sys.platform == 'darwin','requires Apple SDKs')
class IDR97(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.d = Path(tmp.name)
        cls.env = dict(os.environ,HOME=tmp.name,TMPDIR=tmp.name,CLANG_MODULE_CACHE_PATH=tmp.name+'/modules')
        cls.env.pop('SDKROOT',None)
        for name in ('HD97.h','HD97Reader.m','HDMedia82.h'):
            (cls.d/name).write_bytes((TOOL/name).read_bytes())
        cls.data = MOVIE.read_bytes()
        if sha256(cls.data).hexdigest() != DIGEST:
            raise ValueError('Unexpected test asset')
        (cls.d/'live.m').write_text(LIVE)
        (cls.d/'synthetic.m').write_text(SYNTHETIC)
        cls.cc = ['xcrun','--sdk','macosx','clang',*FLAGS]
        cls.command(*cls.cc,'live.m','HD97Reader.m',*LINK,'-o','live')
        cls.command(*cls.cc,'synthetic.m',*LINK,'-o','synthetic')

    @classmethod
    def command(cls,*args):
        return subprocess.check_output(args,cwd=cls.d,env=cls.env,timeout=20)

    def test_device_object_only(self):
        self.command('xcrun','--sdk','iphoneos','clang','-target','arm64-apple-ios27.0',*FLAGS,
                     '-c','HD97Reader.m','-o','reader.o')
        imports = self.command('nm','-u','reader.o').decode('ascii')
        self.assertIn('_CMBlockBufferCopyDataBytes',imports)
        self.assertIn('_CMVideoFormatDescriptionGetHEVCParameterSetAtIndex',imports)
        self.assertIn('_OBJC_CLASS_$_AVAssetReaderTrackOutput',imports)
        self.assertNotRegex(imports,r'VTDecompression|IOSurface|AVPlayer|AVAudio|NSURLSession|_sysctl|_socket')

    def test_synthetic_worker(self):
        (self.d/MOVIE.name).write_bytes(self.data)
        self.assertEqual(self.command('./synthetic'),b'passed\n')

    def live(self,data):
        target = self.d/MOVIE.name
        if data is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(data)
        row = json.loads(self.command('./live'))
        if row['status']=='thermal':
            self.skipTest('Host thermal state disallows reading')
        return row

    def test_pinned_compressed_packet(self):
        row = self.live(self.data)
        self.assertLessEqual(row['markers'],8)
        self.assertEqual(row,dict(error=0,file_bytes=92580,markers=row['markers'],packet_bytes=12095,
                                 samples=1,status='ok',timing=True,tracks=True))

    def test_file_checks_before_reader(self):
        for data,status in ((None,'local_file'),(self.data[:-1],'local_file'),
                           (self.data+b'x','local_file'),(self.data[:-1]+bytes([self.data[-1]^1]),'sha256')):
            with self.subTest(status=status, size=len(data or b'')):
                row = self.live(data)
                self.assertEqual(row.pop('status'),status)
                row.pop('error')
                self.assertEqual(row,dict(file_bytes=0,markers=0,packet_bytes=0,samples=0,timing=False,tracks=False))


LIVE = r'''
#import "HD97.h"
#include <assert.h>
#include <stdio.h>
int main(void) {
    @autoreleasepool {
        dispatch_semaphore_t done=dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT,0), ^{
            @autoreleasepool {
                NSDictionary *row=nil;
                CMSampleBufferRef sample=HD97CopyIDR(HD97NowNS()+6000000000ull,^BOOL{ return YES; },&row);
                assert(!!sample == [row[@"status"] isEqual:@"ok"]);
                if (sample) {
                    // Reader and temporary file bytes were released before this call.
                    assert(CMSampleBufferIsValid(sample) && CMSampleBufferDataIsReady(sample));
                    assert(CMSampleBufferGetNumSamples(sample)==1 && !CMSampleBufferGetImageBuffer(sample));
                    CMBlockBufferRef block=CMSampleBufferGetDataBuffer(sample);
                    uint8_t first[6];
                    assert(block && CMBlockBufferGetDataLength(block)==12095);
                    assert(!CMBlockBufferCopyDataBytes(block,0,6,first) && first[4]>>1==20);
                    CFRelease(sample);
                }
                NSData *data=[NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
                assert(data.length && fwrite(data.bytes,1,data.length,stdout)==data.length);
            }
            dispatch_semaphore_signal(done);
        });
        return dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,8000000000ull)) ? 2 : 0;
    }
}
'''

SYNTHETIC = r'''
#import "HD97.h"
#import <AVFoundation/AVFoundation.h>
#include <assert.h>
#include <stdio.h>
static uint64_t clock97=100;
static NSProcessInfoThermalState state;
@interface TestHeat : NSObject
+ (instancetype)processInfo;
- (NSProcessInfoThermalState)thermalState;
@end
@implementation TestHeat
+ (instancetype)processInfo { return [self new]; }
- (NSProcessInfoThermalState)thermalState { return state; }
@end
#define NSProcessInfo TestHeat
#define HD97NowNS() clock97
#import "HD97Reader.m"
#undef HD97NowNS
#undef NSProcessInfo

// Exercise the real CoreMedia sample checks, including a discontiguous block.
static uint8_t source[FileBytes];
static uint8_t packet[PacketBytes];
static CMSampleBufferRef make(unsigned count,int badTime) {
    CMSampleBufferRef s=NULL;
    const uint8_t *sets[]={source+575,source+604,source+653};
    const size_t sizes[]={24,44,6};
    CMFormatDescriptionRef fmt=NULL;
    assert(!CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL,3,sets,sizes,4,NULL,&fmt));
    CMBlockBufferRef block=NULL;
    assert(!CMBlockBufferCreateEmpty(NULL,2,0,&block));
    for (unsigned i=0;i<2;++i) {
        size_t n=i ? PacketBytes-5 : 5;
        assert(!CMBlockBufferAppendMemoryBlock(block,packet+(i?5:0),n,kCFAllocatorNull,NULL,0,n,0));
    }
    CMSampleTimingInfo t={CMTimeMake(1,30),kCMTimeZero,kCMTimeZero};
    if (badTime==1) t.presentationTimeStamp=CMTimeMake(1,30);
    if (badTime==2) t.decodeTimeStamp=kCMTimeInvalid;
    if (badTime==3) t.duration.flags|=kCMTimeFlags_HasBeenRounded;
    size_t lens[]={count==1?PacketBytes:5,PacketBytes-5};
    assert(!CMSampleBufferCreateReady(NULL,block,fmt,count,1,&t,count,lens,&s));
    CFRelease(block);
    CFRelease(fmt);
    return s;
}

@interface Feed : NSObject
@property unsigned issued, markers;
@property BOOL failed;
- (CMSampleBufferRef)copyNextSampleBuffer CF_RETURNS_RETAINED;
@end
@implementation Feed
- (BOOL)startReading { return YES; }
- (AVAssetReaderStatus)status { return _failed ? AVAssetReaderStatusFailed : AVAssetReaderStatusReading; }
- (NSError *)error { return nil; }
- (CMSampleBufferRef)copyNextSampleBuffer {
    if (++_issued>_markers) return make(1,0);
    CMSampleBufferRef s=NULL;
    assert(!CMSampleBufferCreateReady(NULL,NULL,NULL,0,0,NULL,0,NULL,&s));
    return s;
}
@end

static void check(CMSampleBufferRef s,const char *reason) {
    struct Read97 r={.sample=s};
    BOOL success=inspect(&r,source);
    assert(!!success == !reason);
    if (reason) assert(!strcmp(r.status,reason) && !r.packetBytes);
    else assert(r.samples==1 && r.packetBytes==PacketBytes && r.timing);
    CFRelease(s);
}
static void replay(void) {
    NSURL *url=[NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@(filename)];
    NSData *input=[NSData dataWithContentsOfURL:url];
    assert(input.length==FileBytes);
    memcpy(source,input.bytes,FileBytes);
    memcpy(packet,source+First,PacketBytes);
    check(make(1,0),NULL);
    check(make(2,0),"grouped");
    for (int i=1;i<=3;i++) check(make(1,i),"timing");
    CMSampleBufferRef shifted=make(1,0);
    assert(!CMSampleBufferSetOutputPresentationTimeStamp(shifted,CMTimeMake(1,30)));
    check(shifted,"timing");
    const size_t positions[]={0,4096,PacketBytes-1};
    for (size_t j=0;j<3;++j) {
        size_t i=positions[j];
        packet[i]^=1;
        check(make(1,0),"packet");
        packet[i]^=1;
    }
    for (int i=0;i<3;++i) {
        const size_t pos[]={575,604,653};
        CMSampleBufferRef s=make(1,0);
        source[pos[i]]^=1;
        check(s,"parameters");
        source[pos[i]]^=1;
    }
    CFStringRef keys[]={kCMSampleAttachmentKey_NotSync,kCMSampleAttachmentKey_PartialSync,
                        kCMSampleAttachmentKey_DoNotDisplay,kCMSampleAttachmentKey_DisplayImmediately};
    for (int i=0;i<4;++i) {
        CMSampleBufferRef s=make(1,0);
        CFArrayRef a=CMSampleBufferGetSampleAttachmentsArray(s,true);
        CFDictionarySetValue((CFMutableDictionaryRef)CFArrayGetValueAtIndex(a,0),keys[i],kCFBooleanTrue);
        check(s,"sync");
    }
    HD97Gate yes=^BOOL{ return YES; };
    for (unsigned n=0;n<=10;++n) {
        Feed *f=[Feed new];
        f.markers=n;
        struct Read97 r={.begin=100,.deadline=200};
        readFirst(&r,source,(id)f,(id)f,yes);
        assert(r.sample && f.issued==MIN(n+1,9u) && r.markers==MIN(n,8u));
        assert(!strcmp(r.status,n>8?"marker":"ok"));
        CFRelease(r.sample);
    }
    Feed *f=[Feed new];
    f.failed=YES;
    struct Read97 r={.begin=100,.deadline=200};
    readFirst(&r,source,(id)f,(id)f,yes);
    assert(!strcmp(r.status,"read") && r.sample && !r.packetBytes);
    CFRelease(r.sample);
    // A sample can arrive after the gate changes. Release it without claiming a packet.
    for (int i=0;i<3;++i) {
        Feed *late=[Feed new];
        struct Read97 tx={.begin=100,.deadline=200};
        readFirst(&tx,source,(id)late,(id)late,^BOOL{
            if (!late.issued) return YES;
            if (i==1) clock97=200;
            if (i==2) state=NSProcessInfoThermalStateSerious;
            return i!=0;
        });
        assert(!strcmp(tx.status,i==0?"cancelled":i==1?"deadline":"thermal"));
        assert(late.issued==1 && tx.sample && !tx.packetBytes && !tx.samples);
        CFRelease(tx.sample);
        state=NSProcessInfoThermalStateNominal;
        clock97=100;
    }
    NSDictionary *facts=nil;
    assert(!HD97CopyIDR(200,yes,NULL));
    assert(!HD97CopyIDR(200,nil,&facts) && [facts[@"status"] isEqual:@"invalid_call"]);
    assert(!HD97CopyIDR(100,yes,&facts) && [facts[@"status"] isEqual:@"deadline"]);
    assert(!HD97CopyIDR(6000000101ull,yes,&facts) && [facts[@"status"] isEqual:@"deadline"]);
    assert(!HD97CopyIDR(200,^BOOL{ return NO; },&facts) && [facts[@"status"] isEqual:@"cancelled"]);
    assert(!HD97CopyIDR(200,^BOOL{ @throw [NSException exceptionWithName:@"stop" reason:nil userInfo:nil]; },&facts)
           && [facts[@"status"] isEqual:@"exception"]);
    for (state=NSProcessInfoThermalStateSerious;state<=NSProcessInfoThermalStateCritical;++state)
        assert(!HD97CopyIDR(200,yes,&facts) && [facts[@"status"] isEqual:@"thermal"]);
}
int main(void) {
    @autoreleasepool {
        NSDictionary *facts=nil;
        assert(!HD97CopyIDR(200,^BOOL{ return YES; },&facts) && [facts[@"status"] isEqual:@"invalid_call"]);
        dispatch_semaphore_t done=dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT,0), ^{
            @autoreleasepool { replay(); }
            dispatch_semaphore_signal(done);
        });
        if (dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,8000000000ull))) return 2;
        puts("passed");
    }
}
'''

if __name__ == '__main__':
    unittest.main()
