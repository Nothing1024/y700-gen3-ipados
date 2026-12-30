# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone 720p input and pixels. No presentation, signing, device or CLI worker."""
from hashlib import sha256
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tools/tb321fu-check27"
MAIN = "CHECK27_DELIVERY_MAIN720147"
POOL = "CHECK27_DELIVERY_SHARED120"
CLI = tuple("TB_AV_" + n for n in ("LOCAL", "HD89", "HEVC90", "IDR101", "HANDOFF109",
                                   "SHARED126", "ELIGIBILITY136", "MAIN720145"))
PIN = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"


@unittest.skipUnless(shutil.which("clang"), "requires a C preprocessor")
class Selection(unittest.TestCase):
    def preprocess(self, *options, error=None, worker=False):
        # Evaluate only the project's conditional branches without an SDK.
        files = ["HD97.h", "HD97Reader.m", "HD97Pixel.m", "HD97VT.m"]
        if not worker:
            files.append("Check27Delivery.m")
        source = "\n".join(line for name in files for line in (APP / name).read_text().splitlines()
                           if not line.startswith(("#import", "#include", "#pragma once")))
        cmd = ["clang", "-E", "-P", "-x", "objective-c", "-DTARGET_OS_IOS=1",
               *("-D"+s for s in options), "-"]
        result = subprocess.run(cmd, input=source, capture_output=True, text=True, timeout=10,
                                env={k:v for k,v in os.environ.items() if k != "SDKROOT"})
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_only_the_reference_and_its_description_change(self):
        for flags in ((), (POOL+"=1",)):
            base = self.preprocess(*flags)
            selected = self.preprocess(MAIN+"=1", *flags)
            for marker in ("720p HEVC Main", PIN, "877301AD", "crc == 0x877301adu", "左侧青色竖条贯穿上下",
                           "左上红棕、右上蓝、左下青绿、右下浅黄", "HD97PacketBytes = 660"):
                self.assertIn(marker, selected)
                self.assertNotIn(marker, base)
            for marker in ("1080p HEVC", "左上圆环", "848353E4", "0be1a3eda669e1e8"):
                self.assertIn(marker, base)
                self.assertNotIn(marker, selected)
            self.assertIn("NSBundle.mainBundle.resourceURL", selected)
            self.assertNotIn("/usr/libexec", selected)
            self.assertNotIn("observe136(", selected)
            self.assertEqual("observeShared120(" in selected, bool(flags))
            # All foreground decisions including A/B selection, timing, and manual answers are common.
            def frontend(s):
                policy = s[s.index("enum { D97StableNS"):]
                return policy[:policy.index("UILabel *hint =")], policy[policy.index("hint.textColor ="):]
            self.assertEqual(frontend(base), frontend(selected))

    def test_no_timed_or_hub_mix(self):
        for options in [(MAIN+"=0",), (MAIN+"=2",), (MAIN, *CLI), (MAIN, "CHECK27_VIDEO_HUB=1"),
                        (MAIN, "CHECK27_VIDEO_HUB=0"), (MAIN, "TB_AV_IDR101=0"),
                        *[(MAIN, d) for d in (*CLI, "TB_AV_SEQUENCE", "TB_AV_DELIVERY92")]]:
            with self.subTest(flags=options):
                self.preprocess(*options, error="Bundled Main 720p requires")
        self.preprocess(*CLI, error="cannot use a timed IDR worker")
        self.preprocess(CLI[-1], error="complete timed HEVC eligibility mode", worker=True)
        self.assertIn("HD97PacketBytes = 12095", self.preprocess(*CLI[:-1], worker=True))
        timed = self.preprocess(*CLI, worker=True)
        for marker in (PIN, "HD97PacketBytes = 660", "/usr/libexec", "observe136("):
            self.assertIn(marker, timed)


