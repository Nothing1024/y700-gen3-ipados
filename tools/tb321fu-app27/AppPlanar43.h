// SPDX-License-Identifier: BSD-2-Clause-Patent
// v12. Fixed numerical data in memory only. One converter per direction.
#pragma once
#include <AudioToolbox/AudioConverter.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

struct AppPlanar {
    const char *status;
    int32_t code;
    unsigned passes, blocks, checked, errors;
};

// AudioBufferList ends with mBuffers[1]. Extend it by exactly one contiguous buffer.
struct PlanarPair43 { AudioBufferList list; AudioBuffer right; };
_Static_assert(offsetof(struct PlanarPair43, right) == offsetof(AudioBufferList, mBuffers) + sizeof(AudioBuffer),
               "expected a contiguous two-buffer list");

enum { PlanarFrames43 = 64, PlanarCap43 = 31, PlanarPad43 = 16 };
_Static_assert(sizeof(float) == 4, "requires Float32");
static const unsigned planarEnds43[] = {0, 1, 18, 21, 52, 57, PlanarFrames43};

static int32_t planar_value43(unsigned i) {
    static const int32_t edges[] = {
        -8388608, 8388607, -1, 0, 1, -8388607, 8388606, 255, -256, 256, -257, 32767, -32768, 65535, -65536, 7
    };
    if (i < sizeof edges / sizeof *edges) return edges[i];
    return (int32_t)((i * 0x3a72dbu) & 0xffffffu) - 8388608;
}

static bool planar_guard43(const void *storage, unsigned used) {
    const uint8_t *p = storage;
    for (unsigned i = 0; i < PlanarPad43; ++i)
        if (p[i] != 0xa5 || p[PlanarPad43 + used + i] != 0xa5) return false;
    return true;
}

static const char *planar_block43(struct AppPlanar *r, AudioConverterRef converter,
                                  float planes[2][PlanarFrames43], unsigned first, unsigned n) {
    const bool pack = r->passes != 0;
    if (!n || n > PlanarCap43 || first > PlanarFrames43 - n) return "layout";
    uint8_t storage[PlanarPad43 + 6 * PlanarCap43 + PlanarPad43];
    float samples[2][2 * PlanarPad43 / sizeof(float) + PlanarCap43];
    memset(storage, 0xa5, sizeof storage);
    memset(samples, 0xa5, sizeof samples);
    uint8_t *raw = storage + PlanarPad43;
    float *ch[] = {samples[0] + PlanarPad43 / sizeof(float), samples[1] + PlanarPad43 / sizeof(float)};
    for (unsigned i = 0; i < 2 * n; ++i) {
        const uint32_t bits = (uint32_t)planar_value43(2 * first + i);
        for (unsigned j = 0; j < 3; ++j)
            raw[3 * i + j] = (uint8_t)((pack ? ~bits : bits) >> (8 * j));
        if (pack) ch[i & 1][i / 2] = planes[i & 1][first + i / 2];
    }
    AudioBufferList bytes = {1, {{2, 6 * n, raw}}};
    struct PlanarPair43 pair = {{2, {{1, 4 * n, ch[0]}}}, {1, 4 * n, ch[1]}};
    r->code = AudioConverterConvertComplexBuffer(converter, n, pack ? &pair.list : &bytes,
                                                 pack ? &bytes : &pair.list);
    if (!planar_guard43(storage, 6 * n) || !planar_guard43(samples[0], 4 * n) ||
        !planar_guard43(samples[1], 4 * n)) {
        r->code = 0;
        return "guard";
    }
    if (r->code) return "convert";
    const AudioBuffer *b = bytes.mBuffers, *l = pair.list.mBuffers;
    if (bytes.mNumberBuffers != 1 || b->mNumberChannels != 2 || b->mData != raw || b->mDataByteSize != 6 * n ||
        pair.list.mNumberBuffers != 2 || l->mNumberChannels != 1 || pair.right.mNumberChannels != 1 ||
        l->mData != ch[0] || pair.right.mData != ch[1] || l->mDataByteSize != 4 * n ||
        pair.right.mDataByteSize != 4 * n) return "layout";

    unsigned errors = 0;
    for (unsigned i = 0; i < 2 * n; ++i) {
        const int32_t value = planar_value43(2 * first + i);
        const uint32_t bits = raw[3 * i] | ((uint32_t)raw[3 * i + 1] << 8) | ((uint32_t)raw[3 * i + 2] << 16);
        const bool exactBytes = bits == ((uint32_t)value & 0xffffffu);
        const float sample = ch[i & 1][i / 2];
        const bool exactFloat = sample == (float)value / 8388608.f;
        if (pack ? memcmp(&sample, &planes[i & 1][first + i / 2], sizeof sample) != 0 : !exactBytes)
            return "input";
        errors += pack ? !exactBytes : !exactFloat;
        if (!pack) planes[i & 1][first + i / 2] = sample;
    }
    r->checked += 2 * n;
    r->errors = errors;
    if (errors) return "mismatch";
    ++r->blocks;
    return NULL;
}

static struct AppPlanar planar_check(uint64_t deadline) {
    const AudioStreamBasicDescription packed = {
        .mSampleRate = 48000, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked,
        .mBytesPerPacket = 6, .mFramesPerPacket = 1, .mBytesPerFrame = 6,
        .mChannelsPerFrame = 2, .mBitsPerChannel = 24
    };
    AudioStreamBasicDescription planar = packed;
    planar.mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked |
                          kAudioFormatFlagsNativeEndian | kAudioFormatFlagIsNonInterleaved;
    planar.mBytesPerFrame = planar.mBytesPerPacket = sizeof(float);
    planar.mBitsPerChannel = 32;
    float planes[2][PlanarFrames43];
    struct AppPlanar r = {0};
    const struct AppPlanar budget = {.status = "budget"};
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (deadline <= now) return budget;
    if (deadline - now > 100000000ull) deadline = now + 100000000ull;
    for (unsigned pass = 0; pass < 2; ++pass) {
        if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) return budget;
        AudioConverterRef converter = NULL;
        r.code = AudioConverterNewWithOptions(pass ? &planar : &packed, pass ? &packed : &planar,
                                               kAudioConverterOption_Unbuffered, &converter);
        if (r.code || !converter) {
            if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) return budget;
            r.status = "create";
            return r;
        }
        for (unsigned i = 1; i < sizeof planarEnds43 / sizeof *planarEnds43; ++i) {
            if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) break;
            const unsigned start = planarEnds43[i - 1];
            r.status = planar_block43(&r, converter, planes, start, planarEnds43[i] - start);
            if (r.status) break;
        }
        const OSStatus released = AudioConverterDispose(converter);
        if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) return budget;
        if (r.status) return r;
        if (released) { r.code = released; r.status = "dispose"; return r; }
        ++r.passes;
    }
    r.status = "ok";
    return r;
}

static inline bool append_planar(char *buffer, size_t size, const struct AppPlanar *r) {
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    int n = snprintf(buffer + used, size - used,
        ",\"planar\":{\"status\":\"%s\",\"code\":%d,\"passes\":%u,\"blocks\":%u,\"checked\":%u,\"errors\":%u}",
        r->status ?: "skipped", r->code, r->passes, r->blocks, r->checked, r->errors);
    return n > 0 && (size_t)n < size - used;
}
