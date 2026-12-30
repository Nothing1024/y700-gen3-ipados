// SPDX-License-Identifier: BSD-2-Clause-Patent
// Four pinned, immutable MP4 fixtures. No external buffers or tracks.
// Preserve packet timing. A seek starts at packet zero in every clip.
#pragma once
#include <CoreMedia/CoreMedia.h>
#include "Tb321fuVideoMp4Memory.h"
#include "Tb321fuVideoClips.h"
#include "Tb321fuVideoMp4Files.h"

static inline CMVideoFormatDescriptionRef tb_compressed_open(unsigned movie,
                                                              struct tb_movie_index *index) {
    if (!index || movie>=TB_HD_CLIPS || movie>=sizeof tb_mp4_files/sizeof *tb_mp4_files) return NULL;
    const struct tb_mp4_file *file=&tb_mp4_files[movie];
    const struct tb_hd_clip *ref=&tb_hd[movie];
    if (file->length>8192 || !tb_movie_index(file->bytes,file->length,index) || index->depth!=8 ||
        ref->codec!=index->codec || ref->w!=index->width || ref->h!=index->height ||
        index->duration!=1000 || index->timescale!=30000) return NULL;
    for (unsigned i=0;i<TB_HD_COUNT;++i)
        if (index->picture[i].pts!=(int32_t)i*1000 || index->picture[i].pts!=index->picture[i].dts)
            return NULL;
    CMVideoFormatDescriptionRef f=NULL;
    OSStatus s=CMVideoFormatDescriptionCreateFromBigEndianImageDescriptionData(NULL,
        index->description.p,index->description.n,CFStringGetSystemEncoding(),
        kCMImageDescriptionFlavor_ISOFamily,&f);
    if (!s && f && CMFormatDescriptionGetMediaSubType(f)==
        (index->codec==264?kCMVideoCodecType_H264:kCMVideoCodecType_HEVC)) {
        const CMVideoDimensions d=CMVideoFormatDescriptionGetDimensions(f);
        if (d.width==(int32_t)ref->w && d.height==(int32_t)ref->h) return f;
    }
    if (f) CFRelease(f);
    return NULL;
}

static inline CMSampleBufferRef tb_compressed_sample(const struct tb_movie_index *index,
        CMVideoFormatDescriptionRef format,unsigned packet,bool skip,bool immediate) {
    if (!index || !format || packet>=TB_HD_COUNT || (skip && immediate)) return NULL;
    const struct tb_movie_picture *p=index->picture+packet;
    const CMSampleTimingInfo time={CMTimeMake(index->duration,index->timescale),
        CMTimeMake(p->pts,index->timescale),CMTimeMake(p->dts,index->timescale)};
    CMBlockBufferRef data=NULL;
    CMSampleBufferRef sample=NULL;
    OSStatus s=CMBlockBufferCreateWithMemoryBlock(NULL,(void *)p->bytes.p,p->bytes.n,
        kCFAllocatorNull,NULL,0,p->bytes.n,0,&data);
    if (!s && data) s=CMSampleBufferCreateReady(NULL,data,format,1,1,&time,1,&p->bytes.n,&sample);
    if (data) CFRelease(data);
    if (!s && sample && CMSampleBufferIsValid(sample) && CMSampleBufferDataIsReady(sample)) {
        CFArrayRef array=CMSampleBufferGetSampleAttachmentsArray(sample,true);
        if (array && CFArrayGetCount(array)==1) {
            CFMutableDictionaryRef entry=(CFMutableDictionaryRef)CFArrayGetValueAtIndex(array,0);
            if (entry) {
                if (packet) CFDictionarySetValue(entry,kCMSampleAttachmentKey_NotSync,kCFBooleanTrue);
                if (skip) CFDictionarySetValue(entry,kCMSampleAttachmentKey_DoNotDisplay,kCFBooleanTrue);
                if (immediate) CFDictionarySetValue(entry,kCMSampleAttachmentKey_DisplayImmediately,kCFBooleanTrue);
                return sample;
            }
        }
    }
    if (sample) CFRelease(sample);
    return NULL;
}
