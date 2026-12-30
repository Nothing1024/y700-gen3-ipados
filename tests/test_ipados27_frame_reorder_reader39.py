# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pinned B-frame MP4s read in decode order. No player or external input."""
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
#include <assert.h>
#include <unistd.h>

enum Fault { Clean, NoShift, ExtraShift, BufferPTS, BufferDTS, BufferDuration,
             SamplePTS, SampleDTS, SampleDuration, Rounded, WrongSync, PartialSync, ChangedBytes, Many };
static enum Fault fault;
static unsigned failAt, packet, markers, packets;
static NSArray *mock;

static CMItemCount sampleCount(CMSampleBufferRef s) {
    CMItemCount count = CMSampleBufferGetNumSamples(s);
    if (!count) {
        ++markers;
        return 0;
    }
    packet = packets++;
    assert(count == 1);
    return packet == failAt && fault == Many ? 2 : count;
}
static CMTime changed(CMTime t, enum Fault which) {
    if (packet != failAt) return t;
    if (fault == which) return CMTimeAdd(t, CMTimeMake(1,30));
    if (which != BufferDuration && which != SampleDuration && (fault == NoShift || fault == ExtraShift))
        return CMTimeAdd(t, CMTimeMake(fault == NoShift ? -1 : 1,30));
    return t;
}
static OSStatus times(CMSampleBufferRef s, CMItemIndex i, CMSampleTimingInfo *info) {
    OSStatus rc = CMSampleBufferGetSampleTimingInfo(s, i, info);
    if (!rc) {
        info->presentationTimeStamp = changed(info->presentationTimeStamp, SamplePTS);
        info->decodeTimeStamp = changed(info->decodeTimeStamp, SampleDTS);
        info->duration = changed(info->duration, SampleDuration);
        if (packet == failAt && fault == Rounded) info->presentationTimeStamp.flags |= kCMTimeFlags_HasBeenRounded;
    }
    return rc;
}
static CFArrayRef syncFlags(CMSampleBufferRef s, Boolean create) {
    if (packet == failAt && (fault == WrongSync || fault == PartialSync)) return (__bridge CFArrayRef)mock;
    return CMSampleBufferGetSampleAttachmentsArray(s,create);
}
static OSStatus copyBytes(CMBlockBufferRef buf, size_t start, size_t n, void *dst) {
    OSStatus rc = CMBlockBufferCopyDataBytes(buf,start,n,dst);
    if (!rc && packet == failAt && fault == ChangedBytes) ((uint8_t *)dst)[n-1] ^= 1;
    return rc;
}
#define CMSampleBufferGetNumSamples sampleCount
#define CMSampleBufferGetPresentationTimeStamp(s) changed(CMSampleBufferGetPresentationTimeStamp(s),BufferPTS)
#define CMSampleBufferGetDecodeTimeStamp(s) changed(CMSampleBufferGetDecodeTimeStamp(s),BufferDTS)
#define CMSampleBufferGetDuration(s) changed(CMSampleBufferGetDuration(s),BufferDuration)
#define CMSampleBufferGetSampleTimingInfo times
#define CMSampleBufferGetSampleAttachmentsArray syncFlags
#define CMBlockBufferCopyDataBytes copyBytes
#import "TbFrameLocal27.m"
struct Clip { const uint8_t *data; unsigned length, offsets[31], crc[30], all; };
#include "Fixtures.h"

