#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline only. Test the foreground sample worker without a renderer or user files."""
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tools/tb321fu-check27"
SW = ROOT / "tools/tb321fu-swdecode27"
CACHE = ROOT.parent / "runtime_capture/round25/ffmpeg-lab/decoder-macosx-neon"


FAULTS = r'''
#import <Foundation/Foundation.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#include <libavcodec/avcodec.h>
#include <zlib.h>
#include <assert.h>
#include <stdio.h>

static int locks, unlocks, fault;
enum { FailLock=1, FailUnlock, WrongDTS, WrongDuration, WrongTag, CorruptPlane,
       ForeignTooSmall, ForeignKnown, Overlap, ChangedGuard, WrongHeight };
static uint32_t table[30];
const uint32_t *reference135(BOOL hevc) { (void)hevc; return table; }
// Alter only private synthetic bytes before the CoreVideo call. Never
// modify a borrowed image or a plane accessed through a read-only lock.
static CVReturn create(CFAllocatorRef a,size_t w,size_t h,OSType format,void *data,size_t bytes,
                       size_t count,void *planes[],size_t widths[],size_t heights[],
                       size_t strides[],CVPixelBufferReleasePlanarBytesCallback release,
                       void *base,CFDictionaryRef options,CVPixelBufferRef *out) {
    assert(!data && !bytes && !options && base && count==2);
    if (fault==CorruptPlane) ((uint8_t *)planes[0])[99]^=1;
    if (fault==ChangedGuard) ((uint8_t *)base)[255]^=1;
    return CVPixelBufferCreateWithPlanarBytes(a,w,h,format,data,bytes,count,planes,widths,heights,
                                               strides,release,base,options,out);
}
static CVReturn fakeLocked(CVPixelBufferRef pixel,CVPixelBufferLockFlags flags) {
    assert(flags==kCVPixelBufferLock_ReadOnly);
    if (fault==FailLock) return kCVReturnError;
    CVReturn rc=CVPixelBufferLockBaseAddress(pixel,flags);
    if (!rc) ++locks;
    return rc;
}
static CVReturn unlocked(CVPixelBufferRef pixel,CVPixelBufferLockFlags flags) {
    assert(++unlocks==locks && flags==kCVPixelBufferLock_ReadOnly);
    CVReturn rc=CVPixelBufferUnlockBaseAddress(pixel,flags);
    return fault==FailUnlock?kCVReturnError:rc;
}
static void *fakePlane(CVPixelBufferRef pixel,size_t p) {
    return CVPixelBufferGetBaseAddressOfPlane(pixel,fault==Overlap?0:p);
}
static size_t sizeOfImage(CVPixelBufferRef pixel) {
    (void)pixel;
    return fault==ForeignTooSmall?3110655:3110656;
}
static size_t height(CVPixelBufferRef pixel,size_t p) {
    return CVPixelBufferGetHeightOfPlane(pixel,p)+(fault==WrongHeight);
}
static OSStatus wrap(CFAllocatorRef a,CVImageBufferRef image,CMVideoFormatDescriptionRef d,
                     const CMSampleTimingInfo *in,CMSampleBufferRef *sample) {
    CMSampleTimingInfo t=*in;
    if (fault==WrongDTS) t.decodeTimeStamp=CMTimeMake(0,30);
    if (fault==WrongDuration) t.duration=CMTimeMake(1,60);
    if (fault==WrongTag) CVBufferRemoveAttachment(image,kCVImageBufferColorPrimariesKey);
    return CMSampleBufferCreateReadyWithImageBuffer(a,image,d,&t,sample);
}
#define CVPixelBufferCreateWithPlanarBytes create
#define CVPixelBufferLockBaseAddress fakeLocked
#define CVPixelBufferUnlockBaseAddress unlocked
#define CVPixelBufferGetBaseAddressOfPlane fakePlane
#define CVPixelBufferGetHeightOfPlane height
#define CVPixelBufferGetDataSize sizeOfImage
#define CMSampleBufferCreateReadyWithImageBuffer wrap
#include "Samples135.m"

// Probe actual capacity at rest, instead of reading an internal counter.
static unsigned reservedSlots(void) {
    uint8_t *buffers[4];
    unsigned freeCount=0;
    while (freeCount<4 && (buffers[freeCount]=allocate135(16))) ++freeCount;
    assert(!allocate135(16));
    unsigned reserved=4-freeCount;
    while (freeCount) release135(buffers[--freeCount]);
    return reserved;
}
static CMSampleBufferRef held;
static const uint8_t *storage;
static int once(int mode, int stop) {
    fault=mode;
    __block int gates=0, accepted=0;
    AVFrame *f=av_frame_alloc();
    assert(f);
    f->format=AV_PIX_FMT_YUV420P; f->width=W; f->height=H; f->pts=0;
    assert(!av_frame_get_buffer(f,256));
    for (int p=0;p<3;++p) {
        assert(f->linesize[p]>(p?W/2:W));
        for (int y=0;y<(p?H/2:H);++y)
            memset(f->data[p]+y*f->linesize[p],p?128:23,p?W/2:W);
    }
    SampleState135 state={0};
    NSString *why=supply135(f,NO,0,table[0],^BOOL { return ++gates!=stop; },
        ^BOOL(unsigned n,CMSampleBufferRef s,const uint8_t *base) {
            assert(!n && s && base && !f->buf[0] && !accepted++);
            if (!mode && !stop) { held=(CMSampleBufferRef)CFRetain(s); storage=base; }
            return YES;
        },&state);
    assert(!f->buf[0] && locks==unlocks);
    if (mode || stop) assert(why && !reservedSlots());
    else assert(!why && state.count==1 && state.crc==table[0] && accepted==1 && reservedSlots()==1);
    av_frame_free(&f);
    return gates;
}
static void readTest(int mode,int stop,int expected,BOOL own,unsigned want) {
    fault=mode;
    CVPixelBufferRef p=CMSampleBufferGetImageBuffer(held);
    BOOL same=YES;
    unsigned tags=99;
    __block int calls=0;
    int got=readback135(NO,p,own?p:NULL,own?storage:NULL,NULL,NULL,
       ^BOOL { return ++calls!=stop; },&same,&tags);
    assert(got==expected && locks==unlocks && tags==want);
    assert(same==(own && (got>=0 || got==-3)));
    if (stop) assert(calls==stop);
}
static void checks(void) {
    uint8_t row[W];
    memset(row,23,sizeof row);
    for (int y=0;y<H;++y) table[0]=crc32(table[0],row,W);
    memset(row,128,sizeof row);
    for (int y=0;y<H/2;++y) table[0]=crc32(table[0],row,W);
    int total=once(0,0);
    assert(total>=30);
    readTest(0,0,0,YES,7);
    readTest(FailLock,0,-5,YES,0);
    readTest(FailUnlock,0,-5,YES,0);
    readTest(ForeignTooSmall,0,-2,NO,0);
    readTest(ForeignKnown,0,0,NO,7);
    readTest(Overlap,0,-2,NO,0);
    readTest(WrongHeight,0,-2,NO,0);
    for (int i=1;i<=55;++i) readTest(0,i,-4,YES,0);
    table[1]=table[0];
    readTest(0,0,-3,YES,7); // duplicate CRC is not a unique match
    table[1]=0;
    CVPixelBufferRef p=CMSampleBufferGetImageBuffer(held);
    CVBufferSetAttachment(p,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2,
                          kCVAttachmentMode_ShouldNotPropagate);
    readTest(0,0,0,YES,5);
    CVBufferRemoveAttachment(p,kCVImageBufferYCbCrMatrixKey);
    readTest(0,0,0,YES,4);
    CVBufferRemoveAttachment(p,kCVImageBufferTransferFunctionKey);
    readTest(0,0,0,YES,0);
    table[0]^=1;
    readTest(0,0,-3,YES,0);
    table[0]^=1;
    CFRelease(held);
    assert(!reservedSlots());
    for (int i=1;i<=total;++i) assert(once(0,i)==i);
    for (int i=FailLock;i<=CorruptPlane;++i) once(i,0);
    once(ChangedGuard,0);
    once(WrongHeight,0);
    printf("stops=%d readback-stops=55 lock-balance=%d\n", total,locks);
}
int main(void) {
    @autoreleasepool {
        NSOperationQueue *q=[NSOperationQueue new];
        [q addOperationWithBlock:^{ checks(); }];
        [q waitUntilAllOperationsAreFinished];
    }
}
'''


