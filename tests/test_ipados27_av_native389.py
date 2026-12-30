# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Public CoreMedia fixtures for a native output and an independent pixel transfer."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SOURCE = r"""
#import "HD97Reader.m"
#import "HD97Pixel.m"
#include <assert.h>

static CMSampleBufferRef picture,marker;
static unsigned copies,limit,extra;
@interface NativeFixture : NSObject
@end
@implementation NativeFixture
- (BOOL)startReading { return YES; }
- (AVAssetReaderStatus)status { return copies>limit ? AVAssetReaderStatusCompleted : AVAssetReaderStatusReading; }
- (CMSampleBufferRef)copyNextSampleBuffer CF_RETURNS_RETAINED {
    if (++copies>limit) return NULL;
    return (CMSampleBufferRef)CFRetain(copies==2 || (extra && copies==3) ? picture : marker);
}
@end

static void nativeTest(BOOL correct) {
    uint64_t begin=HD97NowNS(), end=begin+6000000000ull;
    HD97Gate yes=^BOOL{ return YES; };
    struct Read97 file={.begin=begin,.deadline=end,.plain377=YES,.terminal=-1};
    NSURL *url=checkedPlain377(&file,yes);
    if (!correct) {
        assert(!url && !file.fileBytes && !payload389(&file));
        assert(nativeReport389(&file,yes)[@"transfer"]==NSNull.null);
        return;
    }
    assert(url && file.fileBytes==1843941);
    const uint8_t *input=payload389(&file);
    assert(input && crc32(0L,input,Bytes389)==0xb2dddb95u);
    CVPixelBufferRef img=NULL;
    NSDictionary *attrs=@{(__bridge NSString *)kCVPixelBufferBytesPerRowAlignmentKey:@1024};
    assert(!CVPixelBufferCreate(NULL,1280,720,kCVPixelFormatType_422YpCbCr8,
                                (__bridge CFDictionaryRef)attrs,&img));
    CMVideoFormatDescriptionRef desc=NULL;
    assert(!CMVideoFormatDescriptionCreateForImageBuffer(NULL,img,&desc));
    assert(!CMSampleBufferCreateReady(NULL,NULL,NULL,0,0,NULL,0,NULL,&marker));
    NativeFixture *out=[NativeFixture new];
    const char *stages[]={"ok","payload","timing","count","extra","ok","payload"};
    for (int i=0;i<7;++i) @autoreleasepool {
        struct Read97 r={.begin=begin,.deadline=end,.plain377=YES,.terminal=-1,.movie389=file.movie389,
                         .fileBytes=file.fileBytes,.tracks=YES};
        CMSampleTimingInfo t={CMTimeMake(1,30),kCMTimeZero,i==2?kCMTimeInvalid:kCMTimeZero};
        __attribute__((objc_precise_lifetime)) NSMutableData *payload=nil;
        if (i<5) {
            assert(!CVPixelBufferLockBaseAddress(img,0));
            uint8_t *p=CVPixelBufferGetBaseAddress(img);
            size_t stride=CVPixelBufferGetBytesPerRow(img);
            assert(p && stride>=Row389);
            for (int y=0;y<720;++y) {
                memset(p+y*stride,0x53,stride);
                memcpy(p+y*stride,input+y*Row389,Row389);
            }
            if (i==1) p[719*stride+Row389-1]^=1;
            assert(!CVPixelBufferUnlockBaseAddress(img,0));
            assert(!CMSampleBufferCreateReadyWithImageBuffer(NULL,img,desc,&t,&picture));
        } else {
            // The precisely scoped owner retains borrowed memory across the split.
            payload=[NSMutableData dataWithBytes:input length:Bytes389];
            if (i==6) ((uint8_t *)payload.mutableBytes)[Bytes389-1]^=1;
            CMBlockBufferRef block=NULL;
            size_t n=Bytes389, split=6345;
            assert(!CMBlockBufferCreateWithMemoryBlock(NULL,payload.mutableBytes,split,
                    kCFAllocatorNull,NULL,0,split,0,&block));
            assert(!CMBlockBufferAppendMemoryBlock(block,(uint8_t *)payload.mutableBytes+split,n-split,
                    kCFAllocatorNull,NULL,0,n-split,0));
            assert(!CMSampleBufferCreateReady(NULL,block,desc,1,1,&t,1,&n,&picture));
            CFRelease(block);
        }
        copies=0;limit=i==3?1:5;extra=i==4;
        decoded329(&r,(AVAssetReader *)out,(AVAssetReaderTrackOutput *)out,yes);
        assert(!strcmp(r.status,stages[i]));
        if (i==3) {
            assert(!r.sample389 && !r.outputs389 && r.markers==1);
            NSDictionary *result=nativeReport389(&r,yes);
            assert([result[@"status"] isEqual:@"count"] && result[@"sample"]==NSNull.null);
            NSDictionary *x=result[@"transfer"];
            assert([x[@"status"] isEqual:@"ok"] && [x[@"matched"] boolValue]);
            assert([x[@"checked"] unsignedIntValue]==1382400 && [x[@"crc"] unsignedIntValue]==0x7231fb6du);
        } else {
            assert([r.sample389[@"kind"] isEqual:(i<5?@"image":@"block")]);
            assert([r.sample389[@"checked"] unsignedIntValue]==1843200);
            assert([r.sample389[@"matched"] boolValue]==(i!=1 && i!=6));
            if (i==4) assert(r.outputs389==2 && copies==3);
            else assert(r.outputs389==1 && r.markers==4 && r.terminal==2 && copies==6);
        }
        CFRelease(picture);

    }
    file.status="count";
    __block int calls=0;
    HD97Gate mid=^BOOL{ return ++calls<12; };
    NSDictionary *cancel=nativeReport389(&file,mid);
    assert(calls==12 && [cancel isEqual:@{@"status":@"cancelled"}]);
    assert(!transfer389(&file,^BOOL{ return NO; }));
    file.status="count";file.deadline=1;
    assert([nativeReport389(&file,yes) isEqual:@{@"status":@"deadline"}]);
    CFRelease(marker);CFRelease(desc);CVPixelBufferRelease(img);
    puts("7 native paths, transfer independent, cancellation and deadline");
}

