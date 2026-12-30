// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed numerical test vectors only. No stream, codec, device or file I/O.
#pragma once
#include <AudioToolbox/AudioConverter.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

struct AppPcm {
    const char *status;
    int32_t code;
    unsigned float_checked, float_errors, int_checked, int_errors;
};

static bool pcm_convert(struct AppPcm *r, bool to_float, const AudioStreamBasicDescription *from,
                        const AudioStreamBasicDescription *to, const void *source, UInt32 bytes,
                        void *dest, UInt32 capacity, uint64_t deadline)
{
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) return false;
    AudioConverterRef converter = NULL;
    r->code = AudioConverterNewWithOptions(from, to, kAudioConverterOption_Unbuffered, &converter);
    if (r->code || !converter) {
        r->status = to_float ? "create_float" : "create_int";
        return false;
    }
    UInt32 size = capacity;
    const bool ready = clock_gettime_nsec_np(CLOCK_MONOTONIC) < deadline;
    if (ready) r->code = AudioConverterConvertBuffer(converter, bytes, source, &size, dest);
    const OSStatus released = AudioConverterDispose(converter);
    if (!ready) return false;
    if (r->code) r->status = to_float ? "convert_float" : "convert_int";
    else if (released) {
        r->code = released;
        r->status = to_float ? "dispose_float" : "dispose_int";
    } else if (size != capacity) r->status = to_float ? "size_float" : "size_int";
    else return true;
    return false;
}

static struct AppPcm pcm_check(uint64_t deadline)
{
    // Eight interleaved pairs of distinct boundary and interior values.
    static const int16_t values[16] = {INT16_MIN, INT16_MAX, -1, 0, 1, -12345, 24567, 42,
                                       -8193, 16384, 111, -999, 32766, -32767, -3, 7};
    const AudioStreamBasicDescription integer = {
        .mSampleRate = 48000, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked | kAudioFormatFlagsNativeEndian,
        .mBytesPerPacket = 4, .mFramesPerPacket = 1, .mBytesPerFrame = 4,
        .mChannelsPerFrame = 2, .mBitsPerChannel = 16
    };
    AudioStreamBasicDescription floating = integer;
    floating.mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagsNativeEndian;
    floating.mBytesPerFrame = floating.mBytesPerPacket = 8;
    floating.mBitsPerChannel = 32;
    float converted[16];
    int16_t restored[16];
    memset(converted, 0xff, sizeof converted);
    memset(restored, 0x5a, sizeof restored);
    struct AppPcm r = {.status = "budget"};
    if (!pcm_convert(&r, true, &integer, &floating, values, sizeof values, converted, sizeof converted, deadline))
        return r;
    for (unsigned i = 0; i < 16; ++i)
        r.float_errors += converted[i] != (float)values[i] / 32768.0f;
    r.float_checked = 16;
    if (r.float_errors) {
        r.status = "float_mismatch";
        return r;
    }
    if (!pcm_convert(&r, false, &floating, &integer, converted, sizeof converted, restored, sizeof restored, deadline))
        return r;
    for (unsigned i = 0; i < 16; ++i) r.int_errors += restored[i] != values[i];
    r.int_checked = 16;
    r.status = r.int_errors ? "int_mismatch" : "ok";
    return r;
}
