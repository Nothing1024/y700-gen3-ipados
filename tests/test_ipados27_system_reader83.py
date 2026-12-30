# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Manual system reader. Fixed references and in-memory worker regression, no codec or app."""
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zlib

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
READER = (APP / "SystemHD82.m").read_text()
THUMBS = (
    "128d983131d3c6941cf218a38141d1c323388a09918a56b21570758f74214524",
    "6874524c47e37e02f19a99b13b9a9857ed1f9f78605a6a178cada2c001f3b4d9",
    "b987ee31faed128cfceeecc3e7148458b53a4433c1d5c71cc24bf56d309a85af",
    "d6d68b7406f8b483973a275b0d9f504a8f4c879b6185252dba6c85f0fd55ec51",
)


def extract(start, end):
    a = READER.index(start)
    return READER[a:READER.index(end, a)]


class Reader(unittest.TestCase):
    def test_pinned_and_local(self):
        self.assertEqual(sha256((APP / "HDMedia82.h").read_bytes()).hexdigest(),
                         "cbacbdad08fc5788d6d2501f300789677c75eaa3c5c6a6814d4e0a535525e65c")
        self.assertEqual(tuple(re.findall(r'"([0-9a-f]{64})"', READER)), THUMBS)
        for token in ("AVAssetReferenceRestrictionForbidAll", "asset.referenceRestrictions",
                      "O_NOFOLLOW", "CC_SHA256(", "asset.tracks.count != 1", "video.count != 1",
                      "!audio", "audio.count ||", "kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange",
                      "asset cancelLoading", "reader cancelReading", "CLOCK_MONOTONIC_RAW"):
            self.assertIn(token, READER)
        for token in ("AVPlayer", "IOSurface", "PixelBufferPool", "AVAudioSession", "VideoToolbox",
                      "NSURLSession", "PHPhoto", "UIImagePicker", "NSUserDefaults", "writeToFile",
                      "NSLog", "beginBackgroundTask", "sleep(", "DISPATCH_TIME_FOREVER"):
            self.assertNotIn(token, READER)
        self.assertEqual(READER.count("CVPixelBufferLockBaseAddress("), 1)
        self.assertEqual(READER.count("CVPixelBufferUnlockBaseAddress("), 1)
        self.assertEqual(READER.count("kCVPixelBufferLock_ReadOnly"), 2)
        self.assertLess(READER.index("matches(image.bytes"), READER.index('result[@"luma160"]'))

    @unittest.skipUnless(sys.platform == "darwin", "requires Foundation and CMTime")
    def test_synthetic_reader(self):
        # 320x180 and 3 synthetic pictures exercise the real active-row loop cheaply.
        pictures = [bytes([16 + 100*i])*(320*180) + bytes([128+i])*(320*90) for i in range(3)]
        source = HOST.replace("// RESULT", extract("struct Result {", "static uint64_t now"))
        source = source.replace("// GATE", extract("static BOOL proceed(", "static NSURL *checkedFile"))
        source = source.replace("// LOAD", extract("static NSArray<AVAssetTrack *> *load(",
                                                   "static AVAssetTrack *onlyVideo"))
        source = source.replace("// CHECKS", extract("static bool exact(", "static void run("))
        source = source.replace("// ENTRY", READER[READER.index("static bool decoded("):])
        source = source.replace("FRAME_CRCS", ", ".join(str(zlib.crc32(p))+"u" for p in pictures))
        source = source.replace("ALL_CRC", str(zlib.crc32(b"".join(pictures)))+"u")
        source = source.replace("SHA_OF_ZERO_GRAY", sha256(bytes(160*90)).hexdigest())
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT", None)
            exe = Path(td)/"reader"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-", "-I", APP,
                            "-fobjc-arc", "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-framework", "Foundation", "-framework", "CoreMedia", "-lz", "-o", exe],
                           input=source, text=True, check=True, cwd=td, env=env, timeout=30)
            subprocess.run([exe], check=True, env=env, cwd=td, timeout=8)


