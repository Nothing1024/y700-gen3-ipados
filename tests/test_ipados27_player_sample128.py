# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Worker-level tests. File, clock, asset, track and pixel inputs are all stubs."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zlib


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"


def harness():
    # Two synthetic zero-filled files and a deterministic active-row pattern.
    crc = 0
    for y in range(1620):
        crc = zlib.crc32(bytes([y % 251])*1920, crc)
    return (HOST.replace("DIGEST0", hashlib.sha256(bytes(116251)).hexdigest())
                .replace("DIGEST1", hashlib.sha256(bytes(92580)).hexdigest())
                .replace("SYNTHETIC_CRC", str(crc)+"u"))


class Player128(unittest.TestCase):
    def test_references_and_worker_scope(self):
        source = (APP/"PlayerSample128.m").read_text()
        table = (APP/"HDMedia82.h").read_text()
        for slot, codec, prefix in ((0, 264, "9bed7293171efea7"), (1, 265, "0be1a3eda669e1e8")):
            name = f"tb321fu-av27-{codec}-{prefix}.mp4"
            self.assertIn(name, table)
            self.assertIn(name, source)
            block = table.split(f"HDMedia82CRC{slot}[30] = {{", 1)[1].split("};", 1)[0]
            crc = re.findall(r"0x[0-9a-f]{8}u", block)
            self.assertEqual((len(crc), len(set(crc))), (30, 30))
        self.assertEqual(source.count(".mp4"), 2)
        self.assertEqual(source.count("CVPixelBufferLockBaseAddress("), 1)
        self.assertEqual(source.count("CVPixelBufferUnlockBaseAddress("), 1)
        for word in ("NSBundle.mainBundle.resourceURL", "AVAssetReferenceRestrictionForbidAll",
                     "asset.referenceRestrictions", "O_NOFOLLOW", "CC_SHA256(", "CLOCK_MONOTONIC_RAW",
                     "AVMediaTypeAudio", "kCVPixelBufferLock_ReadOnly", "CVPixelBufferGetDataSize"):
            self.assertIn(word, source)
        for word in ("AVPlayer", "NSURLSession", "CVPixelBufferCreate", "IOSurface", "VideoToolbox",
                     "AVAssetReader", "AVAudioSession", "dispatch_get_main_queue", "DISPATCH_TIME_FOREVER"):
            self.assertNotIn(word, source)

    @unittest.skipUnless(sys.platform == "darwin", "uses a Foundation-only synthetic host")
    def test_stubbed_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, HOME=folder, TMPDIR=folder, CLANG_MODULE_CACHE_PATH=folder+"/modules")
            env.pop("SDKROOT", None)
            exe = Path(folder)/"sample128"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-", "-I", APP,
                            "-fblocks", "-fobjc-arc", "-fno-modules", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-framework", "Foundation", "-lz", "-o", exe],
                           cwd=folder, env=env, input=harness(), text=True, check=True, timeout=30)
            subprocess.run([exe], cwd=folder, env=env, check=True, timeout=8)


