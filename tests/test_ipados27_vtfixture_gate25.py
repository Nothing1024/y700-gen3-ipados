# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A synthetic codec check must be disabled outside the explicit experiment."""
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

BOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOARD / "scripts"))
import tb321fu_ipados27_gate2 as policy
import tb321fu_ipados27_live as live


class FixtureGate(unittest.TestCase):
    def test_image(self):
        features = policy.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        base = tomllib.loads((BOARD / "board.toml").read_text())["os_overrides"]["ipados-27.0.1-24A446"]
        line = " ".join([a for a in base["payload"]["kernel_args"] if not a.startswith("autoreset=")]
                        + features + ["tb-fb=3", "tb-g2=2", "autoreset=95", "tb-live=1", "vt-direct=2", "tb-vf=1"])
        policy.validate_args(line, init=False, features=features, allow_audio=True)
        policy.validate_args(line.replace("tb-vf=1", "tb-vf=2"), init=False, features=features, allow_audio=True)
        for key in ("tb-vf=1", "tb-vf=0", "tb-vf=2"):
            with self.assertRaises(ValueError):
                policy.validate_extra([key])
        for key, replacement in (("tb-live=1", ""), ("tb-vf=1", "tb-vf=0"), ("tb-vf=1", "tb-vf=3"),
                                 ("audio=0", "audio=1"),
                                 ("vt-direct=2", "vt-direct=1"), ("vt-direct=2", ""),
                                 ("autoreset=95", "autoreset=90"), ("tb-g2=2", "tb-g2=1"),
                                 ("tb-vf=1", "tb-vf=1 data-reset=1")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                policy.validate_args(line.replace(key, replacement), init=False, features=features, allow_audio=True)

    def test_sequence(self):
        from tb321fu_ipados27_video import fixture_fields
        self.assertFalse(live.complete_fixture({}))
        self.assertTrue(live.complete_fixture({'fixture': fixture_fields([1, 1, 0, 0] * 2)}))
        self.assertFalse(live.complete_fixture({'fixture': fixture_fields([1, 1, 0, 0] + [1, 0, 1, 0])}))
        opts = dict(seconds=95, av_marker_stats=True, av_local=True, vt_sequence=True)
        live.check_probe_mode("av", dict(t=45, version=5), opts)
        with self.assertRaises(ValueError):
            live.check_probe_mode("av", dict(t=45, version=4), opts)
        good = [30, 30, 0, 0] * 2
        self.assertTrue(live.complete_sequence({"sequence": good}))
        for bad in (None, [], good[:-1], good[:-1]+[False], [29, 29, 0, 0]+good[4:],
                    good[:4]+[30, 29, 1, 0], good[:4]+[30, 29, 0, 1]):
            self.assertFalse(live.complete_sequence({"sequence": bad}))

    def test_kernel(self):
        source = r'''
#include <stdint.h>
#include <assert.h>
#include <string.h>
static int missing = -1, changed = -1, calls;
static bool reset;
static bool PE_parse_boot_argn(const char *key, void *out, int n) {
    const char *keys[] = {"tb-vf","tb-live","tb-g2","autoreset","vt-direct","vt-paravirt","tb321fu-iris33","audio"};
    const unsigned values[] = {MODE,1,2,95,2,1,1,0};
    assert(n == 4);
    for (int i=0;i<8;i++) if (!strcmp(key,keys[i])) {
        if (i == missing) return false;
        *(unsigned *)out = values[i] ^ (i == changed);
        return true;
    }
    assert(!strcmp(key,"data-reset"));
    return reset;
}
#if defined(TB321FU_VT_SEQUENCE)
extern "C" void tb321fu_vt_sequence_enable() { calls++; }
#else
extern "C" void tb321fu_vt_fixture_enable() { calls++; }
#endif
#include "Tb321fuVtFixtureGate.inc"
int main() {
    for (missing=0; missing<8; missing++) tb321fu_vt_fixture_arm();
    for (changed=0; changed<8; changed++) tb321fu_vt_fixture_arm();
    reset=true;
    tb321fu_vt_fixture_arm();
    assert(!tb321fu_vt_fixture_armed() && !calls);
    reset=false;
    tb321fu_vt_fixture_arm();
    assert(tb321fu_vt_fixture_armed() && calls == 1);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "vtgate"
            for flags in (["-DMODE=1"], ["-DMODE=2", "-DTB321FU_VT_SEQUENCE=1"]):
                subprocess.run(["clang++", "-std=c++17", "-Wall", "-Werror", *flags, "-I", BOARD / "package/iris33",
                                "-x", "c++", "-", "-o", exe], input=source.encode(), check=True)
                subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
