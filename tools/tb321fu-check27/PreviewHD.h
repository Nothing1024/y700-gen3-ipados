// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#if CHECK27_HD_PLAY && (CHECK27_HD_PLAY != 1 || CHECK27_PREVIEW_HD != 1)
#error "CHECK27_HD_PLAY=1 requires CHECK27_PREVIEW_HD=1"
#endif
#if CHECK27_PREVIEW_HD
#import <Foundation/Foundation.h>
#if CHECK27_HD_PLAY
#import <CoreGraphics/CoreGraphics.h>
#endif

enum { HDStillWidth = 320, HDStillHeight = 180, HDStillBytes = HDStillWidth * HDStillHeight * 4,
       HDSeconds = 6 };
typedef NS_ENUM(unsigned, PreviewHDStatus) { PreviewHDOK, PreviewHDFailed, PreviewHDStopped };
typedef BOOL (^CheckAllowed)(void);
typedef void (^PreviewHDProgress)(NSString *detail);

// Call on the serial worker with CACurrentMediaTime() at the tap plus HDSeconds.
// allowed must check foreground, cancellation and thermal state. Callbacks are synchronous.
// Both out parameters are required. Only PreviewHDOK returns an immutable RGBA8 still.
// The UI owner must recheck the run, deadline and gate when publishing on the main queue.
PreviewHDStatus RunPreviewHDUntil(BOOL hevc, double deadline, CheckAllowed allowed,
                                 PreviewHDProgress progress, NSString **detail, NSData **rgba);
#if CHECK27_HD_PLAY
// Frame 0..29. A single synchronous call on the same serial worker, after both
// NV12 and RGBA verification. Borrowed image: retain explicitly for use after
// return. A NO reply stops this run. Recheck cancellation and deadline in the
// sink, including any wait. A YES reply does not establish screen presentation.
typedef BOOL (^HDPlaySink108)(unsigned frame, CGImageRef image);
PreviewHDStatus RunHDPlay108(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, HDPlaySink108 sink, NSString **detail);
#endif
#endif
