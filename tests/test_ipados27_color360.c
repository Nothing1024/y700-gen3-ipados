// SPDX-License-Identifier: BSD-2-Clause-Patent
// In-memory regression for the eight-pixel, reduced-resolution BT.709 path.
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
#if TB360_SCALAR
#undef __ARM_NEON
#endif
#include "TbColor27.h"

// Frozen original helper and row, with names prefixed to coexist in one process.
#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
static inline uint8x8_t old_tb_color27_pack(int32x4_t lo, int32x4_t hi) {
    // Signed round-to-nearest shift followed by unsigned saturation, matching the scalar clamp.
    return vqmovn_u16(vqrshrun_high_n_s32(vqrshrun_n_s32(lo, 8), hi, 8));
}
#endif

static inline uint8_t old_tb_color27_channel(int value) {
    return value <= 0 ? 0 : value >= 255 * 256 ? 255 : (uint8_t)((value + 128) / 256);
}

// Limited-range BT.709 YUV420P. Each output pixel consumes a 2x2 luma block and one U/V pair.
// The output row is independent of all input planes. No aligned loads or padding required.
static inline void old_tb_color27_row(const uint8_t *a, const uint8_t *b, const uint8_t *u, const uint8_t *v,
                                  uint8_t *p, unsigned width) {
    unsigned x = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    for (; width - x >= 8; x += 8, p += 32) {
        uint16x8_t sum = vpadalq_u8(vpaddlq_u8(vld1q_u8(a+2*x)), vld1q_u8(b+2*x));
        int16x8_t y = vsubq_s16(vreinterpretq_s16_u16(vrshrq_n_u16(sum, 2)), vdupq_n_s16(16));
        int16x8_t d = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(u+x), vdup_n_u8(128)));
        int16x8_t e = vreinterpretq_s16_u16(vsubl_u8(vld1_u8(v+x), vdup_n_u8(128)));
        int32x4_t lo = vmull_n_s16(vget_low_s16(y), 298), hi = vmull_high_n_s16(y, 298);
        int32x4_t gl = vmlsl_n_s16(lo, vget_low_s16(d), 55), gh = vmlsl_high_n_s16(hi, d, 55);
        uint8x8x4_t rgba;
        rgba.val[0] = old_tb_color27_pack(vmlal_n_s16(lo, vget_low_s16(e), 459), vmlal_high_n_s16(hi, e, 459));
        rgba.val[1] = old_tb_color27_pack(vmlsl_n_s16(gl, vget_low_s16(e), 136), vmlsl_high_n_s16(gh, e, 136));
        rgba.val[2] = old_tb_color27_pack(vmlal_n_s16(lo, vget_low_s16(d), 541), vmlal_high_n_s16(hi, d, 541));
        rgba.val[3] = vdup_n_u8(255);
        vst4_u8(p, rgba);
    }
#endif
    for (; x < width; ++x, p += 4) {
        int luma = (a[2*x] + a[2*x+1] + b[2*x] + b[2*x+1] + 2) / 4;
        int c = 298 * (luma - 16), d = u[x] - 128, e = v[x] - 128;
        p[0] = old_tb_color27_channel(c + 459*e);
        p[1] = old_tb_color27_channel(c - 55*d - 136*e);
        p[2] = old_tb_color27_channel(c + 541*d);
        p[3] = 255;
    }
}

static uint32_t state = 0xe86af8f9u;
static void fill(uint8_t *p, size_t n) {
    for (size_t i=0; i<n; ++i) {
        state ^= state << 13; state ^= state >> 17; state ^= state << 5;
        p[i] = (uint8_t)state;
    }
}

