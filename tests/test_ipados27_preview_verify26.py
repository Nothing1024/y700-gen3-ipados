# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the actual preview checksum routine with synthetic planes. No UIKit or playback."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

MODEL = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#if FORCE_SCALAR
#undef __ARM_NEON
#endif
#include "TbColor27.h"
typedef bool BOOL;
enum { NO=0, PreviewFrames=30, AV_PIX_FMT_YUV420P=0, AV_FRAME_FLAG_CORRUPT=1 };
typedef struct {
    int64_t pts;
    int width, height, format, decode_error_flags, flags, linesize[3];
    uint8_t *data[3];
} AVFrame;
// VERIFY
static void picture(int pad, unsigned misalign) {
    AVFrame f={.width=W,.height=H};
    uint8_t *input[3], *raw=malloc(Active);
    assert(raw);
    for (int i=0;i<Active;++i) raw[i]=(uint8_t)(i*37u ^ (i>>7) ^ (i>>15));
    for (int p=0;p<3;++p) {
        int w=p?Width:W, h=p?Height:H, stride=f.linesize[p]=w+pad*(p+1);
        // No readable bytes past the last active row, on either vector or scalar builds.
        size_t bytes=misalign+(h-1)*stride+w;
        input[p]=malloc(bytes);
        assert(input[p]);
        memset(input[p],0x53,bytes);
        f.data[p]=input[p]+misalign;
        for (int y=0;y<h;++y) for(int x=0;x<w;++x)
            f.data[p][y*stride+x]=raw[p ? W*H + y*W + 2*x + p-1 : y*W+x];
    }
    struct Clip c={0};
    uLong total=0;
    for (unsigned n=0;n<PreviewFrames;++n) {
        c.crc[n]=(unsigned)crc32(0,raw,Active);
        c.all=(unsigned)crc32(c.all,raw,Active);
    }
    for(unsigned n=0;n<PreviewFrames;++n) {
        f.pts=n;
        assert(verifyFrame(&f,&c,n,&total));
    }
    assert(total==c.all);
    f.pts=0;
    for (int p=0;p<3;++p) {
        int last=(p?Width:W)-1 + ((p?Height:H)-1)*f.linesize[p];
        f.data[p][last]^=1;
        total=0;
        assert(!verifyFrame(&f,&c,0,&total) && !total);
        f.data[p][last]^=1;
        int saved=f.linesize[p];
        f.linesize[p]=(p?Width:W)-1;
        assert(!verifyFrame(&f,&c,0,&total));
        f.linesize[p]=16385;
        assert(!verifyFrame(&f,&c,0,&total));
        f.linesize[p]=saved;
    }
    f.flags=AV_FRAME_FLAG_CORRUPT;
    assert(!verifyFrame(&f,&c,0,&total));
    f.flags=0;
    f.pts=PreviewFrames-1;
    assert(!verifyFrame(&f,&c,0,&total));
    assert(!verifyFrame(&f,&c,PreviewFrames-1,&total)); // wrong prior sequence
    for (int p=0;p<3;++p) free(input[p]);
    free(raw);
}
int main(void) {
    picture(0,0); picture(0,1); picture(7,3); picture(16,0);
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang"), "requires clang and zlib")
class PreviewVerify(unittest.TestCase):
    def test_active_bytes_and_bad_crc(self):
        src = (APP / "Preview.m").read_text()
        verify = src[src.index("enum { W ="):src.index('#include "Fixtures.h"')]
        verify += src[src.index("static BOOL verifyFrame("):src.index("\n}", src.index("static BOOL verifyFrame("))+2]
        env = {k:v for k,v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"verify"
            for scalar in (0,1):
                with self.subTest(scalar=scalar):
                    subprocess.run(["clang","-std=c11","-Os","-Wall","-Wextra","-Werror",
                                    "-I",APP,"-DFORCE_SCALAR="+str(scalar),"-fno-vectorize",
                                    "-fno-slp-vectorize","-fsanitize=address,undefined",
                                    "-fno-sanitize-recover=all","-x","c","-","-lz","-o",output],
                                   input=MODEL.replace("// VERIFY",verify),env=env,text=True,check=True,timeout=60)
                    subprocess.run([output],env=env,check=True,timeout=15)


if __name__ == "__main__":
    unittest.main()