HOST = r"""
#import "PlayerSample128.h"
#import "HDMedia82.h"
#import <AVFoundation/AVAssetTrack.h>
#import <CoreMedia/CoreMedia.h>
#include <CommonCrypto/CommonDigest.h>
#include <TargetConditionals.h>
#include <dispatch/dispatch.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

enum Scenario {
    Normal, Main, Hot, Ineligible, BadSize, NotRegular, Truncated, Extra, Changed, Interrupted,
    Reference, NoVideo, Audio, ExtraTrack, Late, Fails, Throws, WrongCodec, WrongSize,
    Not420, Geometry, Overlap, Short, TooWide, Absent, BadLock, BadUnlock, CancelRows,
    ThrowRows, ExpiredUnlock
};
static enum Scenario state;
static unsigned selected, closed, created, cancelled, pending, locks, unlocks, rows;
static size_t offset;
static uint64_t ticks;
static HDMedia82Clip clips[2];
static uint32_t reference[2][30];
enum { Stride = 2048 };
static uint8_t image[Stride*1620];

@interface Environment128 : NSObject
+ (BOOL)isMainThread;
+ (Environment128 *)processInfo;
+ (Environment128 *)mainBundle;
- (NSProcessInfoThermalState)thermalState;
- (NSURL *)resourceURL;
@end
@implementation Environment128
+ (BOOL)isMainThread { return state == Main; }
+ (Environment128 *)processInfo { return [self new]; }
+ (Environment128 *)mainBundle { return [self new]; }
- (NSProcessInfoThermalState)thermalState {
    return state == Hot ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateNominal;
}
- (NSURL *)resourceURL { return [NSURL URLWithString:@"file:///synthetic/"]; }
@end

@interface Asset128 : NSObject
- (instancetype)initWithURL:(NSURL *)url options:(NSDictionary *)options;
- (NSUInteger)referenceRestrictions;
- (NSArray *)tracks;
- (NSArray *)formatDescriptions;
- (void)loadTracksWithMediaType:(NSString *)type
             completionHandler:(void (^)(NSArray<Asset128 *> *, NSError *))block;
- (void)cancelLoading;
@end
static void (^late)(NSArray<Asset128 *> *, NSError *);
@implementation Asset128
- (instancetype)initWithURL:(NSURL *)url options:(NSDictionary *)options {
    assert(closed == 1 && url.isFileURL && [url.lastPathComponent isEqual:@(clips[selected].name)]);
    assert([options[@"policy"] unsignedIntegerValue] == AVAssetReferenceRestrictionForbidAll);
    assert([options[@"mime"] isEqual:@"video/mp4"]);
    for (NSString *key in @[@"cell", @"expensive", @"constrained", @"alias"])
        assert([options[key] isEqual:@NO]);
    ++created;
    return [super init];
}
- (NSUInteger)referenceRestrictions {
    return state == Reference ? 0 : AVAssetReferenceRestrictionForbidAll;
}
- (NSArray *)tracks { return state == ExtraTrack ? @[self,self] : @[self]; }
- (NSArray *)formatDescriptions { return @[@"format"]; }
- (void)cancelLoading { ++cancelled; }
- (void)loadTracksWithMediaType:(NSString *)type
             completionHandler:(void (^)(NSArray<Asset128 *> *, NSError *))block {
    if (state == Late) { late = [block copy]; ticks += 6ull*NSEC_PER_SEC; return; }
    if (state == Throws) @throw [NSException exceptionWithName:@"mock" reason:nil userInfo:nil];
    BOOL video = [type isEqual:@"video"];
    assert(video || [type isEqual:@"audio"]);
    BOOL present = video ? state != NoVideo : state == Audio;
    block(present ? @[self] : @[], state == Fails ? [NSError errorWithDomain:@"stub" code:1 userInfo:nil] : nil);
}
@end

static int open128(const char *path, int flags) {
    assert(!strcmp(strrchr(path,'/')+1,clips[selected].name));
    assert(flags == (O_RDONLY|O_CLOEXEC|O_NONBLOCK|O_NOFOLLOW));
    return 21;
}
static int stat128(int fd, struct stat *st) {
    assert(fd == 21);
    st->st_mode = state == NotRegular ? S_IFDIR : S_IFREG;
    st->st_size = clips[selected].bytes + (state == BadSize);
    return 0;
}
static ssize_t read128(int fd, void *buf, size_t count) {
    assert(fd == 21 && !closed && count);
    if (state == Interrupted) { ticks += 6ull*NSEC_PER_SEC; errno = EINTR; return -1; }
    size_t end = clips[selected].bytes + (state == Extra) - (state == Truncated);
    size_t n = MIN(count, MIN(end-offset, 8192u));
    memset(buf, 0, n);
    if (n && offset+n == end && state == Changed) ((uint8_t *)buf)[n-1] ^= 1;
    offset += n;
    return (ssize_t)n;
}
static int close128(int fd) { assert(fd == 21); ++closed; return 0; }

static CVReturn lock128(CVPixelBufferRef p, CVPixelBufferLockFlags f) {
    assert((const void *)p == image && !pending && f == kCVPixelBufferLock_ReadOnly);
    ++locks;
    if (state == BadLock) return -1;
    pending = 1;
    return 0;
}
static CVReturn unlock128(CVPixelBufferRef p, CVPixelBufferLockFlags f) {
    assert((const void *)p == image && pending && f == kCVPixelBufferLock_ReadOnly);
    pending = 0;
    ++unlocks;
    if (state == ExpiredUnlock) ticks += 6ull*NSEC_PER_SEC;
    return state == BadUnlock ? -1 : 0;
}
static uint8_t *plane128(unsigned i) {
    assert(pending && i < 2);
    if (i && state == Absent) return NULL;
    return image + (i && state != Overlap ? Stride*1080 : 0);
}
static uLong crc128(uLong crc, const Bytef *base, uInt n) {
    assert(pending && n == 1920 && base == image+Stride*rows);
    ++rows;
    return crc32(crc,base,n);
}

#define NSProcessInfo Environment128
#define NSThread Environment128
#define NSBundle Environment128
#define AVURLAsset Asset128
#define AVAssetTrack Asset128
#define AVURLAssetReferenceRestrictionsKey @"policy"
#define AVURLAssetOverrideMIMETypeKey @"mime"
#define AVURLAssetPreferPreciseDurationAndTimingKey @"precise"
#define AVURLAssetAllowsCellularAccessKey @"cell"
#define AVURLAssetAllowsExpensiveNetworkAccessKey @"expensive"
#define AVURLAssetAllowsConstrainedNetworkAccessKey @"constrained"
#define AVURLAssetShouldSupportAliasDataReferencesKey @"alias"
#define AVMediaTypeVideo @"video"
#define AVMediaTypeAudio @"audio"
#define CMFormatDescriptionGetTypeID() 1
#define CMFormatDescriptionGetMediaType(d) kCMMediaType_Video
#define CMFormatDescriptionGetMediaSubType(d) ((selected ^ (state == WrongCodec)) ? kCMVideoCodecType_HEVC : kCMVideoCodecType_H264)
#define CMVideoFormatDescriptionGetDimensions(d) ((CMVideoDimensions){1920,state == WrongSize ? 1088 : 1080})
#define CFGetTypeID(p) ((const void *)(p) == image ? 2 : 1)
#define CVPixelBufferGetTypeID() 2
#define CVPixelBufferGetPixelFormatType(p) (state == Not420 ? 0 : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)
#define CVPixelBufferGetWidth(p) 1920u
#define CVPixelBufferGetHeight(p) 1080u
#define CVPixelBufferIsPlanar(p) 1
#define CVPixelBufferGetPlaneCount(p) 2
#define CVPixelBufferGetWidthOfPlane(p,i) ((1920u >> (i)) + ((i) && state == Geometry))
#define CVPixelBufferGetHeightOfPlane(p,i) (1080u >> (i))
#define CVPixelBufferGetBytesPerRowOfPlane(p,i) (state == TooWide ? 16385 : Stride)
#define CVPixelBufferGetBaseAddressOfPlane(p,i) ((void)(p), plane128(i))
#define CVPixelBufferGetDataSize(p) (sizeof image - (state == Short ? Stride-1920+1 : 0))
#define CVPixelBufferLockBaseAddress lock128
#define CVPixelBufferUnlockBaseAddress unlock128
#define crc32 crc128
#define clock_gettime_nsec_np(which) ticks
#undef open
#undef fstat
#undef read
#undef close
#define open open128
#define fstat stat128
#define read read128
#define close close128
#define HDMedia82Clips clips
#define playerAsset128 testAsset128
#import "PlayerSample128.m"
#undef HDMedia82Clips

static BOOL active128(void) {
    if (state == ThrowRows && rows >= 32)
        @throw [NSException exceptionWithName:@"mock" reason:nil userInfo:nil];
    return state != Ineligible && !(state == CancelRows && rows >= 32);
}
static void assetCase(unsigned slot, enum Scenario test, NSString *expected) {
    selected = slot;
    state = test;
    ticks = 100;
    offset = closed = created = cancelled = 0;
    NSString *stage = nil;
    Asset128 *asset = testAsset128(slot, ^BOOL{ return active128(); }, &stage);
    assert([stage isEqual:expected]);
    assert((asset != nil) == [expected isEqual:@"ok"]);
    assert(closed == (slot < 2 && test != Main && test != Hot && test != Ineligible));
    assert(cancelled == (created && !asset));
    if (test == Late) {
        assert(late);
        late(@[[Asset128 new]],nil);
        late = nil;
        assert(!asset && [stage isEqual:@"deadline"]);
    }
}
static void imageCase(unsigned slot, enum Scenario test, int expected) {
    state = test;
    ticks = 100;
    rows = locks = unlocks = 0;
    CVPixelBufferRef pixel = (CVPixelBufferRef)(void *)image;
    int value = playerFrame128(slot,pixel,^BOOL{ return active128(); });
    assert(value == expected && !pending && locks <= 1 && unlocks + (test == BadLock) == locks);
    if (value >= 0 || value == PlayerFrame128Mismatch) assert(rows == 1620);
    if (test == CancelRows || test == ThrowRows) assert(rows == 32);
}
int main(void) {
    @autoreleasepool {
        memcpy(clips, HDMedia82Clips, sizeof clips);
        clips[0].sha256 = "DIGEST0";
        clips[1].sha256 = "DIGEST1";
        for (unsigned i = 0; i < 2; ++i) {
            clips[i].crc = reference[i];
            reference[i][i*29] = SYNTHETIC_CRC;
            assetCase(i,Normal,@"ok");
            assetCase(i,WrongCodec,@"format");
            assetCase(i,Changed,@"sha256");
        }
        assetCase(2,Normal,@"invalid_call");
        assetCase(0,Main,@"invalid_call");
        assetCase(0,Hot,@"thermal");
        assetCase(0,Ineligible,@"cancelled");
        assetCase(0,BadSize,@"local_file");
        assetCase(0,NotRegular,@"local_file");
        assetCase(0,Truncated,@"local_file");
        assetCase(0,Extra,@"local_file");
        assetCase(0,Interrupted,@"deadline");
        assetCase(0,Reference,@"reference_policy");
        assetCase(0,NoVideo,@"track_count");
        assetCase(0,Audio,@"track_count");
        assetCase(0,ExtraTrack,@"track_count");
        assetCase(0,Late,@"deadline");
        assetCase(0,Fails,@"load_tracks");
        assetCase(0,Throws,@"exception");
        assetCase(0,WrongSize,@"format");
        for (unsigned y=0; y<1620; ++y) memset(image+y*Stride, y%251, 1920);
        imageCase(0,Normal,0);
        for (unsigned y=0; y<1620; ++y) memset(image+y*Stride+1920, 255, Stride-1920);
        imageCase(1,Normal,29);
        reference[0][15] = SYNTHETIC_CRC;
        imageCase(0,Normal,PlayerFrame128Mismatch);
        image[Stride*1619+1919] ^= 1;
        imageCase(1,Normal,PlayerFrame128Mismatch);
        image[Stride*1619+1919] ^= 1;
        image[0] ^= 1;
        imageCase(1,Normal,PlayerFrame128Mismatch);
        image[0] ^= 1;
        imageCase(2,Normal,PlayerFrame128Format);
        assert(playerFrame128(0,NULL,^BOOL{ return YES; }) == PlayerFrame128Missing);
        imageCase(1,Not420,PlayerFrame128Format);
        imageCase(1,Geometry,PlayerFrame128Format);
        imageCase(1,Overlap,PlayerFrame128Format);
        imageCase(1,Short,PlayerFrame128Format);
        imageCase(1,TooWide,PlayerFrame128Format);
        imageCase(1,Absent,PlayerFrame128Unreadable);
        imageCase(1,BadLock,PlayerFrame128Unreadable);
        imageCase(1,BadUnlock,PlayerFrame128Unreadable);
        imageCase(1,Hot,PlayerFrame128Cancelled);
        imageCase(1,CancelRows,PlayerFrame128Cancelled);
        imageCase(1,ThrowRows,PlayerFrame128Unreadable);
        imageCase(1,ExpiredUnlock,PlayerFrame128Cancelled);
    }
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
