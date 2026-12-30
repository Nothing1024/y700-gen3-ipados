// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#if CHECK27_SAMPLES135 != 1 || CHECK27_HD_PLAY != 1 || CHECK27_PREVIEW_HD != 1
#error Expected the optional foreground 420v target
#endif
#import "PreviewHD.h"
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>

typedef BOOL (^SampleSink135)(unsigned frame, CMSampleBufferRef borrowed, const uint8_t *storage);

// Serial worker, one fixed clip, deadline = tap + HDSeconds on CACurrentMediaTime.
// Retain the sample or its image before leaving the callback. Keep storage only
// as an opaque allocation identity with the matching, strongly held image.
// Returning YES acknowledges submission; it cannot establish presentation.
PreviewHDStatus RunSamples135(BOOL hevc, double deadline, CheckAllowed allowed,
                             PreviewHDProgress progress, SampleSink135 sink, NSString **detail);

// Run off-main on the actual returned image under the caller's window and
// deadline gate. Keep the two submitted image references alive throughout.
// Supply NULL pairs when absent. 0..29 = unique match; -1 missing; -2 format
// or bounds; -3 unmatched; -4 stopped; -5 lock/unlock failure. Only a full
// read (match or -3) supplies same and the 709 matrix/primaries/transfer bits.
int readback135(BOOL hevc, CVPixelBufferRef pixel, CVPixelBufferRef latest,
                const uint8_t *latestStorage, CVPixelBufferRef previous,
                const uint8_t *previousStorage, CheckAllowed allowed, BOOL *same, unsigned *tags);

#if defined(SAMPLES135_INTERNAL)
struct AVFrame;
typedef struct { unsigned count, crc; BOOL declined; } SampleState135;
const uint32_t *reference135(BOOL hevc);
NSString *supply135(struct AVFrame *frame, BOOL hevc, unsigned n, uint32_t decodedCRC,
                    CheckAllowed gate, SampleSink135 sink, SampleState135 *state);
#endif
