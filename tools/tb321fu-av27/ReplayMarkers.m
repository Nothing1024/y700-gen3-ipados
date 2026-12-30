// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mac-only test. Redirect just this translation unit's sample read to replay
// real zero-sample CMSampleBuffers alongside the fixture's decoded frames.
#import <AVFoundation/AVAssetReaderOutput.h>
#if !TARGET_OS_OSX || !TB_AV_LOCAL
#error Requires the Mac file control
#endif
@interface AVAssetReaderTrackOutput (TBMarkerReplay)
- (CMSampleBufferRef)tb_copyReplaySampleBuffer CF_RETURNS_RETAINED;
@end
#define copyNextSampleBuffer tb_copyReplaySampleBuffer
#define main probe_main
#include "TbAv27.m"
#undef main
#undef copyNextSampleBuffer

enum Mode { Complete, Extra, NoImages, Data, Invalid, Demux };
static enum Mode mode;
static unsigned calls;

static void require_true(bool ok) { if (!ok) abort(); }

static CMSampleBufferRef marker(unsigned i) CF_RETURNS_RETAINED {
    CMBlockBufferRef block = NULL;
    CMSampleBufferRef b = NULL;
    if (mode == Data)
        require_true(!CMBlockBufferCreateWithMemoryBlock(NULL, NULL, 1, NULL, NULL, 0, 1, 0, &block));
    // Only the host's synthetic markers vary readiness. Leave one pending
    // and fail two with distinct codes to verify first-failure reporting.
    if (mode == NoImages && i >= 34 && i <= 36) {
        require_true(!CMSampleBufferCreate(NULL, NULL, false, NULL, NULL, NULL, 0, 0, NULL, 0, NULL, &b));
        if (i != 34)
            require_true(!CMSampleBufferSetDataFailed(b, i == 35 ? kCMSampleBufferError_DataFailed
                                                                : kCMSampleBufferError_DataCanceled));
    } else require_true(!CMSampleBufferCreateReady(NULL, block, NULL, 0, 0, NULL, 0, NULL, &b));
    if (block) CFRelease(block);
    // 30 distinct clip points, one repeat, three off-grid and four untimed.
    if (i < 30) {
        require_true(!CMSampleBufferSetOutputPresentationTimeStamp(b, CMTimeMake(2 * i, 60)));
        CFStringRef keys[] = {kCMSampleBufferAttachmentKey_EmptyMedia,
                              kCMSampleBufferAttachmentKey_PermanentEmptyMedia,
                              kCMSampleBufferAttachmentKey_DisplayEmptyMediaImmediately};
        CMSetAttachment(b, keys[i % 3], kCFBooleanFalse, kCMAttachmentMode_ShouldNotPropagate);
    } else if (i == 30) {
        require_true(!CMSampleBufferSetOutputPresentationTimeStamp(b, CMTimeMake(29, 30)));
    } else if (i <= 33) {
        CMTime t = i == 31 ? CMTimeMake(1, 60) : CMTimeMake(i-2, 30);
        require_true(!CMSampleBufferSetOutputPresentationTimeStamp(b, t));
    }
    if (i == 1 || i == 30)
        CMSetAttachment(b, kCMSampleBufferAttachmentKey_DroppedFrameReason, CFSTR("x"),
                        kCMAttachmentMode_ShouldPropagate);
    if (i == 1 || i == 2)
        CMSetAttachment(b, kCMSampleBufferAttachmentKey_DroppedFrameReasonInfo, CFSTR("x"),
                        kCMAttachmentMode_ShouldPropagate);
    if (i == 0 || i == 31)
        CMSetAttachment(b, kCMSampleBufferAttachmentKey_EndsPreviousSampleDuration,
                        kCFBooleanFalse, kCMAttachmentMode_ShouldNotPropagate);
    if (mode == Invalid) require_true(!CMSampleBufferInvalidate(b));
    return b;
}

@implementation AVAssetReaderTrackOutput (TBMarkerReplay)
- (CMSampleBufferRef)tb_copyReplaySampleBuffer {
    require_true(++calls <= 69);
    if (calls <= 38 || (mode == Extra && calls == 69)) return marker(calls - 1);
    if (mode == NoImages) return NULL;
    // Replace any platform-specific native markers with the fixed test sequence.
    for (unsigned n = 0; n <= 8; ++n) {
        CMSampleBufferRef b = [self copyNextSampleBuffer];
        if (!b || CMSampleBufferGetNumSamples(b)) return b;
        CFRelease(b);
    }
    abort();
}
@end

int main(void) {
    for (mode = Complete; mode <= Demux; ++mode) @autoreleasepool {
        calls = 0;
        struct Result r = run(mode == Demux ? 2 : 4);
        printf("%s %u %u %u %u %u %u %u %u %u %u %u %u %u %u %d\n", r.stage, calls, r.frames,
               r.checked, r.crc, r.markers, (unsigned)__builtin_popcount(r.markerPts),
               r.markerNoPts, r.markerOffGrid, r.markerEmpty, r.markerDropped, r.markerEnd, r.markerTagged,
               r.markerReady, r.markerFailed, (int)r.markerStatus);
    }
    return 0;
}
