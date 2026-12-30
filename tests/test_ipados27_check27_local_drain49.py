# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise real local cancellation and controller reentry with blocked API doubles."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

UI = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_local_ui33.py")))
APP, HOST = UI["HERE"], UI["HOST"]
READER = APP.parent / "tb321fu-frame27"

BLOCKED = r"""
#include <os/lock.h>
#import "TbFrameLocal27.h"
static dispatch_semaphore_t cancelEntered, cancelRelease;
static _Atomic unsigned reads, cancels, starts, overlaps;
static _Atomic bool blockCalls;
enum { AVAssetReaderStatusReading = 1, N = CHECK27_TEST_PAIR ? 2 : 1 };
@interface AVAssetReader : NSObject
@property unsigned status;
@end
@implementation AVAssetReader
- (void)cancelReading {
    ++cancels;
    dispatch_semaphore_signal(cancelEntered);
    take(cancelRelease);
    --cancels;
}
@end
@interface AVURLAsset : NSObject
- (void)cancelLoading;
@end
// JOB
static bool read_local(unsigned i, TbFrameLocalJob *job) {
    assert(i < N && !NSThread.isMainThread);
    if (!blockCalls) {
        if (reads || cancels) ++overlaps;
        return false; // An immediate open failure suffices to test reentry.
    }
    job.reader = [AVAssetReader new];
    job.reader.status = AVAssetReaderStatusReading;
    ++reads;
    dispatch_semaphore_signal(entered);
    take(unblock);
    --reads;
    return false;
}
// READER
PreviewStatus RunPreviewUntil(double until, CheckAllowed allowed, PreviewSink sink) {
    dispatch_assert_queue(worker);
    assert(until == 6. && allowed() && sink);
    ++starts;
    struct TbFrameLocal *inputs = calloc(N, sizeof *inputs);
    assert(inputs);
#if CHECK27_TEST_PAIR
    bool ok = tb_frame_local_pair(inputs, ^bool{ return allowed(); });
#else
    bool ok = tb_frame_local(0, inputs, ^bool{ return allowed(); });
#endif
    assert(!ok);
    for (unsigned i=0; i<N; ++i) assert(!inputs[i].samples && !inputs[i].length);
    free(inputs);
    return allowed() ? PreviewLocalError : PreviewStopped;
}
"""

SCENARIOS = r"""
static void retry(void) {
    unsigned prior = starts;
    [c togglePreview];
    if (c.localRun) {
        SPIN(!c.localRun);
        assert(starts == prior + 1);
    } else {
        assert(starts == prior && !c.previewing && !c->_played && !c->_previewLink && !c->_previewAck);
        assert([c->_progress.text containsString:@"读取"] && [c->_progress.text containsString:@"稍后"]);
    }
    assert(c->_play.enabled && c->_observe.enabled && c->_run.enabled);
}
static void releaseCalls(bool read) {
    for (unsigned j=0; j<N; ++j) dispatch_semaphore_signal(read ? unblock : cancelRelease);
    SPIN(!(read ? reads : cancels));
}
static void roundTrip(bool releaseReadFirst) {
    blockCalls=true;
    [c togglePreview];
    assert(c.previewing && c.localRun && c->_previewLink);
    for (unsigned j=0; j<N; ++j) take(entered);
    blockCalls=false;
    unsigned prior = starts;
    if (releaseReadFirst) [c togglePreview]; else [c inactive];
    SPIN(!c.localRun);
    for (unsigned j=0; j<N; ++j) take(cancelEntered);
    assert(!c.previewing && !c->_played && c->_play.enabled && !c->_screen.image);
    assert(reads==N && cancels==N);
    NSString *reason=c->_progress.text;
    assert([reason containsString:releaseReadFirst ? @"已停止" : @"离开前台"]);
    retry();
    NSString *notice=c->_progress.text;
    releaseCalls(releaseReadFirst);
    retry();
    if (starts==prior) assert([notice hasPrefix:reason] && [c->_progress.text isEqual:notice]);
    printf("readers=%d firstExit=%s prematureStarts=%u\n",N,releaseReadFirst?"read":"cancel",starts-prior);
    releaseCalls(!releaseReadFirst);
    // IDLE
    prior = starts;
    retry();
    assert(starts==prior+1 && [c->_progress.text containsString:@"解封装"]);
}
int main(void) {
    @autoreleasepool {
        worker=dispatch_queue_create("check.local.drain",DISPATCH_QUEUE_SERIAL);
        entered=dispatch_semaphore_create(0); unblock=dispatch_semaphore_create(0);
        cancelEntered=dispatch_semaphore_create(0); cancelRelease=dispatch_semaphore_create(0);
        c=[Controller new]; c->_jobs=dispatch_group_create(); c->_work=worker;
        c.viewIfLoaded=[Fake new]; w=c.viewIfLoaded.window=[Fake new]; w.windowScene=[Fake new];
        c->_play=[Fake new]; c->_play.configuration=[Fake new]; c->_progress=[Fake new]; c->_screen=[Fake new];
        c->_observe=[Fake new]; c->_textButton=[Fake new]; c->_vtButton=[Fake new]; c->_run=[Fake new];
        c->_play.enabled=c->_observe.enabled=c->_run.enabled=w.isKeyWindow=YES;
        roundTrip(true); roundTrip(false);
        printf("overlappingReadCalls=%u\n", overlaps);
        return overlaps ? 1 : 0;
    }
}
"""


