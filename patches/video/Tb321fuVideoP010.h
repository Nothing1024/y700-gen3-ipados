// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private, packed copies only. Preserve the video range and BT.709 matrix.
// Do not use for compressed surfaces, full-range data, HDR or untagged frames.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum tb_video_chroma_filter {
    TB_VIDEO_CHROMA_SAME,
    TB_VIDEO_CHROMA_QUARTER_ROW
};

static inline bool tb_video_x420_sdr709(uint32_t format, bool tagged_sdr709,
                                      enum tb_video_chroma_filter filter,
                                      size_t width, size_t height, const uint8_t *packed,
                                      size_t packed_size, uint8_t *nv12, size_t capacity) {
    if (format != 0x78343230u || !tagged_sdr709 || !packed || !nv12 ||
        (filter != TB_VIDEO_CHROMA_SAME && filter != TB_VIDEO_CHROMA_QUARTER_ROW) ||
        !width || !height || ((width|height)&1u) || width > 16384 || height > 16384)
        return false;
    const size_t samples = width*height*3/2;
    const uintptr_t in = (uintptr_t)packed, out = (uintptr_t)nv12;
    if (packed_size != 2*samples || capacity < samples ||
        packed_size > UINTPTR_MAX-in || capacity > UINTPTR_MAX-out ||
        !(in+packed_size <= out || out+capacity <= in))
        return false;
    // Each little-endian 16-bit word has ten significant bits in bits 15..6.
    // Round to the nearest code value and saturate at 255.
    const size_t direct = filter==TB_VIDEO_CHROMA_SAME ? samples : width*height;
    for (size_t i = 0; i < direct; ++i) {
        const unsigned rounded = packed[2*i+1] + (packed[2*i] >> 7);
        nv12[i] = rounded < 256 ? (uint8_t)rounded : 255;
    }
    // Opt-in experiment to match two specific AVAssetReader comparisons.
    // The format alone does not establish the correct chroma sampling position.
    for (size_t i = direct; i < samples; ++i) {
        const size_t j = i+width < samples ? i+width : i;
        const unsigned a = 4u*packed[2*i+1]+(packed[2*i]>>6);
        const unsigned b = 4u*packed[2*j+1]+(packed[2*j]>>6);
        const unsigned rounded = (3u*a+b+8u)>>4;
        nv12[i] = rounded < 256 ? (uint8_t)rounded : 255;
    }
    return true;
}
