# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real bundled MP4 reader before Check27 can deliver a single frame."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-check27"
FRAME = TOOLS / "tb321fu-frame27"
PREVIEW = runpy.run_path(str(APP / "preview_build.py"))
AV = runpy.run_path(str(TOOLS / "tb321fu-av27" / "build.py"))

# Corrupt one verified field at the boundary between the real reader and decoder.
READER = r"""
#define tb_frame_local_pair readOriginalPair
#import "TbFrameLocal27.m"
#undef tb_frame_local_pair
extern int fault, reading;
static void corrupt(struct TbFrameLocal *p) {
    switch (fault) {
        case 1: --p->verified; break;
        case 2: --p->samples; break;
        case 3: --p->payload; break;
        case 4: --p->length; break;
        case 5: --p->offsets[29]; break;
        case 6: p->data[p->length - 1] ^= 1; break;
    }
}
bool tb_frame_local_pair(struct TbFrameLocal out[2], TbFrameLocalGate gate) {
    reading = 1;
    bool ok = readOriginalPair(out, gate);
    reading = 0;
    if (ok) corrupt(&out[1]);
    else {
        const unsigned char *bytes = (const unsigned char *)out;
        for (size_t i = 0; i < 2 * sizeof *out; ++i)
            if (bytes[i]) abort();
    }
    return ok;
}
"""

CLIENT = r"""
#import "Preview.h"
#import <QuartzCore/QuartzCore.h>
#include <assert.h>
#include <unistd.h>
int fault, reading;
static unsigned denyAt = 2;
#if CHECK27_PREVIEW_MOTION
extern unsigned allocs, releases;
#endif

static void check(double end, unsigned stop, unsigned count, PreviewStatus expected) {
    __block unsigned seen = 0, polls = 0;
    PreviewStatus status = RunPreviewUntil(end, ^BOOL{
        // A single denial while starting or waiting for readers must remain a cancellation.
        return fault != 7 || !reading || ++polls != denyAt;
    }, ^BOOL(unsigned c, unsigned n, CGImageRef image) {
        assert(image && seen / 30 == c && seen % 30 == n && !reading);
        return ++seen != stop;
    });
    assert(status == expected && seen == count);
#if CHECK27_PREVIEW_MOTION
    assert(allocs == releases);
#endif
}

int main(int argc, char **argv) {
    (void)argv;
    alarm(12);
    check(CACurrentMediaTime() + 4, 0, 0, PreviewStopped);  // main thread
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            if (argc == 1) {
                check(CACurrentMediaTime() + 4, 0, 0, PreviewLocalError);
            } else {
                check(NAN, 0, 0, PreviewStopped);
                check(CACurrentMediaTime() - 1, 0, 0, PreviewStopped);
#if CHECK27_PREVIEW_MOTION
                assert(!allocs);
                fault = 8;
                check(CACurrentMediaTime() + 4, 0, 0, PreviewLocalError);
                assert(!allocs);
#endif
                for (fault = 1; fault <= 6; ++fault)
                    check(CACurrentMediaTime() + 4, 0, 0, PreviewLocalError);
                check(CACurrentMediaTime() + 4, 0, 0, PreviewStopped); // fault 7
                // After one launch, after two launches and after the first bounded wait.
                for (denyAt = 3; denyAt <= 5; ++denyAt)
                    check(CACurrentMediaTime() + 4, 0, 0, PreviewStopped);
                fault = 0;
                check(CACurrentMediaTime() + 4, 46, 46, PreviewStopped);
#if CHECK27_PREVIEW_REORDER
                // Stop on each drain frame, then replay with a fresh clip and decoder.
                check(CACurrentMediaTime() + 4, 30, 30, PreviewStopped);
                check(CACurrentMediaTime() + 4, 60, 60, PreviewStopped);
                const unsigned counts[] = {1, 0, 29, 0, 1, 2, 0, 0, 30};
                for (fault = 9; fault <= 17; ++fault)
                    check(CACurrentMediaTime() + 4, 0, counts[fault-9], PreviewFrameError);
                fault = 0;
#endif
                for (int pass = 0; pass < 2; ++pass)
                    check(CACurrentMediaTime() + 4, 0, 60, PreviewOK);
#if CHECK27_PREVIEW_REORDER
                assert(allocs == 24);
#elif CHECK27_PREVIEW_MOTION
                assert(allocs == 13); // Six substitutions, five cancellations, two successes.
#endif
            }
        }
        exit(0);
    });
    dispatch_main();
}
"""

