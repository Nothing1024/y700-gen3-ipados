# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the actual video offscreen renderer in a private, local build."""
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
compile_shader = runpy.run_path(str(TOOL / 'metal_build.py'))['shader_header']

HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include "TbFrameMetal27.h"
enum { W=640, H=360, Row=W*4, Plane=H*Row, Pad=64 };
static uint8_t source[H*(Row+Pad)], result[Plane+2];
static unsigned calls, cutoff;
bool tb_frame_allowed(void) { return ++calls != cutoff; }

#define CHECK(condition) do { if (!(condition)) { \
    fprintf(stderr, "line=%u stage=%s\n", __LINE__, tb_frame_metal_stage()); return 1; \
} } while (0)
int main(int argc, char **argv) {
    const bool decoded=argc==2 && !strcmp(argv[1],"--decoded");
    CHECK(!strcmp(tb_frame_metal_stage(),"idle"));
    cutoff=1;
    CHECK(!tb_frame_metal_start() && !strcmp(tb_frame_metal_stage(),"gate"));
    cutoff=0;
    if (!tb_frame_metal_start() && !strcmp(tb_frame_metal_stage(),"device"))return 77;
    CHECK(!strcmp(tb_frame_metal_stage(),"ok"));
    for (unsigned n=0;n<6;++n) {
        unsigned stride=Row+(n&1 ? Pad : 0);
        memset(source,0xa7,sizeof source);
        for (unsigned y=0;y<H;++y) {
            uint8_t *line=source+y*stride;
            if (decoded) {
                CHECK(fread(line,1,Row,stdin)==Row);
                continue;
            }
            for (unsigned x=0;x<W;++x) {
                line[4*x]=x+n;
                line[4*x+1]=y+3*n;
                line[4*x+2]=(x^y)+n;
                line[4*x+3]=255;
            }
        }
        memset(result,0x3c,sizeof result);
        CHECK(tb_frame_metal_draw(source,stride,result+1,Plane));
        CHECK(!strcmp(tb_frame_metal_stage(),"ok"));
        CHECK(result[0]==0x3c && result[Plane+1]==0x3c);
        for(unsigned y=0;y<H;++y) CHECK(!memcmp(source+y*stride,result+1+y*Row,Row));
    }
    tb_frame_metal_stop();
    CHECK(!tb_frame_metal_draw(source,Row,result,Plane));
    CHECK(!strcmp(tb_frame_metal_stage(),"ok"));
    if (decoded)return 0;
    for(unsigned n=0;n<6;++n) {
        CHECK(tb_frame_metal_start());
        memset(result,0x3c,sizeof result);
        cutoff=n==0 ? calls+2 : 0;
        size_t stride=n==1 ? Row-1 : (n==2 ? SIZE_MAX : Row);
        CHECK(!tb_frame_metal_draw(n==3 ? NULL : source,stride,n==4 ? source+1 : result,
                                    n==5 ? Plane-1 : Plane));
        CHECK(!strcmp(tb_frame_metal_stage(),n==0 ? "gate" : "upload"));
        for(unsigned i=0;i<sizeof result;++i)CHECK(result[i]==0x3c);
        CHECK(!tb_frame_metal_draw(source,Row,result,Plane));
        tb_frame_metal_stop();
    }
    return 0;
}
'''


def build_control(directory, sdk):
    directory = Path(directory)
    shader = compile_shader(directory, sdk, ENV)
    assert shader == directory / 'TbFrameShader27.h'
    main = directory / 'control.c'
    main.write_text(HARNESS)
    output = directory / 'control'
    target = ['-target', 'arm64e-apple-ios27.0'] if sdk == 'iphoneos' else []
    subprocess.run(['xcrun', '--sdk', sdk, 'clang', *target, '-fobjc-arc', '-fno-autolink',
                    '-O2', '-Wall', '-Wextra', '-Werror', '-I', TOOL, '-I', directory,
                    main, TOOL / 'TbFrameMetal27.m', '-o', output], check=True, env=ENV, timeout=60)
    return output


@unittest.skipUnless(sys.platform == 'darwin', 'Apple SDK and macOS controls')
class FrameGPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if subprocess.run(['xcrun', '--sdk', 'iphoneos', '--find', 'metallib'],
                          capture_output=True, env=ENV, timeout=10).returncode:
            raise unittest.SkipTest('Apple Metal toolchain not present')

    def test_arm64e_build(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = build_control(temp, 'iphoneos')
            data = exe.read_bytes()
            magic, cpu, subtype = struct.unpack_from('<3I', data)
            self.assertEqual((magic, cpu, subtype & 0xffffff), (0xfeedfacf, 0x100000c, 2))
            self.assertEqual(data.count(b'MTLB'), 1)
            for required in (b'newLibraryWithData:error:', b'tb_video_vertex\0TYPE\x01\x00\x00',
                             b'tb_video_fragment\0TYPE\x01\x00\x01', b'setFragmentTexture:atIndex:',
                             b'replaceRegion:mipmapLevel:withBytes:bytesPerRow:'):
                self.assertIn(required, data)
            for excluded in (b'newLibraryWithSource:', b'IOSurface', b'CAMetalLayer', b'presentDrawable:'):
                self.assertNotIn(excluded, data)

    def test_six_frames_and_failure_guards(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = build_control(temp, 'macosx')
            run = subprocess.run([exe], env=ENV, capture_output=True, timeout=15)
            if run.returncode == 77:
                self.skipTest('No host Metal device')
            self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'Requires the local software decoder')
    def test_decoded_h264_and_hevc(self):
        reference = runpy.run_path(str(TOOL / 'reference.py'))
        frames = []

        def capture(planes):
            frame = reference['rgba'](planes)
            frames.append(frame)
            return frame

        # Tap exactly the six CPU reference images, after the YUV CRC checks.
        with patch.dict(reference['generate'].__globals__, {'rgba': capture}):
            expected = reference['generate']()
        self.assertEqual(len(frames), 6)
        self.assertEqual([len(frame) for frame in frames], [640 * 360 * 4] * 6)
        checksums = [zlib.crc32(frame) for frame in frames]
        self.assertEqual(len(set(checksums)), 6)
        self.assertEqual(checksums, [v for clip in expected for v in clip])
        with tempfile.TemporaryDirectory() as temp:
            exe = build_control(temp, 'macosx')
            run = subprocess.run([exe, '--decoded'], input=b''.join(frames),
                                 env=ENV, capture_output=True, timeout=10)
            if run.returncode == 77:
                self.skipTest('No host Metal device')
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
