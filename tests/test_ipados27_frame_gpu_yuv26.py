# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline NV12 stripe and legacy RGBA tests. Host rendering only, iOS objects only."""
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
SHADER = runpy.run_path(str(TOOL / "metal_build.py"))["shader_header"]
ENV = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "FFREPORT")}
FLAGS = ["-DTB_FRAME_" + flag + "=1" for flag in
         ("PROFILE", "PAIR", "POLL", "NOTIFY", "FULL_RES", "STRIPES", "SINGLE", "PROGRESS")]
CONTROL = r"""
#include "TbFrameMetal27.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

enum { W = 1280, H = 180, Y = W*H, Packed = 3*Y/2, Plane = Y*4 };
static uint8_t slab[1 + Packed + Plane + 1], expected[Plane];
static uint8_t *const yuv = slab + 1, *const spare = slab + 1 + Packed;
static unsigned calls, cutoff, marks;
static uint32_t seed = 0x26fe33;
static uint64_t end;
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000; }
bool tb_frame_allowed(void) { return ++calls != cutoff && now() < end; }
bool tb_frame_progress(const char *s) {
    static const char *names[] = {"device","library","pipeline","target","upload","draw","commit","status","readback"};
    return marks < 9 && !strcmp(names[marks++],s);
}
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line=%d stage=%s\n",__LINE__,tb_frame_metal_stage());return 1; } } while (0)

static unsigned random_byte(void) {
    seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
    return seed & 255;
}
static void pattern(unsigned n) {
    if (n >= 75) {
        for (unsigned i=0;i<Packed;++i) yuv[i]=random_byte();
        return;
    }
    for (unsigned y=0;y<H/2;++y) for (unsigned x=0;x<W/2;++x) {
        // Exhaust every (Y,U,V) byte triple in 73 stripes, four Y values per chroma pair.
        unsigned b=n*(Y/4)+y*(W/2)+x, pos=2*y*W+2*x, uv=Y+y*W+2*x;
        yuv[uv]=n<73 ? b>>6 : (n==73 ? 128 : x+5*y);
        yuv[uv+1]=n<73 ? b>>14 : (n==73 ? 128 : 255-x+9*y);
        for (unsigned k=0;k<4;++k)
            yuv[pos+(k>>1)*W+(k&1)]=n<73 ? b*4+k : 2*x+19*y+3*k;
    }
}
static uint8_t channel(int x) { return x <= 0 ? 0 : x >= 255*256 ? 255 : (x+128)/256; }
static void reference(void) {
    for (int y=0;y<H;++y) for (int x=0;x<W;++x) {
        int i=y*W+x, j=Y+(y/2)*W+(x & ~1);
        int l=298*(yuv[i]-16), u=yuv[j]-128, v=yuv[j+1]-128;
        expected[4*i]=channel(l+459*v);
        expected[4*i+1]=channel(l-55*u-136*v);
        expected[4*i+2]=channel(l+541*u);
        expected[4*i+3]=255;
    }
}

int main(int argc,char **argv) {
    alarm(10);
    end=now()+6000000;
    bool fixtures=argc==2 && !strcmp(argv[1],"--fixtures");
    CHECK(argc==1 || fixtures);
    cutoff=1;
    CHECK(!tb_frame_metal_start() && !strcmp(tb_frame_metal_stage(),"gate"));
    cutoff=0;
    if (!tb_frame_metal_start() && !strcmp(tb_frame_metal_stage(),"device")) return 77;
    CHECK(!strcmp(tb_frame_metal_stage(),"ok"));
    const unsigned count=fixtures ? 240 : 80;
    memset(slab,0x6d,sizeof slab);
    uLong crc=0;
    uint64_t elapsed=0;
    unsigned notifications=0, immediate=0;
    for (unsigned n=0;n<count;++n) {
        if (fixtures) CHECK(fread(yuv,1,Packed,stdin)==Packed);
        else pattern(n);
        reference();
        struct TbFramePass info={.use_notify=true,.deadline_us=end,.spare=spare};
        const uint64_t begin=now();
#if TB_FRAME_YUV_GPU
        CHECK(tb_frame_metal_profile(yuv,W,&info));
#else
        CHECK(tb_frame_metal_profile(expected,W*4,&info));
#endif
        elapsed+=now()-begin;
        CHECK(info.pixels && !info.attempted && !info.valid && !info.sleep.calls);
        CHECK(info.notice.calls || info.notice.immediate);
        notifications+=info.notice.calls;
        immediate+=info.notice.immediate;
        if (memcmp(expected,info.pixels,Plane)) {
            for (int i=0;i<Plane;++i) if (expected[i]!=info.pixels[i]) {
                fprintf(stderr,"stripe %u x %d y %d channel %d got %u expected %u\n",
                        n,(i/4)%W,i/(4*W),i%4,info.pixels[i],expected[i]);
                return 1;
            }
        }
        crc=crc32(crc,info.pixels,Plane);
        if ((n&3)==3) { printf("%08lx\n",crc); crc=0; }
    }
    CHECK(marks==9 && !strcmp(tb_frame_metal_stage(),"ok"));
    CHECK(slab[0]==0x6d && slab[sizeof slab-1]==0x6d);
    for (unsigned i=0;i<Plane;++i) CHECK(spare[i]==0x6d);
    CHECK(now()<end);
    fprintf(stderr,"stripes %u bytes %u command_us %llu waits %u immediate %u\n",
            count,count*Plane,(unsigned long long)elapsed,notifications,immediate);
    tb_frame_metal_stop();
#if TB_FRAME_YUV_GPU
    if (!fixtures) for (int i=0;i<13;++i) {
        CHECK(tb_frame_metal_start());
        struct TbFramePass p={.use_notify=true,.deadline_us=end,.spare=spare};
        const uint8_t *src=yuv;
        size_t stride=W;
        const char *stage="upload";
        switch(i) {
        case 0: stride=W-1; break;
        case 1: stride=W+1; break;
        case 2: stride=SIZE_MAX; break;
        case 3: src=NULL; break;
        case 4: p.spare=NULL; break;
        case 5: p.spare=spare-1; break;
        case 6: src=(const uint8_t *)(UINTPTR_MAX-Packed+1); break;
        case 7: p.spare=(uint8_t *)(UINTPTR_MAX-Plane+1); break;
        case 8: p.deadline_us=0; stage="timeout"; break;
        case 9: case 10: cutoff=calls+i-7; stage="gate"; break;
        case 11: case 12:
            CHECK(tb_frame_metal_profile(yuv,W,&p));
            if (i==11) src=p.pixels+Plane-1;
            else p.spare=(uint8_t *)p.pixels;
            break;
        }
        CHECK(!tb_frame_metal_profile(src,stride,&p) && !p.pixels);
        CHECK(!strcmp(tb_frame_metal_stage(),stage));
        CHECK(!tb_frame_metal_profile(yuv,W,&p));
        tb_frame_metal_stop();
        cutoff=0;
    }
#endif
    return 0;
}
"""


