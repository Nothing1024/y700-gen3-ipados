# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the optional AVC asset, the decoder, and the first progress row."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PARTS = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_parts70.py")))
SW = PARTS["SW"]
BUILD = SW["BUILD"]
OPTS = dict(neon=True, hd=True, progress=True, alloc=True, footprint=True, parts=True, early_asset=True)
FLAG = "--swdecode-early-asset"


class EarlyFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = PARTS["Parts"]()
        cls.case.setUpClass()
        cls.gates = cls.case.gates
        cls.gate = cls.gates.pack["gate"]

    def test_build_dependencies(self):
        for v in (0, 1, None, "yes"):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | dict(early_asset=v)))
        for key in OPTS.keys() - {"early_asset"}:
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | {key: False}))
        for key in ("hevc_first", "base_dispatch"):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | {key: True}))
        cli = subprocess.run([sys.executable, "-B", SW["TOOL"] / "build.py", "--host",
                              "--early-asset", "--output", "unused"], capture_output=True, timeout=8)
        self.assertNotEqual(cli.returncode, 0)
        self.assertIn(b"--early-asset requires --parts", cli.stderr)
        for enabled in (False, True):
            with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
                args = BUILD["build"](".", **(OPTS | dict(early_asset=enabled)))
                self.assertIs(args.get("early_asset"), True if enabled else None)

    def test_path_and_bytes(self):
        filename, blob = BUILD["early_fixture"]()
        self.assertEqual(filename, self.gate.HD_ASSET_NAME)
        self.assertEqual(blob, self.gate.hd_asset())
        with TemporaryDirectory() as name:
            root = Path(name)
            ref = root / "tools" / "tb321fu-swdecode27" / "hd" / filename
            ref.parent.mkdir(parents=True)
            with patch.dict(self.gate.hd_asset.__globals__, __file__=str(root/"scripts"/"gate.py")):
                with self.assertRaises(ValueError):
                    self.gate.hd_asset()
                for bad in (blob[1:], blob+b"x", blob[:-1]+bytes([blob[-1]^1])):
                    ref.write_bytes(bad)
                    with self.assertRaises(ValueError):
                        self.gate.hd_asset()
                ref.write_bytes(blob)
                self.assertEqual(self.gate.hd_asset(), blob)
                ref.rename(root/"matching")
                ref.symlink_to(root/"matching")
                with self.assertRaises(ValueError):
                    self.gate.hd_asset()

    def test_pack_and_image(self):
        flags = PARTS["flags"]
        argv = [*PARTS["CLI"]["BASE"], "--swdecode-probe", *flags, FLAG]
        for name in [*flags, "--muted", "--live-only", "--swdecode-probe"]:
            self.gates.reject([k for k in argv if k != name])
        for name in ("--swdecode-base-dispatch", "--swdecode-hevc-first"):
            self.gates.reject([*argv, name])
        stage = self.gates.pack["stage_live_tools"]
        before, legacy, old = self.gates.simulate(*flags, kind="swdecode")
        fixture = self.gate.hd_asset()
        with patch.object(self.gate, "hd_asset", return_value=fixture) as load:
            built, report, now = self.gates.simulate(*flags, FLAG, kind="swdecode")
            load.assert_called_once()
        self.assertEqual(report["variants"], legacy["variants"])
        self.assertEqual(built, before | dict(early_asset=True))
        self.assertNotIn("swdecode_early_asset", old)
        self.assertEqual(now, old | dict(swdecode_early_asset=True))
        file = "wifi-bin/" + self.gate.HD_ASSET_NAME
        self.assertEqual([n for n in report["addon_files"] if n.endswith(".mp4")], [file])
        for bad in (0, 1, None, "yes"):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(swdecode_early_asset=bad))
            with self.assertRaises(ValueError):
                stage([], None, video=False, swdecode_early_asset=bad)
        for key in flags:
            with self.assertRaises(ValueError):
                self.gates.options(report | {key[2:].replace("-", "_"): False})
        for bad in (legacy["addon_files"], report["addon_files"]+[file], report["addon_files"]+["extra.MP4"]):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(addon_files=bad))
        for stale in (file, "anything.MP4", "wifi-bin/tb321fu-av27-stale"):
            with self.assertRaisesRegex(ValueError, "pre-existing"):
                stage([(stale, 0o644, b"")], None, video=False, swdecode=True,
                      **{"swdecode_"+k:v for k,v in OPTS.items()})
        for mode, cfg, wrong in (("parts", old, now), ("asset", now, old)):
            rows = PARTS["marks"]()
            rows[0]["step"] = mode
            for end in (1, 2, 3, len(rows)):
                p = PARTS["parse"](PARTS["raw"](rows[:end]))
                self.gates.live.check_probe_mode("swdecode", p, cfg)
                with self.assertRaises(ValueError):
                    self.gates.live.check_probe_mode("swdecode", p, wrong)

    def test_native_rejects_modified_input(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        with patch.object(sys, "path", [str(SW["TOOL"].parents[1]/"scripts"), *sys.path]):
            import tb321fu_ipados27_compare as comparison
        with TemporaryDirectory() as folder:
            root = Path(folder)
            filename, movie = BUILD["early_fixture"]()
            path = root/filename
            binary = BUILD["build_executable"](root/"mac", host=True, **OPTS)

            def invoke(ok):
                proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8, env=SW["ENV"])
                self.assertEqual(proc.returncode == 0, ok, (proc.stderr, proc.stdout[-200:]))
                self.assertLessEqual(len(proc.stdout), 4096)
                r = PARTS["WIRE"]["_validate_progress"](proc.stdout, host=True)
                self.assertIs(r["ok"], ok)
                self.assertEqual(r["progress"][0]["step"], "asset")
                if not ok:
                    self.assertEqual(r["status"], "asset_error")
                    self.assertEqual([x["step"] for x in r["progress"]], ["asset","gate"])
                    self.assertEqual([x["stage"] for x in r["clips"]], ["skipped"]*2)
                return r

            invoke(False)
            path.write_bytes(movie[:-1])
            invoke(False)
            path.write_bytes(movie[:128]+bytes([movie[128]^1])+movie[129:])
            invoke(False)
            path.write_bytes(movie)
            path.rename(root/"source")
            path.symlink_to(root/"source")
            invoke(False)
            path.unlink()
            path.write_bytes(movie)
            r = invoke(True)
            self.assertEqual([c["checked"] for c in r["clips"]], [93312000]*2)
            self.assertEqual([c["frames"] for c in r["clips"]], [30]*2)
            self.assertEqual(len(r["progress"]), 23)
            code = BUILD["build_executable"](root/"device", **OPTS)
            b = code.read_bytes()
            comparison.verify_clips(b, **OPTS)
            for bad in (dict(early_asset=False), dict(parts=False), dict(early_asset=1)):
                with self.assertRaises(ValueError):
                    comparison.verify_clips(b, **(OPTS | bad))
            with self.assertRaises(ValueError):
                comparison.verify_clips(b.replace(movie, bytes(len(movie))), **OPTS)
            symbols = subprocess.check_output(["xcrun","nm","-u",code])
            for name in (b"_VTDecompressionSessionCreate", b"_task_for_pid", b"_AVPlayer", b"_IOSurfaceCreate"):
                self.assertNotIn(name, symbols)


if __name__ == "__main__":
    unittest.main()
