# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Public CoreVideo buffers, synthetic Reader, private inputs and the real v25 guards."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FIXED = "tb321fu-av27-2vuy-1df419a16f26679a.mov"
SOURCE = r"""
#import "HD97Reader.m"
#import "HD97Pixel.m"
#include <assert.h>

static CMSampleBufferRef pic, marker;
static unsigned copies;
static BOOL onlyMarker;
@interface Synthetic377 : NSObject
@end
@implementation Synthetic377
- (BOOL)startReading { return YES; }
- (AVAssetReaderStatus)status { return copies>=2 ? AVAssetReaderStatusCompleted : AVAssetReaderStatusReading; }
- (CMSampleBufferRef)copyNextSampleBuffer CF_RETURNS_RETAINED {
    if (++copies==1) return (CMSampleBufferRef)CFRetain(onlyMarker ? marker : pic);
    return NULL;
}
@end

static void fill377(CVPixelBufferRef p,int corrupt) {
    assert(!CVPixelBufferLockBaseAddress(p,0));
    for (int i=0; i<2; ++i) {
        size_t stride=CVPixelBufferGetBytesPerRowOfPlane(p,i), h=CVPixelBufferGetHeightOfPlane(p,i);
        uint8_t *base=CVPixelBufferGetBaseAddressOfPlane(p,i);
        assert(stride>=1280 && h==(i ? 360 : 720));
        for (size_t y=0; y<h; ++y) {
            uint8_t *row=base+stride*y;
            // Independent construction. Write non-picture padding where present.
            memset(row,0x93,stride);
            if (i) memset(row,128,1280);
            else {
                memset(row,y<360 ? 48 : 192,640);
                memset(row+640,y<360 ? 192 : 48,640);
            }
        }
        if (i==corrupt) base[(h-1)*stride+1279]^=1;
    }
    assert(!CVPixelBufferUnlockBaseAddress(p,0));
}

static void sample377(CVPixelBufferRef p, BOOL partial) {
    CMVideoFormatDescriptionRef desc=NULL;
    assert(!CMVideoFormatDescriptionCreateForImageBuffer(NULL,p,&desc));
    CMSampleTimingInfo times={partial ? kCMTimeInvalid : CMTimeMake(1,30),kCMTimeZero,
                              partial ? kCMTimeInvalid : kCMTimeZero};
    assert(!CMSampleBufferCreateReadyWithImageBuffer(NULL,p,desc,&times,&pic));
    CFRelease(desc);
}
static void run377(NSString *expectFile) {
    uint64_t begin=HD97NowNS(), end=begin+6000000000ull;
    HD97Gate yes=^BOOL{ return YES; };
    HD97Observe329 never=^BOOL(unsigned i){ (void)i; assert(0); return NO; };
    struct Read97 raw={.begin=begin,.deadline=end,.plain377=YES};
    assert(!checkedPlain377(&raw,yes) && !raw.fileBytes && [@(raw.status) isEqual:expectFile]);
    NSDictionary *pair=HD97ReadPair377(end,yes,never);
    assert(pair.count==4 && [pair[@"reader"][@"status"] isEqual:@"local_file"]);
    assert([pair[@"plain377"][@"status"] isEqual:expectFile] && ![pair[@"plain377"][@"images"] unsignedIntValue]);
    assert([pair[@"reader_us"] unsignedLongLongValue]+[pair[@"plain_us"] unsignedLongLongValue]<6000000);
    __block unsigned gates=0;
    HD97Gate reject=^BOOL{ ++gates; return NO; };
    assert([HD97ReadPair377(1,reject,never) isEqual:@{@"status":@"deadline"}] && !gates);
    assert([HD97ReadPair377(end+6000000000ull,reject,never) isEqual:@{@"status":@"deadline"}] && !gates);
    assert([HD97ReadPair377(end,reject,never) isEqual:@{@"status":@"cancelled"}] && gates==1);
    HD97Gate exception=^BOOL{ @throw [NSException exceptionWithName:@"fixture" reason:nil userInfo:nil]; };
    assert([HD97ReadPair377(end,exception,never) isEqual:@{@"status":@"exception"}]);
    if (![expectFile isEqual:@"sha256"]) return;
    // A cancellation during streaming verification must discard the entire pair.
    gates=0;
    HD97Gate mid=^BOOL{ return ++gates<12; };
    assert([HD97ReadPair377(end,mid,never) isEqual:@{@"status":@"cancelled"}] && gates==12);
    NSDictionary *attrs=@{(__bridge NSString *)kCVPixelBufferBytesPerRowAlignmentKey:@512};
    CVPixelBufferRef p=NULL;
    assert(!CVPixelBufferCreate(NULL,1280,720,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                (__bridge CFDictionaryRef)attrs,&p));
    CVBufferSetAttachment(p,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2,kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(p,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2,kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(p,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2,kCVAttachmentMode_ShouldPropagate);
    assert(!CMSampleBufferCreateReady(NULL,NULL,NULL,0,0,NULL,0,NULL,&marker));
    Synthetic377 *source=[Synthetic377 new];
    const char *expected[]={"ok","decoded_pts","pixels","pixels","color","count"};
    for (unsigned i=0;i<6;++i) {
        onlyMarker=i==5; copies=0;
        fill377(p,i==2 ? 0 : i==3 ? 1 : -1);
        if (i==4) CVBufferRemoveAttachment(p,kCVImageBufferYCbCrMatrixKey);
        sample377(p,i==1);
        struct Read97 one={.begin=begin,.deadline=end,.plain377=YES,.terminal=-1};
        decoded329(&one,(AVAssetReader *)source,(AVAssetReaderTrackOutput *)source,yes);
        assert(copies==2 && one.terminal==2 && !strcmp(one.status,expected[i]));
        if (onlyMarker) assert(!one.image && !one.images && one.markers==1);
        else {
            BOOL good=i!=2 && i!=3;
            assert(one.images==1 && one.image && [one.image[@"byte_match"] boolValue]==good);
            assert(([one.image[@"crc"] unsignedIntValue]==0x7231fb6du)==good);
            assert([one.image[@"checked"] unsignedIntValue]==1382400);
            assert([one.image[@"matched"] boolValue]==good);
            assert([one.image[@"pts"] isEqual:@"match"] && [one.image[@"output_pts"] isEqual:@"match"]);
            if (i==1) assert([one.image[@"dts"] isEqual:@"absent"] && [one.image[@"duration"] isEqual:@"absent"]);
        }
        if (!i) {
            struct Read97 hevc={.begin=begin,.deadline=end,.terminal=-1};
            copies=0;
            decoded329(&hevc,(AVAssetReader *)source,(AVAssetReaderTrackOutput *)source,yes);
            assert(!strcmp(hevc.status,"pixels") && !hevc.image[@"byte_match"]);
            NSMutableDictionary *alt=[one.image mutableCopy];
            one.image=alt;
            alt[@"duration"]=@"other"; assert(!strcmp(eof329(&one),"timing"));
            alt[@"description_matches"]=@NO; assert(!strcmp(eof329(&one),"description"));
            alt[@"matched"]=@NO; assert(!strcmp(eof329(&one),"pixels"));
            gates=0;
            NSDictionary *facts=nil;
            assert(!HD97CheckPlain377(p,end,mid,&facts) && gates==12);
            assert([facts[@"status"] isEqual:@"cancelled"] && !facts[@"checked"] && !facts[@"byte_match"]);
            printf("stride=%zu/%zu active=%u\n",CVPixelBufferGetBytesPerRowOfPlane(p,0),
                   CVPixelBufferGetBytesPerRowOfPlane(p,1),[one.image[@"checked"] unsignedIntValue]);
        }
        CFRelease(pic);
    }
    CFRelease(marker);
    CVPixelBufferRelease(p);
}

int main(int argc,char **argv) {
    @autoreleasepool {
        assert(argc==2);
        NSString *expected=@(argv[1]);
        dispatch_semaphore_t done=dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
            @autoreleasepool { run377(expected); }
            dispatch_semaphore_signal(done);
        });
        assert(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,6000000000ll)));
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class Plain377(unittest.TestCase):
    def test_paired_guards_and_independent_420v(self):
        with tempfile.TemporaryDirectory() as root:
            temp = Path(root)
            exe = temp / "fixture"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            args = ["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=14.4", "-fobjc-arc",
                    "-fblocks", "-Wall", "-Wextra", "-Werror", "-O1", "-DTB_AV_LOCAL=1", "-DTB_AV_HD89=1",
                    "-DTB_AV_HEVC90=1", "-DTB_AV_READER329=1", "-DTB_AV_PLAIN377=1", "-I", TOOLS/"tb321fu-check27",
                    "-x", "objective-c", "-", "-framework", "Foundation", "-framework", "AVFoundation",
                    "-framework", "CoreMedia", "-framework", "CoreVideo", "-lz", "-o", exe]
            subprocess.run(args, input=SOURCE.encode(), check=True, cwd=temp, env=env, timeout=25)
            source = temp / FIXED
            for case in ("missing", "short", "long", "symlink", "wrong"):
                with self.subTest(case=case):
                    if case == "symlink":
                        target = temp / 'same-size.mov'
                        target.write_bytes(bytes(1843941))
                        source.symlink_to(target)
                    elif case != "missing":
                        source.write_bytes(bytes(1843941+{"short": -1, "long": 1, "wrong": 0}[case]))
                    expect = "sha256" if case=="wrong" else "local_file"
                    result = subprocess.run([exe, expect], check=True, stdout=subprocess.PIPE, env=env, cwd=temp, timeout=8)
                    if case=="wrong":
                        self.assertIn(b"active=1382400", result.stdout)
                    source.unlink(missing_ok=True)
