// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <Foundation/Foundation.h>
#import <AVFoundation/AVAsset.h>
#import <CoreVideo/CVPixelBuffer.h>

NS_ASSUME_NONNULL_BEGIN

// Both functions run on a worker. The caller's thread-safe gate includes
// foreground eligibility and the absolute deadline from the manual request.
// Slot 0 is AVC, slot 1 is HEVC. No other resources can be selected.
FOUNDATION_EXPORT AVURLAsset * _Nullable playerAsset128(unsigned slot, BOOL (^eligible)(void),
                                                        NSString * _Nonnull * _Nonnull stage);

typedef NS_ENUM(int, PlayerFrame128Status) {
    PlayerFrame128Missing    = -1,
    PlayerFrame128Format     = -2,
    PlayerFrame128Mismatch   = -3,
    PlayerFrame128Cancelled  = -4,
    PlayerFrame128Unreadable = -5,
};

// The buffer is borrowed for this call. A nonnegative result is its unique
// active-row CRC index (0..29) in the selected clip, independent of timestamps.
FOUNDATION_EXPORT int playerFrame128(unsigned slot, CVPixelBufferRef _Nullable pixel,
                                    BOOL (^eligible)(void));

NS_ASSUME_NONNULL_END