# Use the real bundle reader and recheck the retained IDR against damaged reference bytes.
# The pixel buffer contains a separate software decode with deliberate row padding.
HOST = r"""
#import "HD97Reader.m"
#import "HD97Pixel.m"
#include <assert.h>
#include <stdio.h>
static int verify147(NSString *status) {
    _Static_assert(FileBytes == 2735 && First == 984 && PacketBytes == 660 && Markers == 8 &&
                   HD97Width == 1280 && HD97Height == 720 && Active97 == 1382400, "wrong clip");
    uint64_t end = HD97NowNS()+6000000000ull;
    HD97Gate gate = ^BOOL { return YES; };
    NSDictionary *facts = nil;
    CMSampleBufferRef idr = HD97CopyIDR(end,gate,&facts);
    if ([facts[@"status"] isEqual:@"thermal"]) return 77;
    assert([facts[@"status"] isEqual:status] && !facts[@"eligibility"]);
    if (!idr) {
        assert(![status isEqual:@"ok"] && ![facts[@"packet_bytes"] intValue]);
        return 0;
    }
    assert([status isEqual:@"ok"] && [facts[@"file_bytes"] intValue]==FileBytes &&
           [facts[@"packet_bytes"] intValue]==PacketBytes && [facts[@"timing"] boolValue]);
    uint8_t data[FileBytes];
    assert(fread(data,1,sizeof data,stdin)==sizeof data);
    const unsigned offsets[] = {575,604,649,First+PacketBytes-1};
    for (unsigned i=0; i<4; ++i) {
        struct Read97 r = {.sample=idr};
        data[offsets[i]] ^= 1;
        assert(!inspect(&r,data) && !strcmp(r.status,i==3 ? "packet" : "parameters"));
        data[offsets[i]] ^= 1;
    }
    CFRelease(idr);
    CVPixelBufferRef image = NULL;
    NSDictionary *attrs = @{(__bridge NSString *)kCVPixelBufferBytesPerRowAlignmentKey:@1024};
    assert(!CVPixelBufferCreate(NULL,1280,720,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                                (__bridge CFDictionaryRef)attrs,&image));
    for (unsigned pass=0; pass<2; ++pass) {
        assert(!CVPixelBufferLockBaseAddress(image,0));
        for (unsigned p=0; p<2; ++p) {
            size_t stride = CVPixelBufferGetBytesPerRowOfPlane(image,p);
            uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(image,p);
            assert(stride > 1280 && base);
            for (unsigned y=0; y<(720u>>p); ++y) {
                uint8_t *line = base+y*stride;
                if (!pass) assert(fread(line,1,1280,stdin)==1280);
                memset(line+1280,0xa5,stride-1280);
                if (pass && p && y==359) line[1279] ^= 1;
            }
        }
        assert(!CVPixelBufferUnlockBaseAddress(image,0));
        BOOL ok = HD97Check420(image,end,gate,&facts);
        assert(ok==!pass && [facts[@"matched"] boolValue]==ok && [facts[@"checked"] intValue]==Active97);
        assert([facts[@"status"] isEqual:pass ? @"pixels" : @"ok"]);
        assert(([facts[@"crc"] unsignedIntValue]==0x877301adu)==ok);
    }
    CFRelease(image);
    return 0;
}
int main(int argc, char **argv) { @autoreleasepool {
    assert(argc==2);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block int code = 1;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        @autoreleasepool { code = verify147(@(argv[1])); }
        dispatch_semaphore_signal(done);
    });
    assert(!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,8000000000ull)));
    return code;
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(n) for n in ("xcrun", "ffmpeg", "ffprobe")),
                     "requires macOS SDK and local fixture tools")
class Native(unittest.TestCase):
    def test_bundled_packet_and_padded_pixels(self):
        gate = runpy.run_path(str(ROOT / "scripts/tb321fu_ipados27_gate2.py"))
        movie = gate["main720_asset"]()
        self.assertEqual((len(movie), sha256(movie).hexdigest()), (2735, PIN))
        raw = subprocess.check_output(["ffmpeg", "-nostdin", "-loglevel", "error", "-hwaccel", "none",
                                       "-threads", "1", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-an",
                                       "-frames:v", "1", "-pix_fmt", "nv12", "-f", "rawvideo", "pipe:1"],
                                      input=movie, timeout=15)
        self.assertEqual((len(raw), zlib.crc32(raw)), (1382400, 0x877301ad))
        # Active Y/Cb/Cr at the stripe and each of the four fields named in the UI.
        for x,y,pixel in ((64,0,(180,140,60)), (64,719,(180,140,60)), (384,180,(48,104,160)),
                          (960,180,(96,160,96)), (384,540,(144,128,80)), (960,540,(208,96,144))):
            pos = (720+y//2)*1280+x
            self.assertEqual((raw[y*1280+x], *raw[pos:pos+2]), pixel)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            exe = folder / "bundle"
            env = dict(os.environ, TMPDIR=temp, HOME=temp, CLANG_MODULE_CACHE_PATH=temp+"/cache")
            env.pop("SDKROOT", None)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
                            "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-I", APP,
                            "-D"+MAIN+"=1", "-x", "objective-c", "-", "-framework", "Foundation",
                            "-framework", "AVFoundation", "-framework", "CoreMedia", "-framework", "CoreVideo",
                            "-lz", "-o", exe], input=HOST, text=True, env=env, check=True, timeout=30)
            (folder / gate["HD_HEVC_NAME"]).write_bytes(gate["hd_asset"](hevc=True))
            for data,status in ((None,"local_file"), (movie[:-1],"local_file"),
                                (movie[:-1]+bytes([movie[-1]^1]),"sha256"), (movie,"ok")):
                if data is not None:
                    (folder / gate["MAIN720_NAME"]).write_bytes(data)
                p = subprocess.run([exe,status], input=movie+raw if status=="ok" else b"", env=env, timeout=12)
                if p.returncode == 77:
                    self.skipTest("Host thermal state disallows reading")
                self.assertEqual(p.returncode, 0, status)


if __name__ == "__main__":
    unittest.main()