HOST = r"""
#import "SystemHD82.h"
#import "HDMedia82.h"
#import <CoreMedia/CMTime.h>
#include <dispatch/dispatch.h>
#include <CommonCrypto/CommonDigest.h>
#include <assert.h>
#include <zlib.h>

// The local stub vends times and a padded two-plane synthetic image only.
enum { LumaBytes=14400, MaxFrames=30, W=320, H=180, Stride=W+27 };
static const char *const lumaSHA[]={"SHA_OF_ZERO_GRAY"};
static const uint32_t crcTable[]={FRAME_CRCS};
static const HDMedia82Clip mock[]={{
    "x","x",264,W,H,3,100,W*H*3/2,30000,1000,ALL_CRC,crcTable
}};
#define HDMedia82Clips mock
// RESULT

enum Case {
    Good, Missing, Mixed, NoPTS, BadPTS, BadDTS, BadDuration, Rounded, Indefinite, BadCRC, BadLayout,
    NoLock, NoUnlock, Gap, Extra, BadMarker, Markers, Hot, Back, Cancel, Deadline, Thermal,
    Blocked, Delayed, LateTrack, TrackFailure, StartFailure, NoEOF, LateEOF, BadThumbnail,
    LateCancel, Unready, Throw, ThrowFinal
};
static enum Case fault;
static uint8_t planes[Stride*(H+H/2)];
static BOOL cancelled, mainThread, hot;
static uint64_t clockNS, until;
static unsigned waits, reads, sent, releases, locks, unlocks, starts, gates, callbacks;
static uint64_t now(void) { return clockNS; }
@interface Host : NSObject
+ (Host *)processInfo;
+ (BOOL)isMainThread;
@property (readonly) NSProcessInfoThermalState thermalState;
@property (readonly) NSInteger status;
@property (readonly) NSError *error;
- (BOOL)startReading;
- (void)loadTracksWithMediaType:(NSString *)type
             completionHandler:(void (^)(NSArray<Host *> *, NSError *))block;
- (void *)copyNextSampleBuffer;
@end
static void (^late)(NSArray<Host *> *, NSError *);
enum { AVAssetReaderStatusCompleted=2 };
typedef struct {
    int count;
    CMTime pts,dts,duration;
} Picture;
static Picture fixtureSample;
@implementation Host
+ (Host *)processInfo { return [Host new]; }
+ (BOOL)isMainThread { return mainThread; }
- (NSProcessInfoThermalState)thermalState {
    return hot ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateNominal;
}
- (void)loadTracksWithMediaType:(NSString *)type
             completionHandler:(void (^)(NSArray<Host *> *, NSError *))block {
    assert([type isEqual:@"video"]);
    ++callbacks;
    if (fault==Blocked || fault==Delayed || fault==LateTrack || fault==Cancel) late=[block copy];
    else if (fault==TrackFailure) block(nil,self.error);
    else block(@[self],nil);
}
- (BOOL)startReading {
    ++starts;
    if (fault==Deadline) clockNS=until;
    if (fault==Throw) @throw [NSException exceptionWithName:@"stub" reason:nil userInfo:nil];
    return fault!=StartFailure;
}
- (NSInteger)status { return fault==NoEOF ? 0 : AVAssetReaderStatusCompleted; }
- (NSError *)error { return [NSError errorWithDomain:@"stub" code:-7 userInfo:nil]; }
- (void *)copyNextSampleBuffer {
    ++reads;
    if (fault==BadMarker || fault==Markers) {
        if (fault==BadMarker || reads<=11) { fixtureSample=(Picture){0}; return &fixtureSample; }
    }
    if (sent == (fault==Gap ? 2u : fault==Extra ? 4u : 3u)) {
        if (fault==LateEOF) clockNS=until;
        return NULL;
    }
    unsigned i=sent++;
    fixtureSample=(Picture){1,CMTimeMake(i,30),CMTimeMake(i,30),CMTimeMake(1,30)};
    memset(planes,0x73,sizeof planes);
    for (unsigned y=0;y<H+H/2;y++)
        memset(planes+y*Stride,y<H ? 16+100*i : 128+i,W);
    if (fault==Missing || (fault==Mixed && i==1)) fixtureSample.duration=fixtureSample.dts=kCMTimeInvalid;
    if (fault==NoPTS && i==1) fixtureSample.pts=kCMTimeInvalid;
    if (fault==BadPTS && i==1) fixtureSample.pts.value++;
    if (fault==BadDTS && i==1) fixtureSample.dts.value++;
    if (fault==BadDuration && i==2) fixtureSample.duration.value++;
    if (fault==Indefinite && i==1) fixtureSample.duration=kCMTimeIndefinite;
    if (fault==Rounded && i==1) fixtureSample.pts.flags|=kCMTimeFlags_HasBeenRounded;
    if (fault==BadCRC && i==2) planes[Stride*(H+H/2-1)+W-1]^=1;
    if (fault==Thermal && i==1) hot=YES;
    if (fault==Back && i==1) cancelled=YES;
    return &fixtureSample;
}
@end

#define NSThread Host
#define NSProcessInfo Host
#define AVAssetTrack Host
#define AVAssetReader Host
#define AVAssetReaderTrackOutput Host
#define AVURLAsset Host
typedef NSString *AVMediaType;
static long replayWait(dispatch_semaphore_t done, dispatch_time_t delay) {
    ++waits;
    assert(delay && delay<=50000000);
    if (!dispatch_semaphore_wait(done,DISPATCH_TIME_NOW)) return 0;
    clockNS+=delay;
    if (fault==Cancel) cancelled=YES;
    if ((fault==Delayed && waits==2) || fault==LateTrack) {
        late(@[[Host new]],nil);
        late=nil;
        if (fault==LateTrack) clockNS=until;
        return dispatch_semaphore_wait(done,DISPATCH_TIME_NOW);
    }
    return 1;
}
#define dispatch_time(origin,delay) ((dispatch_time_t)(delay))
#define dispatch_semaphore_wait replayWait
// GATE
// LOAD

#define CMSampleBufferRef Picture *
#define CMItemCount int
#define CMSampleBufferGetNumSamples(s) ((s)->count)
#define CMSampleBufferIsValid(s) ((s)!=NULL)
#define CMSampleBufferGetDataBuffer(s) NULL
#define CMSampleBufferGetImageBuffer(s) ((s)->count ? planes : NULL)
#define CMSampleBufferGetTotalSampleSize(s) (fault==BadMarker)
#define CMSampleBufferDataIsReady(s) (fault!=Unready)
#define CMSampleBufferGetPresentationTimeStamp(s) ((s)->pts)
#define CMSampleBufferGetDecodeTimeStamp(s) ((s)->dts)
#define CMSampleBufferGetDuration(s) ((s)->duration)
#define CVPixelBufferRef uint8_t *
#define kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange 42
#define CVPixelBufferGetPixelFormatType(p) 42
#define CVPixelBufferGetWidth(p) W
#define CVPixelBufferGetHeight(p) H
#define CVPixelBufferGetPlaneCount(p) 2
#define CVPixelBufferGetWidthOfPlane(p,i) ((unsigned)W>>(i))
#define CVPixelBufferGetHeightOfPlane(p,i) ((unsigned)H>>(i))
#define CVPixelBufferGetBaseAddressOfPlane(p,i) ((p)+(i)*H*Stride)
#define CVPixelBufferGetBytesPerRowOfPlane(p,i) ((i)&&fault==BadLayout ? W-1 : Stride)
#define CVPixelBufferLockBaseAddress(p,f) (++locks,fault==NoLock ? -2 : 0)
#define CVPixelBufferUnlockBaseAddress(p,f) (++unlocks,fault==NoUnlock ? -3 : 0)
#define CFRelease(s) do { assert(s==&fixtureSample); ++releases; } while(0)
// CHECKS

static void run(unsigned slot,const HDMedia82Clip *m,struct Result *r,BOOL (^eligible)(void)) {
    assert(slot==0);
    Host *stub=[Host new];
    if (!load(stub,@"video",r,eligible)) return;
    r->verified=m->bytes; r->tracksOK=true;
    readFrames(stub,stub,m,r,eligible);
    if (fault==BadThumbnail) r->luma[LumaBytes-1]^=1;
}
// ENTRY
static unsigned finalGate;
static NSDictionary *attempt(enum Case test, uint64_t budget, NSString *stage) {
    fault=test;
    clockNS=9000000000;
    until=clockNS+budget;
    mainThread=cancelled=NO;
    hot=fault==Hot;
    waits=reads=sent=releases=locks=unlocks=starts=gates=callbacks=0;
    assert(!late);
    NSDictionary *row=HDRead82Until(0,until,^BOOL{
        ++gates;
        if (fault==ThrowFinal && gates==finalGate)
            @throw [NSException exceptionWithName:@"late" reason:nil userInfo:nil];
        if (fault==LateCancel && gates==finalGate) cancelled=YES;
        return !cancelled;
    });
    if (![row[@"stage"] isEqual:stage]) {
        fprintf(stderr,"case %d expected %s got %s\n",test,stage.UTF8String,[row[@"stage"] UTF8String]);
        abort();
    }
    assert(locks==unlocks+(test==NoLock));
    assert(releases==sent+[row[@"empty_markers"] unsignedIntValue]+(test==BadMarker));
    NSData *thumb=row[@"luma160"];
    if ([stage isEqual:@"ok"] || [stage isEqual:@"decoded_pts"]) {
        assert(thumb.length==14400 && ![thumb isKindOfClass:NSMutableData.class]);
        assert([row[@"completed"] boolValue] && [row[@"single_video_no_audio"] boolValue]);
        assert([row[@"crc_match"] intValue]==3 && [row[@"pts_match"] intValue]==3);
        assert([row[@"nv12_bytes"] intValue]==3*W*H*3/2 && [row[@"all"] unsignedIntValue]==ALL_CRC);
        assert([row[@"strict_timing"] boolValue]==[stage isEqual:@"ok"]);
        for (unsigned i=0;i<thumb.length;i++) assert(((const uint8_t *)thumb.bytes)[i]==0);
    } else assert(!thumb);
    if (late) {
        assert(!starts && !reads);
        late(@[[Host new]],nil);
        late=nil;
        assert(!row[@"luma160"] && [row[@"stage"] isEqual:stage]);
    }
    return row;
}

static void geometry(unsigned w,unsigned h) {
    unsigned stride=w+31;
    uint8_t out[14402]={0};
    uint8_t *base=malloc((size_t)stride*h);
    assert(base);
    memset(base,0xa5,(size_t)stride*h);
    for (unsigned i=0;i<14400;i++) {
        unsigned x=i%160,y=i/160;
        base[((2*y+1)*h/180)*stride+(2*x+1)*w/320]=(uint8_t)i;
    }
    firstLuma(out+1,base,stride,w);
    assert(!out[0] && !out[14401]);
    for (unsigned i=0;i<14400;i++) {
        int yy=(int)(i%256)-16;
        int v=yy<0?0:yy>219?255:(int)(yy*255./219.+.5);
        assert(out[i+1]==v);
    }
    free(base);
}

int main(void) {
    @autoreleasepool {
        geometry(1920,1080); geometry(3840,2160);
        uint64_t d=6ull*NSEC_PER_SEC;
        NSDictionary *r=attempt(Good,d,@"ok");
        finalGate=gates;
        assert([r[@"duration_match"] intValue]==3 && [r[@"dts_match"] intValue]==3);
        assert([r[@"last_duration"][0] intValue]==1 && [r[@"last_duration"][1] intValue]==30);
        attempt(LateCancel,d,@"cancelled");
        attempt(ThrowFinal,d,@"exception");
        r=attempt(Missing,d,@"decoded_pts");
        assert([r[@"duration_invalid"] intValue]==3 && [r[@"dts_absent"] intValue]==3);
        assert([r[@"duration_match"] intValue]==0 && [r[@"dts_match"] intValue]==0);
        assert(r[@"last_duration"]==NSNull.null);
        r=attempt(Mixed,d,@"decoded_pts");
        assert([r[@"duration_invalid"] intValue]==1 && [r[@"dts_absent"] intValue]==1);
        assert([r[@"duration_match"] intValue]==2 && [r[@"dts_match"] intValue]==2);
        r=attempt(NoPTS,d,@"pts");
        assert([r[@"pts_match"] intValue]==2 && [r[@"pts_absent"] intValue]==1);
        r=attempt(BadPTS,d,@"pts");
        assert([r[@"pts_match"] intValue]==2 && [r[@"pts_absent"] intValue]==0);
        r=attempt(BadDTS,d,@"dts"); assert([r[@"dts_absent"] intValue]==0);
        r=attempt(BadDuration,d,@"duration"); assert([r[@"duration_invalid"] intValue]==0);
        attempt(Rounded,d,@"pts"); attempt(Indefinite,d,@"duration");
        r=attempt(BadCRC,d,@"crc"); assert([r[@"crc_match"] intValue]==2);
        attempt(BadLayout,d,@"nv12"); assert(locks==1);
        r=attempt(NoLock,d,@"nv12"); assert([r[@"error"] intValue]==-2);
        r=attempt(NoUnlock,d,@"nv12"); assert([r[@"error"] intValue]==-3);
        attempt(Gap,d,@"count"); attempt(Extra,d,@"sample"); attempt(Unready,d,@"sample");
        attempt(BadMarker,d,@"marker"); r=attempt(Markers,d,@"ok");
        assert([r[@"empty_markers"] intValue]==11 && sent==3);
        attempt(Hot,d,@"thermal"); assert(!callbacks);
        attempt(Back,d,@"cancelled"); assert(reads==2 && locks==1);
        attempt(Cancel,d,@"cancelled"); assert(waits==1 && !starts);
        attempt(Deadline,d,@"deadline"); assert(starts==1 && !reads);
        attempt(Thermal,d,@"thermal"); assert(reads==2 && locks==1);
        attempt(Blocked,118000000,@"deadline"); assert(waits==3 && clockNS==until);
        attempt(Delayed,d,@"ok"); assert(waits==2);
        attempt(LateTrack,d,@"deadline"); assert(!starts);
        r=attempt(TrackFailure,d,@"load_tracks"); assert([r[@"error"] intValue]==-7);
        r=attempt(StartFailure,d,@"start"); assert([r[@"error"] intValue]==-7);
        r=attempt(NoEOF,d,@"read"); assert([r[@"error"] intValue]==-7);
        r=attempt(LateEOF,d,@"deadline"); assert(sent==3 && ![r[@"completed"] boolValue]);
        attempt(BadThumbnail,d,@"thumbnail"); attempt(Throw,d,@"exception");
        attempt(Good,0,@"deadline"); assert(!callbacks);
        attempt(Good,d+1,@"deadline"); assert(!callbacks);
        assert([HDRead82Until(0,clockNS+d,nil)[@"stage"] isEqual:@"cancelled"]);
        assert([HDRead82Until(4,clockNS+d,nil)[@"stage"] isEqual:@"invalid_call"]);
        mainThread=YES;
        assert([HDRead82Until(0,clockNS+d,nil)[@"stage"] isEqual:@"invalid_call"]);
        assert(!callbacks);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
