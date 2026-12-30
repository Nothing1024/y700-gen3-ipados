# SPDX-License-Identifier: BSD-2-Clause-Patent
"""CoreVideo-only BGRA controls, independent of the CV report encoder."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-cv27"
SMOKE = r"""
    #include "MetalControl26.h"
    #include "MetalControl26.h"
    #include <stdio.h>
    int main(void) {
        int32_t out[8];
        tb_cv26_metal_control(out);
        for (unsigned i = 0; i < 8; ++i) printf("%d\n", out[i]);
        return 0;
    }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
class MetalControls(unittest.TestCase):
    def build(self, code, *, ios=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output = Path(tmp.name) / ("main.o" if ios else "main")
        flags = (["-target", "arm64e-apple-ios27.0", "-c"] if ios else
                 ["-framework", "CoreFoundation", "-framework", "CoreVideo"])
        subprocess.run(["xcrun", "--sdk", "iphoneos" if ios else "macosx", "clang",
                        "-O2", "-Wall", "-Wextra", "-Werror", "-I", HERE, "-x", "c", "-",
                        *flags, "-o", output], input=code, text=True, check=True,
                       env={k: v for k, v in os.environ.items() if k != "SDKROOT"})
        return output

    def test_host(self):
        data = subprocess.check_output([self.build(SMOKE)], timeout=10)
        result = list(map(int, data.split()))
        # Metal compatibility alone does not require a specific backing store.
        self.assertIn(result[2], (0, 1))
        self.assertEqual(result, [0, 1, result[2], 1, 0, 1, 1, 1])

    def test_arm64e_imports(self):
        if subprocess.call(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
            self.skipTest("requires the iPhoneOS SDK")
        obj = self.build(SMOKE, ios=True)
        symbols = subprocess.check_output(["xcrun", "nm", "-u", obj], text=True)
        self.assertIn("_CVPixelBufferGetIOSurface", symbols)
        self.assertIn("_kCVPixelBufferMetalCompatibilityKey", symbols)
        self.assertNotRegex(symbols, r"\b_(?:MTL|IOSurface)")

    def test_independent_results_and_cleanup(self):
        harness = r"""
        #include <CoreVideo/CoreVideo.h>
        #include <CoreVideo/CVPixelBufferIOSurface.h>
        #include <assert.h>
        #include <string.h>

        static int dict, fail_dict, calls, live, fail_buffer;
        static int64_t token;
        #define BUFFER ((CVPixelBufferRef)&token)
        static CVReturn create(CFAllocatorRef a, size_t w, size_t h, OSType fmt,
                               CFDictionaryRef attrs, CVPixelBufferRef *out) {
            assert(!a && w == 64 && h == 64 && fmt == kCVPixelFormatType_32BGRA);
            assert(!live && out && !*out && attrs);
            assert(CFDictionaryGetValue(attrs, kCVPixelBufferMetalCompatibilityKey) == kCFBooleanTrue);
            CFDictionaryRef empty = CFDictionaryGetValue(attrs, kCVPixelBufferIOSurfacePropertiesKey);
            int second = fail_dict == 1 || calls != 0;
            assert(CFDictionaryGetCount(attrs) == 1 + second);
            assert(second ? (empty && CFDictionaryGetCount(empty) == 0) : empty == NULL);
            ++calls;
            if (calls == fail_buffer) return kCVReturnAllocationFailed;
            *out = BUFFER;
            live = 1;
            return 0;
        }
        static void release(CVPixelBufferRef pb) {
            assert(live && pb == BUFFER);
            live = 0;
        }
        #define CFDictionaryCreate(...) (++dict == fail_dict ? NULL : CFDictionaryCreate(__VA_ARGS__))
        #define CVPixelBufferCreate create
        #define CVPixelBufferRelease release
        #define CVPixelBufferGetIOSurface(pb) (dict == 1 ? NULL : (IOSurfaceRef)(pb))
        #define CVPixelBufferGetWidth(pb) 64
        #define CVPixelBufferGetHeight(pb) 64
        #define CVPixelBufferGetPixelFormatType(pb) kCVPixelFormatType_32BGRA
        #define CVPixelBufferGetPlaneCount(pb) (dict == 1 ? 0 : 2)
        #include "MetalControl26.h"

        int main(void) {
            const int32_t plain[] = {0, 1, 0, 1}, planar[] = {0, 1, 1, 0};
            const int32_t failed[] = {kCVReturnAllocationFailed, 0, 0, 0};
            const int32_t skipped[] = {INT32_MIN, 0, 0, 0};
            for (int test = 0; test <= 5; ++test) {
                int32_t guarded[10];
                for (int i = 0; i < 10; ++i) guarded[i] = 123;
                dict = calls = 0;
                fail_dict = test <= 3 ? test : 0;
                fail_buffer = test - 3;
                tb_cv26_metal_control(guarded + 1);
                assert(guarded[0] == 123 && guarded[9] == 123 && !live);
                assert(calls == (fail_dict ? 1 : 2));
                const int32_t *a = fail_dict == 1 ? skipped : fail_buffer == 1 ? failed : plain;
                const int32_t *b = fail_dict >= 2 ? skipped : fail_buffer == 2 ? failed : planar;
                assert(!memcmp(guarded + 1, a, sizeof(plain)));
                assert(!memcmp(guarded + 5, b, sizeof(plain)));
            }
            return 0;
        }
        """
        subprocess.run([self.build(harness)], timeout=10, check=True)


if __name__ == "__main__":
    unittest.main()
