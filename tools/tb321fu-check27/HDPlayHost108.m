// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mac verification only. Input is two fixed uncompressed YUV420P fixtures.
#import "PreviewHD.h"
#import <QuartzCore/QuartzCore.h>
#include <TargetConditionals.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <zlib.h>

#if !TARGET_OS_OSX || !CHECK27_HD_PLAY
#error "The test consumer must never be included in an iOS app"
#endif

enum { W108 = 1920, H108 = 1080, Pixels108 = W108*H108, Bytes108 = Pixels108*4 };
static unsigned channel108(int v) {
    return v < 0 ? 0 : v >= 255*256 ? 255 : (v + 128) / 256;
}

// Use scalar 32-bit arithmetic on the CLI decoder's three planes. This does
// not use the in-app SIMD converter or the generated RGBA/checksum tables.
static BOOL matches108(CGImageRef image, uint8_t *ref, uLong *streamCRC) {
    if (!image || CGImageGetWidth(image) != W108 || CGImageGetHeight(image) != H108 ||
        CGImageGetBytesPerRow(image) != W108*4 ||
        fread(ref, 1, Pixels108*3/2, stdin) != Pixels108*3/2) return NO;
    CGDataProviderRef provider = CGImageGetDataProvider(image);
    CFDataRef data = provider ? CGDataProviderCopyData(provider) : NULL;
    if (!data) return NO;
    BOOL matched = CFDataGetLength(data) == Bytes108;
    const UInt8 *px = CFDataGetBytePtr(data);
    for (unsigned y = 0; matched && y < H108; ++y) {
        for (unsigned x = 0; x < W108; ++x) {
            unsigned i = y*W108+x, j = y/2*(W108/2) + x/2 + Pixels108;
            const int l = 298*(ref[i]-16), cb = ref[j]-128, cr = ref[j+Pixels108/4]-128;
            if (px[4*i] != channel108(l+459*cr) || px[4*i+1] != channel108(l-55*cb-136*cr) ||
                px[4*i+2] != channel108(l+541*cb) || px[4*i+3] != 255) {
                matched = NO;
                break;
            }
        }
    }
    if (matched) *streamCRC = crc32(*streamCRC, px, Bytes108);
    CFRelease(data);
    return matched;
}

static BOOL play108(BOOL hevc) {
    uint8_t *reference = malloc(Pixels108*3/2);
    if (!reference) return NO;
    __block CGImageRef held = NULL;
    __block unsigned seen = 0;
    __block uLong streamCRC = 0;
    __block BOOL good = YES;
    NSString *detail = nil;
    double start = CACurrentMediaTime();
    PreviewHDStatus status = RunHDPlay108(hevc, start+HDSeconds, ^BOOL{ return YES; }, nil,
        ^BOOL(unsigned n, CGImageRef image) {
            if (!image || n != seen || n >= 30) return NO;
            // Validate the previous image after the next decode. The caller's
            // retained image must not alias a reused output buffer.
            if (held) {
                good = matches108(held, reference, &streamCRC);
                CGImageRelease(held);
                held = NULL;
                if (!good) return NO;
            }
            held = CGImageRetain(image);
            ++seen;
            return YES;
        }, &detail);
    if (held) {
        good = good && matches108(held, reference, &streamCRC);
        CGImageRelease(held);
    } else good = NO;
    free(reference);
    fprintf(stderr, "Mac %s %.3f s, %u images, CRC32 %08lx\n%s\n", hevc ? "HEVC" : "AVC",
            CACurrentMediaTime()-start, seen, streamCRC, detail.UTF8String ?: "");
    return good && status == PreviewHDOK && seen == 30 &&
           streamCRC == (hevc ? 0x4e3d7a83u : 0xb862e2ccu);
}

static BOOL stop108(BOOL hevc) {
    NSString *detail = nil;
    __block unsigned count = 0;
    HDPlaySink108 reject = ^BOOL(unsigned frame, CGImageRef image) {
        ++count;
        return frame || !image;
    };
    if (RunHDPlay108(hevc, CACurrentMediaTime()+HDSeconds, ^BOOL{ return NO; }, nil, reject, &detail)
            != PreviewHDStopped || count) return NO;
    if (RunHDPlay108(hevc, CACurrentMediaTime(), ^BOOL{ return YES; }, nil, reject, &detail)
            != PreviewHDStopped || count) return NO;
    if (RunHDPlay108(hevc, CACurrentMediaTime()+HDSeconds, ^BOOL{ return YES; }, nil, reject, &detail)
            != PreviewHDStopped || count != 1) return NO;
    count = 0;
    PreviewHDStatus trial = RunHDPlay108(hevc, CACurrentMediaTime()+HDSeconds,
        ^BOOL{ return count < 30; }, nil,
        ^BOOL(unsigned n, CGImageRef image) {
            if (!image || n != count) return NO;
            ++count;
            return YES;
        }, &detail);
    return trial == PreviewHDStopped && count == 30;
}

int main(void) {
    @autoreleasepool {
        alarm(32);
        NSString *detail = nil;
        if (RunHDPlay108(NO, CACurrentMediaTime()+HDSeconds, ^BOOL{ return YES; }, nil,
            ^BOOL(unsigned n, CGImageRef image) { (void)n; (void)image; return YES; }, &detail)
            != PreviewHDFailed) return 1;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            @autoreleasepool {
                if (!play108(NO) || !play108(YES) || fgetc(stdin) != EOF || ferror(stdin)) exit(2);
                if (!stop108(NO) || !stop108(YES)) exit(3);
                puts("Mac CPU verified 60 images, 497664000 RGBA bytes, main-thread refusal and 8 stop cases");
                exit(0);
            }
        });
        dispatch_main();
    }
}
