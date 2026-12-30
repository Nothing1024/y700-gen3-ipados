// SPDX-License-Identifier: BSD-2-Clause-Patent
// The real converter handles "real". Synthetic outputs exercise different
// legal callback schedules independently of the host's filter and priming.
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static const char *mode;
static unsigned pass, target, consumed, gaps, produced, drains, opened, closed, partial;
static bool late;
static bool at(const char *name) { return pass == target && !strcmp(mode, name); }
static uint64_t now45(clockid_t id) {
    assert(id == CLOCK_MONOTONIC);
    return late ? 100000010 : 10;
}
static OSStatus begin45(const AudioStreamBasicDescription *in, const AudioStreamBasicDescription *out,
                        AudioConverterOptions options, AudioConverterRef *converter);
static OSStatus fill45(AudioConverterRef c, AudioConverterComplexInputDataProc callback, void *ctx,
                       UInt32 *size, AudioBufferList *list, AudioStreamPacketDescription *desc);
static OSStatus end45(AudioConverterRef c);
#define clock_gettime_nsec_np now45
#define AudioConverterNewWithOptions begin45
#define AudioConverterFillComplexBuffer fill45
#define AudioConverterDispose end45
#include "AppResume45.h"
#undef AudioConverterNewWithOptions
#undef AudioConverterFillComplexBuffer
#undef AudioConverterDispose

static OSStatus begin45(const AudioStreamBasicDescription *in, const AudioStreamBasicDescription *out,
                        AudioConverterOptions options, AudioConverterRef *converter) {
    assert(!*converter && !options && opened == closed && opened <= 1);
    pass = opened;
    consumed = gaps = produced = drains = 0;
    const UInt32 flags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagsNativeEndian;
    assert(in->mFormatFlags == flags && out->mFormatFlags == (flags | kAudioFormatFlagIsNonInterleaved));
    assert(in->mSampleRate == 48000 && out->mSampleRate == 44100);
    for (unsigned i = 0; i < 2; ++i) {
        const AudioStreamBasicDescription *d = i ? out : in;
        assert(d->mFormatID == kAudioFormatLinearPCM && d->mChannelsPerFrame == 2 && d->mBitsPerChannel == 32);
        assert(d->mBytesPerPacket == (i ? 4u : 8u) && d->mBytesPerFrame == d->mBytesPerPacket &&
               d->mFramesPerPacket == 1 && !d->mReserved);
    }
    if (at("create")) return -51;
    if (at("null")) return 0;
    if (at("late_create")) late = true;
    OSStatus rc = AudioConverterNewWithOptions(in, out, options, converter);
    assert(!rc && *converter);
    ++opened;
    return rc;
}

struct Proxy { AudioConverterComplexInputDataProc callback; struct ResumeSource45 *s; };
static OSStatus feed45(AudioConverterRef c, UInt32 *n, AudioBufferList *list, AudioStreamPacketDescription **desc,
                       void *context) {
    struct Proxy *p = context;
    struct ResumeSource45 *s = p->s;
    assert(s->offset == consumed && s->gaps == gaps && s->deadline == 100000010);
    UInt32 requested = *n;
    if (at("late_supply")) late = true;
    OSStatus rc = p->callback(c, n, list, desc, s);
    assert(!desc || !*desc);
    assert(*n <= requested && list->mNumberBuffers == 1 && list->mBuffers[0].mNumberChannels == 2);
    assert(list->mBuffers[0].mDataByteSize == *n * 8);
    if (!*n) {
        assert(!list->mBuffers[0].mData && s->offset == consumed);
        if (rc == ResumePending45) {
            const unsigned stops[] = {0, 149, 317};
            assert(pass && gaps < 3 && consumed == stops[gaps] && !s->eof && s->pending);
            ++gaps;
        } else assert(late || (!rc && consumed == 480 && s->eof && !s->pending));
    } else {
        assert(!rc && !s->pending && !s->eof && (!pass || *n <= 23));
        float *data = list->mBuffers[0].mData;
        assert(data == s->storage + RateGuard26 + 2 * consumed);
        for (unsigned j = 0; j < 2 * *n; ++j)
            assert(data[j] == rate_vector26(j & 1, (float)(consumed + j / 2)));
        consumed += *n;
        assert(s->offset == consumed && consumed <= 480);
    }
    return rc;
}

