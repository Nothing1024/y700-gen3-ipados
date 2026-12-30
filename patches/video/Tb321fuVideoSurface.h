// SPDX-License-Identifier: BSD-2-Clause-Patent
// Metadata only. The caller retains a stable, authorized, uncompressed
// application-owned surface. Use outside display, GPU or surface locks.
// No global surface lookup, buffer mapping or property changes.
#pragma once
#include <CoreVideo/CVPixelBufferIOSurface.h>
#include <IOSurface/IOSurfaceRef.h>
#include "Tb321fuVideoX420Buffer.h"

enum tb_surface_status {
    TB_SURFACE_INVALID, TB_SURFACE_WRAP_FAILED, TB_SURFACE_MISMATCH,
    TB_SURFACE_CHANGED, TB_SURFACE_NO_MATRIX, TB_SURFACE_OTHER_MATRIX, TB_SURFACE_TAGGED
};
struct tb_surface_color {
    enum tb_surface_status status;
    unsigned matrix;
    bool sdr709_left;
};

// The seed comparison detects some concurrent changes. It does NOT prove
// ownership, synchronization, or freshness of color tags. Never cache across
// producer submissions. Unknown and untagged images stay unclassified.
static inline struct tb_surface_color tb_video_surface_color(IOSurfaceRef surface,OSType expected,
                                                              size_t width,size_t height) {
    struct tb_surface_color result={TB_SURFACE_INVALID,0,false};
    if (!surface || (expected!=TB_VIDEO_420V && expected!=TB_VIDEO_X420) ||
        !width || !height || ((width|height)&1) || width>16384 || height>16384 ||
        IOSurfaceGetPixelFormat(surface)!=expected || IOSurfaceGetPlaneCount(surface)!=2 ||
        IOSurfaceGetWidth(surface)!=width || IOSurfaceGetHeight(surface)!=height) return result;
    const uint32_t seed=IOSurfaceGetSeed(surface);
    CVPixelBufferRef view=NULL;
    if (CVPixelBufferCreateWithIOSurface(NULL,surface,NULL,&view)!=kCVReturnSuccess || !view) {
        if (view) CVPixelBufferRelease(view);
        result.status=TB_SURFACE_WRAP_FAILED;
        return result;
    }
    if (CVPixelBufferGetIOSurface(view)!=surface || CVPixelBufferGetPixelFormatType(view)!=expected ||
        CVPixelBufferGetPlaneCount(view)!=2 || CVPixelBufferGetWidth(view)!=width ||
        CVPixelBufferGetHeight(view)!=height) result.status=TB_SURFACE_MISMATCH;
    else {
        CFTypeRef matrix=CVBufferCopyAttachment(view,kCVImageBufferYCbCrMatrixKey,NULL);
        if (!matrix) result.status=TB_SURFACE_NO_MATRIX;
        else {
            if (CFGetTypeID(matrix)==CFStringGetTypeID()) {
                if (CFEqual(matrix,kCVImageBufferYCbCrMatrix_ITU_R_601_4)) result.matrix=601;
                if (CFEqual(matrix,kCVImageBufferYCbCrMatrix_ITU_R_709_2)) result.matrix=709;
            }
            CFRelease(matrix);
            result.status=result.matrix?TB_SURFACE_TAGGED:TB_SURFACE_OTHER_MATRIX;
            result.sdr709_left=result.matrix==709 && tb_video_sdr709_profile(view,expected);
        }
    }
    CVPixelBufferRelease(view);
    if (IOSurfaceGetSeed(surface)!=seed)
        return (struct tb_surface_color){TB_SURFACE_CHANGED,0,false};
    return result;
}
