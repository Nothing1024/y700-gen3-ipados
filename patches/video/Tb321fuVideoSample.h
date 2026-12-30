// SPDX-License-Identifier: BSD-2-Clause-Patent
// Build an output-timed image sample from a completed, application-owned
// pixel buffer. The producer sets any known color information first. The
// sample retains the pixel buffer. Do not reuse its storage until released.
#pragma once
#include <CoreMedia/CMSampleBuffer.h>
#include <CoreVideo/CVPixelBuffer.h>

static inline CMSampleBufferRef tb_video_create_output_sample(CVPixelBufferRef pixel,
                                                             CMTime output_pts,CMTime span) {
    if (!pixel || !CMTIME_IS_NUMERIC(output_pts) || !CMTIME_IS_NUMERIC(span) ||
        output_pts.timescale<=0 || span.timescale<=0 || span.value<=0 || span.epoch ||
        CVPixelBufferGetPlaneCount(pixel)!=2) return NULL;
    const OSType format=CVPixelBufferGetPixelFormatType(pixel);
    if (format!=kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange &&
        format!=kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange) return NULL;
    CMVideoFormatDescriptionRef description=NULL;
    if (CMVideoFormatDescriptionCreateForImageBuffer(NULL,pixel,&description) || !description)
        return NULL;
    CMSampleBufferRef result=NULL;
    const CMSampleTimingInfo timing={span,output_pts,kCMTimeInvalid};
    const OSStatus status=CMSampleBufferCreateReadyWithImageBuffer(NULL,pixel,description,&timing,&result);
    CFRelease(description);
    if (status || !result) return NULL;
    if (!CMSampleBufferIsValid(result) || !CMSampleBufferDataIsReady(result)) {
        CFRelease(result);
        return NULL;
    }
    return result;
}