TRACK = r"""
#import "TbFrameLocal27.h"
#include <stdlib.h>
#include <assert.h>
extern int fault;
unsigned allocs, releases;
static void *borrowed;
static void *packetAlloc(size_t count, size_t size) {
    assert(!borrowed && count == 2 && size == sizeof(struct TbFrameLocal));
    if (fault == 8) return NULL;
    ++allocs;
    return borrowed = calloc(count, size);
}
static void packetFree(void *p) {
    if (p && p == borrowed) { borrowed = NULL; ++releases; }
    free(p);
}
#if CHECK27_PREVIEW_REORDER
#include <libavcodec/avcodec.h>
static unsigned sent;
static int openDecoder(AVCodecContext *ctx, const AVCodec *codec, AVDictionary **options) {
    sent = 0;
    assert(ctx->thread_count == 1 && ctx->pkt_timebase.num == 1 && ctx->pkt_timebase.den == 30);
    return avcodec_open2(ctx, codec, options);
}
static int sendPacket(AVCodecContext *ctx, const AVPacket *packet) {
    int n = sent++;
    assert(n <= 30 && !packet == (n == 30));
    if (packet) {
        int pts = !n || n == 29 ? n : (n & 1) ? n + 1 : n - 1;
        assert(packet->pts == pts && packet->dts == n - 1 && packet->duration == 1);
        assert(packet->time_base.num == 1 && packet->time_base.den == 30);
    }
    return avcodec_send_packet(ctx, packet);
}
static int receiveFrame(AVCodecContext *ctx, AVFrame *f) {
    int rc = avcodec_receive_frame(ctx, f);
    if (rc == AVERROR_EOF) {
        assert(sent == 31);
        if (fault == 17) return 0;  // Extra output after the drain frame
    }
    if (rc < 0) return rc;
    if (fault == 9 && f->pts == 1) f->pts = 0;
    if (fault == 10) f->duration = 0;
    if (fault == 11 && f->pts == 29) f->pkt_dts = 29;
    if (fault == 12) ctx->has_b_frames = 2;
    if (fault == 13 && f->pts == 1) f->pict_type = AV_PICTURE_TYPE_P;
    if (fault == 14 && f->pts == 2) f->flags |= AV_FRAME_FLAG_DISCARD;
    if (fault == 15) f->flags &= ~AV_FRAME_FLAG_KEY;
    if (fault == 16) { av_frame_unref(f); return AVERROR(EAGAIN); }
    return rc;
}
#define avcodec_open2 openDecoder
#define avcodec_send_packet sendPacket
#define avcodec_receive_frame receiveFrame
#endif
#define calloc packetAlloc
#define free packetFree
#import "Preview.m"
"""


@unittest.skipUnless(sys.platform == "darwin" and (PREVIEW["LAB"] / "decoder-macosx/receipt.json").exists()
                     and all(shutil.which(p) for p in ("ffprobe", "ffmpeg")), "requires local Apple decoder lab")
class PreviewLocalPlayer(unittest.TestCase):
    def test_reader_rejection_cancellation_and_replay(self):
        self.exercise(False)

    def test_motion_packet_lifetime_and_replay(self):
        self.exercise(True)

    def test_reordered_packet_timing_drain_and_replay(self):
        self.exercise(True, reorder=True)

    def exercise(self, motion, reorder=False):
        cache = PREVIEW["host_cache"]()
        env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "FFREPORT")}
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "Reader.m").write_text(READER)
            (d / "Client.m").write_text(CLIENT)
            flags = []
            if motion:
                source = PREVIEW["motion_source"](reorder=reorder)
                (d / "Track.m").write_text(TRACK)
                flags = ["-DCHECK27_PREVIEW_MOTION=1", "-DTB_FRAME_MOTION=1"]
                if reorder:
                    flags.extend(["-DCHECK27_PREVIEW_REORDER=1", "-DTB_FRAME_REORDER=1"])
            else:
                source = PREVIEW["DECODER"]
            timing = source["timing_header"]() if reorder else ""
            (d / "Fixtures.h").write_text(source["header"]() + timing)
            (d / "Preview720Checks.h").write_text(PREVIEW["preview_checks"](motion=motion, reorder=reorder))
            (d / "MovieFixtures.h").write_text(source["movie_header"]() + timing if motion else AV["header"](sequence=True))
            exe = d / "Check"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                            "-fmodules-cache-path=" + str(d / "Modules"), "-Wall", "-Wextra", "-Werror",
                            "-Os", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-DCHECK27_PREVIEW=1", "-DCHECK27_PREVIEW_FULL_RES=1",
                            "-DCHECK27_PREVIEW_LOCAL=1", "-DTB_AV_LOCAL=1",
                            "-I", d, "-I", APP, "-I", FRAME, "-I", cache, "-I", cache / PREVIEW["RELEASE"],
                            *flags, d / "Client.m", d / "Reader.m", d / "Track.m" if motion else APP / "Preview.m",
                            *(cache / a for a in PREVIEW["ARCHIVES"]), "-lz", "-o", exe],
                           env=env, timeout=90, check=True)
            files = [(d / name, data) for name, data in (source if motion else AV)["fixtures"]().items()]
            for path, data in files:
                path.write_bytes(data)
            for path, data in files:
                with self.subTest(path=path.name):
                    path.unlink()
                    subprocess.run([exe], env=env, timeout=15, check=True)
                    copy = d / "valid-copy.mp4"
                    copy.write_bytes(data)
                    path.symlink_to(copy)
                    subprocess.run([exe], env=env, timeout=15, check=True)
                    path.unlink()
                    for bad in (data[:-1], data[:-1] + bytes([data[-1] ^ 1])):
                        path.write_bytes(bad)
                        subprocess.run([exe], env=env, timeout=15, check=True)
                    path.write_bytes(data)
            subprocess.run([exe, "replay"], env=env, timeout=15, check=True)


if __name__ == "__main__":
    unittest.main()
