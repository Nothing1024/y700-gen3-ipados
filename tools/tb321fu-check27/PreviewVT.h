// SPDX-License-Identifier: BSD-2-Clause-Patent
#if CHECK27_PREVIEW
#import "Checks.h"

typedef NS_ENUM(unsigned, PreviewVTStatus) { PreviewVTOK, PreviewVTFailed, PreviewVTStopped };

// Call on the serial worker. One synchronous result per attempted clip, 0 H.264, 1 HEVC.
// The owner supplies a foreground/thermal/deadline gate and discards stale UI updates.
PreviewVTStatus RunPreviewVT(CheckAllowed allowed, CheckResult result);

// Optional synchronous worker callback for one checked HEVC still. The caller
// may publish it only after PreviewVTOK and a fresh foreground/deadline check.
enum { VTStillWidth = 640, VTStillHeight = 360, VTStillBytes = VTStillWidth * VTStillHeight * 4 };
typedef void (^PreviewVTImage)(NSData *rgba, NSString *caption);
PreviewVTStatus RunPreviewVTStill(CheckAllowed allowed, CheckResult result, PreviewVTImage image);
#if CHECK27_PREVIEW_RENDERER
#import <CoreMedia/CoreMedia.h>
// One compressed, non-reordered IDR. The caller owns the sample, never a VT session.
CMSampleBufferRef Check27CopyRendererIDR(BOOL hevc, uint32_t *expected) CF_RETURNS_RETAINED;
#endif
#endif
