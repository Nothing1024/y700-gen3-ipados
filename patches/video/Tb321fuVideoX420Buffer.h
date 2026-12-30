// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only the application's own progressive decoded frames. Read explicit Core
// Video attachments. Never infer the transfer function or matrix from size.
#pragma once
#include <CoreVideo/CoreVideo.h>
#include "Tb321fuVideoX420Bgra.h"

static inline bool tb_x420_matches(CVPixelBufferRef image,CFStringRef key,CFStringRef target) {
    CFTypeRef tag=CVBufferCopyAttachment(image,key,NULL);
    const bool valid=tag && CFGetTypeID(tag)==CFStringGetTypeID() && CFEqual(tag,target);
    if (tag) CFRelease(tag);
    return valid;
}

static inline bool tb_video_sdr709_profile(CVPixelBufferRef image,OSType expected) {
    if (!image || (expected!=TB_VIDEO_X420 && expected!=TB_VIDEO_420V) ||
        CVPixelBufferGetPixelFormatType(image)!=expected ||
        CVPixelBufferGetPlaneCount(image)!=2 ||
        CVBufferHasAttachment(image,kCVImageBufferMasteringDisplayColorVolumeKey) ||
        CVBufferHasAttachment(image,kCVImageBufferContentLightLevelInfoKey) ||
        !tb_x420_matches(image,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2) ||
        !tb_x420_matches(image,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2) ||
        !tb_x420_matches(image,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_ITU_R_709_2) ||
        !tb_x420_matches(image,kCVImageBufferChromaLocationTopFieldKey,kCVImageBufferChromaLocation_Left) ||
        !tb_x420_matches(image,kCVImageBufferChromaLocationBottomFieldKey,kCVImageBufferChromaLocation_Left))
        return false;
    CFTypeRef fields=CVBufferCopyAttachment(image,kCVImageBufferFieldCountKey,NULL);
    int n=0;
    const bool ok=fields && CFGetTypeID(fields)==CFNumberGetTypeID() &&
                  CFNumberGetValue((CFNumberRef)fields,kCFNumberIntType,&n) && n==1;
    if (fields) CFRelease(fields);
    return ok;
}

static inline bool tb_x420_reader_profile(CVPixelBufferRef image) {
    return tb_video_sdr709_profile(image,TB_VIDEO_X420);
}

// The caller retains the image and owns the separate private copy. A false
// result invalidates the copy, including on a failed read-only unlock.
static inline bool tb_video_copy_sdr709_reader(CVPixelBufferRef image,OSType expected,size_t w,size_t h,
                                               uint8_t *copy,size_t bytes) {
    const size_t unit=expected==TB_VIDEO_X420?2:1;
    if (!image || !copy || w<16 || !h || ((w|h)&1) || w>16384 || h>16384 ||
        bytes!=3*w*h*unit/2 || !tb_video_sdr709_profile(image,expected) ||
        CVPixelBufferGetWidth(image)!=w || CVPixelBufferGetHeight(image)!=h ||
        CVPixelBufferLockBaseAddress(image,kCVPixelBufferLock_ReadOnly)!=kCVReturnSuccess) return false;
    const uint8_t *plane[2];
    size_t pitches[2],span[2];
    bool ok=true;
    for (unsigned p=0;p<2;++p) {
        plane[p]=(const uint8_t *)CVPixelBufferGetBaseAddressOfPlane(image,p);
        pitches[p]=CVPixelBufferGetBytesPerRowOfPlane(image,p);
        if (CVPixelBufferGetWidthOfPlane(image,p)!=(w>>p) || CVPixelBufferGetHeightOfPlane(image,p)!=(h>>p) ||
            pitches[p]<unit*w || pitches[p]>65536 || (pitches[p]&(unit-1))) {ok=false;break;}
        span[p]=pitches[p]*(h>>p);
        if (!tb_video_separate(plane[p],span[p],copy,bytes)) {ok=false;break;}
    }
    ok=ok && tb_video_separate(plane[0],span[0],plane[1],span[1]);
    if (ok) {
        for (unsigned p=0;p<2;++p)
            for (size_t row=0;row<(h>>p);++row) {
                memcpy(copy,plane[p]+row*pitches[p],unit*w);
                copy+=unit*w;
            }
    }
    return CVPixelBufferUnlockBaseAddress(image,kCVPixelBufferLock_ReadOnly)==kCVReturnSuccess && ok;
}

static inline bool tb_video_copy_x420_reader(CVPixelBufferRef image,size_t w,size_t h,
                                             uint8_t *copy,size_t bytes) {
    return tb_video_copy_sdr709_reader(image,TB_VIDEO_X420,w,h,copy,bytes);
}
