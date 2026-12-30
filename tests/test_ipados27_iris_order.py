# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host replay of the two AV1 input paths in the real TB321FU VtHost."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

BOARD = Path(__file__).resolve().parents[1]
SOURCE = BOARD / ".cache/QcomIris-work/kernel/VtHost.cpp"
BUILDER = BOARD / "scripts/build-tb321fu-ipados27.py"


def extract(source):
    def section(start, end):
        i = source.index(start)
        return source[i:source.index(end, i)]

    return (
        section("// Scan AV1 low-overhead", "// The avcC or hvcC") +
        section("void clearReplay(Session *s)", "void forgetStartMessage") +
        "int submit(Session *s, Atom sdat, Bytes &result) {\n" +
        section("    const uint32_t capacity = sdat.size", "    IOLockLock(s->lock);") +
        "    const bool sync = true; const int64_t frame = 111, ptsUs = 3;\n" +
        section("    // Kept for a start again:", "    s->inputs[s->inputHead++") +
        """
        result.assign(bytes, bytes + at);
        IOFree(bytes, capacity);
        return 0;
        }
        """
    )


@unittest.skipUnless(SOURCE.is_file(), "requires the staged TB321FU QcomIris driver")
class IrisAV1Tests(unittest.TestCase):
    def test_queue_and_replay(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            builder = BUILDER.read_text()
            start = builder.index("iris_vt_patch =")
            block = builder[start:builder.index("for src in (", start)]
            args = {"IRIS_WORK": SOURCE.parents[1], "KITS": BOARD / "package", "IRIS_OUT": output, "fixture_flags": (),
                    "run": lambda cmd: subprocess.run(cmd, env=env, check=True)}
            exec(block, args)
            (output / "staged.inc").write_text(extract(args["iris_vt_src"].read_text()))
            exe = output / "test-order"
            subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", output,
                            BOARD / "tests/test-ipados27-iris-order.cpp", "-o", exe], env=env, check=True)
            subprocess.run([exe], env=env, check=True)


if __name__ == "__main__":
    unittest.main()
