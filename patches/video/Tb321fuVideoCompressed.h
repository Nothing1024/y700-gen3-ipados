// SPDX-License-Identifier: BSD-2-Clause-Patent
// Public Core Media input. The caller supplies an ordinary, clear, single-picture
// compressed sample plus two independent work buffers. No retained CM objects.
#pragma once
#include <CoreMedia/CMSampleBuffer.h>
#include "Tb321fuVideoLinear.h"

struct tb_video_access_unit {
    CMTime pts,dts,duration;
    CMTime output_pts,output_dts,output_duration;
    size_t bytes,parameter_sets;
    unsigned codec;
};

// Prepend parameter sets at the first independently decodable picture and after
// a format change. The caller decides when to start a new decoder sequence.
static inline bool tb_video_pack_sample(CMSampleBufferRef sample,bool prepend,
                                       uint8_t *scratch,size_t scratch_size,
                                       uint8_t *dest,size_t capacity,struct tb_video_access_unit *unit) {
    if (!sample || !unit || !CMSampleBufferIsValid(sample) || !CMSampleBufferDataIsReady(sample) ||
        CMSampleBufferGetNumSamples(sample)!=1 ||
        !tb_video_separate(scratch,scratch_size,dest,capacity) ||
        !tb_video_separate(scratch,scratch_size,unit,sizeof *unit) ||
        !tb_video_separate(dest,capacity,unit,sizeof *unit)) return false;
    CMFormatDescriptionRef f=CMSampleBufferGetFormatDescription(sample);
    CMBlockBufferRef b=CMSampleBufferGetDataBuffer(sample);
    if (!f || !b || CMFormatDescriptionGetMediaType(f)!=kCMMediaType_Video) return false;
    const FourCharCode media=CMFormatDescriptionGetMediaSubType(f);
    if (media!=kCMVideoCodecType_H264 && media!=kCMVideoCodecType_HEVC) return false;
    const unsigned codec=media==kCMVideoCodecType_H264?264u:265u;
    const size_t size=CMBlockBufferGetDataLength(b);
    if (!size || size>scratch_size || CMSampleBufferGetSampleSize(sample,0)!=size) return false;
    __typeof__(&CMVideoFormatDescriptionGetH264ParameterSetAtIndex) get =
        codec==264 ? CMVideoFormatDescriptionGetH264ParameterSetAtIndex :
                     CMVideoFormatDescriptionGetHEVCParameterSetAtIndex;
    size_t count=0;
    int length=0;
    if (get(f,0,NULL,NULL,&count,&length) || count<(codec==264?2u:3u) || count>32 ||
        (length!=1 && length!=2 && length!=4)) return false;
    const uint8_t *parameters[32];
    size_t lengths[32], header=0;
    if (!prepend) count=0;
    for (size_t i=0;i<count;++i) {
        if (get(f,i,&parameters[i],&lengths[i],NULL,NULL) ||
            lengths[i]<(codec==264?1u:2u) || capacity-header<4 || lengths[i]>capacity-header-4 ||
            !tb_video_separate(parameters[i],lengths[i],dest,capacity) ||
            !tb_video_separate(parameters[i],lengths[i],scratch,scratch_size)) return false;
        header+=4+lengths[i];
    }
    size_t n=0;
    if (header==capacity || CMBlockBufferCopyDataBytes(b,0,size,scratch) ||
        !tb_video_annex_b(codec,(unsigned)length,scratch,size,dest+header,capacity-header,&n)) return false;
    size_t offset=0;
    for (size_t i=0;i<count;++i) {
        dest[offset]=dest[offset+1]=dest[offset+2]=0;
        dest[offset+3]=1;
        memcpy(dest+offset+4,parameters[i],lengths[i]);
        offset+=4+lengths[i];
    }
    *unit=(struct tb_video_access_unit){
        CMSampleBufferGetPresentationTimeStamp(sample),CMSampleBufferGetDecodeTimeStamp(sample),
        CMSampleBufferGetDuration(sample),
        CMSampleBufferGetOutputPresentationTimeStamp(sample),CMSampleBufferGetOutputDecodeTimeStamp(sample),
        CMSampleBufferGetOutputDuration(sample),header+n,count,codec};
    return true;
}