static OSStatus fill45(AudioConverterRef c, AudioConverterComplexInputDataProc callback, void *ctx,
                       UInt32 *size, AudioBufferList *list, AudioStreamPacketDescription *desc) {
    assert(c && opened == closed + 1 && !desc);
    struct Proxy p = {callback, ctx};
    const unsigned cap = *size;
    struct PlanarPair43 *pair = (struct PlanarPair43 *)list;
    float *left = list->mBuffers[0].mData, *right = pair->right.mData;
    assert((cap == 1 || cap == (pass ? 83u : 441u)) && list->mNumberBuffers == 2 && left && right && left != right);
    assert(list->mBuffers[0].mDataByteSize == 4 * cap && pair->right.mDataByteSize == 4 * cap);
    if (!strcmp(mode, "real")) {
        OSStatus rc = AudioConverterFillComplexBuffer(c, feed45, &p, size, list, NULL);
        if (rc == ResumePending45) partial += *size;
        else if (!*size) ++drains;
        produced += *size;
        return rc;
    }
    if (at("convert")) return -52;
    if (at("unsolicited")) return ResumePending45;
    if (at("short")) {
        *size = list->mBuffers[0].mDataByteSize = pair->right.mDataByteSize = 0;
        return 0;
    }
    OSStatus rc = 0;
    while (consumed < 480 || !p.s->eof) {
        UInt32 count = UINT32_MAX;
        AudioBufferList input = {0};
        AudioStreamPacketDescription packet, *d = &packet;
        rc = feed45(c, &count, &input, &d, &p);
        if (!count) break;
    }
    if (late) return rc;
    if (at("late_fill")) late = true;
    if (rc && at("again")) {
        UInt32 count = 10;
        AudioBufferList input;
        assert(callback(c, &count, &input, NULL, ctx) == -50 && !count);
    }
    unsigned got = 441 - produced < cap ? 441 - produced : cap;
    if (rc) {
        assert(rc == ResumePending45);
        got = gaps == 1 ? 0 : at("empty") ? 0 : at("single") ? 1 : at("full") ? cap : gaps == 2 ? 39 : 71;
        if (gaps == 1 && at("first_data")) got = 1;
        partial += got;
        if (at("swallow")) rc = 0;
        if (at("system_error") && gaps == 2) return -55;
    }
    for (unsigned j = 0; j < got; ++j) {
        const float x = (float)(produced + j) * (160.f / 147.f);
        left[j] = rate_vector26(0, x);
        right[j] = rate_vector26(1, x);
        if (at("swap")) { float t = left[j]; left[j] = right[j]; right[j] = t; }
        if (at("nan") && produced + j == 0) left[j] = __builtin_nanf("");
        if (at("ramp") && produced + j == 100) left[j] += 1.f / 1024;
        if (at("edge") && produced + j == 440) right[j] += 1.f / 2048;
    }
    if (at("duplicate") && gaps == 3 && rc) left[0] = rate_vector26(0, (float)(produced - 1) * (160.f / 147.f));
    if (!rc && !got) {
        ++drains;
        if (at("extra") && drains == 2) got = 1;
        if (at("no_eof")) p.s->eof = false;
    }
    produced += got;
    if (at("drop") && rc) got = 0;
    if (at("lost_tail") && !rc && produced == 441 && got) --got;
    *size = got;
    list->mBuffers[0].mDataByteSize = pair->right.mDataByteSize = got * 4;
    if (at("guard") || at("combined")) right[cap] = 0;
    if (at("combined")) return -53;
    if (at("before")) left[-1] = 0;
    if (at("source_guard")) p.s->storage[0] = 0;
    if (at("input") && consumed == 480) p.s->storage[RateGuard26] = -0.5f;
    if (at("count")) *size = cap + 1;
    if (at("size")) ++pair->right.mDataByteSize;
    if (at("pointer")) pair->right.mData = left;
    if (at("buffers")) list->mNumberBuffers = 1;
    if (at("channels")) list->mBuffers[0].mNumberChannels = 2;
    return rc;
}

static OSStatus end45(AudioConverterRef c) {
    assert(opened == closed + 1);
    if (at("late_dispose")) late = true;
    ++closed;
    assert(!AudioConverterDispose(c));
    return at("dispose") ? -54 : 0;
}

int main(int argc, char **argv) {
    assert(argc == 3);
    (void)pcm_rate_check;
    (void)planar_check;
    mode = argv[1];
    target = (unsigned)atoi(argv[2]);
    struct AppResume r = resume_check(!strcmp(mode, "expired") ? 10 : UINT64_MAX);
    assert(opened == closed);
    if (!strcmp(r.status, "ok")) {
        assert(opened == 2 && consumed == 480 && produced == 441 && gaps == 3 && drains == 2);
        assert(partial == r.partial && r.checked == 882 && !r.errors && r.passes == 2);
    }
    char buf[180] = "", small[180] = "";
    assert(append_resume(buf, sizeof buf, &r));
    const size_t n = strlen(buf);
    assert(buf[0] == ',' && !append_resume(small, n, &r));
    small[0] = 0;
    assert(append_resume(small, n + 1, &r) && !strcmp(small, buf));
    printf("{%s}\n", buf + 1);
    return 0;
}
