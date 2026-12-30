// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only synthetic data. No files, decoder, display or device access.
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#if TB720_SCALAR
#undef __ARM_NEON
#endif
#include "TbColor720.h"

static uint32_t seed = 0x789ab12fu;
static void random_bytes(uint8_t *dst, size_t count) {
    while (count--) {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        *dst++ = (uint8_t)seed;
    }
}

// Plain C baseline. Pairing adjacent pixels makes the U and V loads
// contiguous for the compiler without using intrinsics or changing precision.
static inline uint8_t old_channel(int value) {
    // Same clamp as the old channel function, in a vectorizable order.
    int q = value < 0 ? 0 : value;
    q = q > 255*256 ? 255*256 : q;
    return (uint8_t)((q+128)/256);
}
static inline void old_pixel(int y, int d, int e, uint8_t *p) {
    int c = 298 * (y - 16);
    p[0] = old_channel(c + 459*e);
    p[1] = old_channel(c - 55*d - 136*e);
    p[2] = old_channel(c + 541*d);
    p[3] = 255;
}
__attribute__((noinline))
static void old_row(const uint8_t *restrict y, const uint8_t *restrict u,
                    const uint8_t *restrict v, uint8_t *restrict p, unsigned w) {
    for (unsigned i = 0; i < w/2; ++i) {
        int d = u[i] - 128, e = v[i] - 128;
        old_pixel(y[2*i], d, e, p + 8*(size_t)i);
        old_pixel(y[2*i+1], d, e, p + 8*(size_t)i + 4);
    }
    if (w & 1) old_pixel(y[w-1], u[w/2] - 128, v[w/2] - 128, p + 4*(size_t)(w-1));
}

#if !TB720_BENCH
static uint8_t ref(int value) {
    const int rounded = (value + 128) / 256;
    return rounded < 0 ? 0 : rounded > 255 ? 255 : (uint8_t)rounded;
}
static void check(const uint8_t *y, const uint8_t *u, const uint8_t *v, uint8_t *out, unsigned w) {
    tb_color720_row(y, u, v, out, w);
    for (unsigned i = 0; i < w; ++i) {
        int luma = 298 * ((int)y[i] - 16), cb = u[i/2] - 128, cr = v[i/2] - 128;
        const uint8_t expected[] = {ref(luma + cr*459), ref(luma - cr*136 - cb*55),
                                    ref(luma + cb*541), 255};
        if (memcmp(out + 4*(size_t)i, expected, 4)) {
            fprintf(stderr, "failed width=%u index=%u Y=%u U=%u V=%u\n", w, i, y[i], u[i/2], v[i/2]);
            abort();
        }
    }
}

static void exhaustive(void) {
    uint8_t y[512], other[512], u[256], v[256], rgba[2048], old[2048], pair[2][2048];
    // Every triple occurs once at an even x and once at an odd x. Neighbours
    // have different Y, so a duplicate or swapped luma lane cannot pass.
    for (unsigned i = 0; i < 256; ++i) v[i] = (uint8_t)i;
    for (unsigned l = 0; l < 256; ++l) {
        for (unsigned i = 0; i < 512; i += 2) {
            y[i] = (uint8_t)l;
            y[i+1] = (uint8_t)(255-l);
            other[i] = (uint8_t)(l+41);
            other[i+1] = (uint8_t)(l+113);
        }
        for (unsigned c = 0; c < 256; ++c) {
            memset(u, (int)c, sizeof u);
            check(y, u, v, rgba, 512);
            old_row(y, u, v, old, 512);
            assert(!memcmp(old, rgba, sizeof old));
            // Cover every YUV triple independently in all four positions.
            tb_color720_row_pair(y, other, u, v, pair[0], pair[1], 512);
            assert(!memcmp(pair[0], rgba, sizeof rgba));
            old_row(other, u, v, old, 512);
            assert(!memcmp(pair[1], old, sizeof old));
        }
    }
}

// ASan sees the last byte of every row as the last byte of the allocation.
static void offsets(unsigned w) {
    const size_t count[] = {w, (w+1)/2, (w+1)/2, 4*(size_t)w};
    for (unsigned phase = 0; phase < 32; ++phase) {
        uint8_t *raw[4], *p[4];
        const unsigned offset[] = {phase, (3*phase+5)%32, (7*phase+6)%32, (13*phase+1)%32};
        for (unsigned k = 0; k < 4; ++k) {
            size_t n = offset[k] + count[k];
            raw[k] = malloc(n);
            assert(raw[k]);
            p[k] = raw[k] + offset[k];
            if (k < 3) random_bytes(raw[k], n);
            else memset(raw[k], 0xa5, n);
        }
        check(p[0], p[1], p[2], p[3], w);
        uint8_t *second = malloc(count[3]);
        assert(second);
        tb_color720_row_pair(p[0], p[0], p[1], p[2], p[3], second, w);
        assert(!memcmp(p[3], second, count[3]));
        old_row(p[0], p[1], p[2], second, w);
        assert(!memcmp(p[3], second, count[3]));
        free(second);
        for (unsigned j = 0; j < offset[3]; ++j) assert(raw[3][j] == 0xa5);
        for (unsigned k = 0; k < 4; ++k) free(raw[k]);
    }
}

