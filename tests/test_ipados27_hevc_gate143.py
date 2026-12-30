# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Cross-check the HEVC experiment switch on the host and the board."""
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

BOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOARD / "scripts"))
import tb321fu_ipados27_gate2 as gate


class LabGate(unittest.TestCase):
    def test_managed_only(self):
        for x in ("tb-hc143", "tb-hc143=0", "tb-hc143=1", "tb-hc143=2"):
            with self.subTest(extra=x), self.assertRaises(ValueError):
                gate.validate_extra([x], allow_audio=True)

    def test_payload(self):
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        payload = tomllib.loads((BOARD / "board.toml").read_text())["os_overrides"]["ipados-27.0.1-24A446"]["payload"]
        keys = [a for a in payload["kernel_args"] if not a.startswith("autoreset=")]
        args = keys + features + ["autoreset=95", "tb-live=1", "tb-g2=2", "tb-fb=3"]
        mode = "tb-hc143=1"

        def validate(tokens, init=False):
            gate.validate_args(" ".join(tokens), init=init, features=features, allow_audio=True)

        validate(args)
        validate(args + [mode])
        with self.assertRaises(ValueError):
            validate(args + [mode, "data-reset=1"], True)
        for key in gate.HEVC_MAIN_REQUIRED:
            extra = args + [mode]
            with self.subTest(duplicate=key), self.assertRaises(ValueError):
                validate(extra + [key])
            with self.subTest(value=key), self.assertRaises(ValueError):
                validate([x if x != key else key.partition("=")[0] + "=7" for x in extra])
            if key != mode:
                with self.subTest(omit=key), self.assertRaises(ValueError):
                    validate([x for x in extra if x != key])
        for key in gate.HEVC_MAIN_EXCLUDE:
            for val in (0, 1, 2):
                with self.subTest(conflict=key, value=val), self.assertRaises(ValueError):
                    validate(args + [mode, f"{key}={val}"])

    def test_cpp_predicate(self):
        code = r"""
#include <cstring>
#include <cstdio>
#include <cstdlib>
static int count;
static const char **tokens;
static bool PE_parse_boot_argn(const char *key, void *dest, int size) {
    if (size != sizeof(unsigned)) std::abort();
    auto n = std::strlen(key);
    for (int i = 1; i < count; ++i) {
        const auto a = tokens[i];
        if (!std::strncmp(a, key, n) && a[n] == '=') {
            *static_cast<unsigned *>(dest) = unsigned(std::strtoul(a + n + 1, nullptr, 10));
            return true;
        }
    }
    return false;
}
#include "Tb321fuHevcMain143.inc"
int main(int argc, const char **argv) {
    count = argc;
    tokens = argv;
    std::puts(tb321fu_hevc_main_lab() ? "on" : "off");
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "gate"
            subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I",
                            BOARD / "package/iris33", "-x", "c++", "-", "-o", exe],
                           input=code, text=True, check=True)

            def on(words):
                out = subprocess.check_output([exe, *words], text=True)
                self.assertIn(out, ("on\n", "off\n"))
                return out == "on\n"

            required = list(gate.HEVC_MAIN_REQUIRED)
            self.assertTrue(on(required))
            self.assertTrue(on(["tb-rp=1", *reversed(required)]))
            for token in required:
                with self.subTest(required=token):
                    self.assertFalse(on([k for k in required if k != token]))
                    self.assertFalse(on([k if k != token else k.split("=")[0] + "=3" + k.split("=")[1]
                                         for k in required]))
            for name in gate.HEVC_MAIN_EXCLUDE:
                with self.subTest(conflict=name):
                    self.assertFalse(on([*required, name + "=0"]))
                    self.assertFalse(on([*required, name + "=1"]))


if __name__ == "__main__":
    unittest.main()
