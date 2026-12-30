// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed interleaved Float32 arithmetic in private memory. No endpoints or files.
// Use inside a timed worker. An in-progress framework call cannot be preempted.
#pragma once
#include <AudioToolbox/AudioConverter.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

enum { RateInput26 = 441, RateOutput26 = 480, RateGuard26 = 4, RateBytes26 = 2 * sizeof(float) };

struct AppPcmRate {
    const char *status;
    int32_t code;
    unsigned passes, supplied[2], produced[2], callbacks[2], eof[2], fills[2];
    unsigned channel_errors, ramp_errors, compared, differences;
};

struct RateSource26 {
    uint64_t deadline;
    unsigned offset, calls, eof;
    bool split;
    float storage[RateGuard26 + 2 * RateInput26 + RateGuard26];
};

static bool rate_expired26(uint64_t deadline) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline;
}

static float rate_vector26(unsigned channel, float x) {
    return channel ? -(256.f + 3.f * x) / 8192.f : (256.f + x) / 2048.f;
}

static bool rate_guards26(const float *storage, unsigned frames) {
    for (unsigned i = 0; i < RateGuard26; ++i)
        if (storage[i] != -99.f || storage[RateGuard26 + 2 * frames + i] != -99.f) return false;
    return true;
}

static OSStatus rate_supply26(AudioConverterRef converter, UInt32 *packets, AudioBufferList *list,
                              AudioStreamPacketDescription **desc, void *context) {
    (void)converter;
    struct RateSource26 *s = context;
    unsigned n = *packets;
    *packets = 0;
    if (desc) *desc = NULL;  // Constant-size, one-frame PCM packets.
    list->mNumberBuffers = 1;
    list->mBuffers[0] = (AudioBuffer){2, 0, NULL};
    if (++s->calls > 1024 || s->offset > RateInput26 || rate_expired26(s->deadline)) return -50;
    if (s->offset == RateInput26) {
        ++s->eof;
        return 0;
    }
    if (!n) return -50;
    if (s->split) {
        static const unsigned limits[] = {7, 1, 23, 11, 3, 19};
        const unsigned cap = limits[(s->calls - 1) % (sizeof limits / sizeof limits[0])];
        if (n > cap) n = cap;
    }
    if (n > RateInput26 - s->offset) n = RateInput26 - s->offset;
    list->mBuffers[0] = (AudioBuffer){2, n * RateBytes26, s->storage + RateGuard26 + 2 * s->offset};
    *packets = n;
    s->offset += n;
    return 0;
}