#if !TB360_BENCH
static uint8_t clamp(int n) {
    int q = (n+128) / 256;
    return q < 0 ? 0 : q > 255 ? 255 : (uint8_t)q;
}
enum { Maximum = 32769 };
static void check(const uint8_t *a, const uint8_t *b, const uint8_t *u, const uint8_t *v,
                  uint8_t *out, unsigned width) {
    static uint8_t original[4*Maximum];
    assert(width <= Maximum);
    tb_color27_row(a,b,u,v,out,width);
    old_tb_color27_row(a,b,u,v,original,width);
    for (unsigned i=0; i<width; ++i) {
        const unsigned j = 2*i;
        int sum = a[j]+b[j]+a[j+1]+b[j+1];
        int l = 298 * ((sum+2)/4-16), cb = u[i]-128, cr = v[i]-128;
        uint8_t expected[] = {clamp(l+459*cr), clamp(l-55*cb-136*cr), clamp(l+541*cb), 255};
        if (memcmp(out+4*i, expected, 4) || memcmp(out+4*i, original+4*i, 4)) {
            fprintf(stderr, "width=%u x=%u sum=%d u=%u v=%u\n", width, i, sum, u[i], v[i]);
            abort();
        }
    }
}

static void channels(void) {
    uint8_t a[512], b[512], u[256], v[256], out[1024];
    for (unsigned k=0; k<256; ++k) v[k]=(uint8_t)k;
    for (unsigned y=0; y<256; ++y) {
        memset(a, y, sizeof a);
        memset(b, y, sizeof b);
        for (unsigned cb=0; cb<256; ++cb) {
            memset(u, cb, sizeof u);
            check(a,b,u,v,out,256);
        }
    }
}

static void luma_blocks(void) {
    // Every 2x2 sum, rotated over the four input positions, in both the
    // first NEON lane and the odd-width tail. Neighbouring blocks differ.
    uint8_t a[34], b[34], u[17], v[17], out[68];
    fill(u,sizeof u); fill(v,sizeof v);
    u[0]=v[0]=u[16]=v[16]=128;
    for (unsigned sum=0; sum<=1020; ++sum) {
        for (unsigned rotation=0; rotation<4; ++rotation) {
            for (unsigned i=0; i<17; ++i) {
                unsigned left = (sum + (i%16)*41) % 1021;
                uint8_t block[4];
                for (unsigned j=0; j<4; ++j) {
                    unsigned part = left < 255 ? left : 255;
                    block[(j+rotation)%4]=(uint8_t)part;
                    left -= part;
                }
                a[2*i]=block[0]; a[2*i+1]=block[1];
                b[2*i]=block[2]; b[2*i+1]=block[3];
            }
            check(a,b,u,v,out,17);
        }
    }
    // Mixed blocks at studio-range and rounding boundaries, 16^4 combinations.
    static const uint8_t edge[] = {0,1,2,3,14,15,16,17,18,127,128,234,235,236,254,255};
    for (unsigned i=0; i<65536; i+=16) {
        for (unsigned k=0; k<16; ++k) {
            unsigned j = i+k;
            a[2*k]=edge[j&15]; a[2*k+1]=edge[(j>>4)&15];
            b[2*k]=edge[(j>>8)&15]; b[2*k+1]=edge[j>>12];
        }
        check(a,b,u,v,out,16);
    }
}

static void offsets(unsigned w) {
    const size_t count[] = {2*w,2*w,w,w,4*w};
    for (unsigned phase=0; phase<32; ++phase) {
        uint8_t *raw[5], *p[5];
        const unsigned prefix[] = {phase,(3*phase+1)%32,(5*phase+7)%32,(11*phase+2)%32,(13*phase+5)%32};
        for (unsigned i=0; i<5; ++i) {
            size_t n = count[i]+prefix[i];
            raw[i]=malloc(n);
            assert(raw[i]);
            p[i]=raw[i]+prefix[i];
            if (i<4) fill(raw[i],n);
            else memset(raw[i],0x5a,n);
        }
        check(p[0],p[1],p[2],p[3],p[4],w);
        for (unsigned i=0; i<prefix[4]; ++i) assert(raw[4][i]==0x5a);
        for (unsigned i=0; i<5; ++i) free(raw[i]);
    }
}

