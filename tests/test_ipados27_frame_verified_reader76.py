# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pinned reordered MP4 preflight plus mandatory AVAssetReader cross-check."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

FRAME = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
CLIENT = r"""
#import <Foundation/Foundation.h>
#import <CoreMedia/CoreMedia.h>
#include <errno.h>
#include <stdatomic.h>
#include <unistd.h>
#define CHECK(c) do { if (!(c)) { fprintf(stderr,"check failed at %d: %s\n",__LINE__,#c); exit(2); } } while(0)
enum Fault { Clean, Short, Extra, EofError, Interrupt, Stalled, WrongPTS };
static enum Fault fault;
static unsigned bytes, eof, injected;
static atomic_bool stalled;
static dispatch_semaphore_t resumeRead, released;
static ssize_t watched(int fd, void *dst, size_t n) {
    if (fault == Stalled) {
        atomic_store(&stalled,true);
        CHECK(!dispatch_semaphore_wait(resumeRead,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
        dispatch_semaphore_signal(released);
        errno=EIO;
        return -1;
    }
    if (fault == Interrupt && !injected++) { errno=EINTR; return -1; }
    if (fault == Short && bytes) return 0;
    ssize_t count=read(fd,dst,n);
    if (!count) {
        ++eof;
        if (fault == Extra) { *(uint8_t *)dst=42; return 1; }
        if (fault == EofError) { errno=EIO; return -1; }
    }
    if (count>0) bytes+=(unsigned)count;
    return count;
}
static CMTime pts(CMSampleBufferRef s) {
    CMTime t=CMSampleBufferGetPresentationTimeStamp(s);
    return fault == WrongPTS ? CMTimeAdd(t,CMTimeMake(1,30)) : t;
}
#define read watched
#define CMSampleBufferGetPresentationTimeStamp pts
#import "TbFrameLocal27.m"
#undef read
struct Clip { const uint8_t *data; unsigned length, offsets[31], crc[30], all; };
#include "Fixtures.h"

static uint64_t deadline;
static struct TbFrameLocal early, post, zero;
static bool allowed(void) {
    CHECK(NSThread.isMainThread);
    return !atomic_load(&stalled) && clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)<deadline &&
           NSProcessInfo.processInfo.thermalState<NSProcessInfoThermalStateSerious;
}
static void reject(unsigned i, TbFrameLocalGate gate) {
    memset(&early,0xa5,sizeof early);
    CHECK(!tb_frame_verified_read(i,&early,gate) && !memcmp(&early,&zero,sizeof early));
}
static void clean(unsigned i) {
    const struct Movie *m=&movies[i];
    bytes=eof=injected=0;
    CHECK(tb_frame_verified_read(i,&early,allowed));
    CHECK(bytes==m->length && eof==1 && motion_complete(i,&early));
    CHECK(!memcmp(early.readMarks,zero.readMarks,sizeof early.readMarks));
    CHECK(!memcmp(early.assetMarks,zero.assetMarks,sizeof early.assetMarks));
    CHECK(early.length==clips[i].length && !memcmp(early.data,clips[i].data,early.length));
    CHECK(!memcmp(early.offsets,clips[i].offsets,sizeof early.offsets));
    CHECK(!memcmp(early.data+early.length,zero.data,sizeof early.data-early.length));
}
static void actualFile(unsigned i) {
    const struct Movie *m=&movies[i];
    // After verified_url, a change to the private copy must not be masked by
    // replaying parameter sets or packet payloads from the compiled reference.
    for (unsigned k=0;k<3;++k) {
        TbFrameLocalJob *job=[TbFrameLocalJob new];
        job->preflight=true;
        CHECK(verified_url(i,job));
        uint8_t *file=job->progress.data+FileStart;
        CHECK(!memcmp(file,m->bytes,m->length));
        file[k==0?(i?575:559):k==1?m->offset[1]+4:m->length-1]^=1;
        CHECK(!unpack_verified(i,job));
    }
}
int main(int argc, const char **argv) {
    alarm(9);
    @autoreleasepool {
        deadline=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)+6000000000ull;
        if (argc==2) { reject((unsigned)atoi(argv[1]),allowed); return 0; }
        CHECK(!tb_frame_verified_read(0,NULL,allowed));
        reject(2,allowed);
        reject(0,NULL);
        for (unsigned i=0;i<2;++i) {
            fault=Clean;
            clean(i);
            CHECK(tb_frame_local(i,&post,allowed));
            CHECK(post.verified==early.verified && post.samples==30 && post.payload==early.payload &&
                  post.length==early.length && !memcmp(post.offsets,early.offsets,sizeof post.offsets) &&
                  !memcmp(post.data,early.data,sizeof post.data));
            CHECK(post.readMarks[1]<=post.assetMarks[0] && post.assetMarks[3]<=post.readMarks[3]);
            fault=WrongPTS;
            CHECK(!tb_frame_local(i,&post,allowed) && post.samples==0 && !post.readMarks[0]);
            CHECK(!memcmp(post.data,zero.data,sizeof post.data));
            fault=Clean;
            actualFile(i);
            for (fault=Short;fault<=EofError;++fault) {
                bytes=eof=0;
                reject(i,allowed);
                CHECK(fault==Short ? bytes==1024 : (eof==1 && bytes==movies[i].length));
            }
            fault=Interrupt;
            clean(i);
            CHECK(injected>1);
        }
        // Make a real gate denial while the worker is still reading.
        resumeRead=dispatch_semaphore_create(0);
        released=dispatch_semaphore_create(0);
        fault=Stalled;
        reject(0,allowed);
        CHECK(atomic_load(&stalled));
        dispatch_semaphore_signal(resumeRead);
        CHECK(!dispatch_semaphore_wait(released,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
        CHECK(!memcmp(&early,&zero,sizeof early));
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires the Apple SDK")
class VerifiedReader(unittest.TestCase):
    def test_fixed_files_and_cancellation(self):
        reorder = runpy.run_path(str(FRAME / "reorder.py"))
        env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "FFREPORT")}
        with tempfile.TemporaryDirectory() as temp:
            w = Path(temp)
            (w / "MovieFixtures.h").write_text(reorder["movie_header"]() + reorder["timing_header"]())
            (w / "Fixtures.h").write_text(reorder["header"]())
            (w / "Probe.m").write_text(CLIENT)
            movies = reorder["fixtures"]()
            for name, data in movies.items():
                (w / name).write_bytes(data)
            exe = w / "Probe"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fblocks", "-fobjc-arc", "-fno-autolink", "-DTB_AV_LOCAL=1",
                            "-DTB_FRAME_MOTION=1", "-DTB_FRAME_LOCAL_WAKE=1", "-DTB_FRAME_REORDER=1",
                            "-DTB_FRAME_THREE_STRIPES=1", "-DTB_FRAME_ASSET_PARTS=1",
                            "-DTB_FRAME_VERIFIED_READ=1", "-I", FRAME, "-I", w, w / "Probe.m",
                            "-framework", "Foundation", "-framework", "CoreFoundation",
                            "-framework", "CoreMedia", "-framework", "AVFoundation", "-o", exe],
                           env=env, timeout=45, check=True)
            subprocess.run([exe], env=env, timeout=10, check=True)
            for i, (name, data) in enumerate(movies.items()):
                path = w / name
                for bad in (None, data[1:], data + b"x", bytes([data[0] ^ 1]) + data[1:],
                            data[:-1] + bytes([data[-1] ^ 1])):
                    if bad is None:
                        path.unlink()
                    else:
                        path.write_bytes(bad)
                    subprocess.run([exe, str(i)], env=env, timeout=10, check=True)
                path.write_bytes(data)


if __name__ == "__main__":
    unittest.main()
