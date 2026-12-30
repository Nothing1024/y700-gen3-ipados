// SPDX-License-Identifier: BSD-2-Clause-Patent
// v13. Buffered, stereo Float32 arithmetic on fixed arrays. No files or endpoints.
#pragma once
#include "AppPcmRate26.h"
#include "AppPlanar43.h"

struct AppResume {
    const char *status;
    int32_t code;
    unsigned passes, checked, errors, partial;
};

enum { ResumeIn45 = 480, ResumeOut45 = 441, ResumeCap45 = 83, ResumeGaps45 = 3,
       ResumePending45 = 0x67617021 }; // Private callback result, never a system error.

struct ResumeSource45 {
    uint64_t deadline;
    unsigned offset, calls, gaps;
    bool split, pending, eof, unexpected;
    float storage[RateGuard26 + 2 * ResumeIn45 + RateGuard26];
};

static OSStatus resume_supply45(AudioConverterRef converter, UInt32 *packets, AudioBufferList *list,
                                AudioStreamPacketDescription **desc, void *context) {
    (void)converter;
    struct ResumeSource45 *s = context;
    unsigned n = *packets;
    *packets = 0;
    if (desc) *desc = NULL;
    *list = (AudioBufferList){1, {{2, 0, NULL}}};
    if (++s->calls > 1024 || s->offset > ResumeIn45 || rate_expired26(s->deadline)) return -50;
    if (s->pending) { s->unexpected = true; return -50; }
    if (s->offset == ResumeIn45) { s->eof = true; return 0; }
    if (!n) return -50;
    unsigned stop = ResumeIn45;
    if (s->split) {
        static const unsigned gaps[ResumeGaps45] = {0, 149, 317};
        static const unsigned limits[] = {1, 17, 3, 23, 5, 11};
        if (s->gaps < ResumeGaps45) stop = gaps[s->gaps];
        if (s->offset > stop) return -50;
        if (s->offset == stop) {
            ++s->gaps;
            s->pending = true;
            return ResumePending45; // Empty for this call only. Do not consume or signal EOF.
        }
        unsigned limit = limits[(s->calls - 1) % (sizeof limits / sizeof *limits)];
        if (n > limit) n = limit;
    }
    if (n > stop - s->offset) n = stop - s->offset;
    list->mBuffers[0] = (AudioBuffer){2, n * RateBytes26, s->storage + RateGuard26 + 2 * s->offset};
    *packets = n;
    s->offset += n;
    return 0;
}

