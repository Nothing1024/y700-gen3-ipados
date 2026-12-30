// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <stdint.h>

namespace tb321fu {
namespace half_blit {
// The scanout and IOSurface mappings contain bytes. Keep their accesses valid
// for callers with a different underlying element type (e.g. RGBA16F).
typedef uint64_t Word __attribute__((__may_alias__));
typedef uint32_t Pixel __attribute__((__may_alias__));

// Bound the accessible part of the last row, not the optional padding after it.
static inline bool span(uintptr_t base, uint64_t length, uint64_t stride,
                        uint64_t row, uint32_t height, uintptr_t &end) {
    if (!base || ((base | stride) & 7u) || !row || !height || stride < row)
        return false;
    const uint64_t room = ~uintptr_t(0) - base;
    if (length > room) length = room;
    if (row > length || uint64_t(height - 1) > (length - row) / stride)
        return false;
    end = base + stride * (height - 1) + row;
    return true;
}

static inline uint32_t bgra(uint64_t p, const uint8_t *lut) {
    const uint32_t r = lut[uint16_t(p)];
    const uint32_t g = lut[uint16_t(p >> 16)];
    const uint32_t b = lut[uint16_t(p >> 32)];
    return 0xff000000u | (r << 16) | (g << 8) | b;
}

static inline uint64_t pair(uint64_t a, uint64_t b, const uint8_t *lut) {
    return bgra(a, lut) | (uint64_t(bgra(b, lut)) << 32);
}
} // namespace half_blit

// Full-frame, 1:1 RGhA -> opaque BGRA. The upper 32768 entries in the 65536
// byte LUT must be zero (all negative input bit patterns). The producer fence,
// cache maintenance and presentation ordering belong to the display driver.
static inline bool halfBlit(volatile void *dst, uint64_t dstLength, uint64_t dstStride,
                            const void *src, uint64_t srcLength, uint64_t srcStride,
                            uint32_t width, uint32_t height, const uint8_t *table) {
    using namespace half_blit;
    const uintptr_t db = reinterpret_cast<uintptr_t>(dst);
    const uintptr_t sb = reinterpret_cast<uintptr_t>(src);
    const uintptr_t tb = reinterpret_cast<uintptr_t>(table);
    uintptr_t de, se;
    if (!tb || tb > ~uintptr_t(0) - 65536u ||
        !span(db, dstLength, dstStride, uint64_t(width) * 4, height, de) ||
        !span(sb, srcLength, srcStride, uint64_t(width) * 8, height, se) ||
        (db < se && sb < de) || (db < tb + 65536u && tb < de))
        return false;
    for (uint32_t y = 0; y < height; ++y) {
        const Word *in = reinterpret_cast<const Word *>(sb + y * srcStride);
        volatile Word *out = reinterpret_cast<volatile Word *>(db + y * dstStride);
        uint64_t x = 0;
        for (; x + 4 <= width; x += 4) {
            const uint64_t a = in[x], b = in[x+1], c = in[x+2], d = in[x+3];
            if (((a ^ b) | (c ^ d) | (a ^ c)) == 0) {
                const uint64_t fill = uint64_t(bgra(a, table)) * 0x100000001ULL;
                out[x/2] = fill;
                out[x/2+1] = fill;
            } else {
                out[x/2] = pair(a, b, table);
                out[x/2+1] = pair(c, d, table);
            }
        }
        if (x + 2 <= width) {
            out[x/2] = pair(in[x], in[x+1], table);
            x += 2;
        }
        if (x < width)
            *reinterpret_cast<volatile Pixel *>(out + x/2) = bgra(in[x], table);
    }
    return true;
}
} // namespace tb321fu