def controller():
    def part(text, first, last):
        start = text.index(first)
        return text[start:text.index(last, start)]

    source = (APP / "Main.m").read_text()
    reader = (READER / "TbFrameLocal27.m").read_text()
    starter = UI["MODEL"].split("static void start(int m)")[0]
    worker = part(starter, "enum { Play,", "// Count worker releases")
    job = part(reader, "@interface TbFrameLocalJob", "#if TB_FRAME_LOCAL_WAKE\nstatic void read_mark")
    job += "#if TB_FRAME_MOTION\n" + part(reader, "static void motion_counts", "static bool read_local(")
    blocked = BLOCKED.replace("// JOB", job).replace("// READER", reader[reader.index("static void cancel("):])
    fields = part(source, "UIButton *_play;", "\n#endif\n}")
    methods = "".join(part(source,a,b) for a,b in (
        ("- (void)cancelPath {","- (void)observeOnce {"),
        ("- (BOOL)deferBusyJob:", "- (void)addTextTo:"),
        ("#if CHECK27_PREVIEW_LOCAL\n- (NSString *)localTitle {","\n#endif\n\n- (void)didReceiveMemoryWarning"),
        ("- (void)inactive {","@end")))
    code = starter.replace(worker, blocked).replace("// FIELDS",fields).replace("// METHODS",methods)
    idle = "SPIN(!tb_frame_local_busy());" if "tb_frame_local_busy(" in reader else ""
    return "#define CHECK27_REPLAY_READER 1\n" + code + SCENARIOS.replace("// IDLE", idle)


@unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
class LocalDrain(unittest.TestCase):
    def test_local_reader_baseline_arm64(self):
        build = runpy.run_path(str(APP / 'preview_build.py'))
        sdk = subprocess.run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
                             capture_output=True, text=True, timeout=10)
        if sdk.returncode:
            self.skipTest('iPhoneOS SDK required')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'reader.o'
            (root / 'MovieFixtures.h').write_text(build['fixture_header'](
                motion=True, reorder=True, movie=True))
            subprocess.run(['xcrun', '--sdk', 'iphoneos', 'clang', '-isysroot', sdk.stdout.strip(),
                            '-target', 'arm64-apple-ios27.0', '-fobjc-arc', '-fblocks', '-O2',
                            '-DCHECK27_PREVIEW=1', '-DCHECK27_PREVIEW_FULL_RES=1',
                            '-Wall', '-Wextra', '-Werror', '-DCHECK27_PREVIEW_LOCAL=1', '-DTB_AV_LOCAL=1',
                            '-DCHECK27_PREVIEW_MOTION=1', '-DTB_FRAME_MOTION=1',
                            '-DCHECK27_PREVIEW_REORDER=1', '-DTB_FRAME_REORDER=1', '-I', root,
                            '-c', READER / 'TbFrameLocal27.m', '-o', out], check=True, timeout=45)
            asm = subprocess.check_output(['xcrun', 'llvm-objdump', '--macho', '--disassemble',
                                           '--no-show-raw-insn', out], timeout=20).decode(errors='replace')
        self.assertIn('_tb_frame_local_busy:', asm)
        # llvm-objdump left-pads the smaller addresses in an unlinked object.
        text = '\n'.join(line.lstrip() for line in asm.splitlines())
        hit = build['DECODER']['FORBIDDEN'].search(text)
        self.assertIsNone(hit, hit.group(0) if hit else '')

    def test_blocked_read_or_cleanup(self):
        # Retain the single-reader control alongside all three foreground pairs.
        for mode in ("single", "local", "motion", "reorder"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                flags = f"#define CHECK27_TEST_PAIR {int(mode != 'single')}\n"
                if mode in ("motion", "reorder"):
                    flags += "#define CHECK27_PREVIEW_MOTION 1\n#define TB_FRAME_MOTION 1\n"
                if mode == "reorder":
                    flags += "#define CHECK27_PREVIEW_REORDER 1\n#define TB_FRAME_REORDER 1\n"
                folder = Path(tmp)
                (folder / "TbFrameLocal27.h").write_bytes((READER / "TbFrameLocal27.h").read_bytes())
                HOST["build_and_replay"](flags + controller(), APP, folder, 1)


if __name__ == "__main__":
    unittest.main()