static const char *resume_pass45(struct AppResume *r, float ref[2][ResumeOut45], uint64_t deadline) {
    const AudioStreamBasicDescription in = {
        .mSampleRate = 48000, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagsNativeEndian,
        .mBytesPerPacket = RateBytes26, .mFramesPerPacket = 1, .mBytesPerFrame = RateBytes26,
        .mChannelsPerFrame = 2, .mBitsPerChannel = 32
    };
    AudioStreamBasicDescription out = in;
    out.mSampleRate = 44100;
    out.mFormatFlags |= kAudioFormatFlagIsNonInterleaved;
    out.mBytesPerFrame = out.mBytesPerPacket = sizeof(float);
    struct ResumeSource45 s = {.deadline = deadline, .split = r->passes != 0};
    for (unsigned i = 0; i < RateGuard26; ++i)
        s.storage[i] = s.storage[RateGuard26 + 2 * ResumeIn45 + i] = -99.f;
    for (unsigned j = 0; j < 2 * ResumeIn45; ++j)
        s.storage[RateGuard26 + j] = rate_vector26(j & 1, (float)(j / 2));

    if (rate_expired26(deadline)) return "budget";
    AudioConverterRef c = NULL;
    r->code = AudioConverterNewWithOptions(&in, &out, (AudioConverterOptions)0, &c);
    if (r->code || !c) return "create";
    const char *failure = NULL;
    unsigned total = 0, drained = 0, partial = 0, channel = 0, ramp = 0, differences = 0;
    while (drained < 2) {
        if (rate_expired26(deadline)) { failure = "budget"; break; }
        unsigned cap = total == ResumeOut45 ? 1 : (s.split ? ResumeCap45 : ResumeOut45);
        float storage[2][2 * PlanarPad43 / sizeof(float) + ResumeOut45];
        float *dst[] = {storage[0] + PlanarPad43 / sizeof(float), storage[1] + PlanarPad43 / sizeof(float)};
        memset(storage, 0xa5, sizeof storage);
        for (unsigned k = 0; k < 2; ++k) memset(dst[k], 0xff, cap * sizeof(float));
        struct PlanarPair43 pair = {{2, {{1, 4 * cap, dst[0]}}}, {1, 4 * cap, dst[1]}};
        UInt32 got = cap;
        s.pending = false;
        const OSStatus rc = AudioConverterFillComplexBuffer(c, resume_supply45, &s, &got, &pair.list, NULL);
        if (!rate_guards26(s.storage, ResumeIn45) || !planar_guard43(storage[0], 4 * cap) ||
            !planar_guard43(storage[1], 4 * cap)) { failure = "guard"; break; }
        if (s.unexpected) { failure = "gap"; break; }
        if (rc && rc != ResumePending45) { r->code = rc; failure = "convert"; break; }
        if ((rc == ResumePending45) != s.pending) { failure = "gap"; break; }
        const AudioBuffer *l = pair.list.mBuffers, *b = &pair.right;
        if (got > cap || pair.list.mNumberBuffers != 2 || l->mNumberChannels != 1 || b->mNumberChannels != 1 ||
            l->mData != dst[0] || b->mData != dst[1] || l->mDataByteSize != 4 * got || b->mDataByteSize != 4 * got) {
            failure = "layout";
            break;
        }
        if (got > ResumeOut45 - total) { failure = "extra"; break; }
        // AudioConverter can return already produced output with a temporary input
        // error. Keep those frames once and continue with this same converter.
        if (s.pending) {
            if (s.gaps == 1 && got) { failure = "gap"; break; }
            partial += got;
        } else if (!got) {
            if (total != ResumeOut45 || !s.eof || s.gaps != (s.split ? ResumeGaps45 : 0u)) {
                failure = "short";
                break;
            }
            ++drained;
        }
        // Each iteration advances total, consumes a distinct gap or confirms EOF.
        for (unsigned k = 0; k < 2; ++k) {
            for (unsigned i = 0; i < got; ++i) {
                const unsigned frame = total + i;
                const float v = dst[k][i];
                if (!(k ? (v < 0.f && v > -1.f) : (v > 0.f && v < 1.f))) ++channel;
                if (frame >= 64 && frame < ResumeOut45 - 64) {
                    const float expected = rate_vector26(k, (float)frame * (160.f / 147.f));
                    if (!(__builtin_fabsf(v - expected) <= 1.f / 8192.f)) ++ramp;
                }
                if (!s.split) ref[k][frame] = v;
                else if (!(__builtin_fabsf(v - ref[k][frame]) <= 1.f / 1048576.f)) ++differences;
            }
        }
        total += got;
    }
    const OSStatus released = AudioConverterDispose(c);
    if (failure) return failure;
    if (released) { r->code = released; return "dispose"; }
    if (!rate_guards26(s.storage, ResumeIn45)) return "guard";
    for (unsigned j = 0; j < 2 * ResumeIn45; ++j)
        if (s.storage[RateGuard26 + j] != rate_vector26(j & 1, (float)(j / 2))) return "input";
    if (channel || ramp || differences) {
        r->checked = 2 * (ResumeOut45 - (!channel && ramp ? 128 : 0));
        r->errors = channel ? channel : ramp ? ramp : differences;
        return channel ? "channel" : ramp ? "ramp" : "continuity";
    }
    if (s.split) {
        r->checked = 2 * ResumeOut45;
        r->partial = partial;
    }
    return NULL;
}

static struct AppResume resume_check(uint64_t deadline) {
    const struct AppResume budget = {.status = "budget"};
    const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (deadline <= start) return budget;
    if (deadline - start > 100000000ull) deadline = start + 100000000ull;
    struct AppResume r = {0};
    float ref[2][ResumeOut45];
    for (; r.passes < 2; ++r.passes) {
        r.status = resume_pass45(&r, ref, deadline);
        if (rate_expired26(deadline)) return budget;
        if (r.status) return r;
    }
    r.status = "ok";
    return r;
}

static inline bool append_resume(char *buffer, size_t size, const struct AppResume *r) {
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    int n = snprintf(buffer + used, size - used,
        ",\"resume\":{\"status\":\"%s\",\"code\":%d,\"passes\":%u,\"checked\":%u,\"errors\":%u,\"partial\":%u}",
        r->status ?: "skipped", r->code, r->passes, r->checked, r->errors, r->partial);
    return n > 0 && (size_t)n < size - used;
}
