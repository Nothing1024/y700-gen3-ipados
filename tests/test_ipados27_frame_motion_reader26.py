# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pinned silent motion clips, real AVAssetReader handoff and fail-closed cancellation."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

FRAME = Path(__file__).resolve().parents[1] / "tools" / "tb321fu-frame27"
CLIENT = r"""
#import <CoreMedia/CoreMedia.h>
#include <assert.h>
#include <unistd.h>

static int fault;
static OSStatus timing(CMSampleBufferRef sample, CMItemIndex i, CMSampleTimingInfo *info) {
    OSStatus rc = CMSampleBufferGetSampleTimingInfo(sample, i, info);
    if (!rc && !CMTimeCompare(info->presentationTimeStamp, CMTimeMake(11, 30))) {
        if (fault == 1) info->presentationTimeStamp = CMTimeMake(12, 30);
        if (fault == 2) info->decodeTimeStamp = CMTimeMake(10, 30);
        if (fault == 3) info->duration = CMTimeMake(2, 30);
        if (fault == 4) info->decodeTimeStamp = kCMTimeInvalid;
    }
    return rc;
}
#define CMSampleBufferGetSampleTimingInfo timing
#import "TbFrameLocal27.m"
#undef CMSampleBufferGetSampleTimingInfo
struct Clip { const uint8_t *data; unsigned length, offsets[31], crc[30], all; };
#include "Fixtures.h"

static struct TbFrameLocal out;
static uint64_t deadline;
static unsigned calls;
static bool gate(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) < deadline &&
           NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static bool cancel_once(void) { return gate() && ++calls == 1; }
static void rejected(unsigned i, TbFrameLocalGate allowed) {
    memset(&out, 0xa5, sizeof out);
    assert(!tb_frame_local(i, &out, allowed));
    for (size_t j = 0; j < sizeof out.data; ++j) assert(!out.data[j]);
    for (size_t j = 0; j <= Frames; ++j) assert(!out.offsets[j]);
}
int main(int argc, char **argv) {
    alarm(8);
    @autoreleasepool {
        deadline = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) + 6000000000ull;
        if (argc == 2) {
            rejected((unsigned)atoi(argv[1]), gate);
            assert(!out.verified && !out.samples && !out.payload && !out.length);
            return 0;
        }
        for (unsigned i = 0; i < 2; ++i) {
            for (fault = 1; fault <= 4; ++fault) {
                rejected(i, gate);
                assert(out.verified == movies[i].length && out.samples == 11);
                assert(out.payload == movies[i].offset[11] - movies[i].offset[0]);
                assert(out.length == clips[i].offsets[11]);
            }
            fault = 0;
            assert(tb_frame_local(i, &out, gate) && motion_complete(i, &out));
            assert(out.length == clips[i].length && !memcmp(out.data, clips[i].data, out.length));
            assert(!memcmp(out.offsets, clips[i].offsets, sizeof out.offsets));
            out.data[4] ^= 1;
            assert(!motion_complete(i, &out));
            out.data[4] ^= 1;
            --out.offsets[29];
            assert(!motion_complete(i, &out));
            ++out.offsets[29];
            out.data[out.length-1] ^= 1;
            assert(!motion_complete(i, &out));
        }
        calls = 0;
        rejected(0, cancel_once);
        assert(calls == 2 && tb_frame_local(1, &out, gate) && motion_complete(1, &out));
        rejected(2, gate);
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires the Apple SDK")
class MotionReader(unittest.TestCase):
    def test_original_reconstruction_and_rejections(self):
        motion = runpy.run_path(str(FRAME / "motion.py"))
        env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "FFREPORT")}
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            (work / "MovieFixtures.h").write_text(motion["movie_header"]())
            (work / "Fixtures.h").write_text(motion["header"]())
            (work / "Client.m").write_text(CLIENT)
            exe = work / "Reader"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fobjc-arc", "-fblocks", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-DTB_AV_LOCAL=1", "-DTB_FRAME_MOTION=1", "-I", FRAME, "-I", work,
                            work / "Client.m", "-framework", "AVFoundation", "-framework", "CoreMedia",
                            "-framework", "Foundation", "-framework", "CoreFoundation", "-o", exe],
                           env=env, timeout=60, check=True)
            files = [(work / name, data) for name, data in sorted(motion["fixtures"]().items())]
            for path, data in files:
                path.write_bytes(data)
            subprocess.run([exe], env=env, timeout=10, check=True)
            for i, (path, data) in enumerate(files):
                with self.subTest(codec=i):
                    path.unlink()
                    subprocess.run([exe, str(i)], env=env, timeout=10, check=True)
                    copy = work / "valid.mp4"
                    copy.write_bytes(data)
                    path.symlink_to(copy)
                    subprocess.run([exe, str(i)], env=env, timeout=10, check=True)
                    path.unlink()
                    for bad in (data[:-1], data + b"x", data[:1024] + bytes([data[1024] ^ 1]) + data[1025:],
                                data[:-1] + bytes([data[-1] ^ 1])):
                        path.write_bytes(bad)
                        subprocess.run([exe, str(i)], env=env, timeout=10, check=True)
                    path.write_bytes(data)


if __name__ == "__main__":
    unittest.main()
