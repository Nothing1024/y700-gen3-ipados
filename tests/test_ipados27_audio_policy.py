# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline checks for TB321FU's iPadOS 27 startup and boot-argument gates."""
import ast
import itertools
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
PACKAGE = ROOT / "package"
sys.path.insert(0, str(SCRIPTS))
import tb321fu_ipados27_gate2 as gate


def assignment(filename, name):
    """Read the packer or builder without executing its top-level build steps."""
    tree = ast.parse((SCRIPTS / filename).read_text())
    value, = (node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == name for t in node.targets))
    return value


class AudioPolicyTests(unittest.TestCase):
    def test_no_adsp_or_audio_start_in_ipados_probe(self):
        # Both shared workers default to enabled. Omitting their boot args alone
        # would allow amp setup before any audio client starts playback.
        builder = "build-tb321fu-ipados27.py"
        source = assignment(builder, "probe_src").right.value
        self.assertEqual(source, "Tb321fuLegacyDisplay27.cpp")
        compile_call = assignment(builder, "probe_obj")
        self.assertEqual(compile_call.args[0].id, "probe_src")
        extra, = (kw.value for kw in compile_call.keywords if kw.arg == "extra")
        defines = [node.value for node in extra.elts if isinstance(node, ast.Constant)
                   and node.value.startswith(("-D", "-U"))]
        self.assertIn("-DTB321FU_IPADOS27=1", defines)
        # Preprocessing only. Elide XNU includes so no SDK, target kernel,
        # runtime files, build outputs or attached tablet are required.
        code = re.sub(r"(?m)^\s*#\s*include\b.*$", "", (PACKAGE / source).read_text())
        expanded = subprocess.run(
            ["clang++", "-E", "-P", "-x", "c++", *defines, "-"],
            input=code, text=True, capture_output=True, check=True,
            env={k: v for k, v in os.environ.items() if k != "SDKROOT"},
        ).stdout
        self.assertIn(gate.SILENT_KERNEL.decode("ascii"), expanded)
        self.assertIn("native_legacy_display_late_probe", expanded)
        # Exclude weak prototypes. Even taking a worker's address to launch it
        # indirectly would be a regression.
        active = re.sub(r'extern "C" void tb321fu_(?:audio|adsp)_start\(void\)[^;]*;', "", expanded)
        self.assertNotRegex(active, r"\btb321fu_(?:audio|adsp)_start\b")

    def test_gate1_probe_has_no_audio_options(self):
        args = assignment("pack-tb321fu-ipados27-gate1.py", "gate1_args")
        for item in args.elts:
            if isinstance(item, ast.JoinedStr):
                self.assertEqual(item.values[0].value, "autoreset=")
                continue
            self.assertNotRegex(ast.literal_eval(item), r"(?:^|\s)(?:audio|adsp)(?:[-=]|$)")

    def test_every_audio_option_is_rejected_by_both_gate2_checks(self):
        keys = set()
        for filename in ("Tb321fuAdsp.cpp", "Tb321fuAudio.cpp"):
            keys.update(re.findall(r'PE_parse_boot_argn\(\s*"((?:audio|adsp)[^"]*)"',
                                   (PACKAGE / filename).read_text()))
        self.assertTrue({"audio", "adsp", "audio-pa", "audio-mic"} <= keys)
        config = tomllib.loads((ROOT / "board.toml").read_text())
        base = config["os_overrides"]["ipados-27.0.1-24A446"]["payload"]["kernel_args"]
        overrides = [key + suffix for key in sorted(keys) for suffix in ("", "=0", "=1", "=2")]
        for arg in overrides:
            with self.subTest(extra=arg), self.assertRaises(ValueError):
                gate.validate_extra([arg])
        # Keep space for each override so the boot line length guard cannot
        # conceal a missing sound-policy check.
        required = set(gate.REQUIRED) | {"autoreset"}
        short = [arg for arg in base if arg.partition("=")[0] in required]
        for init, wifi, bt, iris in itertools.product((False, True), repeat=4):
            flags = gate.feature_args(wifi=wifi, bluetooth=bt, iris=iris)
            common = flags + (["data-reset=1"] if init else [])
            gate.validate_args(" ".join(base + common), init=init, features=flags)
            line = " ".join(short + common)
            gate.validate_args(line, init=init, features=flags)
            for arg in overrides:
                self.assertLessEqual(len(line) + 1 + len(arg), 1000)
                with self.subTest(init=init, flags=flags, arg=arg), self.assertRaises(ValueError):
                    gate.validate_args(line + " " + arg, init=init, features=flags)


if __name__ == "__main__":
    unittest.main()
