# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the board's actual display wake entry points with fake fence progress."""
import ast
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


BOARD = Path(__file__).resolve().parents[1]
PACKAGE = BOARD / "package"
SCRIPT = BOARD / "scripts" / "build-tb321fu-adreno750.py"
FLAG = "-DTB321FU_GPU_WAKE_24A446=1"

STUBS = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>

// Keep the signatures used by NativeLegacyDisplay and NativeAdrenoPublish.
extern "C" void native_adreno_register_display_wake(void (*)(void *), void *);
extern "C" void native_adreno_arm_display_watch(uint32_t, uint32_t, uint32_t, bool);
extern "C" void native_adreno_disarm_display_watch(void);
extern "C" void native_legacy_display_gpu_wake(void);
unsigned events, reads, retired;
bool known = true, signalDuringRead = false;
void fire(void *context) { assert(context == &events); ++events; }
void IOSleep(unsigned) { assert(false); }
extern "C" bool nt01_hwsched_fences(uint32_t *sub, uint32_t *ret) {
    ++reads;
    *sub = 100;
    *ret = retired;
    if (signalDuringRead) native_legacy_display_gpu_wake();
    return known;
}
#ifdef TB321FU_GPU_WAKE_TEST
unsigned profile = 4, seconds = 600, hz = 120;
bool PE_parse_boot_argn(const char *key, unsigned *out, unsigned) {
    if (!strcmp(key, "tb321fu-desktop")) *out = profile;
    else if (!strcmp(key, "tb321fu-capture-sec")) *out = seconds;
    else if (!strcmp(key, "vsync")) *out = hz;
    else return false;
    return true;
}
#endif
"""

SCENARIOS = r"""
int main() {
    auto arm = [](uint32_t target) { native_adreno_arm_display_watch(0, 0, target, false); };
#ifdef TB321FU_GPU_WAKE_TEST
    for (auto value : {&profile, &seconds, &hz}) {
        --*value;
        native_adreno_register_display_wake(fire, &events);
        arm(1);
        native_legacy_display_gpu_wake();
        assert(!reads && !events);
        ++*value;
    }
#endif
    native_adreno_register_display_wake(fire, &events);
    retired = 7;
    native_legacy_display_gpu_wake();  // after the original query, before registration
    arm(7);
#if defined(TB321FU_GPU_WAKE_24A446) || defined(TB321FU_GPU_WAKE_TEST)
    assert(events == 1 && reads == 1);
    native_legacy_display_gpu_wake();
    assert(events == 1);
    arm(8);
    assert(events == 1 && reads == 2);
    retired = 8;
    native_legacy_display_gpu_wake();
    native_legacy_display_gpu_wake();
    assert(events == 2 && reads == 2);
    retired = 9;
    signalDuringRead = true;
    arm(9);
    signalDuringRead = false;
    assert(events == 3 && reads == 3);
    known = false;
    arm(9);
    assert(events == 3 && reads == 4);
    native_adreno_disarm_display_watch();
    native_legacy_display_gpu_wake();
    known = true;
    native_adreno_arm_display_watch(1, 2, 9, true);
    assert(events == 3 && reads == 4);  // no global guess for surface fences
    native_legacy_display_gpu_wake();
    assert(events == 4);
    arm(10);
    native_legacy_display_gpu_wake();  // unrelated notification, normal query still pending
    assert(events == 5 && reads == 5);
    retired = 10;
    arm(10);
    assert(events == 6 && reads == 6);
#else
    assert(!reads && !events);
    native_legacy_display_gpu_wake();
    assert(events == 1 && !reads);
#endif
    unsigned delivered = events, queries = reads;
    native_adreno_register_display_wake(nullptr, nullptr);
    arm(10);
    native_legacy_display_gpu_wake();
    assert(events == delivered && reads == queries);
}
"""


class GpuWakeTests(unittest.TestCase):
    def test_build_selection(self):
        # The rest of the build script requires a staged kernel tree.
        tree = ast.parse(SCRIPT.read_text())
        target = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name == "is_ipados27_target")
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "main")
        select = next(node for node in main.body if isinstance(node, ast.If) and FLAG in ast.unparse(node))
        code = compile(ast.Module(body=[target, select], type_ignores=[]), str(SCRIPT), "exec")
        for arch, build, platform, expected in (
            ("arm64e", "24A446", "ios", [FLAG]),
            ("arm64e", "26C5035r", "macosx", []),
            ("arm64", "21H461", "ios", []),
            ("arm64e", "24A446", "macosx", []),
            ("arm64", "24A446", "ios", []),
            ("arm64e", "24A447", "ios", []),
        ):
            with self.subTest(arch=arch, build=build, platform=platform), patch.dict(
                os.environ, UNIXNU_XNU_ARCH=arch, UNIXNU_IPSW_BUILD=build, UNIXNU_XNU_TARGET=platform
            ):
                ctx = {"os": os, "glue_flags": []}
                exec(code, ctx)
                self.assertEqual(ctx["glue_flags"], expected)

    def test_wake_entry_points(self):
        glue = (PACKAGE / "Tb321fuGpuGlue.cpp").read_text()
        preamble = glue.split('#include "Tb321fuGpuTrace.inc"', 1)[1].split("struct processor;", 1)[0]
        start = glue.index("namespace {", glue.index('extern "C" bool native_adreno_fences_detail('))
        hooks = glue[start:glue.index("bool native_adreno_surface_fence(", start)] + "}\n"
        source = "#include <initializer_list>\n" + STUBS + preamble + hooks + SCENARIOS
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as tmp:
            for flags in ([FLAG], ["-DTB321FU_GPU_WAKE_TEST=1"], []):
                with self.subTest(flags=flags):
                    subprocess.run(
                        [env.get("CXX", "clang++"), "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                         "-I", str(PACKAGE), *flags, "-x", "c++", "-", "-o", "wake"],
                        input=source, text=True, cwd=tmp, env=env, check=True,
                    )
                    subprocess.run(["./wake"], cwd=tmp, env=env, check=True)


if __name__ == "__main__":
    unittest.main()