static const unsigned widths[] = {127,128,129,255,256,257,319,320,321,639,640,641,
    719,720,721,1023,1024,1025,1279,1280,1281,1919,1920,1921,3839,3840,3841,
    4095,4096,4097,8191,8192,8193,65535,65536,65537};
static void guarded(void) {
    long n = sysconf(_SC_PAGESIZE);
    assert(n > 0);
    size_t page = (size_t)n, span = (4*65537 + page - 1) / page * page;
    size_t length = span + 2*page;
    uint8_t *base[4];
    for (unsigned i = 0; i < 4; ++i) {
        uint8_t *m = mmap(NULL, length, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANON, -1, 0);
        assert(m != MAP_FAILED);
        assert(!mprotect(m, page, PROT_NONE));
        assert(!mprotect(m+page+span, page, PROT_NONE));
        base[i] = m + page;
        if (i < 3) {
            random_bytes(base[i], span);
            assert(!mprotect(base[i], span, PROT_READ));
        }
    }
    for (unsigned t = 0; t < 97 + sizeof widths / sizeof *widths; ++t) {
        unsigned w = t < 97 ? t : widths[t-97];
        const size_t bytes[] = {w, (w+1)/2, (w+1)/2, 4*(size_t)w};
        for (unsigned side = 0; side < 16; ++side) {
            uint8_t *p[4];
            for (unsigned i = 0; i < 4; ++i)
                p[i] = base[i] + ((side >> i) & 1 ? span-bytes[i] : 0);
            uint8_t *sentinel = side & 8 ? p[3]-1 : p[3]+bytes[3];
            *sentinel = 0x5a;
            check(p[0], p[1], p[2], p[3], w);
            assert(*sentinel == 0x5a);
        }
    }
    for (unsigned k = 0; k < 4; ++k) assert(!munmap(base[k]-page, length));
}

int main(void) {
    tb_color720_row(NULL, NULL, NULL, NULL, 0);
    tb_color720_row_pair(NULL, NULL, NULL, NULL, NULL, NULL, 0);
    exhaustive();
    for (unsigned w = 1; w <= 96; ++w) offsets(w);
    for (unsigned i = 0; i < sizeof widths / sizeof *widths; ++i) offsets(widths[i]);
    guarded();
    puts("16777216 triples x both parities, offsets 0..31, private guard pages passed");
    return 0;
}
#else
enum { W = 1280, H = 720 };
typedef void (*Row)(const uint8_t *, const uint8_t *, const uint8_t *, uint8_t *, unsigned);
__attribute__((noinline))
static void optimized_row(const uint8_t *y, const uint8_t *u, const uint8_t *v, uint8_t *out, unsigned width) {
    tb_color720_row(y, u, v, out, width);
}
static uint64_t now_ns(void) {
    struct timespec ts;
    assert(!clock_gettime(CLOCK_MONOTONIC, &ts));
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
__attribute__((noinline))
static double measure(Row fn, unsigned rows, unsigned runs, const uint8_t *y, const uint8_t *u,
                      const uint8_t *v, uint8_t *out) {
    uint64_t start = now_ns();
    for (unsigned i = 0; i < runs; ++i) {
        for (unsigned row = 0; row < rows; ++row) {
            unsigned c = (row >> 1) * (W/2);
            fn(y + row*W, u + c, v + c, out + 4*row*W, W);
        }
        __asm__ volatile("" : : "r"(out) : "memory");
    }
    return (double)(now_ns() - start) / ((double)runs * rows);
}
static void benchmark(unsigned rows, unsigned runs, unsigned off) {
    size_t pixels = W * H;
    uint8_t *raw = malloc(2*pixels + 64), *a = malloc(4*pixels + 64), *b = malloc(4*pixels + 64);
    assert(raw && a && b);
    random_bytes(raw, 2*pixels + 64);
    const uint8_t *y = raw + off, *u = raw + pixels + 5*off, *v = raw + pixels + pixels/4 + 11*off;
    uint8_t *old = a + 3*off, *next = b + 3*off;
    measure(old_row, rows, 4, y, u, v, old);
    measure(optimized_row, rows, 4, y, u, v, next);
    assert(!memcmp(old, next, 4*rows*W));
    for (unsigned k = 0; k < 9; ++k) {
        double baseline, neon;
        if (k & 1) {
            neon = measure(optimized_row, rows, runs, y, u, v, next);
            baseline = measure(old_row, rows, runs, y, u, v, old);
        } else {
            baseline = measure(old_row, rows, runs, y, u, v, old);
            neon = measure(optimized_row, rows, runs, y, u, v, next);
        }
        assert(!memcmp(old, next, 4*rows*W));
        printf("%u,%u,%u,%.3f,%.3f\n", rows, off, k+1, baseline, neon);
    }
    free(raw); free(a); free(b);
}
int main(void) {
    puts("rows,unaligned,run,old_ns_per_row,new_ns_per_row");
    benchmark(1, 32768, 0);
    benchmark(1, 32768, 1);
    benchmark(H, 32, 0);
    benchmark(H, 32, 1);
    return 0;
}
#endif
