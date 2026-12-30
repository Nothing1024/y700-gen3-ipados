# SPDX-License-Identifier: BSD-2-Clause-Patent
"""CPU-only regression for the two pinned one-B motion movies."""
from pathlib import Path
import json
import platform
import runpy
import subprocess
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent / "tools"
FRAME = TOOLS / "tb321fu-frame27"
REORDER = runpy.run_path(str(FRAME / "reorder.py"))
LIB = runpy.run_path(str(TOOLS / "tb321fu-swdecode27/build.py"))


def function(source, name):
    pos = source.index("static bool " + name + "(")
    return source[pos:source.index("\n}", pos) + 2] + "\n"


class ReorderedDecode(unittest.TestCase):
    def test_clock(self):
        expected = (0, *(x for even in range(2, 30, 2) for x in (even, even-1)), 29)
        self.assertEqual(tuple(REORDER["PTS"]), expected)
        self.assertEqual(tuple(REORDER["DTS"]), tuple(range(-1, 29)))
        self.assertEqual(len(REORDER["fixtures"]()), 2)

    def test_real_decoder(self):
        cache = LIB["LAB"] / "decoder-macosx-neon"
        if (platform.system() != "Darwin" or platform.machine() != "arm64" or
                not (cache / "receipt.json").is_file()):
            self.skipTest("Requires macOS arm64 and the verified local NEON cache")
        LIB["verify_config"](cache, neon=True)
        self.assertEqual(json.loads((cache / "receipt.json").read_bytes()),
                         LIB["receipt"](cache, neon=True, host=True))
        c = (FRAME / "TbFrame27.c").read_text()
        ref = function(c, "neon_only") + function(c, "verify")
        rows = json.loads((FRAME / "reorder/checks.json").read_bytes())
        ref += "static const unsigned nvRef[2][31] = {\n"
        ref += "".join("{" + ",".join(f"{n}u" for n in row["nvPrefix"]) + "},\n" for row in rows)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "DecodeReference.h").write_text(ref + "};\n")
            (work / "Fixtures.h").write_text(REORDER["header"]())
            (work / "Timing.h").write_text(REORDER["timing_header"]())
            exe = work / "test"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", *LIB["target_flags"](True, True),
                            "-O2", "-Wall", "-Wextra", "-Werror", "-fno-autolink", "-Wl,-dead_strip",
                            "-I", work, "-I", FRAME, "-I", cache, "-I", cache / LIB["RELEASE"],
                            TESTS / "tb321fu_frame_reorder_decode26.c",
                            *(cache / x for x in LIB["ARCHIVES"]), "-lz", "-o", exe],
                           check=True, timeout=45)
            LIB["audit_neon"](exe, True)
            subprocess.run([exe], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
