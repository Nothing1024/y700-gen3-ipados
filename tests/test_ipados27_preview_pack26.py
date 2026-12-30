# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise all four Check27 Metal strips with unaligned, padded and tightly packed input."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
PROGRAM = r"""
#import "PreviewMetal.h"
#import <QuartzCore/QuartzCore.h>
#include <assert.h>
#include <unistd.h>
static BOOL cool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static int sat(int v) { return v <= 0 ? 0 : v >= 255*256 ? 255 : v/256; }
static void check(PreviewMetal *gpu, unsigned pad, unsigned delta) {
    enum { W=1280, H=720 };
    uint8_t *planes[3];
    int strides[3];
    for (unsigned p=0; p<3; ++p) {
        int w=p ? W/2 : W, h=p ? H/2 : H;
        strides[p]=w+(p+1)*pad;
        // Last row ends precisely at the last active byte, even with a padded stride.
        size_t size=delta+(h-1)*strides[p]+w;
        uint8_t *mem=malloc(size);
        assert(mem);
        memset(mem,0xa5,size);
        planes[p]=mem+delta;
        for (int y=0; y<h; ++y) for (int x=0; x<w; ++x) {
            unsigned v=37*pad+67*delta+179*p+13*y+x*(p?41:197);
            planes[p][y*strides[p]+x]=(uint8_t)(v^(v>>8));
        }
    }
    NSMutableData *output=[[NSMutableData alloc] initWithLength:PreviewBytes];
    assert([gpu convert:output planes:planes strides:strides allowed:^BOOL{return cool();}] == PreviewOK);
    const uint8_t *rgba=output.bytes;
    for (int y=0; y<H; ++y) for (int x=0; x<W; ++x) {
        int c=298*(planes[0][y*strides[0]+x]-16)+128;
        int u=planes[1][(y/2)*strides[1]+x/2]-128;
        int v=planes[2][(y/2)*strides[2]+x/2]-128;
        const uint8_t *p=rgba+4*(y*W+x);
        assert(p[0]==sat(c+459*v) && p[1]==sat(c-55*u-136*v) && p[2]==sat(c+541*u) && p[3]==255);
    }
    for (unsigned i=0; i<3; ++i) free(planes[i]-delta);
}

int main(void) {
    alarm(8);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool {
            PreviewMetal *gpu=[PreviewMetal new];
            assert([gpu prepareUntil:CACurrentMediaTime()+4 allowed:^BOOL{return cool();}] == PreviewOK);
            check(gpu,0,0);
            check(gpu,0,1);
            check(gpu,1,3);
            check(gpu,31,15);
            uint8_t sentinel=0;
            uint8_t *planes[]={&sentinel,&sentinel,&sentinel};
            int invalid[]={1280,640,639};
            NSMutableData *output=[[NSMutableData alloc] initWithLength:PreviewBytes];
            assert([gpu convert:output planes:planes strides:invalid allowed:^BOOL{return cool();}] == PreviewFrameError);
        }
        exit(0);
    });
    dispatch_main();
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires Mac Metal and Xcode")
class PreviewPack(unittest.TestCase):
    def test_nv12_strips(self):
        build = runpy.run_path(str(APP / "preview_build.py"))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            t = Path(folder)
            build["preview_shader"](t, "macosx")
            (t / "Check.m").write_text(PROGRAM)
            source = (APP / "PreviewMetal.m").read_text()
            for scalar in (False, True):
                with self.subTest(scalar=scalar):
                    metal = t / "PreviewMetal.m"
                    gate = "#if defined(__aarch64__) && defined(__ARM_NEON)"
                    self.assertIn(gate, source)
                    metal.write_text(source.replace(gate, "#if 0") if scalar else source)
                    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                                    "-fmodules-cache-path=" + str(t / "Modules"), "-Wall", "-Wextra", "-Werror",
                                    "-Os", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-DCHECK27_PREVIEW=1", "-DCHECK27_PREVIEW_FULL_RES=1", "-DCHECK27_PREVIEW_METAL=1",
                                    "-I", t, "-I", APP, t / "Check.m", metal, "-o", t / "Check"],
                                   check=True, env=env, timeout=60)
                    subprocess.run([t / "Check"], check=True, env=env, timeout=10)


if __name__ == "__main__":
    unittest.main()
