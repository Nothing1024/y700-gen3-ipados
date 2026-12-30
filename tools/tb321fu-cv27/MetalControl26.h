// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <CoreFoundation/CoreFoundation.h>
#include <CoreVideo/CoreVideo.h>
#include <CoreVideo/CVPixelBufferIOSurface.h>
#include <stdint.h>

// Two independent 64x64 BGRA allocations. Request Metal compatibility in
// both, adding an empty IOSurface properties dictionary only in the second.
// Each row is [CVReturn, buffer, backing surface, expected geometry].
// INT32_MIN marks a failure to build attributes before calling CoreVideo.
static void tb_cv26_metal_control(int32_t out[8])
{
    const void *keys[] = {kCVPixelBufferMetalCompatibilityKey, kCVPixelBufferIOSurfacePropertiesKey};
    for (unsigned i = 0; i < 2; ++i) {
        int32_t *row = out + i * 4;
        row[0] = INT32_MIN;
        row[1] = row[2] = row[3] = 0;
        CFDictionaryRef empty = NULL;
        if (i) {
            empty = CFDictionaryCreate(NULL, NULL, NULL, 0, &kCFTypeDictionaryKeyCallBacks,
                                       &kCFTypeDictionaryValueCallBacks);
            if (!empty) continue;
        }
        const void *values[] = {kCFBooleanTrue, empty};
        CFDictionaryRef attrs = CFDictionaryCreate(NULL, keys, values, i + 1,
                                                   &kCFTypeDictionaryKeyCallBacks,
                                                   &kCFTypeDictionaryValueCallBacks);
        if (empty) CFRelease(empty);
        if (!attrs) continue;
        CVPixelBufferRef pb = NULL;
        row[0] = CVPixelBufferCreate(NULL, 64, 64, kCVPixelFormatType_32BGRA, attrs, &pb);
        CFRelease(attrs);
        if (pb) {
            row[1] = 1;
            row[2] = CVPixelBufferGetIOSurface(pb) != NULL;
            row[3] = CVPixelBufferGetWidth(pb) == 64 && CVPixelBufferGetHeight(pb) == 64 &&
                     CVPixelBufferGetPixelFormatType(pb) == kCVPixelFormatType_32BGRA &&
                     CVPixelBufferGetPlaneCount(pb) == 0;
            CVPixelBufferRelease(pb);
        }
    }
}
