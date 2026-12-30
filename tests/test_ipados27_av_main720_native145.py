# SPDX-License-Identifier: BSD-2-Clause-Patent
"""First IDR only. Use the pinned elementary stream, no playback or VT decoding."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
AV = ROOT / "tools/tb321fu-av27"
CHECK = ROOT / "tools/tb321fu-check27"
BUILD = runpy.run_path(str(AV / "build.py"))
OPTIONS = dict.fromkeys(("local", "hd", "hd_hevc", "idr", "handoff", "shared", "eligibility"), True)
DEFS = ["-DTB_AV_" + m + "=1" for m in ("LOCAL", "HD89", "HEVC90", "IDR101", "HANDOFF109",
                                       "SHARED126", "ELIGIBILITY136", "MAIN720145")]
DIGEST = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"
NAME = f"tb321fu-av27-265-{DIGEST[:16]}.mp4"


def fixture():
    gen = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-mp4.py"))
    data = gen["CLIPS"].read_bytes()
    assert sha256(data).hexdigest() == BUILD["DIGEST"]
    assert gen["EXPECTED"][1] == (2735, DIGEST)
    clip, = [e for e in json.loads(data) if (e["codec"], e["width"], e["height"]) == (265, 1280, 720)]
    assert clip["frame_crc32"][0] == 0x877301ad
    vps, sps, pps, idr = [base64.b64decode(x, validate=True) for x in clip["units"][:4]]
    assert tuple(map(len, (vps, sps, pps, idr))) == (24, 40, 6, 656)
    # A synthetic image of the hvcC / mdat offsets. Cannot pass the file hash.
    view = bytearray(2735)
    for pos, payload in ((575, vps), (604, sps), (649, pps), (984, len(idr).to_bytes(4, "big") + idr)):
        view[pos:pos + len(payload)] = payload
    return bytes(view)


class Options(unittest.TestCase):
    def test_enable_only_after_eligibility(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda p, **kw: kw):
            self.assertNotIn("main720", build("tmp", **OPTIONS))
            self.assertIs(build("tmp", main720=True, **OPTIONS)["main720"], True)
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "out"
            invalid = [{"main720": v} for v in (1, 0, None, "1", [])]
            invalid += [{name: v} for name in OPTIONS for v in (False, 1)]
            invalid += [{"sequence": True}, {"delivery": True}]
            for name in ("build", "build_executable"):
                for bad in invalid:
                    args = OPTIONS | {"main720": True} | bad
                    with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                        BUILD[name](dest, **args)
            p = subprocess.run([sys.executable, "-B", AV / "build.py", "--main720", "--output", dest],
                               capture_output=True, timeout=10)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"--main720 requires --eligibility", p.stderr)
            self.assertFalse(dest.exists())

    def test_fixture(self):
        data = fixture()
        self.assertEqual(data[984:989], bytes.fromhex("0000029028"))


# Construct a single complete CM sample from the exact pinned VPS/SPS/PPS and IDR.
# No application output, layer or session is requested.
SYNTHETIC = r"""
#import "HD97Reader.m"
#include <assert.h>
#include <stdio.h>
static uint8_t data[FileBytes], unit[PacketBytes];
static void check(CMFormatDescriptionRef fmt, CMTime dts, const char *failure) {
    CMBlockBufferRef b = NULL;
    assert(!CMBlockBufferCreateWithMemoryBlock(NULL,unit,PacketBytes,kCFAllocatorNull,
                                              NULL,0,PacketBytes,0,&b));
    CMSampleTimingInfo t = {CMTimeMake(1000,30000),kCMTimeZero,dts};
    size_t size = PacketBytes;
    CMSampleBufferRef s = NULL;
    assert(!CMSampleBufferCreateReady(NULL,b,fmt,1,1,&t,1,&size,&s));
    struct Read97 r = {.sample=s};
    BOOL ok = inspect(&r,data);
    if (failure) assert(!ok && !strcmp(r.status,failure) && r.packetBytes == 0);
    else assert(ok && r.timing && r.samples == 1 && r.packetBytes == 660);
    CFRelease(s);
    CFRelease(b);
}
int main(void) { @autoreleasepool {
    _Static_assert(FileBytes == 2735 && First == 984 && PacketBytes == 660 &&
                   HD97Width == 1280 && HD97Height == 720 && Markers == 8, "wrong fixture");
    assert(fread(data,1,sizeof data,stdin)==sizeof data);
    memcpy(unit,data+First,sizeof unit);
    const uint8_t *sets[]={data+575,data+604,data+649};
    size_t lengths[]={24,40,6};
    CMFormatDescriptionRef fmt=NULL;
    assert(!CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL,3,sets,lengths,4,NULL,&fmt));
    check(fmt,kCMTimeZero,NULL);
    check(fmt,kCMTimeInvalid,"timing");
    check(fmt,CMTimeMake(1,30),"timing");
    for (unsigned j=0;j<3;++j) {
        size_t pos[]={575,604,649};
        data[pos[j]] ^= 1;
        check(fmt,kCMTimeZero,"parameters");
        data[pos[j]] ^= 1;
    }
    unit[659] ^= 1;
    check(fmt,kCMTimeZero,"packet");
    CFRelease(fmt);
    return 0;
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple SDK")
class Native(unittest.TestCase):
    def test_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "sample"
            src = exe.with_suffix(".m")
            src.write_text(SYNTHETIC)
            cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fblocks", "-fno-modules",
                   "-Wall", "-Wextra", "-Werror", "-I", CHECK, *DEFS, src]
            subprocess.run([*cmd, "-framework", "Foundation", "-framework", "AVFoundation",
                            "-framework", "CoreMedia", "-framework", "CoreVideo", "-framework",
                            "VideoToolbox", "-o", exe], check=True, timeout=30)
            subprocess.run([exe], input=fixture(), check=True, timeout=10)
            for invalid in ("-UTB_AV_ELIGIBILITY136", "-UTB_AV_LOCAL", "-DTB_AV_DELIVERY92=1"):
                p = subprocess.run([*cmd, invalid, "-fsyntax-only"], capture_output=True, timeout=20)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b"Main 720p requires", p.stderr)

    def test_pin_before_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "worker"
            subprocess.run([sys.executable, "-B", AV / "build.py", "--host", "--hd", "--hd-hevc",
                            "--idr", "--handoff", "--shared", "--eligibility", "--main720",
                            "--output", exe], check=True, timeout=40)
            binary = exe.read_bytes()
            self.assertIn(DIGEST.encode(), binary)
            self.assertNotIn(b"tb321fu-av27-265-0be1a3eda669e1e8.mp4", binary)
            for payload, stage in ((None, "local_file"), (bytes(2736), "local_file"), (fixture(), "sha256")):
                if payload is not None:
                    (exe.parent / NAME).write_bytes(payload)
                p = subprocess.run([exe, "--host-test"], capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 1)
                self.assertLessEqual(len(p.stdout), 4096)
                report = json.loads(p.stdout)
                self.assertEqual((report["platform"], report["version"], report["status"]),
                                 ("macos", 15, "reader"))
                self.assertIs(report["ok"], False)
                result, = report["results"]
                self.assertEqual(result["reader"]["status"], stage)
                self.assertIsNone(result["reader"]["eligibility"])
                self.assertIsNone(result["vt"])
                self.assertEqual(result["handoff"], [[None, None], [None, None]])


if __name__ == "__main__":
    unittest.main()