static struct TbFrameLocal out;
static uint64_t deadline;
static bool allowed(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) < deadline &&
           NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static void reject(unsigned codec, enum Fault f, unsigned n) {
    fault = f; failAt = n; packets = markers = 0;
    mock = @[@{(__bridge NSString *)kCMSampleAttachmentKey_NotSync:@(f == WrongSync ? !n : !!n),
               (__bridge NSString *)kCMSampleAttachmentKey_PartialSync:@(f == PartialSync)}];
    memset(&out,0xa5,sizeof out);
    assert(!tb_frame_local(codec,&out,allowed));
    assert(out.verified == movies[codec].length && out.samples == n && out.length == clips[codec].offsets[n]);
    assert(out.payload == movies[codec].offset[n] - movies[codec].offset[0]);
    for (unsigned i=0; i<7; ++i) assert(!out.readMarks[i]);
    for (unsigned i=0; i<sizeof out.data; ++i) assert(!out.data[i]);
    for (unsigned i=0; i<=Frames; ++i) assert(!out.offsets[i]);
}
static void badHeaders(unsigned codec) {
    TbFrameLocalJob *job = [TbFrameLocalJob new];
    const struct Movie *m = &movies[codec];
    struct Prefix h = {.length = codec ? 87u : 42u};
    memcpy(h.bytes,clips[codec].data,h.length);
    assert(motion_prefix(codec,h.bytes,h.length));
    h.bytes[h.length-1] ^= 1;
    assert(!motion_prefix(codec,h.bytes,h.length));
    h.bytes[h.length-1] ^= 1;
    for (unsigned p=0; p<3; ++p) {
        unsigned n=m->offset[p+1]-m->offset[p], at=(!p && !codec ? h.length : 0)+4;
        const uint8_t *src=m->bytes+m->offset[p];
        memcpy(job->packet,src,n);
        // IDR to P, P to B and B to P. AVC P/B share nal_unit_type.
        job->packet[at] = codec ? (p == 1 ? 0 : 2) : (p == 1 ? 0x01 : 0x41);
        assert(!append(job,&h,codec,job->packet,n) && job->progress.samples==p);
        memcpy(job->packet,src,n);
        assert(append(job,&h,codec,job->packet,n));
    }
}
int main(void) {
    alarm(10);
    @autoreleasepool {
        deadline = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) + 8000000000ull;
        for (unsigned i=0; i<2; ++i) {
            for (enum Fault f=NoShift; f<=Many; ++f) reject(i,f,f<=ExtraShift ? 0 : 2);
            reject(i,WrongSync,0);
            reject(i,ChangedBytes,29);
            badHeaders(i);
            fault=Clean; packets=markers=0;
            assert(tb_frame_local(i,&out,allowed) && motion_complete(i,&out));
            assert(packets==30 && markers==4);
            assert(out.length==clips[i].length && !memcmp(out.data,clips[i].data,out.length));
            assert(!memcmp(out.offsets,clips[i].offsets,sizeof out.offsets));
            for (unsigned j=0; j<7; ++j) assert(out.readMarks[j] && (!j || out.readMarks[j]>=out.readMarks[j-1]));
            out.data[4]^=1;
            assert(!motion_complete(i,&out));
            out.data[4]^=1;
            --out.offsets[29];
            assert(!motion_complete(i,&out));
        }
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires the Apple SDK")
class ReorderReader(unittest.TestCase):
    def test_pinned_mov_timeline_and_corruption(self):
        reorder = runpy.run_path(str(FRAME / "reorder.py"))
        env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "FFREPORT")}
        with tempfile.TemporaryDirectory() as temp:
            w = Path(temp)
            (w / "MovieFixtures.h").write_text(reorder["movie_header"]() + reorder["timing_header"]())
            (w / "Fixtures.h").write_text(reorder["header"]())
            (w / "Reader.m").write_text(CLIENT)
            for name, data in reorder["fixtures"]().items():
                (w / name).write_bytes(data)
            exe = w / "Reader"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fblocks", "-fobjc-arc", "-fno-autolink", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-DTB_AV_LOCAL=1", "-DTB_FRAME_MOTION=1",
                            "-DTB_FRAME_LOCAL_WAKE=1", "-DTB_FRAME_REORDER=1", "-I", FRAME, "-I", w,
                            w / "Reader.m", "-framework", "Foundation", "-framework", "CoreFoundation",
                            "-framework", "CoreMedia", "-framework", "AVFoundation", "-o", exe],
                           env=env, timeout=60, check=True)
            subprocess.run([exe], env=env, timeout=12, check=True)


if __name__ == "__main__":
    unittest.main()
