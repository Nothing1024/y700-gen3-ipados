# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Cross-thread read boundaries, integer timestamps, last-gate denial and late cleanup."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

T = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
CLIENT = r"""
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <assert.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>

static bool synthetic, atDone, rejectDone, hold;
static unsigned count, polls;
static uint64_t ticks[7], deadline;
static dispatch_semaphore_t resume, drained;
static uint64_t observe(clockid_t clock) {
    unsigned i = count++;
    assert(i < 7 && clock == CLOCK_MONOTONIC_RAW && NSThread.isMainThread == (i == 6));
    if (i == 6) atDone = true;
    static const unsigned ns[7] = {0,501,999,1000,1999,100007,100013};
    // Above the exact integer range of a double, with ties after integer division.
    ticks[i] = synthetic ? UINT64_C(18014398509482000000) + ns[i] : clock_gettime_nsec_np(clock);
    return ticks[i];
}
static void enqueue(dispatch_group_t g, dispatch_queue_t q, dispatch_block_t work) {
    if (!hold) { dispatch_group_async(g,q,work); return; }
    dispatch_group_async(g,q,^{
        assert(!dispatch_semaphore_wait(resume,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
        work();
        dispatch_semaphore_signal(drained);
    });
}
#define clock_gettime_nsec_np observe
#define dispatch_group_async enqueue
#import "TbFrameLocal27.m"
#undef dispatch_group_async
#undef clock_gettime_nsec_np
_Static_assert(sizeof(((struct TbFrameLocal *)0)->readMarks) == 7 * sizeof(uint64_t), "seven marks");
static bool gate(void) {
    assert(NSThread.isMainThread);
    ++polls;
    return !(atDone && rejectDone) && !(hold && polls>1) &&
        clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) < deadline &&
        NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static void attempt(unsigned clip, bool ok) {
    struct TbFrameLocal *out = malloc(sizeof *out);
    assert(out);
    memset(out,0xa5,sizeof *out);
    count=polls=0;
    atDone=false;
    uint64_t before = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/1000;
    assert(tb_frame_local(clip,out,gate) == ok);
    uint64_t after = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/1000;
    if (ok) {
        assert(count == 7 && atDone && motion_complete(clip,out));
        for (unsigned i=0; i<7; ++i) {
            uint64_t stamp = out->readMarks[i];
            assert(stamp == ticks[i]/1000 && (i == 0 || out->readMarks[i-1] <= stamp));
            if (!synthetic) assert(stamp >= before && stamp <= after);
        }
    } else {
        for (unsigned i=0; i<7; ++i) assert(!out->readMarks[i]);
        for (size_t i=0; i<sizeof out->data; ++i) assert(!out->data[i]);
        for (unsigned i=0; i<=Frames; ++i) assert(!out->offsets[i]);
        if (rejectDone) assert(count == 7 && atDone && out->samples == Frames && out->verified == movies[clip].length);
    }
    free(out);
    if (hold) {
        // The reader starts after the client storage is already gone.
        dispatch_semaphore_signal(resume);
        assert(!dispatch_semaphore_wait(drained,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
    }
}
int main(int argc, char **argv) {
    (void)argv;
    alarm(8);
    @autoreleasepool {
        deadline = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) + 6000000000ull;
        if (argc>1) {
            attempt(0,false);
            assert(count == 1 && !atDone);
            return 0;
        }
        resume = dispatch_semaphore_create(0);
        drained = dispatch_semaphore_create(0);
        for (unsigned clip=0; clip<2; ++clip) {
            synthetic = false;
            attempt(clip,true);
            rejectDone = true;
            attempt(clip,false);
            rejectDone = false;
            hold = true;
            attempt(clip,false);
            hold = false;
            synthetic = true;
            attempt(clip,true);
            attempt(2,false);
            assert(!count);
        }
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires macOS SDK")
class ReadMarks(unittest.TestCase):
    def test_marks_only_on_complete_allowed_reads(self):
        motion = runpy.run_path(str(T/"motion.py"))
        env = {k:v for k,v in os.environ.items() if k not in ("SDKROOT","FFREPORT")}
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            (w/"MovieFixtures.h").write_text(motion["movie_header"]())
            (w/"Client.m").write_text(CLIENT)
            for name, data in motion["fixtures"]().items():
                (w/name).write_bytes(data)
            exe = w/"Timing"
            subprocess.run(["xcrun","--sdk","macosx","clang","-O1","-Wall","-Wextra","-Werror",
                            "-fblocks","-fobjc-arc","-fno-autolink","-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all","-DTB_AV_LOCAL=1","-DTB_FRAME_MOTION=1",
                            "-DTB_FRAME_LOCAL_WAKE=1","-I",T,"-I",w,w/"Client.m",
                            "-framework","Foundation","-framework","CoreFoundation","-framework","CoreMedia",
                            "-framework","AVFoundation","-o",exe],env=env,check=True,timeout=60)
            subprocess.run([exe],env=env,check=True,timeout=10)
            next(w.glob("*-264-*.mp4")).unlink()
            subprocess.run([exe,"missing"],env=env,check=True,timeout=10)


if __name__ == "__main__":
    unittest.main()