static const char *rate_pass26(struct AppPcmRate *r, float *reference, unsigned pass, uint64_t deadline) {
    const AudioStreamBasicDescription in = {
        .mSampleRate = 44100, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagsNativeEndian,
        .mBytesPerPacket = RateBytes26, .mFramesPerPacket = 1, .mBytesPerFrame = RateBytes26,
        .mChannelsPerFrame = 2, .mBitsPerChannel = 32
    };
    AudioStreamBasicDescription out = in;
    out.mSampleRate = 48000;
    struct RateSource26 s = {.deadline = deadline, .split = pass != 0};
    for (unsigned i = 0; i < RateGuard26; ++i)
        s.storage[i] = s.storage[RateGuard26 + 2 * RateInput26 + i] = -99.f;
    for (unsigned j = 0; j < 2 * RateInput26; ++j)
        s.storage[RateGuard26 + j] = rate_vector26(j & 1, (float)(j / 2));

    if (rate_expired26(deadline)) return "budget";
    AudioConverterRef converter = NULL;
    // The unbuffered option on the v9 type converter forbids rate conversion.
    r->code = AudioConverterNewWithOptions(&in, &out, (AudioConverterOptions)0, &converter);
    if (r->code || !converter) return "create";
    const char *failure = NULL;
    unsigned total = 0, drained = 0;
    // Two further successful empty reads after the exact ratio check stable EOF.
    while (drained < 2) {
        if (rate_expired26(deadline)) { failure = "budget"; break; }
        if (++r->fills[pass] > RateOutput26 + 2) { failure = "limit"; break; }
        const unsigned cap = total == RateOutput26 ? 1 : (pass ? 47 : RateOutput26);
        float storage[RateGuard26 + 2 * RateOutput26 + RateGuard26];
        float *dst = storage + RateGuard26;
        for (unsigned i = 0; i < RateGuard26; ++i) storage[i] = dst[2 * cap + i] = -99.f;
        memset(dst, 0xff, cap * RateBytes26);
        UInt32 got = cap;
        AudioBufferList list = {.mNumberBuffers = 1, .mBuffers = {{2, cap * RateBytes26, dst}}};
        r->code = AudioConverterFillComplexBuffer(converter, rate_supply26, &s, &got, &list, NULL);
        if (!rate_guards26(storage, cap) || !rate_guards26(s.storage, RateInput26)) {
            r->code = 0;
            failure = "guard";
            break;
        }
        if (r->code) { failure = "convert"; break; }
        if (got > cap || list.mNumberBuffers != 1 || list.mBuffers[0].mNumberChannels != 2 ||
            list.mBuffers[0].mData != dst || list.mBuffers[0].mDataByteSize != got * RateBytes26) {
            failure = "layout";
            break;
        }
        if (got > RateOutput26 - total) { failure = "extra"; break; }
        if (!got) {
            if (total != RateOutput26 || s.offset != RateInput26 || !s.eof) { failure = "short"; break; }
            ++drained;
            continue;
        }
        for (unsigned j = 0; j < 2 * got; ++j) {
            const unsigned index = 2 * total + j, frame = index / 2, channel = index & 1;
            const float v = dst[j];
            // Opposing signs and unequal slopes detect swaps even if both paths agree.
            if (!(channel ? (v < 0.f && v > -1.f) : (v > 0.f && v < 1.f))) ++r->channel_errors;
            // Ignore the filter transient for the analytic check only.
            if (frame >= 64 && frame < RateOutput26 - 64) {
                const float expected = rate_vector26(channel, (float)frame * (147.f / 160.f));
                if (!(__builtin_fabsf(v - expected) <= 1.f / 8192.f)) ++r->ramp_errors;
            }
            if (!pass) reference[index] = v;
            else {
                ++r->compared;
                if (!(__builtin_fabsf(v - reference[index]) <= 1.f / 1048576.f)) ++r->differences;
            }
        }
        total += got;
    }
    const OSStatus released = AudioConverterDispose(converter);
    r->supplied[pass] = s.offset;
    r->produced[pass] = total;
    r->callbacks[pass] = s.calls;
    r->eof[pass] = s.eof;
    if (failure) return failure;
    if (released) { r->code = released; return "dispose"; }
    if (!rate_guards26(s.storage, RateInput26)) return "guard";
    for (unsigned j = 0; j < 2 * RateInput26; ++j)
        if (s.storage[RateGuard26 + j] != rate_vector26(j & 1, (float)(j / 2))) return "input";
    if (r->channel_errors) return "channel";
    if (r->ramp_errors) return "ramp";
    if (r->differences) return "continuity";
    return NULL;
}

static struct AppPcmRate pcm_rate_check(uint64_t deadline) {
    const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (deadline <= start) return (struct AppPcmRate){.status = "budget"};
    if (deadline - start > 100000000ull) deadline = start + 100000000ull;
    float reference[2 * RateOutput26];
    struct AppPcmRate r = {0};
    for (unsigned i = 0; i < 2; ++i) {
        r.status = rate_pass26(&r, reference, i, deadline);
        if (rate_expired26(deadline)) return (struct AppPcmRate){.status = "budget"};
        if (r.status) return r;
        ++r.passes;
    }
    r.status = "ok";
    return r;
}

// Publish only the count belonging to the named check. In particular a
// partial converter call cannot claim to have compared a complete output.
static inline bool append_rate(char *buffer, size_t size, const struct AppPcmRate *r) {
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    const char *state = r->status ?: "skipped";
    unsigned checked = 0, errors = 0;
    if (!strcmp(state, "ok") || !strcmp(state, "continuity")) {
        checked = r->compared;
        errors = r->differences;
    } else if (!strcmp(state, "channel")) {
        checked = 2 * RateOutput26;
        errors = r->channel_errors;
    } else if (!strcmp(state, "ramp")) {
        checked = 2 * (RateOutput26 - 2 * 64);
        errors = r->ramp_errors;
    }
    const int n = snprintf(buffer + used, size - used,
        ",\"rate\":{\"status\":\"%s\",\"code\":%d,\"passes\":%u,\"checked\":%u,\"errors\":%u}",
        state, r->code, r->passes, checked, errors);
    return n > 0 && (size_t)n < size - used;
}
