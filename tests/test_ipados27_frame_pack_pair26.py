# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the actual v13 CPU packer and stripe decoder without Metal or FFmpeg."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SOURCE = TOOLS / "tb321fu-frame27/TbFrame27.c"
INCLUDE = TOOLS / "tb321fu-check27"

HEAD = r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#if FORCE_SCALAR
#undef __ARM_NEON
#endif
#include "TbColor720.h"
#define TB_FRAME_FULL_RES 1
#define TB_FRAME_STRIPES 1
#define TB_FRAME_SINGLE 1
enum { Width=1280, Height=720, W=Width, H=Height, TbTargetHeight=180, Band=4*Width*TbTargetHeight };
struct Draw { unsigned source, output, checked, mismatches, prefix[4]; };
typedef struct { uint8_t *data[3]; int linesize[3]; } AVFrame;
"""


def extract(src):
    # Keep the actual mode guards along with the code that they select.
    start = src.index("#define TB_FRAME_PACK_PAIR")
    define = src[start:src.index("#if TB_FRAME_COLOR_TEST", start)]
    start = src.index("static void convert_row(")
    color = src[start:src.index("\n}", start)+2]
    start = src.index("enum { Row =")
    codec = src[start:src.index("#else\nstruct Packed { uLongf", start)]
    return HEAD + define + color + "\n" + codec


CASES = r"""
static uint8_t clip(int x) {
    return x<=0 ? 0 : x>=255*256 ? 255 : (uint8_t)((x+128)/256);
}
static void picture(AVFrame *f, unsigned span, unsigned runs) {
    for (int y=0; y<Height; ++y) {
        unsigned band=y/span;
        for (int x=0; x<Width; ++x) {
            unsigned s=(unsigned)x*runs/Width;
            f->data[0][y*f->linesize[0]+x]=(uint8_t)(16+((band*43+s*97)%218));
        }
    }
    for (int y=0; y<Height/2; ++y) for (int x=0; x<Width/2; ++x) {
        // For capacity tests, neutral UV and four distinct horizontal bands.
        f->data[1][y*f->linesize[1]+x]=!runs || runs>=341 ? 128 : 91+((unsigned)x/107)%70;
        f->data[2][y*f->linesize[2]+x]=!runs || runs>=341 ? 128 : 102+((2*y/span)*11)%55;
    }
}
static void check(AVFrame *f, unsigned span, unsigned runs, size_t exact) {
    picture(f,span,runs);
    struct Packed p;
    struct Draw draw={0};
    if (exact>sizeof p.bytes) {
        assert(!pack_rows(f,&p,&draw) && p.size<=sizeof p.bytes && !draw.source);
        return;
    }
    assert(pack_rows(f,&p,&draw));
    if (exact) assert(p.size==exact);
    uint8_t *buf=malloc(Band);
    assert(buf);
    uLong crc=0;
    for (int stripe=0;stripe<4;++stripe) {
        int first=stripe*TbTargetHeight;
        assert(unpack_range(&p,buf,first,TbTargetHeight));
        for (int k=0;k<TbTargetHeight;++k) {
            int y=first+k;
            for (int x=0;x<Width;++x) {
                int c=298*(f->data[0][y*f->linesize[0]+x]-16);
                int d=f->data[1][(y/2)*f->linesize[1]+x/2]-128;
                int e=f->data[2][(y/2)*f->linesize[2]+x/2]-128;
                const uint8_t *q=buf+4*(k*Width+x);
                assert(q[0]==clip(c+459*e) && q[1]==clip(c-55*d-136*e) &&
                       q[2]==clip(c+541*d) && q[3]==255);
            }
        }
        crc=crc32(crc,buf,Band);
        assert(crc==draw.prefix[stripe]);
    }
    assert(crc==draw.source);
    --p.size;
    assert(!unpack_range(&p,buf,0,TbTargetHeight));
    free(buf);
}
int main(void) {
    AVFrame f={0};
    uint8_t *base[3];
    for (int p=0;p<3;++p) {
        int w=p?Width/2:Width,h=p?Height/2:Height;
        int pitch=f.linesize[p]=w+7*(p+1);
        base[p]=malloc(p+1+pitch*(h-1)+w);
        assert(base[p]);
        f.data[p]=base[p]+p+1;
    }
    rows=malloc(WorkRows*Row);
    assert(rows && WorkRows==3);
    const unsigned spans[]={7,11,89,90,91,179,180,181,359,360,361,539,540,541,719,720};
    for (unsigned i=0;i<sizeof spans/sizeof spans[0];++i) check(&f,spans[i],2,0);
    check(&f,720,0,8);
    check(&f,1,0,5760);
    check(&f,2,0,2880);
    check(&f,180,341,8192); // Four groups of 341 runs. Exactly fills the record.
    check(&f,180,342,8193);
    check(&f,1,1280,8193);
    free(rows);
    for (int p=0;p<3;++p) free(base[p]);
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang"), "requires clang and zlib")
class PackRows(unittest.TestCase):
    def test_v13_pairs_and_stripe_boundaries(self):
        source = extract(SOURCE.read_text()) + CASES
        env = {k:v for k,v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/"pack"
            for scalar in (0,1):
                with self.subTest(scalar=scalar):
                    subprocess.run(["clang","-std=c11","-O2","-Wall","-Wextra","-Werror",
                                    "-I",INCLUDE,"-DFORCE_SCALAR="+str(scalar),
                                    "-fno-vectorize","-fno-slp-vectorize","-fsanitize=address,undefined",
                                    "-fno-sanitize-recover=all","-x","c","-","-lz","-o",exe],
                                   input=source,text=True,env=env,check=True,timeout=45)
                    subprocess.run([exe],env=env,check=True,timeout=20)


if __name__ == "__main__":
    unittest.main()