int main(int argc,char **argv) {
    @autoreleasepool {
        (void)argv;
        dispatch_semaphore_t done=dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
            @autoreleasepool { nativeTest(argc==2); }
            dispatch_semaphore_signal(done);
        });
        assert(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,7000000000ll)));
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class Native389(unittest.TestCase):
    def test_native_samples_and_separate_transfer(self):
        with tempfile.TemporaryDirectory() as root:
            temp = Path(root)
            exe = temp / "fixture"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            args = ["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=14.4", "-fobjc-arc",
                    "-fblocks", "-Wall", "-Wextra", "-Werror", "-O1", "-DTB_AV_LOCAL=1", "-DTB_AV_HD89=1",
                    "-DTB_AV_HEVC90=1", "-DTB_AV_READER329=1", "-DTB_AV_PLAIN377=1", "-DTB_AV_NATIVE389=1",
                    "-I", TOOLS/"tb321fu-check27", "-x", "objective-c", "-", "-framework", "Foundation",
                    "-framework", "AVFoundation", "-framework", "CoreMedia", "-framework", "CoreVideo",
                    "-framework", "VideoToolbox", "-lz", "-o", exe]
            subprocess.run(args, input=SOURCE.encode(), check=True, cwd=temp, env=env, timeout=25)
            maker = runpy.run_path(str(TOOLS/"tb321fu-av27"/"plain377.py"))
            movie = maker["plain377_asset"]()
            path = temp / maker["PLAIN377_NAME"]
            path.write_bytes(movie[:-1] + bytes([movie[-1] ^ 1]))
            subprocess.run([exe], check=True, cwd=temp, env=env, timeout=9)
            path.write_bytes(movie)
            run = subprocess.run([exe, "valid"], check=True, stdout=subprocess.PIPE, env=env, cwd=temp, timeout=9)
            self.assertIn(b"7 native paths, transfer independent", run.stdout)
