# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check27 foreground BGRA controls in isolation from video and Metal submission."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
class ForegroundControls(unittest.TestCase):
    def test_order_attributes_results_and_stop(self):
        harness = r"""
        #import "Checks.h"
        #import <CoreVideo/CoreVideo.h>
        #import <IOSurface/IOSurfaceRef.h>
        #import <Metal/Metal.h>
        #include <assert.h>

        enum { Ordinary, FirstFails, SecondFails, BothFail, NoSurface, BadLayout, StopAfterFirst };
        static unsigned scenario, attempts, regular;
        static CVPixelBufferRef live;

        static CVReturn create(CFAllocatorRef a, size_t w, size_t h, OSType fmt,
                               CFDictionaryRef attrs, CVPixelBufferRef *out) {
            assert(!a && w == 64 && h == 64 && out && !*out && !live);
            CFDictionaryRef empty = attrs ? CFDictionaryGetValue(attrs, kCVPixelBufferIOSurfacePropertiesKey) : NULL;
            if (empty) assert(CFDictionaryGetCount(empty) == 0);
            if (regular < 4) {
                assert(fmt == (regular < 2 ? kCVPixelFormatType_32BGRA : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange));
                assert((regular & 1) ? empty && CFDictionaryGetCount(attrs) == 1 : !attrs);
                ++regular;
                return CVPixelBufferCreate(a, w, h, fmt, attrs, out);
            }
            assert(fmt == kCVPixelFormatType_32BGRA && attrs && attempts < 2);
            assert(CFDictionaryGetValue(attrs, kCVPixelBufferMetalCompatibilityKey) == kCFBooleanTrue);
            assert(CFDictionaryGetCount(attrs) == 1 + attempts && !!empty == attempts);
            ++attempts;
            if (scenario == BothFail || (scenario == FirstFails && attempts == 1) ||
                (scenario == SecondFails && attempts == 2)) return kCVReturnAllocationFailed;
            CVReturn rc = CVPixelBufferCreate(a, scenario == BadLayout ? 32 : w, h, fmt, NULL, out);
            assert(!rc && *out);
            live = *out;
            return rc;
        }
        static IOSurfaceRef surface(CVPixelBufferRef pb) {
            if (!live) return CVPixelBufferGetIOSurface(pb);
            assert(pb == live);
            // Only the presence bit is observed. No object is dereferenced here.
            return attempts == 2 && scenario != NoSurface ? (IOSurfaceRef)pb : NULL;
        }
        static void release(CFTypeRef value) {
            if (value == live) live = NULL;
            CFRelease(value);
        }
        #define CVPixelBufferCreate create
        #define CVPixelBufferGetIOSurface surface
        #define CFRelease release
        #import "Checks.m"

        void CheckVideo(unsigned row, BOOL hevc, CheckAllowed allowed, CheckResult result) {
            (void)row; (void)hevc; (void)result;
            assert(!allowed());
        }
        int main(void) {
            @autoreleasepool {
                assert(BaseCheckCount == 8 && MetalControlCount == 2 && CheckCount == 10);
                for (scenario = Ordinary; scenario <= StopAfterFirst; ++scenario) {
                    regular = attempts = 0;
                    __block unsigned count = 0;
                    unsigned limit = scenario == StopAfterFirst ? 6 : 7;
                    RunChecks(^BOOL{ return count < limit; }, ^(unsigned row, NSString *text, BOOL ok) {
                        unsigned index = count++;
                        if (index < 5) {
                            assert(row == index && ok);
                            return;
                        }
                        assert(row == index + 3 && index < limit);
                        BOOL second = row == 9;
                        BOOL failed = scenario == BothFail || scenario == (second ? SecondFails : FirstFails);
                        BOOL backed = second && !failed && scenario != NoSurface;
                        BOOL layout = !failed && scenario != BadLayout;
                        NSString *expected = [NSString stringWithFormat:@"返回 %d，缓冲 %d，IOSurface %d，布局 %d",
                            failed ? kCVReturnAllocationFailed : 0, !failed, backed, layout];
                        assert([text isEqualToString:expected] && ok == (layout && (!second || backed)));
                    });
                    assert(!live && regular == 4 && count == limit && attempts == limit - 5);
                }
            }
            return 0;
        }
        """
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "foreground"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fmodules",
                            "-fmodules-cache-path=" + tmp + "/Modules", "-Wall", "-Wextra", "-Werror",
                            "-O2", "-I", HERE, "-x", "objective-c", "-", "-o", binary],
                           input=harness, text=True, check=True, env=env, timeout=90)
            subprocess.run([binary], check=True, timeout=10, env=env)


if __name__ == "__main__":
    unittest.main()
