// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <CoreGraphics/CoreGraphics.h>
#import "Checks.h"

enum { PreviewFrames = 30, PreviewClips = 2, PreviewSeconds = 4 };
#ifndef CHECK27_PREVIEW_FULL_RES
#define CHECK27_PREVIEW_FULL_RES 0
#endif
#ifndef CHECK27_PREVIEW_METAL
#define CHECK27_PREVIEW_METAL 0
#endif
#ifndef CHECK27_PREVIEW_LOCAL
#define CHECK27_PREVIEW_LOCAL 0
#endif
#ifndef CHECK27_PREVIEW_MOTION
#define CHECK27_PREVIEW_MOTION 0
#endif
#ifndef CHECK27_PREVIEW_REORDER
#define CHECK27_PREVIEW_REORDER 0
#endif
#if CHECK27_PREVIEW_REORDER && (!CHECK27_PREVIEW_MOTION || !TB_FRAME_REORDER || TB_FRAME_LOCAL_WAKE)
#error "B-picture preview requires the app motion reader and its packet timeline"
#endif
#if CHECK27_PREVIEW_MOTION && (!CHECK27_PREVIEW_LOCAL || !TB_FRAME_MOTION)
#error "Motion preview requires both local preview and motion fixtures"
#endif
#if CHECK27_PREVIEW_LOCAL && (!CHECK27_PREVIEW_FULL_RES || !TB_AV_LOCAL)
#error "Local preview requires full-resolution output and local movie fixtures"
#endif
#if CHECK27_PREVIEW_METAL && !CHECK27_PREVIEW_FULL_RES
#error "Metal preview requires full-resolution output"
#endif
enum { PreviewWidth = CHECK27_PREVIEW_FULL_RES ? 1280 : 640,
       PreviewHeight = CHECK27_PREVIEW_FULL_RES ? 720 : 360,
       PreviewBytes = PreviewWidth * PreviewHeight * 4 };
typedef NS_ENUM(unsigned, PreviewStatus) {
    PreviewOK, PreviewStopped, PreviewDecoderError, PreviewFrameError, PreviewImageError,
    PreviewMetalUnavailable, PreviewMetalTimeout, PreviewMetalError, PreviewLocalError
};

// Borrowed image, valid until the callback returns. One synchronous consumer, no frame queue.
typedef BOOL (^PreviewSink)(unsigned clip, unsigned frame, CGImageRef image);
PreviewStatus RunPreview(CheckAllowed allowed, PreviewSink sink);
#if CHECK27_PREVIEW_METAL || CHECK27_PREVIEW_LOCAL
// Worker only. Absolute CACurrentMediaTime deadline shared by reads, decode and presentation.
PreviewStatus RunPreviewUntil(double deadline, CheckAllowed allowed, PreviewSink sink);
#else
static inline PreviewStatus RunPreviewUntil(double deadline, CheckAllowed allowed, PreviewSink sink) {
    (void)deadline;
    return RunPreview(allowed, sink);
}
#endif
