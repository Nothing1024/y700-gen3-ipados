// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two fixed, memory-only workloads. No audio session, capture, render queue,
// file access or application-provided media. Report numeric summaries only.
#include "Tb321fuAudioCodec.h"
#include "Tb321fuAudioCodecSamples.h"
#include "Tb321fuAudioQ23.h"
#ifdef TB_AUDIO_REFERENCE
#include "Tb321fuAudioReference.h"
#endif
#include <AudioToolbox/AudioConverter.h>
#include <AudioToolbox/AudioFormat.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define TB_AUDIO_API(X) \
    X(AudioConverterNew) \
    X(AudioConverterNewSpecific) \
    X(AudioConverterSetProperty) \
    X(AudioConverterFillComplexBuffer) \
    X(AudioConverterDispose)

struct tb_codec_api {
    void *framework;
#define TB_AUDIO_FIELD(name) __typeof__(&name) name;
    TB_AUDIO_API(TB_AUDIO_FIELD)
#undef TB_AUDIO_FIELD
};

static unsigned load_api(struct tb_codec_api *api) {
    api->framework=dlopen("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox",
                          RTLD_LAZY|RTLD_LOCAL);
    if(!api->framework)return 1;
#define TB_AUDIO_LOOKUP(name) api->name=(__typeof__(&name))dlsym(api->framework,#name); if(!api->name)return 2;
    TB_AUDIO_API(TB_AUDIO_LOOKUP)
#undef TB_AUDIO_LOOKUP
    return 0;
}
#undef TB_AUDIO_API

enum { AAC=1, RESAMPLE=2, AAC_PACKETS=8, PCM_FRAMES=4410, OUT_BLOCK=1024 };
_Static_assert(sizeof(tb_aac_offsets)/sizeof(tb_aac_offsets[0])==AAC_PACKETS+1,"AAC packet offsets");
_Static_assert(sizeof(Float32)==sizeof(uint32_t),"Float32 PCM");
struct tb_codec_metrics {
    unsigned operation, stage, packets, frames, cycles[2], peak, hash, us;
    int32_t status;
    int below[2];
#ifdef TB_AUDIO_REFERENCE
    uint32_t excerpt[TB_AUDIO_REF_WORDS];
    unsigned collected;
#endif
};
struct tb_codec_source {
    struct tb_codec_metrics *metrics;
    AudioStreamPacketDescription description;
    union { uint8_t aac[512]; int16_t pcm[256][2]; } input;
    Float32 output[OUT_BLOCK][2];
};
static void fail(struct tb_codec_metrics *m,unsigned stage,OSStatus rc) {
    if(!m->stage){m->stage=stage;m->status=rc;}
}

static OSStatus supply(AudioConverterRef converter,UInt32 *count,AudioBufferList *buffers,
                       AudioStreamPacketDescription **desc,void *context) {
    (void)converter;
    struct tb_codec_source *s=context;
    if(!count)return -50;
    const UInt32 wanted=*count;
    *count=0;
    if(desc)*desc=NULL;
    if(!s || !buffers || !wanted)return -50;
    struct tb_codec_metrics *m=s->metrics;
    buffers->mNumberBuffers=1;
    AudioBuffer *b=&buffers->mBuffers[0];
    b->mNumberChannels=2;b->mData=NULL;b->mDataByteSize=0;
    if(m->operation==AAC) {
        if(m->packets>=AAC_PACKETS)return 0;
        const unsigned begin=tb_aac_offsets[m->packets],end=tb_aac_offsets[m->packets+1];
        if(!desc || end<=begin || end>sizeof tb_aac_data || end-begin>sizeof s->input.aac)return -50;
        memcpy(s->input.aac,tb_aac_data+begin,end-begin);
        b->mData=s->input.aac;b->mDataByteSize=end-begin;
        s->description=(AudioStreamPacketDescription){0,0,end-begin};
        *desc=&s->description;
        *count=1;
    } else {
        if(m->packets>=PCM_FRAMES)return 0;
        unsigned n=PCM_FRAMES-m->packets;
        if(n>wanted)n=wanted;
        if(n>256)n=256;
        for(unsigned i=0;i<n;++i)
            memcpy(s->input.pcm[i],tb_pcm_cycle[(m->packets+i)%100],sizeof s->input.pcm[i]);
        b->mData=s->input.pcm;b->mDataByteSize=n*sizeof s->input.pcm[0];
        *count=n;
    }
    m->packets+=*count;
    return 0;
}

