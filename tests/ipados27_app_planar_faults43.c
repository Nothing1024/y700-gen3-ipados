// SPDX-License-Identifier: BSD-2-Clause-Patent
// Faults are injected into synthetic buffers after actual in-memory conversion.
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static unsigned at, opens, closes, block;
static bool late;
static const char *mode;
static bool is(const char *kind) { return !strcmp(mode,kind); }
static uint64_t fake_now(clockid_t c) { assert(c == CLOCK_MONOTONIC); return late ? 1000 : 1; }

static OSStatus make(const AudioStreamBasicDescription *in, const AudioStreamBasicDescription *out,
                     AudioConverterOptions option, AudioConverterRef *c) {
    const bool pack = opens == 1;
    assert(!late && opens == closes && opens < 2 && block == 6 * opens && !*c);
    assert(option == kAudioConverterOption_Unbuffered);
    for (unsigned i=0; i<2; ++i) {
        const AudioStreamBasicDescription *f = i ? out : in;
        const bool plane = i != pack;
        assert(f->mFormatID == kAudioFormatLinearPCM && f->mSampleRate == 48000 &&
               f->mFramesPerPacket == 1 && f->mChannelsPerFrame == 2 &&
               f->mBytesPerPacket == f->mBytesPerFrame && f->mBytesPerFrame == (plane ? 4u : 6u) &&
               f->mBitsPerChannel == (plane ? 32u : 24u));
        assert(f->mFormatFlags == (kAudioFormatFlagIsPacked | (plane ?
            kAudioFormatFlagIsFloat | kAudioFormatFlagIsNonInterleaved : kAudioFormatFlagIsSignedInteger)));
    }
    if (opens == at && is("create")) return -51;
    if (opens == at && is("null")) return 0;
    OSStatus code = AudioConverterNewWithOptions(in,out,option,c);
    assert(!code && *c);
    if (opens == at && is("late_create")) late = true;
    ++opens;
    return code;
}
static OSStatus release(AudioConverterRef c) {
    assert(c && opens == closes + 1 && !AudioConverterDispose(c));
    if (closes == at && is("late_dispose")) late = true;
    return closes++ == at && is("dispose") ? -53 : 0;
}

static OSStatus convert(AudioConverterRef c, UInt32 n, const AudioBufferList *src, AudioBufferList *dst) {
    static const unsigned expected[] = {1, 17, 3, 31, 5, 7};
    static uint8_t previous[4];
    const bool pack = closes == 1;
    assert(!late && c && opens == closes + 1 && block < 12 && n == expected[block % 6]);
    assert(src->mNumberBuffers == (pack ? 2u : 1u) && dst->mNumberBuffers == (pack ? 1u : 2u));
    uint8_t *input = src->mBuffers->mData;
    uint8_t *output = dst->mBuffers->mData;
    AudioBuffer *right = (AudioBuffer *)((uint8_t *)(pack ? src : dst) + offsetof(AudioBufferList,mBuffers)
                                          + sizeof(AudioBuffer));
    assert(right->mNumberChannels == 1 && right->mDataByteSize == 4*n && right->mData);
    const unsigned i = block++;
    if (i == at && is("convert")) return -52;
    OSStatus rc = AudioConverterConvertComplexBuffer(c,n,src,dst);
    assert(!rc);
    if (i == at) {
        if (is("late_convert")) late = true;
        if (is("before")) input[-1] ^= 1;
        if (is("after")) output[dst->mBuffers->mDataByteSize] ^= 1;
        if (is("right_guard")) ((uint8_t *)right->mData)[4*n] ^= 1;
        if (is("input")) input[0] ^= 1;
        if (is("right_size")) --right->mDataByteSize;
        if (is("channels")) right->mNumberChannels = 2;
        if (is("buffers")) dst->mNumberBuffers = 0;
        if (is("null_data")) dst->mBuffers->mData = NULL;
        if (is("bytes")) dst->mBuffers->mDataByteSize = 0;
        if (is("value")) output[0] ^= 1;
        if (is("repeat")) { assert(i%6); memcpy(output,previous,pack ? 3 : 4); }
        if (is("swap")) {
            for (unsigned f=0; f<n; ++f) {
                const unsigned width = pack ? 3 : 4;
                uint8_t *a = output + f*(pack ? 6 : 4);
                uint8_t *b = pack ? a+3 : (uint8_t *)right->mData+4*f;
                uint8_t tmp[4];
                memcpy(tmp,a,width); memcpy(a,b,width); memcpy(b,tmp,width);
            }
        }
    }
    if (is("repeat")) memcpy(previous,output+(n-1)*(pack ? 6 : 4),pack ? 3 : 4);
    return rc;
}

#define AudioConverterNewWithOptions make
#define AudioConverterDispose release
#define AudioConverterConvertComplexBuffer convert
#define clock_gettime_nsec_np fake_now
#include "AppPlanar43.h"

int main(int argc, char **argv) {
    assert(argc == 3);
    mode=argv[1];
    at=(unsigned)atoi(argv[2]);
    struct AppPlanar r=planar_check(is("expired") ? 1 : 1000);
    assert(opens==closes && (!is("expired") || !opens));
    char line[192]="";
    assert(append_planar(line,sizeof line,&r) && line[0]==',');
    char small[192]="";
    assert(!append_planar(small,strlen(line),&r));
    small[0]=0;
    assert(append_planar(small,strlen(line)+1,&r) && !strcmp(small,line));
    printf("{%s}\n",line+1);
    return 0;
}
