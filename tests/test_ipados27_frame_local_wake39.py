# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Real silent MP4s plus private main-loop completion and late-cancellation replay."""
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
#import <CoreFoundation/CoreFoundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <unistd.h>

static CFRunLoopSourceRef watched;
static dispatch_block_t delayed;
static dispatch_semaphore_t resume, drained;
static _Atomic unsigned signals;
static bool noSource, holdNotify, holdWorker;
static unsigned polls, loops, stop;
static CFRunLoopRunResult forceExit;
static uint64_t deadline;

static CFRunLoopSourceRef createSource(CFAllocatorRef allocator, CFIndex order, CFRunLoopSourceContext *ctx) {
    assert(!watched && ctx && ctx->perform);
    if (noSource) return NULL;
    watched = CFRunLoopSourceCreate(allocator,order,ctx);
    CFRetain(watched);
    return watched;
}
static void signalSource(CFRunLoopSourceRef src) {
    assert(CFRunLoopSourceIsValid(src));
    ++signals;
    CFRunLoopSourceSignal(src);
}
static CFRunLoopRunResult runMode(CFRunLoopMode mode, CFTimeInterval wait, Boolean once) {
    assert(once && wait == .005 && mode == kCFRunLoopDefaultMode);
    ++loops;
    if (forceExit) return forceExit;
    CFRunLoopRunResult rc = CFRunLoopRunInMode(mode,wait,once);
    assert(rc != kCFRunLoopRunFinished);
    return rc;
}
static void submit(dispatch_group_t group, dispatch_queue_t queue, dispatch_block_t work) {
    if (!holdWorker) { dispatch_group_async(group,queue,work); return; }
    dispatch_group_async(group, queue, ^{
        assert(!dispatch_semaphore_wait(resume, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)));
        work();
    });
}
static void notify(dispatch_group_t group, dispatch_queue_t queue, dispatch_block_t work) {
    if (holdNotify) { assert(!delayed); delayed = work; return; }
    dispatch_group_notify(group,queue,^{ work(); dispatch_semaphore_signal(drained); });
}
#define CFRunLoopSourceCreate createSource
#define CFRunLoopSourceSignal signalSource
#define CFRunLoopRunInMode runMode
#define dispatch_group_async submit
#define dispatch_group_notify notify
#import "TbFrameLocal27.m"
#undef dispatch_group_async
#undef dispatch_group_notify
struct Clip { const uint8_t *data; unsigned length, offsets[31], crc[30], all; };
#include "Fixtures.h"
static struct TbFrameLocal out;
static bool gate(void) {
    assert(NSThread.isMainThread);
    ++polls;
    return polls != stop && clock_gettime_nsec_np(CLOCK_UPTIME_RAW) < deadline &&
           NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static void check(unsigned index, bool expect) {
    polls = loops = 0;
    memset(&out,0xff,sizeof out);
    assert(tb_frame_local(index,&out,gate) == expect);
    if (noSource) {
        assert(!watched && !loops && polls == 1 && !out.verified);
    } else {
        assert(watched && !CFRunLoopSourceIsValid(watched));
        CFRelease(watched);
        watched = NULL;
    }
    if (expect) {
        assert(motion_complete(index,&out));
        assert(out.length == clips[index].length && !memcmp(out.data,clips[index].data,out.length));
        assert(!memcmp(out.offsets,clips[index].offsets,sizeof out.offsets));
    } else {
        for (size_t i=0; i<sizeof out.data; ++i) assert(!out.data[i]);
        for (unsigned i=0; i<=30; ++i) assert(!out.offsets[i]);
    }
}
static void drain(void) {
    assert(!dispatch_semaphore_wait(drained, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)));
}
int main(int argc, char **argv) {
    (void)argv;
    alarm(8);
    @autoreleasepool {
        deadline = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) + 6000000000ull;
        drained = dispatch_semaphore_create(0);
        resume = dispatch_semaphore_create(0);
        if (argc > 1) {
            check(1,false); drain();
            assert(!out.samples && !out.verified);
            return 0;
        }
        noSource=true; check(0,false); noSource=false;
        check(0,true); drain();
        check(1,true); drain();
        for (unsigned n=0; n<2; ++n) {
            holdWorker=true;
            forceExit = n ? kCFRunLoopRunStopped : kCFRunLoopRunFinished;
            check(1,false);
            assert(polls==3 && loops==1);
            holdWorker=false;
            forceExit=0;
            dispatch_semaphore_signal(resume);
            drain();
        }
        for (int pass=0; pass<8; ++pass) {
            unsigned before = signals;
            holdWorker=true;
            stop=2+(pass&1); // Gate before or after the first trip through the run loop.
            check(0,false);
            assert(polls==stop && loops==stop-2);
            holdWorker=false;
            stop=0;
            dispatch_semaphore_signal(resume);
            drain();
            assert(signals==before && !out.samples && !out.verified);
            holdNotify=true;
            check(1,true);
            assert(delayed && signals==before);
            holdNotify=false;
            check(0,true); drain();
            before = signals;
            delayed(); delayed=nil;
            assert(signals==before && motion_complete(0,&out));
        }
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires macOS SDK")
class LocalWake(unittest.TestCase):
    def test_scoped_wakeup_and_late_cleanup(self):
        m = runpy.run_path(str(T/"motion.py"))
        env = {k:v for k,v in os.environ.items() if k not in ("SDKROOT","FFREPORT")}
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            (w/"Fixtures.h").write_text(m["header"]())
            (w/"MovieFixtures.h").write_text(m["movie_header"]())
            (w/"Client.m").write_text(CLIENT)
            for name, data in sorted(m["fixtures"]().items()):
                (w/name).write_bytes(data)
            exe = w/"Wake"
            subprocess.run(["xcrun","--sdk","macosx","clang","-O1","-Wall","-Wextra","-Werror",
                            "-fblocks","-fobjc-arc","-fno-autolink","-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all","-DTB_AV_LOCAL=1","-DTB_FRAME_MOTION=1",
                            "-DTB_FRAME_LOCAL_WAKE=1","-I",T,"-I",w,w/"Client.m",
                            "-framework","Foundation","-framework","CoreFoundation","-framework","CoreMedia",
                            "-framework","AVFoundation","-o",exe],env=env,check=True,timeout=60)
            subprocess.run([exe],env=env,check=True,timeout=10)
            (w/name).write_bytes(data[:-1]+bytes([data[-1]^1]))
            subprocess.run([exe,"damaged"],env=env,check=True,timeout=10)


if __name__ == "__main__":
    unittest.main()
