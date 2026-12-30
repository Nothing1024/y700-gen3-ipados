// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuHalfBlit.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

using tb321fu::halfBlit;
alignas(8) static uint8_t table[65536];
static uint32_t nextRandom() {
    static uint32_t value = 0x24a446u;
    value ^= value << 13;
    value ^= value >> 17;
    value ^= value << 5;
    return value;
}

// Reference for both supported transfer functions, with the original
// per-channel sign tests and one volatile 32-bit store per pixel.
__attribute__((noinline))
static void reference(volatile void *dst, uint64_t dstStride, const void *src,
                      uint64_t srcStride, unsigned width, unsigned height) {
    for (unsigned y = 0; y < height; ++y) {
        auto *in = reinterpret_cast<const uint64_t *>(static_cast<const uint8_t *>(src) + y * srcStride);
        auto *out = reinterpret_cast<volatile tb321fu::half_blit::Pixel *>(
            static_cast<volatile uint8_t *>(dst) + y * dstStride);
        for (unsigned x = 0; x < width; ++x) {
            uint64_t p = in[x];
            uint32_t r = p & 0xffffu, g = (p >> 16) & 0xffffu, b = (p >> 32) & 0xffffu;
            uint32_t rv = (r & 0x8000) ? 0 : table[r];
            uint32_t gv = (g & 0x8000) ? 0 : table[g];
            uint32_t bv = (b & 0x8000) ? 0 : table[b];
            out[x] = 0xff000000u | (rv << 16) | (gv << 8) | bv;
        }
    }
}

static void compare(unsigned w, unsigned h, unsigned srcPad, unsigned dstPad, bool solid) {
    unsigned s = w * 8 + srcPad, d = ((w * 4 + 7) & ~7u) + dstPad;
    size_t sl = (h - 1) * s + w * 8, dl = (h - 1) * d + w * 4;
    auto *src = static_cast<uint64_t *>(malloc(sl));
    void *ref = malloc(dl), *out = malloc(dl);
    assert(src && ref && out);
    memset(ref, 0xa5, dl);
    memset(out, 0xa5, dl);
    for (unsigned y = 0; y < h; ++y) {
        for (unsigned x = 0; x < w; ++x) {
            uint64_t p = uint16_t(y * w + x);
            // Every 16-bit encoding appears in every channel, including NaNs,
            // negative zero, both infinities, subnormals and signed inputs.
            uint64_t pixel = p | ((p ^ 0x7fffu) << 16) | ((65535u - p) << 32) |
                             (uint64_t(nextRandom()) << 48);
            if (solid) pixel = 0x3c00ffff00003c00ULL;
            else if (srcPad) pixel = (uint64_t(nextRandom()) << 32) | nextRandom();
            src[y * (s / 8) + x] = pixel;
        }
    }
    reference(ref, d, src, s, w, h);
    assert(halfBlit(out, dl, d, src, sl, s, w, h, table));
    assert(!memcmp(out, ref, dl));
    free(out); free(ref); free(src);
}

static void checkRejections() {
    alignas(8) uint8_t dst[80] = {}, src[128] = {}, before[80] = {};
    // Last visible byte must fit before any writes are attempted.
    assert(!halfBlit(dst, 63, 32, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src, 127, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 24, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src, 128, 56, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src, 128, 64, 8, 0, table));
    assert(!halfBlit(dst, 64, 32, src, 128, 64, 0, 2, table));
    assert(!halfBlit(dst, 64, 32, src, 128, 64, 8, 2, nullptr));
    assert(!halfBlit(nullptr, 64, 32, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, nullptr, 128, 64, 8, 2, table));
    assert(!halfBlit(dst + 4, 64, 32, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src + 2, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 80, 36, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src, 128, 60, 7, 2, table));
    assert(!halfBlit(dst, 64, 32, dst + 8, 64, 32, 4, 2, table));
    assert(!halfBlit(table + 65496, 64, 32, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, UINT64_MAX, UINT64_MAX - 7, src, 128, 64, 8, 2, table));
    assert(!halfBlit(dst, 64, 32, src, UINT64_MAX, 1ull << 63, 1, 3, table));
    assert(!halfBlit(dst, UINT64_MAX, 1ull << 36, src, 128, 64, UINT32_MAX, UINT32_MAX, table));
    assert(!halfBlit(reinterpret_cast<void *>(~uintptr_t(7)), 64, 32, src, 128, 64, 8, 2, table));
    assert(!memcmp(dst, before, sizeof dst));
}

static uint64_t nowNs() {
    timespec t{};
    assert(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
    return uint64_t(t.tv_sec) * 1000000000u + t.tv_nsec;
}

static void benchmark(unsigned run) {
    constexpr uint32_t w = 1600, h = 2560, n = w * h;
    auto *src = static_cast<uint64_t *>(malloc(n * 8));
    void *ref = malloc(n * 4), *out = malloc(n * 4);
    assert(src && ref && out);
    uint64_t px = 0;
    for (unsigned i = 0; i < n; ++i) {
        if (i % run == 0) {
            uint64_t r = nextRandom() % 0x3c01, g = nextRandom() % 0x3c01, b = nextRandom() % 0x3c01;
            px = r | (g << 16) | (b << 32) | (0x3c00ull << 48);
        }
        src[i] = px;
    }
    unsigned long long us[2][11] = {};
    for (int i = -1; i < 11; ++i) {
        for (unsigned j = 0; j < 2; ++j) {
            unsigned k = unsigned(i + 1 + j) & 1;
            uint64_t t = nowNs();
            if (k == 0) reference(ref, w * 4, src, w * 8, w, h);
            else assert(halfBlit(out, n * 4, w * 4, src, n * 8, w * 8, w, h, table));
            uint64_t dt = nowNs() - t;
            if (i >= 0) us[k][i] = dt / 1000;
        }
    }
    assert(!memcmp(out, ref, n * 4));
    for (auto &row : us) {
        for (unsigned i = 1; i < 11; ++i)
            for (unsigned j = i; j && row[j] < row[j - 1]; --j) {
                auto value = row[j]; row[j] = row[j - 1]; row[j - 1] = value;
            }
    }
    printf("1600x2560 run=%u median_us reference=%llu fast=%llu\n", run, us[0][5], us[1][5]);
    free(out); free(ref); free(src);
}

int main(int argc, char **) {
    for (unsigned i = 0; i < 32768; ++i) table[i] = uint8_t(nextRandom());
    compare(256, 256, 0, 0, false);
    for (unsigned w = 1; w < 82; ++w) {
        compare(w, 5, 16, 8, false);
        compare(w, 3, 0, 16, true);
    }
    compare(1600, 2560, 0, 0, false);
    checkRejections();
    if (argc > 1) {
        benchmark(1);
        benchmark(13);
        benchmark(1600);
    }
}
