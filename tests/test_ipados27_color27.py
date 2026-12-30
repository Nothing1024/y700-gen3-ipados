# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Byte-exact Check27 and frame27 BT.709 rows against independent scalar arithmetic."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HEADER = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

MODEL = r"""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if SCALAR
#undef __ARM_NEON
#endif
#include "TbColor27.h"

static uint8_t clip(int v) {
    int q = (v + 128) / 256;
    return q < 0 ? 0 : q > 255 ? 255 : (uint8_t)q;
}
static void check(const uint8_t *a, const uint8_t *b, const uint8_t *u, const uint8_t *v,
                  uint8_t *out, unsigned width) {
    tb_color27_row(a,b,u,v,out,width);
    for (unsigned i=0; i<width; ++i) {
        int y = (2 + a[2*i] + b[2*i] + a[2*i+1] + b[2*i+1])/4;
        int l = 298*(y-16), cb = u[i]-128, cr = v[i]-128;
        assert(out[4*i]   == clip(l + 459*cr));
        assert(out[4*i+1] == clip(l - 136*cr - 55*cb));
        assert(out[4*i+2] == clip(l + 541*cb));
        assert(out[4*i+3] == 255);
    }
}
static uint32_t seed = 0x129AC05B;
static uint8_t next(void) {
    seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
    return (uint8_t)seed;
}
static void picture(unsigned w, unsigned h, unsigned pad, unsigned offset) {
    uint8_t *base[4];
    unsigned n[] = {2*w,w,w,4*w}, rows[] = {2*h,h,h,h};
    for (unsigned k=0;k<4;++k) {
        // Deliberately no padding beyond the last active byte of any plane.
        size_t count = offset + (n[k]+pad)*(rows[k]-1) + n[k];
        base[k] = malloc(count);
        assert(base[k]);
        for (size_t i=0;i<count;++i) base[k][i] = k==3 ? 0x5A : next();
    }
    unsigned stride = 2*w+pad;
    for (unsigned r=0;r<h;++r) {
        uint8_t *y = base[0]+offset+2*r*stride;
        uint8_t *out = base[3]+offset+r*(n[3]+pad);
        check(y,y+stride,base[1]+offset+r*(w+pad),base[2]+offset+r*(w+pad),out,w);
        if (r+1<h) for (unsigned i=0;i<pad;++i) assert(out[n[3]+i]==0x5A);
    }
    for (unsigned i=0;i<offset;++i) assert(base[3][i]==0x5A);
    for (unsigned k=0;k<4;++k) free(base[k]);
}
int main(void) {
    uint8_t y[512],u[256],v[256],out[1024];
    memset(out,0xAA,sizeof out);
    check(y,y,u,v,out,0);
    assert(out[0]==0xAA);
    for (unsigned w=1;w<=35;++w) {
        picture(w,5,0,w%16);
        picture(w,11,13,1);
    }
    picture(360,640,0,1);
    picture(359,641,7,3);
    picture(640,360,0,0);
    picture(641,359,31,7);
    // All 16,777,216 combinations after the rounded 2x2 luma reduction.
    for (unsigned i=0;i<256;++i) v[i]=(uint8_t)i;
    for (unsigned l=0;l<256;++l) {
        memset(y,l,sizeof y);
        for (unsigned c=0;c<256;++c) {
            memset(u,c,sizeof u);
            check(y,y,u,v,out,256);
        }
    }
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class ColorRows(unittest.TestCase):
    def test_neon_and_scalar(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "colors"
            for scalar in (0, 1):
                with self.subTest(scalar=scalar):
                    subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                                    "-fno-vectorize", "-fno-slp-vectorize",
                                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-DSCALAR=" + str(scalar), "-I", HEADER, "-x", "c", "-", "-o", exe],
                                   input=MODEL, text=True, check=True, env=env, timeout=90)
                    subprocess.run([exe], check=True, env=env, timeout=30)


if __name__ == "__main__":
    unittest.main()
