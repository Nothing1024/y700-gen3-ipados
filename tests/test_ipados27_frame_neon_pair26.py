# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v14 and v15 compare NEON loops on every verified frame in their respective pipelines."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

V9 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_notify26.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE = (V9[k] for k in "APPLE BUILD ENV LAB TOOL WIRE".split())
OPTIONS = dict(V9["OPTIONS"], neon_pair=True)
ROWS = dict(V9["OPTIONS"], full_res=True, stripes=True, single=True, row_pair=True)


class NeonPair(unittest.TestCase):
    def test_rows_require_striped_single_only(self):
        for key in ROWS:
            if key != "row_pair":
                with self.subTest(key=key), self.assertRaises(ValueError):
                    BUILD["build_executable"](None, **(ROWS | {key: False}))
        for change in (dict(neon_pair=True), dict(color_pair=True), dict(row_pair=1), dict(row_pair=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(ROWS | change))

    def test_mode_requires_v9_and_excludes_other_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "unused"
            for key in V9["OPTIONS"]:
                with self.subTest(missing=key), self.assertRaises(ValueError):
                    BUILD["build"](output, **dict(OPTIONS, **{key: False}))
            for key in ("color_pair", "full_res", "stripes", "single"):
                with self.subTest(exclude=key), self.assertRaises(ValueError):
                    BUILD["build"](output, **dict(OPTIONS, **{key: True}))
            for bad in (0, 1, None, "true"):
                with self.subTest(flag=bad), self.assertRaises(ValueError):
                    BUILD["build"](output, **dict(OPTIONS, neon_pair=bad))
            self.assertFalse(output.exists())

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iOS cache")
    def test_unsigned_arm64e(self):
        d, work = BUILD["DECODER"], LAB/"decoder-iphoneos-neon"
        d["verify_config"](work, neon=True)
        self.assertEqual(json.loads((work/"receipt.json").read_bytes()), d["receipt"](work, neon=True))
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            (temp/"Fixtures.h").write_text(d["header"]())
            (temp/"FrameRefs.h").write_text(BUILD["frame_references"]())
            BUILD["SHADER"](temp, "iphoneos", ENV)
            obj, exe = temp/"frame.o", temp/"frame14"
            flags = [f"-DTB_FRAME_{k}=1" for k in
                     ("PROGRESS", "DEFERRED", "COMPACT", "ALL", "PROFILE", "PAIR", "POLL", "NOTIFY", "NEON_PAIR")]
            cc = ["xcrun", "--sdk", "iphoneos", "clang", *d["target_flags"](False, True), *flags,
                  "-O2", "-Wall", "-Wextra", "-Werror", "-fno-autolink", "-fobjc-arc",
                  "-I", temp, "-I", work, "-I", work/d["RELEASE"]]
            subprocess.run([*cc, "-c", TOOL/"TbFrame27.c", "-o", obj], env=ENV, check=True, timeout=45)
            subprocess.run([*cc, obj, TOOL/"TbFrameMetal27.m", *(work/x for x in d["ARCHIVES"]), "-lz",
                            "-Wl,-dead_strip", "-Wl,-dead_strip_dylibs", "-Wl,-no_adhoc_codesign",
                            "-o", exe], env=ENV, check=True, timeout=45)
            d["audit_neon"](exe, False)
            self.assertNotIn("LC_CODE_SIGNATURE", d["run"](["xcrun", "otool", "-l", exe]))
            # Inspect the C object alone to exclude unrelated decoder instructions.
            asm = d["run"](["xcrun", "llvm-objdump", "--macho", "--disassemble", "--no-show-raw-insn", obj])
            for mnemonic in ("\tsqrshrun.4h", "\tsqrshrun2.8h", "\tsrsra.8h"):
                self.assertGreaterEqual(asm.count(mnemonic), 3, mnemonic)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_mac_order_crc_and_incomplete_pairs(self):
        self.check_mac_pair(OPTIONS)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_full_size_order_crc_and_incomplete_pairs(self):
        self.check_mac_pair(ROWS)

    def check_mac_pair(self, options):
        original_size = options.get("row_pair", False)
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            builder = BUILD["build_executable"]
            exe = builder(temp/"real", host=True, **options)
            data = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            self.assertLessEqual(len(data), 4096)
            obj = WIRE["_parse_stream"](data, host=True)
            self.assertTrue(obj["ok"])
            self.assertIs(obj["row_pair" if original_size else "neon_pair"], True)
            self.assertEqual(obj["version"], 15 if original_size else 14)
            expected = WIRE["STEPS_V13"] if original_size else V9["STEPS"]
            self.assertEqual([json.loads(s)["step"] for s in data.splitlines()[:-1]], list(expected))
            if original_size:
                self.assertNotIn("baseline", obj)
                self.assertNotIn("neon_pair", obj)
                self.assertEqual([r["notify_calls"] for r in obj["clips"]], [120,120])
            for group in (("clips",) if original_size else ("clips", "baseline")):
                self.assertEqual([r["checked"] for r in obj[group]], [110592000 if original_size else 27648000]*2)
                sums = [0x4bd8b28b,0x5add4727] if original_size else [0xeaec0d4d,0xbbee3db5]
                self.assertEqual([r["readback_crc32"] for r in obj[group]], sums)
                self.assertEqual([r["source_crc32"] for r in obj[group]], sums)
            # Faults live only in this disposable Mac copy. Exercise both orders and both guards.
            src = (TOOL/"TbFrame27.c").read_text()
            for old, new in (
                ("unsigned neon = first ^ pass;", """unsigned neon = first ^ pass;
        if (neon != (index + pick + pass) % 2) abort();
        int fault = atoi(getenv("NEON_FAULT"));"""),
                ("crc = crc32(crc, rows, WorkRows*Row);", """if ((fault==1 && !neon && !index && !pick && !y) ||
                (fault==2 && neon && index==1 && pick==29 && y==Height-WorkRows))
                rows[WorkRows*Row-1] ^= 1;
            crc = crc32(crc, rows, WorkRows*Row);"""),
                ("if (time[neon] < 1000)", """if (fault==3 && !index && pick==1 && !pass) workEnd=0;
        if (fault==4 && index==1 && pick==1 && pass) workEnd=0;
        if (time[neon] < 1000)""")):
                self.assertEqual(src.count(old), 1)
                src = src.replace(old, new)
            (temp/"TbFrame27.c").write_text(src)
            for name in ("TbFrameMetal27.h", "TbFrameMetal27.m", "protocol.py"):
                shutil.copyfile(TOOL/name, temp/name)
            with patch.dict(builder.__globals__, HERE=temp):
                bad = builder(temp/"fault", host=True, **options)
            for case, i, n, why in ((1,0,0,"convert"), (2,1,29,"convert"), (3,0,1,"timeout"), (4,1,1,"timeout")):
                run = subprocess.run([bad, "--host-test"], env=dict(ENV, NEON_FAULT=str(case)),
                                     timeout=10, capture_output=True)
                self.assertEqual(run.returncode, 1)
                result = WIRE["_parse_stream"](run.stdout, host=True)
                row = result["clips"][i]
                self.assertEqual((result["status"], row["packed"], row["failed_frame"]), (why, n, n))
                self.assertTrue(all(not c["drawn"] for c in result["clips"]+result.get("baseline", [])))
                if n == 1:
                    self.assertEqual([x > 0 for x in result["color_us"][i][:4]], [not i, not i, bool(i), bool(i)])


if __name__ == "__main__":
    unittest.main()
