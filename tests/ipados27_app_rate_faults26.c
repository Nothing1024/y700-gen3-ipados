// SPDX-License-Identifier: BSD-2-Clause-Patent
// Injection stays within the arrays that include the explicit guard regions.
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

static const char *mode;
static unsigned attempts, opens, closes, fills, modified;
static bool late;
static bool is(const char *s) { return !strcmp(mode,s); }
static uint64_t fake_now(clockid_t clock) {
    assert(clock == CLOCK_MONOTONIC);
    return late ? 100000010ull : 10ull;
}

static OSStatus create_rate(const AudioStreamBasicDescription *in,const AudioStreamBasicDescription *out,
                            AudioConverterOptions flags,AudioConverterRef *converter) {
    assert(!flags && !*converter && opens==closes && attempts<2);
    ++attempts;
    for (unsigned j=0;j<2;++j) {
        const AudioStreamBasicDescription *d=j?out:in;
        assert(d->mSampleRate==(j?48000:44100) && d->mFormatID==kAudioFormatLinearPCM &&
               d->mFormatFlags==(kAudioFormatFlagIsFloat|kAudioFormatFlagIsPacked|kAudioFormatFlagsNativeEndian));
        assert(d->mBytesPerFrame==8 && d->mBytesPerPacket==8 && d->mFramesPerPacket==1 &&
               d->mBitsPerChannel==32 && d->mChannelsPerFrame==2 && !d->mReserved);
    }
    if (is("create") || (is("create2")&&attempts==2)) return -51;
    if (is("null")) return 0;
    const OSStatus rc=AudioConverterNewWithOptions(in,out,flags,converter);
    assert(!rc && *converter);
    ++opens;
    fills=0;
    if (is("late_create"))late=true;
    return rc;
}

struct Source { AudioConverterComplexInputDataProc callback; void *context; unsigned supplied; };
static OSStatus proxy(AudioConverterRef c,UInt32 *count,AudioBufferList *list,
                      AudioStreamPacketDescription **desc,void *context) {
    struct Source *s=context;
    const UInt32 requested=*count;
    if (is("late_callback")) late=true;
    OSStatus rc=s->callback(c,count,list,desc,s->context);
    assert(*count<=requested && (!opens || opens==1 || *count<=23));
    assert(list->mNumberBuffers==1 && list->mBuffers[0].mNumberChannels==2);
    assert(*count*8==list->mBuffers[0].mDataByteSize);
    if (rc || !*count) {
        assert(!*count && !list->mBuffers[0].mData);
        return rc;
    }
    float *src=list->mBuffers[0].mData;
    assert(src && s->supplied+*count<=441);
    if (!modified && is("input_guard")) {src[-1]=0; ++modified;}
    if (!modified && is("input")) {src[0]=0.25f; ++modified;}
    s->supplied+=*count;
    return 0;
}