// Count distinct left/right periods over a central window, away from encoder
// delay and resampler edges. Hysteresis avoids counting quantization noise.
static int observe(struct tb_codec_metrics *m,const Float32 (*samples)[2],unsigned n) {
    const unsigned start=m->operation==AAC?2048u:480u;
    const unsigned end=m->operation==AAC?6656u:4320u;
    const unsigned limit=m->operation==AAC?8192u:4800u;
    if(n>OUT_BLOCK || m->frames>limit || n>limit-m->frames)return 0;
    for(unsigned i=0;i<n;++i) {
        for(unsigned channel=0;channel<2;++channel) {
            uint32_t bits;
            memcpy(&bits,&samples[i][channel],sizeof bits);
            if((bits&0x7f800000u)==0x7f800000u)return 0;
            const uint32_t q=tb_audio_float_q23(bits);
            const uint32_t magnitude=(q>>31)?0u-q:q;
            if(magnitude>65536u)return 0;
            if(magnitude>m->peak)m->peak=magnitude;
            m->hash=(m->hash^q)*16777619u;
#ifdef TB_AUDIO_REFERENCE
            if(m->operation==AAC && m->frames>=TB_AUDIO_REF_FIRST &&
               m->frames<TB_AUDIO_REF_FIRST+TB_AUDIO_REF_FRAMES) {
                if(m->collected>=TB_AUDIO_REF_WORDS)return 0;
                m->excerpt[m->collected++]=q;
            }
#endif
            if(m->frames<start || m->frames>=end)continue;
            if((int32_t)q < -2048)m->below[channel]=1;
            if(m->below[channel] && (int32_t)q > 2048) {
                ++m->cycles[channel];
                m->below[channel]=0;
            }
        }
        ++m->frames;
    }
    return 1;
}

static void verify(struct tb_codec_metrics *m) {
    const int aac=m->operation==AAC;
    if(m->packets!=(aac?AAC_PACKETS:PCM_FRAMES) || m->frames!=(aac?8192u:4800u))fail(m,9,0);
    else if(m->peak<8192 || m->peak>65536 || !m->hash ||
            m->cycles[0]<(aac?47u:34u) || m->cycles[0]>(aac?49u:36u) ||
            m->cycles[1]<(aac?95u:69u) || m->cycles[1]>(aac?97u:71u))fail(m,10,0);
}

