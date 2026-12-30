# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check Check27's original-size bitmap and fail-before-handoff semantics in RAM."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
BUILD = runpy.run_path(str(APP / "preview_build.py"))
CHECK = r"""
#import "Preview.h"
#include <assert.h>
int main(void) {
    @autoreleasepool {
        NSProcessInfo *p = NSProcessInfo.processInfo;
        double end = p.systemUptime + PreviewSeconds;
        CheckAllowed allowed = ^BOOL {
            return p.systemUptime < end && p.thermalState < NSProcessInfoThermalStateSerious;
        };
        __block unsigned seen = 0;
        PreviewStatus status = RunPreview(allowed, ^BOOL(unsigned c, unsigned n, CGImageRef image) {
            assert(c == seen / 30 && n == seen % 30);
            assert(CGImageGetWidth(image) == 1280 && CGImageGetHeight(image) == 720);
            assert(CGImageGetBytesPerRow(image) == 5120);
            ++seen;
            return seen != CANCEL_AFTER;
        });
        return allowed() && status == EXPECT_STATUS && seen == EXPECT_COUNT ? 0 : 1;
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and (BUILD["LAB"] / "decoder-macosx/receipt.json").exists(),
                     "requires a local verified macOS decoder cache and SDK")
class Preview720(unittest.TestCase):
    def test_full_size_and_rejection(self):
        cache = BUILD["host_cache"]()
        reference = runpy.run_path(str(BUILD["FRAME_TOOL"] / "protocol.py"))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as temp:
            t = Path(temp)
            (t / "Fixtures.h").write_text(BUILD["DECODER"]["header"]())
            (t / "Consumer.m").write_text(CHECK)
            for table, n, status, count in ((None, 0, "PreviewOK", 60),
                                             (None, 46, "PreviewStopped", 46),
                                             ("FULL_RGBA_FRAME", 0, "PreviewFrameError", 0),
                                             ("FULL_RGBA_FRAME", 45, "PreviewFrameError", 45),
                                             ("FULL_RGBA_PREFIX", 59, "PreviewFrameError", 59)):
                with self.subTest(table=table, n=n, status=status):
                    header = BUILD["preview_checks"]()
                    if table:
                        key = "previewCRC" if table == "FULL_RGBA_FRAME" else "previewPrefix"
                        value = reference[table][n // 30][n % 30 + int(key == "previewPrefix")]
                        before, rest = header.split(key, 1)
                        old = f"0x{value:08x}u"
                        self.assertEqual(rest.split("};", 1)[0].count(old), 1)
                        header = before + key + rest.replace(old, f"0x{value^1:08x}u", 1)
                    (t / "Preview720Checks.h").write_text(header)
                    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                                    "-fmodules-cache-path=" + str(t / "Modules"), "-Wall", "-Wextra", "-Werror",
                                    "-Os", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-DCHECK27_PREVIEW=1", "-DCHECK27_PREVIEW_FULL_RES=1",
                                    "-DEXPECT_STATUS=" + status, f"-DEXPECT_COUNT={count}",
                                    f"-DCANCEL_AFTER={0 if table else n}",
                                    "-I", t, "-I", APP, "-I", cache, "-I", cache / BUILD["RELEASE"],
                                    t / "Consumer.m", APP / "Preview.m", *(cache / a for a in BUILD["ARCHIVES"]),
                                    "-lz", "-o", t / "Check"], env=env, timeout=60, check=True)
                    subprocess.run([t / "Check"], env=env, timeout=8, check=True)


if __name__ == "__main__":
    unittest.main()