def build(folder, yuv, *, arch=None, mismatch=False):
    sdk = "iphoneos" if arch else "macosx"
    sub = folder / f"{arch or 'mac'}-{int(yuv)}-{int(mismatch)}"
    sub.mkdir()
    SHADER(sub, sdk, ENV, yuv_gpu=yuv != mismatch)
    binary = sub / ("frame.o" if arch else "frame")
    flags = ["-target", f"{arch}-apple-ios27.0", "-c"] if arch else [sub / "main.c", "-lz"]
    if not arch:
        (sub / "main.c").write_text(CONTROL)
    subprocess.run(["xcrun", "--sdk", sdk, "clang", "-fobjc-arc", "-fno-autolink", "-O2",
                    "-Wall", "-Wextra", "-Werror", *FLAGS, *(["-DTB_FRAME_YUV_GPU=1"] if yuv else []),
                    "-I", TOOL, "-I", sub, TOOL / "TbFrameMetal27.m", *flags, "-o", binary],
                   check=True, env=ENV, timeout=60, capture_output=mismatch)
    return binary


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple SDKs")
class FrameGpuYuv(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if subprocess.run(["xcrun", "--sdk", "iphoneos", "--find", "metallib"], env=ENV,
                          capture_output=True, timeout=10).returncode:
            raise unittest.SkipTest("Metal toolchain unavailable")
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        cls.programs = [build(cls.folder, yuv) for yuv in (False, True)]

    def test_objects_and_mismatched_shader(self):
        for arch in ("arm64", "arm64e"):
            for yuv in (False, True):
                with self.subTest(arch=arch, yuv=yuv):
                    obj = build(self.folder, yuv, arch=arch)
                    data = obj.read_bytes()
                    magic, cpu, subtype, kind = struct.unpack_from("<4I", data)
                    self.assertEqual((magic, cpu, subtype & 0xffffff, kind),
                                     (0xfeedfacf, 0x100000c, 2 if arch == "arm64e" else 0, 1))
                    self.assertEqual(data.count(b"MTLB"), 1)
                    for symbol in (b"tb_video_vertex\0", b"tb_video_fragment\0", b"addCompletedHandler:",
                                   b"replaceRegion:mipmapLevel:withBytes:bytesPerRow:"):
                        self.assertIn(symbol, data)
                    load = subprocess.check_output(["xcrun", "otool", "-l", obj], env=ENV, timeout=10)
                    self.assertNotIn(b"LC_CODE_SIGNATURE", load)
                    self.assertIn(b"platform 2\n", load)
                    self.assertIn(b"minos 27.0\n", load)
        for yuv in (False, True):
            with self.assertRaises(subprocess.CalledProcessError) as err:
                build(self.folder, yuv, arch="arm64e", mismatch=True)
            self.assertIn(b"shader must match", err.exception.stderr)
        with self.assertRaises(ValueError):
            SHADER(self.folder, "macosx", ENV, yuv_gpu=1)

    def test_exhaustive_gradient_random_and_guards(self):
        checksums = []
        for program in self.programs:
            p = subprocess.run([program], env=ENV, capture_output=True, timeout=15)
            if p.returncode == 77:
                self.skipTest("No Mac Metal device")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn(b"stripes 80 bytes 73728000", p.stderr)
            self.assertEqual(len(p.stdout.splitlines()), 20)
            checksums.append(p.stdout)
        self.assertEqual(*checksums)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires a local software decoder")
    def test_two_complete_clips(self):
        ref = runpy.run_path(str(TOOL / "reference720.py"))
        protocol = runpy.run_path(str(TOOL / "protocol.py"))
        expected = [n for row in protocol["FULL_RGBA_FRAME"] for n in row]
        y_size, stripe = 1280 * 720, 1280 * 180
        for program in self.programs:
            with subprocess.Popen([program, "--fixtures"], env=ENV, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                try:
                    for index, frame, raw in ref["decode"]():
                        yuv = memoryview(raw)
                        uv = bytearray(y_size // 2)
                        uv[0::2], uv[1::2] = yuv[y_size:y_size*5//4], yuv[y_size*5//4:]
                        for i in range(4):
                            child.stdin.write(yuv[i*stripe:(i+1)*stripe])
                            child.stdin.write(uv[i*stripe//2:(i+1)*stripe//2])
                    child.stdin.close()
                except BrokenPipeError:
                    pass
                rc = child.wait(timeout=12)
                if rc == 77:
                    self.skipTest("No Mac Metal device")
                self.assertEqual(rc, 0, child.stderr.read())
                self.assertEqual([int(n, 16) for n in child.stdout.read().splitlines()], expected)


if __name__ == "__main__":
    unittest.main()