static void convert_audio(const struct tb_codec_api *api,struct tb_codec_metrics *m) {
    struct tb_codec_source *s=calloc(1,sizeof *s);
    if(!s){fail(m,3,0);return;}
    s->metrics=m;
    AudioConverterRef converter=NULL;
    const AudioStreamBasicDescription dest={
        .mSampleRate=48000,.mFormatID=kAudioFormatLinearPCM,
        .mFormatFlags=kAudioFormatFlagIsPacked|kAudioFormatFlagIsFloat,
        .mBytesPerPacket=8,.mFramesPerPacket=1,.mBytesPerFrame=8,.mChannelsPerFrame=2,.mBitsPerChannel=32};
    OSStatus rc;
    if(m->operation==AAC) {
        const AudioStreamBasicDescription input={
            .mSampleRate=48000,.mFormatID=kAudioFormatMPEG4AAC,.mFormatFlags=kMPEG4Object_AAC_LC,
            .mFramesPerPacket=1024,.mChannelsPerFrame=2};
        // AudioFormat.h exposes these two FourCCs under TARGET_OS_IPHONE.
        const AudioClassDescription software={'adec',kAudioFormatMPEG4AAC,'appl'};
        rc=api->AudioConverterNewSpecific(&input,&dest,1,&software,&converter);
    } else {
        const AudioStreamBasicDescription input={
            .mSampleRate=44100,.mFormatID=kAudioFormatLinearPCM,
            .mFormatFlags=kAudioFormatFlagIsPacked|kAudioFormatFlagIsSignedInteger,
            .mBytesPerPacket=4,.mFramesPerPacket=1,.mBytesPerFrame=4,.mChannelsPerFrame=2,.mBitsPerChannel=16};
        rc=api->AudioConverterNew(&input,&dest,&converter);
    }
    if(rc || !converter){fail(m,4,rc);goto done;}
    if(m->operation==AAC) {
        // MPEG-4 ES Descriptor, AAC-LC 48 kHz stereo, ASC 0x1190.
        const uint8_t cookie[]={3,25,0,1,0,4,17,0x40,0x15,0,0,0,0,1,0x77,0,
                                0,1,0x77,0,5,2,0x11,0x90,6,1,2};
        rc=api->AudioConverterSetProperty(converter,kAudioConverterDecompressionMagicCookie,
                                          sizeof cookie,cookie);
        if(rc){fail(m,5,rc);goto done;}
    }
    for(unsigned i=0;i<24;++i) {
        UInt32 n=OUT_BLOCK;
        AudioBufferList output={1,{{2,sizeof s->output,s->output}}};
        rc=api->AudioConverterFillComplexBuffer(converter,supply,s,&n,&output,NULL);
        if(rc){fail(m,6,rc);break;}
        if(!n){verify(m);break;}
        const AudioBuffer *b=&output.mBuffers[0];
        if(n>OUT_BLOCK || output.mNumberBuffers!=1 || b->mNumberChannels!=2 ||
           b->mData!=s->output || b->mDataByteSize!=n*sizeof s->output[0]){fail(m,7,0);break;}
        if(!observe(m,s->output,n)){fail(m,8,0);break;}
        if(i==23)fail(m,9,0);
    }
done:
    if(converter) {
        rc=api->AudioConverterDispose(converter);
        if(rc)fail(m,11,rc);
    }
    free(s);
}

void tb_audio_codec_probe(void (*emit)(void *,const char *),void *ctx) {
    if(!emit)return;
    struct tb_codec_api api={0};
    const unsigned load=load_api(&api);
    for(unsigned operation=AAC;operation<=RESAMPLE;++operation) {
        struct tb_codec_metrics m={.operation=operation,.stage=load,.hash=2166136261u};
        const uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        if(!m.stage)convert_audio(&api,&m);
        const uint64_t elapsed=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-start;
        if(!elapsed || elapsed>UINT32_MAX*1000ull)fail(&m,12,0);
        else m.us=(unsigned)((elapsed+999)/1000);
        char line[112];
        const int n=snprintf(line,sizeof line,"M2A_TAC %u %u %d %u %u %u %u %u %u %u",
            m.operation,m.stage,m.status,m.packets,m.frames,m.cycles[0],m.cycles[1],m.peak,m.hash,m.us);
        if(n>0 && (size_t)n<sizeof line)emit(ctx,line);
#if defined(TB_AUDIO_REFERENCE) && !defined(TB_AUDIO_GENERATE_REFERENCE)
        if(operation==AAC && !m.stage && m.collected==TB_AUDIO_REF_WORDS) {
            struct tb_audio_match result={0};
            for(unsigned i=0;i<m.collected;++i)tb_audio_ref_append(&result,m.excerpt[i]);
            const int len=snprintf(line,sizeof line,"M2A_TAR %u %u %u %u %u",
                (unsigned)TB_AUDIO_REF_FIRST,result.words/2,result.hash,result.diff,result.max_delta);
            if(len>0 && (size_t)len<sizeof line)emit(ctx,line);
        }
#endif
    }
    if(api.framework)dlclose(api.framework);
}