static OSStatus fill_rate(AudioConverterRef c,AudioConverterComplexInputDataProc callback,void *ctx,
                          UInt32 *n,AudioBufferList *list,AudioStreamPacketDescription *d) {
    static struct Source s;
    assert(c && opens==closes+1 && !d);
    if (!fills) s=(struct Source){callback,ctx,0};
    ++fills;
    const unsigned cap=*n;
    float *dst=list->mBuffers[0].mData;
    assert(dst && list->mNumberBuffers==1 && list->mBuffers[0].mNumberChannels==2 &&
           list->mBuffers[0].mDataByteSize==cap*8);
    assert(cap==1 || cap==(opens==1?480u:47u));
    if (is("convert") || (opens==2 && is("convert2"))) return -52;
    OSStatus rc=AudioConverterFillComplexBuffer(c,proxy,&s,n,list,d);
    if (is("late_fill"))late=true;
    if (rc) return rc;
    if (is("layout_bytes")) list->mBuffers[0].mDataByteSize++;
    if (is("layout_count")) *n=cap+1;
    if (is("layout_buffers"))list->mNumberBuffers=2;
    if (is("layout_channels"))list->mBuffers[0].mNumberChannels=1;
    if (is("layout_ptr"))list->mBuffers[0].mData=NULL;
    if (is("before"))dst[-1]=0;
    if (is("after") || is("guard_and_rc")) dst[cap*2]=0;
    if (is("guard_and_rc")) return -54;
    if (is("short")) {*n=0;list->mBuffers[0].mDataByteSize=0;}
    if (is("extra") && !*n) {*n=1;list->mBuffers[0].mDataByteSize=8;dst[0]=0.25f;dst[1]=-0.25f;}
    if (is("swap")) for (unsigned i=0;i<*n;++i) {
        float t=dst[2*i];dst[2*i]=dst[2*i+1];dst[2*i+1]=t;
    }
    if (is("nonfinite") && *n) dst[0]=__builtin_nanf("");
    if (is("shift") && *n>101) dst[200]=dst[202];
    if (is("boundary") && opens==2 && fills==2) {assert(*n);dst[0]+=1.f/2048.f;}
    return rc;
}
static OSStatus release_rate(AudioConverterRef c) {
    assert(c && opens==closes+1);
    const OSStatus rc=AudioConverterDispose(c); ++closes;
    assert(!rc);
    if (is("late_dispose") && closes==2) late=true;
    return is("dispose")|| (is("dispose2")&&closes==2)?-53:rc;
}
#define AudioConverterNewWithOptions create_rate
#define AudioConverterFillComplexBuffer fill_rate
#define AudioConverterDispose release_rate
#define clock_gettime_nsec_np fake_now
#include "AppPcmRate26.h"

static void bounds(void) {
    struct RateSource26 s={.deadline=UINT64_MAX};
    AudioBufferList list={0};
    AudioStreamPacketDescription packet;
    AudioStreamPacketDescription *d=&packet;
    UInt32 n=UINT32_MAX;
    assert(!rate_supply26(NULL,&n,&list,&d,&s));
    assert(!d && n==441 && list.mBuffers[0].mDataByteSize==3528 && s.offset==441);
    for (unsigned i=0;i<3;++i) {
        n=UINT32_MAX;
        assert(!rate_supply26(NULL,&n,&list,NULL,&s) && !n && !list.mBuffers[0].mData && s.eof==i+1);
    }
    s.offset=442;n=1;
    assert(rate_supply26(NULL,&n,&list,NULL,&s)==-50 && !n);
    s.offset=0;s.calls=1024;n=1;
    assert(rate_supply26(NULL,&n,&list,NULL,&s)==-50 && !n);
    s.calls=0;n=0;
    assert(rate_supply26(NULL,&n,&list,NULL,&s)==-50 && !n);
    s.deadline=10;n=2;
    assert(rate_supply26(NULL,&n,&list,NULL,&s)==-50 && !n);
}
int main(int argc,char **argv) {
    assert(argc==2);
    mode=argv[1];
    bounds();
    struct AppPcmRate r=pcm_rate_check(is("expired")?10:UINT64_MAX);
    assert(opens==closes);
    if (!strcmp(r.status,"budget")) {
        assert(!r.code && !r.passes && !r.compared && !r.supplied[0] && !r.produced[1]);
    }
    if (is("ok")) {
        assert(r.passes==2 && r.compared==960 && !r.channel_errors && !r.ramp_errors && !r.differences);
        for (unsigned i=0;i<2;++i) {
            assert(r.supplied[i]==441 && r.produced[i]==480 && r.eof[i] &&
                   r.callbacks[i]>r.eof[i] && r.fills[i]>2);
        }
        assert(r.callbacks[1]>=20 && r.fills[1]>=13);
    }
    if (is("boundary"))assert(r.differences==1 && !r.channel_errors && !r.ramp_errors);
    if (is("swap"))assert(r.channel_errors==960);
    if (is("shift"))assert(r.ramp_errors==1);
    char buffer[160]="";
    assert(append_rate(buffer,sizeof buffer,&r));
    const size_t size=strlen(buffer);
    assert(size>2 && buffer[0]==',');
    char short_buffer[160]="";
    assert(!append_rate(short_buffer,size,&r));
    short_buffer[0]=0;
    assert(append_rate(short_buffer,size+1,&r) && !strcmp(short_buffer,buffer));
    printf("{%s,\"opened\":%u,\"disposed\":%u}\n",buffer+1,opens,closes);
}
