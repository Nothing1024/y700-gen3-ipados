# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the fixed file precheck, all frames and package checks for the v9 comparison."""
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

T = Path(__file__).resolve().parent
BASE = runpy.run_path(str(T / "test_ipados27_sw_cost_build94.py"))
CAP = runpy.run_path(str(T / "test_ipados27_sw_asset_pixels_binding111.py"))
BUILD, SW, WIRE, COMPARE = (BASE[k] for k in ("BUILD", "SW", "WIRE", "COMPARE"))
OPTS = dict.fromkeys((*CAP["STEPS"], "asset_pixels"), True)


class AssetImages111(unittest.TestCase):
    def test_only_fixed_asset_and_parts(self):
        invalid = [dict(asset_pixels=v) for v in (0, 1, "", [], None)]
        invalid += [{key: v} for key in CAP["STEPS"] for v in (1, False)]
        invalid += [{key: v} for key in CAP["OTHER"] for v in (True, 0)]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **OPTS)["asset_pixels"], True)
            self.assertNotIn("asset_pixels", BUILD["build"](".", **dict.fromkeys(CAP["STEPS"], True)))

    def test_executable_and_bundled_payload(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{s}-neon/receipt.json").exists()
                                      for s in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        case = CAP["AssetPixelBinding"]()
        case.setUpClass()
        meta, _ = case.simulate()
        pair = COMPARE["pair"]
        flags = {k: v for k, v in meta.items() if k.startswith("swdecode_") or k == "muted_adsp"}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = BUILD["build_executable"](root/"host", host=True, **OPTS)
            raw = BUILD["build_executable"](root/"device", **OPTS).read_bytes()
            name, movie = BUILD["early_fixture"]()
            self.assertEqual((name, movie), (pair.HD_ASSET_NAME, pair.hd_asset()))
            fixture_path = root / name

            def invoke(status):
                proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8,
                                      env=SW["ENV"], cwd=root)
                self.assertEqual(proc.returncode, status, (proc.stderr, proc.stdout[-1050:]))
                return proc.stdout

            for data in (None, movie[:-1], movie[:-1] + bytes([movie[-1] ^ 1])):
                if data is not None:
                    fixture_path.write_bytes(data)
                result = WIRE["_validate_progress"](invoke(1), host=True)
                self.assertEqual((result["status"], result["ok"], result["version"]),
                                 ("asset_error", False, 9))
                self.assertEqual([p["step"] for p in result["progress"]], ["pxasset", "gate"])
                self.assertEqual([item["stage"] for item in result["clips"]], ["skipped", "skipped"])
            fixture_path.write_bytes(movie)
            stream = invoke(0)
            lines = stream.splitlines(keepends=True)
            self.assertLessEqual(len(stream), 4096)
            self.assertEqual(len(lines), 24)
            self.assertLess(len(lines[-1]), 1200)
            with self.assertRaises(ValueError):
                WIRE["parse_swdecode_stream"](stream)
            row = WIRE["_validate_progress"](stream, host=True)
            self.assertEqual((row["version"], row["progress"][0]["step"], row["status"], row["ok"]),
                             (9, "pxasset", "ok", True))
            terminal = json.loads(lines[-1])
            for i, clip in enumerate(row["clips"]):
                self.assertEqual(WIRE["pixels_to_wire"](clip), terminal["clips"][i])
                self.assertEqual((clip["codec"], clip["frames"], clip["checked"], clip["crc32"]),
                                 (264+i, 30, 93312000, WIRE["HD_PREFIX"][i][30]))
                self.assertEqual(clip["rgb_crc32"], (0xb862e2cc, 0x4e3d7a83)[i])
                rgb = clip["rgb_end_us"]
                self.assertEqual(len(rgb), 30)
                last = 0
                for y, x in zip(clip["frame_end_us"], rgb, strict=True):
                    self.assertTrue(last < y < x <= clip["elapsed_us"])
                    last = x
            pair.verify_clips(raw, **OPTS)
            with self.assertRaises(ValueError):
                pair.verify_clips(raw, **dict.fromkeys((*CAP["V8"]["PARTS"], "pixels"), True))
            tokens = (b"\0pxasset\0", b"TB321FU_SW_PIXELS_110\0", b"TB321FU_SW_ASSET_PIXELS_111\0",
                      b'"version":9', b'"rgb36":"', b'"rgb_crc32":', b'"ends36":"', b'asset_error\0')
            for token in tokens:
                self.assertEqual(raw.count(token), 1)
                with self.subTest(missing=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            for token in (*tokens[:3], b'\0pixels\0', b'\0asset\0', b'"version":8'):
                with self.subTest(extra=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw + token, **OPTS)
            self.assertIn(b"AVFoundation.framework/", raw)
            self.assertIn(b"CoreGraphics.framework/", raw)
            path = "wifi-bin/" + name
            payload, fixture = COMPARE["CompareTests"].addon_fixture(
                {pair.SW: 0o755, path: 0o644}, **{pair.SW: raw, path: movie})
            with patch.object(pair, "code_hash", return_value="5"*40):
                pair.addon(payload, fixture | flags, root)
                for key in ("swdecode_asset_pixels", "swdecode_early_asset", "swdecode_parts", "muted_adsp"):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pair.addon(payload, fixture | flags | {key: False}, root)


if __name__ == "__main__":
    unittest.main()
