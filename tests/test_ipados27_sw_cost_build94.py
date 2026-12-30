# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Verify the real v4 executable against flags serialized by the packer's report."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

T = Path(__file__).resolve().parent
OLD = runpy.run_path(str(T / "test_ipados27_swdecode_asset_wire85.py"))
CAP = runpy.run_path(str(T / "test_ipados27_sw_cost_capture94.py"))
COMPARE = runpy.run_path(str(T / "test_ipados27_compare25.py"))
BUILD, SW = OLD["BUILD"], OLD["SW"]
OPTS = OLD["OPTS"] | dict(cost=True)
WIRE = runpy.run_path(str(SW["TOOL"] / "protocol.py"))


class CostBuild(unittest.TestCase):
    def test_timings_require_the_fixed_asset(self):
        for v in (1, 0, [], None):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | dict(cost=v)))
        for change in ([{k: False} for k in OPTS if k != "cost"] +
                       [dict(hevc_first=True), dict(local_url=True), dict(base_dispatch=True)]):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **OPTS)["cost"], True)
            self.assertNotIn("cost", BUILD["build"](".", **OLD["OPTS"]))

    def test_real_software_progress_and_binary_binding(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        comparison = COMPARE["pair"]
        case = CAP["CostCapture"]()
        case.setUpClass()
        report, _ = case.simulate()
        flags = {k: v for k, v in report.items() if k.startswith("swdecode_") or k == "muted_adsp"}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            base, fixture = BUILD["early_fixture"]()
            movie = root/base
            binary = BUILD["build_executable"](root/"mac", host=True, **OPTS)
            for good in (False, True):
                if good:
                    movie.write_bytes(fixture)
                proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8, env=SW["ENV"])
                self.assertEqual(proc.returncode, 0 if good else 1, (proc.stderr, proc.stdout[-200:]))
                self.assertLessEqual(len(proc.stdout), 4096)
                self.assertLess(len(proc.stdout.splitlines(keepends=True)[-1]), 1200)
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode_stream"](proc.stdout)
                r = WIRE["_validate_progress"](proc.stdout, host=True)
                self.assertEqual((r["version"], r["progress"][0]["step"]), (4, "cost"))
                self.assertEqual(r["status"], "ok" if good else "asset_error")
                self.assertIs(type(r["prep_us"]), int)
                self.assertEqual(len(r["progress"]), 23 if good else 2)
                for clip in r["clips"]:
                    if not good:
                        self.assertIsNone(clip["cost_us"])
                        self.assertIsNone(clip["prefix16_us"])
                        continue
                    self.assertEqual((clip["frames"], clip["checked"]), (30, 93312000))
                    for field, elapsed in (("cost_us", clip["elapsed_us"]),
                                           ("prefix16_us", clip["frame_end_us"][15])):
                        send, receive, verify, thread = clip[field]
                        self.assertLessEqual(send + receive + verify, elapsed)
                        if thread is not None:
                            self.assertLessEqual(thread, elapsed)
            raw = BUILD["build_executable"](root/"device", **OPTS).read_bytes()
            comparison.verify_clips(raw, **OPTS)
            for token in (b'\0cost\0', b'"version":4', b'"prefix16_us"', b'"prep_us"', b'"cost_us"'):
                with self.assertRaises(ValueError):
                    comparison.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            for delta in ({"cost": False}, {"cost": 1}, {"early_asset": False}, {"parts": False}):
                with self.assertRaises(ValueError):
                    comparison.verify_clips(raw, **(OPTS | delta))
            name = comparison.SW
            payload, meta = COMPARE["CompareTests"].addon_fixture(
                {name: 0o755}, **{name: raw, "wifi-bin/" + base: fixture})
            with patch.object(comparison, "code_hash", return_value="5"*40):
                comparison.addon(payload, meta | flags, root)
                for k in ("muted_adsp", "swdecode_early_asset", "swdecode_cost", "swdecode_hd"):
                    with self.assertRaises(ValueError):
                        comparison.addon(payload, meta | flags | {k: False}, root)
