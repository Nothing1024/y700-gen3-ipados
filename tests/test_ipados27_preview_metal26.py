# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offscreen Check27 preview, one in-flight strip, failure and lifetime checks."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
BUILD = runpy.run_path(str(APP / "preview_build.py"))
CASES = r"""
#import "PreviewMetal.h"
#import <QuartzCore/QuartzCore.h>
#include <assert.h>
#include <stdatomic.h>
#include <unistd.h>

enum Scenario { Normal, NoGPU, BuildLate, SubmitLate, CancelLate, FailedCommand };
static _Atomic int mode;
static _Atomic unsigned submitted;
static dispatch_semaphore_t delayed;
static void (^releaseLater)(void);
static void hold(void (^done)(void)) {
    assert(!releaseLater);
    releaseLater = [done copy];
    dispatch_semaphore_signal(delayed);
}
#import "InstrumentedMetal.m"

static BOOL available(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}

static void late(enum Scenario scenario) {
    mode = scenario;
    submitted = 0;
    delayed = dispatch_semaphore_create(0);
    __weak PreviewMetal *owner;
    __weak NSMutableData *image;
    CheckAllowed active = ^BOOL { return available() && !(mode == CancelLate && submitted); };
    @autoreleasepool {
        PreviewMetal *gpu = [PreviewMetal new];
        owner = gpu;
        double start = CACurrentMediaTime();
        double end = start + (mode == BuildLate ? .12 : PreviewSeconds);
        PreviewStatus init = [gpu prepareUntil:end allowed:active];
        if (mode == BuildLate) {
            assert(init == PreviewMetalTimeout && !submitted);
            assert(CACurrentMediaTime() - start < .6);
        } else {
            assert(init == PreviewOK);
            static uint8_t sample[1280*720*3/2];
            uint8_t *planes[] = {sample, sample+1280*720, sample+1280*720*5/4};
            int strides[] = {1280,640,640};
            NSMutableData *pixels = [[NSMutableData alloc] initWithLength:PreviewBytes];
            image = pixels;
            start = CACurrentMediaTime();
            PreviewStatus result = [gpu convert:pixels planes:planes strides:strides allowed:active];
            assert(result == (mode == CancelLate ? PreviewStopped : PreviewMetalTimeout));
            assert(CACurrentMediaTime() - start < (mode == CancelLate ? .15 : .6));
            assert([gpu convert:pixels planes:planes strides:strides allowed:active] == PreviewMetalUnavailable);
            assert(submitted == 1);
        }
        assert([gpu prepareUntil:end allowed:active] == PreviewMetalUnavailable);
    }
    assert(dispatch_semaphore_wait(delayed, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)) == 0);
    @autoreleasepool {
        assert(owner && (mode == BuildLate || image));
    }
    // Keep the handler itself alive past completion, as a driver may do.
    @autoreleasepool { releaseLater(); }
    assert(!owner && !image);
    releaseLater = nil;
    delayed = nil;
}

static PreviewStatus consume(unsigned limit, unsigned expected) {
    __block unsigned count = 0;
    CheckAllowed active = ^BOOL { return available(); };
    PreviewStatus result = RunPreview(active, ^BOOL(unsigned c, unsigned n, CGImageRef image) {
        assert(c == count/30 && n == count%30 && image);
        assert(CGImageGetWidth(image)==1280 && CGImageGetHeight(image)==720);
        return ++count != limit;
    });
    assert(count == expected);
    return result;
}

int main(void) {
    alarm(12);
    @autoreleasepool {
        assert(NSThread.isMainThread);
        assert(consume(0, 0) == PreviewMetalUnavailable);
    }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            assert(!NSThread.isMainThread && available());
            mode = NoGPU;
            assert(consume(0, 0) == PreviewMetalUnavailable && !submitted);
            mode = FailedCommand;
            assert(consume(0, 0) == PreviewMetalError && submitted == 1);
            late(BuildLate);
            late(SubmitLate);
            late(CancelLate);
            mode = Normal;
            submitted = 0;
            assert(consume(1, 1) == PreviewStopped && submitted == 4);
            submitted = 0;
            assert(consume(0, EXPECT_FRAMES) == EXPECT_RESULT);
            assert(submitted == 4*(EXPECT_FRAMES + (EXPECT_RESULT != PreviewOK)));
        }
        exit(0);
    });
    dispatch_main();
}
"""


def instrument():
    # Hold only a private test copy's final completion notifications. The device,
    # shaders, queue, data, commands and calls to commit remain real on the Mac.
    source = (APP / "PreviewMetal.m").read_text()
    before, middle, after = source.split("[fence complete];")
    source = (before + "if (mode == BuildLate) hold(^{ [fence complete]; }); else [fence complete];" +
              middle + "if (mode == SubmitLate || mode == CancelLate) hold(^{ [fence complete]; }); "
              "else [fence complete];" + after)
    return (source.replace("= MTLCreateSystemDefaultDevice();", "= mode == NoGPU ? nil : MTLCreateSystemDefaultDevice();")
            .replace("[cmd commit];", "[cmd commit]; ++submitted;")
            .replace("if (cmd.status !=", "if (mode == FailedCommand || cmd.status !="))


class MetalPreview(unittest.TestCase):
    def test_requires_full_resolution(self):
        p = subprocess.run([sys.executable, "-B", APP / "verify.py", "--preview-metal"],
                           capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, 2)
        self.assertIn("--preview-metal requires --preview-full-res", p.stderr)

    @unittest.skipUnless(sys.platform == "darwin" and (BUILD["LAB"] / "decoder-macosx/receipt.json").exists(),
                         "requires Mac Metal, Xcode and the verified local macOS decoder cache")
    def test_real_commands_and_late_completion(self):
        cache = BUILD["host_cache"]()
        ref = runpy.run_path(str(BUILD["FRAME_TOOL"] / "protocol.py"))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            t = Path(folder)
            BUILD["preview_shader"](t, "macosx")
            (t / "InstrumentedMetal.m").write_text(instrument())
            (t / "Consumer.m").write_text(CASES)
            (t / "Fixtures.h").write_text(BUILD["DECODER"]["header"]())
            for table, index in ((None, 60), ("FULL_RGBA_FRAME", 45), ("FULL_RGBA_PREFIX", 59)):
                with self.subTest(table=table):
                    header = BUILD["preview_checks"]()
                    if table:
                        value = ref[table][index // 30][index % 30 + int(table.endswith("PREFIX"))]
                        old = f"0x{value:08x}u"
                        self.assertEqual(header.count(old), 1)
                        header = header.replace(old, f"0x{value^1:08x}u", 1)
                    (t / "Preview720Checks.h").write_text(header)
                    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                                    "-fmodules-cache-path=" + str(t / "Modules"), "-Wall", "-Wextra", "-Werror",
                                    "-Os", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-DCHECK27_PREVIEW=1", "-DCHECK27_PREVIEW_FULL_RES=1", "-DCHECK27_PREVIEW_METAL=1",
                                    "-DEXPECT_RESULT=" + ("PreviewFrameError" if table else "PreviewOK"),
                                    f"-DEXPECT_FRAMES={index}", "-I", t, "-I", APP, "-I", cache, "-I", cache / BUILD["RELEASE"],
                                    t / "Consumer.m", APP / "Preview.m", *(cache / a for a in BUILD["ARCHIVES"]),
                                    "-lz", "-o", t / "Check"], env=env, timeout=60, check=True)
                    subprocess.run([t / "Check"], env=env, timeout=14, check=True)


if __name__ == "__main__":
    unittest.main()
