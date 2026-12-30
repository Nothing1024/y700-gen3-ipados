// SPDX-License-Identifier: BSD-2-Clause-Patent
// macOS-only consumer. Emit samples from the synthetic fixtures for verify.py.
#import "Preview.h"
#include <assert.h>
#include <stdio.h>
#include <zlib.h>
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
#import <QuartzCore/QuartzCore.h>
#include <unistd.h>
#endif
#if CHECK27_PREVIEW_FULL_RES
#include "Preview720Checks.h"
#if CHECK27_COMPARE_PIXELS
#include <unistd.h>
#endif
#endif

#if CHECK27_PREVIEW_AHEAD
#include "PreviewAhead107.h"
// Exercise the real decoder with deterministic delayed consumption on the Mac.
// The held CGImage must survive decoding the next packet, including AVFrame
// reuse. This checks ownership and byte equality, not UI timing.
static PreviewStatus hostAhead107(double deadline, CheckAllowed allowed, PreviewSink consume) {
    __block PreviewFlow107 flow;
    p107Init(&flow);
    __block CGImageRef pending = NULL;
    __block unsigned ordinal = 0, overlapped = 0;
    P107Action live = ^bool{
        return CACurrentMediaTime() < deadline && allowed() && CACurrentMediaTime() < deadline;
    };
    PreviewStatus status = RunPreviewUntil(deadline, allowed, ^BOOL(unsigned clip, unsigned frame, CGImageRef image) {
        if (!image) return NO;
        if (pending) ++overlapped;
        return p107Push(&flow, clip, frame, true, live, ^bool{
            if (pending) return false;
            pending = CGImageRetain(image);
            ordinal = clip * PreviewFrames + frame + 1;
            return pending != NULL;
        }, ^bool{
            if (!pending || !ordinal || !live()) return false;
            BOOL ok = consume((ordinal - 1) / PreviewFrames, (ordinal - 1) % PreviewFrames, pending);
            CGImageRelease(pending);
            pending = NULL;
            return ok && live() && p107Ack(&flow, ordinal);
        });
    });
    if (pending) {
        CGImageRelease(pending);
        return PreviewFrameError;
    }
    if (status != PreviewOK) return status;
    if (!p107Complete(&flow) || overlapped != (PreviewFrames-1) * PreviewClips || !live()) return PreviewFrameError;
    fprintf(stderr, "Mac handoff validated %u delayed images across %u clips\n", overlapped, PreviewClips);
    return PreviewOK;
}
#endif

static int verifyPreview(void) {
    @autoreleasepool {
#if CHECK27_COMPARE_PIXELS
        alarm(8);  // Bound a stalled host-only reference pipe, even if its reader exits.
#endif
        NSProcessInfo *process = NSProcessInfo.processInfo;
        double until = process.systemUptime + PreviewSeconds;
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
        double deadline = CACurrentMediaTime() + PreviewSeconds;
#else
        double deadline = until;
#endif
        CheckAllowed allowed = ^BOOL{
            return process.systemUptime < until && process.thermalState < NSProcessInfoThermalStateSerious;
        };
        __block unsigned seen = 0;
        PreviewSink stop = ^BOOL(unsigned clip, unsigned frame, CGImageRef image) {
            assert(!clip && !frame && image);
            ++seen;
            return NO;
        };
        assert(RunPreview(^BOOL{ return NO; }, stop) == PreviewStopped && seen == 0);
        if (!allowed() || RunPreviewUntil(deadline, allowed, stop) != PreviewStopped || seen != 1) return 2;
        seen = 0;
        __block uLong previous = 0;
#if CHECK27_PREVIEW_FULL_RES
        __block uLong prefix = 0;
#endif
        PreviewSink checkPicture = ^BOOL(unsigned clip, unsigned frame, CGImageRef image) {
            assert(clip == seen / PreviewFrames && frame == seen % PreviewFrames);
            assert(CGImageGetWidth(image) == PreviewWidth && CGImageGetHeight(image) == PreviewHeight);
            assert(CGImageGetBitsPerPixel(image) == 32 && CGImageGetBytesPerRow(image) == 4 * PreviewWidth);
            CFDataRef data = CGDataProviderCopyData(CGImageGetDataProvider(image));
            assert(data && CFDataGetLength(data) == PreviewBytes);
            const uint8_t *p = CFDataGetBytePtr(data);
            uLong signature = crc32(0, p, PreviewBytes);
            assert(!frame || signature != previous);
            previous = signature;
#if CHECK27_PREVIEW_FULL_RES
            prefix = crc32_combine(frame ? prefix : 0, signature, PreviewBytes);
            assert(signature == previewCRC[clip][frame] && prefix == previewPrefix[clip][frame+1]);
#endif
#if CHECK27_COMPARE_PIXELS
            if (fwrite(p, 1, PreviewBytes, stdout) != PreviewBytes) { CFRelease(data); return NO; }
#else
            for (unsigned i = 0; i < 16; ++i) {
                unsigned x = (i * 173 + frame * 31) % PreviewWidth, y = (i * 41 + frame * 13) % PreviewHeight;
                const uint8_t *rgba = p + (PreviewWidth * y + x) * 4;
                assert(rgba[3] == 255);
                if (fwrite(rgba, 1, 4, stdout) != 4) { CFRelease(data); return NO; }
            }
#endif
            CFRelease(data);
            ++seen;
            return YES;
        };
#if CHECK27_PREVIEW_AHEAD
        PreviewStatus status = hostAhead107(deadline, allowed, checkPicture);
#else
        PreviewStatus status = RunPreviewUntil(deadline, allowed, checkPicture);
#endif
        return status == PreviewOK && seen == PreviewClips * PreviewFrames ? 0 : 1;
    }
}

int main(void) {
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
    alarm(8);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        exit(verifyPreview());
    });
    dispatch_main();
#else
    return verifyPreview();
#endif
}
