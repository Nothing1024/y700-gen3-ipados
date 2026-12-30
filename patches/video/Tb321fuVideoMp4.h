// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <CoreMedia/CMTime.h>
#include <CoreVideo/CVPixelBuffer.h>

struct tb_mp4_result {
    unsigned requests, delivered;
    int32_t status;
};

// The index selects a built-in one-second movie. The only callback receiving
// a borrowed image runs on the caller's thread, before tb_mp4_read returns.
unsigned tb_mp4_read(unsigned index, CFStringRef pixel_key,
                     int (*consume)(void *, CVImageBufferRef, CMTime),
                     void *context, struct tb_mp4_result *result);