EOF_FAULT = r'''
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#include <libavcodec/avcodec.h>
#include <assert.h>
static int receive(AVCodecContext *c, AVFrame *f) {
    int rc=avcodec_receive_frame(c,f);
    return rc==AVERROR_EOF?AVERROR(EIO):rc;
}
#define avcodec_receive_frame receive
#include "PreviewHD.m"

int main(void) {
    @autoreleasepool {
        NSOperationQueue *q=[NSOperationQueue new];
        [q addOperationWithBlock:^{
            NSString *detail;
            __block unsigned received=0;
            SampleSink135 sink=^BOOL(unsigned n,CMSampleBufferRef sample,const uint8_t *storage) {
                assert(n==received++ && sample && storage);
                return YES;
            };
            PreviewHDStatus status=RunSamples135(NO,CACurrentMediaTime()+6,^BOOL {return YES;},nil,sink,&detail);
            assert(received==30 && status==PreviewHDFailed && [detail containsString:@"未收到流结束"]);
            assert(![detail containsString:@"已排空"]);
        }];
        [q waitUntilAllOperationsAreFinished];
    }
}
'''


@unittest.skipUnless(sys.platform == "darwin" and os.uname().machine == "arm64","requires Apple silicon")
class Samples135(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (CACHE/"receipt.json").is_file():
            raise unittest.SkipTest("needs the existing macOS NEON cache")
        lib=runpy.run_path(str(SW/"build.py"))
        receipt=json.loads((CACHE/"receipt.json").read_bytes())
        if receipt["source"] != lib["SOURCE_SHA"]:
            raise ValueError("Unexpected offline decoder")
        lib["verify_config"](CACHE,neon=True)
        cls.libraries=[]
        for name in lib["ARCHIVES"]:
            if sha256((CACHE/name).read_bytes()).hexdigest()!=receipt["files"][name]:
                raise ValueError("Unverified decoder archive")
            cls.libraries.append(CACHE/name)
        cls.flags=lib["target_flags"](host=True,neon=True)
        cls.release=CACHE/lib["RELEASE"]

    def check(self, files, harness=None, sanitize=False):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder)
            env=dict(os.environ,TMPDIR=folder+"/",CLANG_MODULE_CACHE_PATH=str(tmp/"modules"))
            env.pop("SDKROOT",None)
            raw=runpy.run_path(str(SW/"hd.py"))["sw_header"]().encode()
            self.assertEqual(sha256(raw).hexdigest(),"f6190c7564367d143b958323c98dfc1916153a17450a52b7192589c6b7a68730")
            (tmp/"HDClips.h").write_bytes(raw)
            sources=[APP/path for path in files]
            if harness:
                (tmp/"test.m").write_text(harness)
                sources.append(tmp/"test.m")
            extra=["-fsanitize=address,undefined","-fno-sanitize-recover=all"] if sanitize else []
            cmd=["xcrun","--sdk","macosx","clang","-Wall","-Wextra","-Werror","-Os","-fblocks",
                 "-fobjc-arc","-fobjc-arc-exceptions","-fno-modules","-DCHECK27_PREVIEW_HD=1",
                 "-DCHECK27_HD_PLAY=1","-DCHECK27_SAMPLES135=1",*self.flags,*extra,
                 "-I",APP,"-I",SW,"-I",CACHE,"-I",self.release,"-I",tmp,*sources,*self.libraries,
                 "-lz","-framework","Foundation","-framework","CoreGraphics","-framework","QuartzCore",
                 "-framework","CoreMedia","-framework","CoreVideo","-o",tmp/"test"]
            subprocess.run(cmd,check=True,env=env,timeout=35)
            subprocess.run([tmp/"test"],check=True,env=env,timeout=35)

    def test_real_fixed_pair_and_ownership(self):
        self.check(["PreviewHD.m","Samples135.m","HostSamples135.m"])

    def test_cancellation_locks_layout_and_release(self):
        self.check([],FAULTS,sanitize=True)

    def test_last_sample_does_not_imply_eof(self):
        self.check(["Samples135.m"],EOF_FAULT)


if __name__ == "__main__":
    unittest.main()
