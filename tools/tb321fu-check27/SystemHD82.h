// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <Foundation/Foundation.h>
#include <stdint.h>

// Serial background worker only. deadlineNS is CLOCK_MONOTONIC_RAW at the
// manual start plus six seconds, including queue latency. The host supplies
// a thread-safe cancellation gate and rechecks eligibility on UI delivery.
// Slots 0..3 are HD AVC, HD HEVC, UHD AVC, UHD HEVC, respectively.
// Only ok and decoded_pts can carry immutable NSData in luma160 (160x90,
// one byte per pixel). decoded_pts lacks valid duration or DTS metadata.
FOUNDATION_EXPORT NSDictionary *HDRead82Until(unsigned slot, uint64_t deadlineNS,
                                               BOOL (^eligible)(void));