static void bounds(void) {
    // Private anonymous test allocations only. Each row touches a guard page
    // at its start or end. Test all 32 choices for the five rows together.
    long n = sysconf(_SC_PAGESIZE);
    assert(n>0);
    size_t page=(size_t)n, span=(4*Maximum+page-1)/page*page, size=span+2*page;
    uint8_t *base[5];
    for (unsigned i=0; i<5; ++i) {
        uint8_t *m = mmap(NULL,size,PROT_READ|PROT_WRITE,MAP_ANON|MAP_PRIVATE,-1,0);
        assert(m!=MAP_FAILED);
        assert(!mprotect(m,page,PROT_NONE));
        assert(!mprotect(m+page+span,page,PROT_NONE));
        base[i]=m+page;
        if (i<4) {
            fill(base[i],span);
            assert(!mprotect(base[i],span,PROT_READ));
        }
    }
    const unsigned extra[] = {127,128,129,255,256,257,319,320,321,359,360,361,639,640,641,
        719,720,721,1279,1280,1281,1919,1920,1921,4095,4096,4097,32767,32768,32769};
    for (unsigned t=0; t<97+sizeof extra/sizeof *extra; ++t) {
        unsigned w=t<97?t:extra[t-97];
        if (w) offsets(w);
        const size_t count[] = {2*w,2*w,w,w,4*w};
        for (unsigned mask=0; mask<32; ++mask) {
            uint8_t *p[5];
            for (unsigned k=0; k<5; ++k)
                p[k]=base[k]+(((mask>>k)&1) ? span-count[k] : 0);
            uint8_t *sentinel = mask&16 ? p[4]-1 : p[4]+count[4];
            *sentinel=0x7b;
            check(p[0],p[1],p[2],p[3],p[4],w);
            assert(*sentinel==0x7b);
        }
    }
    for (unsigned k=0; k<5; ++k) assert(!munmap(base[k]-page,size));
}
int main(void) {
    tb_color27_row(NULL,NULL,NULL,NULL,NULL,0);
    channels(); luma_blocks(); bounds();
    puts("16777216 YUV triples, 1021 sums, 65536 edge blocks and guarded rows passed");
    return 0;
}
#else
enum { W=640, H=360, Samples=12 };
typedef void (*Row)(const uint8_t *,const uint8_t *,const uint8_t *,const uint8_t *,uint8_t *,unsigned);
static uint64_t now_ns(void) {
    struct timespec ts;
    assert(!clock_gettime(CLOCK_MONOTONIC,&ts));
    return (uint64_t)ts.tv_sec*1000000000ull + (uint64_t)ts.tv_nsec;
}
__attribute__((noinline))
static double measure(Row function, unsigned rows, unsigned repeats, const uint8_t *y,
                      const uint8_t *u, const uint8_t *v, uint8_t *dst) {
    uint64_t start=now_ns();
    for (unsigned i=0; i<repeats; ++i) {
        for (unsigned r=0; r<rows; ++r) {
            const uint8_t *a=y+4*r*W;
            function(a,a+2*W,u+r*W,v+r*W,dst+4*r*W,W);
        }
        __asm__ volatile("" : : "r"(dst) : "memory");
    }
    return (double)(now_ns()-start)/((double)repeats*rows);
}
static void bench(unsigned rows, unsigned repeats, unsigned off) {
    const size_t pixels=W*H;
    uint8_t *src=malloc(6*pixels+64),*a=malloc(4*pixels+64),*b=malloc(4*pixels+64);
    assert(src && a && b);
    fill(src,6*pixels+64);
    uint8_t *y=src+off,*u=src+4*pixels+3*off,*v=src+5*pixels+5*off;
    uint8_t *old=a+7*off,*next=b+7*off;
    measure(old_tb_color27_row,rows,16,y,u,v,old);
    measure(tb_color27_row,rows,16,y,u,v,next);
    assert(!memcmp(old,next,4*rows*W));
    for (unsigned k=0; k<Samples; ++k) {
        double before,after;
        if (k&1) {
            after=measure(tb_color27_row,rows,repeats,y,u,v,next);
            before=measure(old_tb_color27_row,rows,repeats,y,u,v,old);
        } else {
            before=measure(old_tb_color27_row,rows,repeats,y,u,v,old);
            after=measure(tb_color27_row,rows,repeats,y,u,v,next);
        }
        assert(!memcmp(old,next,4*rows*W));
        printf("%u,%u,%u,%.3f,%.3f\n",rows,off,k+1,before,after);
    }
    free(src); free(a); free(b);
}
int main(void) {
    puts("rows,unaligned,run,original_neon_ns,candidate_neon_ns");
    bench(1,65536,0);
    bench(1,65536,1);
    bench(H,128,0);
    bench(H,128,1);
    return 0;
}
#endif
