# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise real v6 binaries and the packaged software mode without device access."""
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

T = Path(__file__).resolve().parent
BASE = runpy.run_path(str(T / "test_ipados27_sw_cores_build95.py"))
CAPTURE = runpy.run_path(str(T / "test_ipados27_sw_color_binding104.py"))
BUILD, SW, WIRE = (BASE[k] for k in ("BUILD", "SW", "WIRE"))
OPTS = BASE["OPTS"] | dict(color=True)


class FullSizeFirstImages(unittest.TestCase):
    def test_requires_explicit_checkpoints(self):
        for change in [dict(color=v) for v in (1, 0, [], None)] + [
                {key: False} for key in OPTS if key != "color" and OPTS[key] is True] + [
                dict(cores=1), dict(hevc_first=True), dict(base_dispatch=True), dict(local_url=True)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **OPTS)["color"], True)
            self.assertNotIn("color", BUILD["build"](".", **BASE["OPTS"]))

    def test_image_and_progress(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{s}-neon/receipt.json").exists()
                                      for s in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        case = CAPTURE["ColorBinding"]()
        case.setUpClass()
        report, _ = case.simulate()
        pair = BASE["BASE"]["COMPARE"]["pair"]
        flags = {k: v for k, v in report.items() if k.startswith("swdecode_") or k == "muted_adsp"}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            name, fixture = BUILD["early_fixture"]()
            binary = BUILD["build_executable"](root/"host", host=True, **OPTS)
            for loaded in (False, True):
                if loaded:
                    (root/name).write_bytes(fixture)
                proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8, env=SW["ENV"])
                raw = proc.stdout
                self.assertEqual(proc.returncode, 0 if loaded else 1, (proc.stderr, raw[-700:]))
                self.assertLessEqual(len(raw), 4096)
                self.assertLess(len(raw.splitlines(keepends=True)[-1]), 1200)
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode_stream"](raw)
                row = WIRE["_validate_progress"](raw, host=True)
                self.assertEqual((row["version"], row["progress"][0]["step"]), (6, "color"))
                self.assertEqual(row["status"], "ok" if loaded else "asset_error")
                self.assertRegex(row["cores"], r"^[0-7?]{12}$" if loaded else r"^\.{12}$")
                terminal = json.loads(raw.splitlines()[-1])
                for index, clip in enumerate(row["clips"]):
                    self.assertEqual(terminal["clips"][index], WIRE["color_to_wire"](clip))
                    self.assertEqual((clip["frames"], clip["checked"]), (30, 93312000) if loaded else (0, 0))
                    if loaded:
                        crc = (0x96f3bfd6, 0x39f46def)[index]
                        self.assertEqual(clip["rgba"][:2], ["ok", crc])
                        self.assertTrue(0 < clip["rgba"][2] <= clip["frame_end_us"][1] - clip["frame_end_us"][0])
                    else:
                        self.assertIsNone(clip["rgba"])
            raw = BUILD["build_executable"](root/"device", **OPTS).read_bytes()
            pair.verify_clips(raw, **OPTS)
            for token in (b'color\0', b'"version":6', b'"cores":"%s"', b'_pthread_cpu_number_np',
                          b'TB321FU_SW_COLOR_104\0', b'"frame_end_hex":"', b'"rgba":', b'"cost_us"'):
                self.assertIn(token, raw)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            for opts in ({"cores": False}, {"color": 1}, {"color": False}, {"cost": False}, {"parts": False}):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    pair.verify_clips(raw, **(OPTS | opts))
            payload, meta = BASE["BASE"]["COMPARE"]["CompareTests"].addon_fixture(
                {pair.SW: 0o755}, **{pair.SW: raw, "wifi-bin/" + name: fixture})
            with patch.object(pair, "code_hash", return_value="5"*40):
                pair.addon(payload, meta | flags, root)
                for key in ("swdecode_color", "swdecode_cores", "swdecode_cost", "swdecode_hd", "muted_adsp"):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pair.addon(payload, meta | flags | {key: False}, root)
