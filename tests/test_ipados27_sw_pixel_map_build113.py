# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build both per-frame CPU observation modes, execute on Mac and verify real SDK payloads."""
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
BASE = runpy.run_path(str(TESTS / "test_ipados27_sw_cost_build94.py"))
CAP = runpy.run_path(str(TESTS / "test_ipados27_sw_pixel_map_binding113.py"))
BUILD, SW, WIRE, COMPARE = (BASE[k] for k in ("BUILD", "SW", "WIRE", "COMPARE"))
OPTS = dict.fromkeys((*CAP['QOS']['STEPS'], 'pixel_map'), True)
NONE = [-1, 0, -1, -1, -1, -1, -1, -1, -1, -1]


class PixelMapBuild(unittest.TestCase):
    def test_options(self):
        bad = [{key: v} for key in CAP["QOS"]["STEPS"] for v in (1, False)]
        bad += [{key: v} for key in ("pixel_qos", "pixel_user", "pixel_map") for v in (0, "", [], None, 1)]
        bad += [{key: v} for key in CAP["QOS"]["CAP"]["OTHER"] for v in (True, 0)]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | {"pixel_user": True} | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            for user in (False, True):
                got = BUILD["build"](".", **OPTS, pixel_user=user)
                self.assertIs(got["pixel_qos"], True)
                self.assertIs(got["pixel_map"], True)
                self.assertEqual("pixel_user" in got, user)
            old = BUILD["build"](".", **dict(OPTS, pixel_map=False))
            self.assertNotIn("pixel_map", old)
            self.assertIs(old["pixel_qos"], True)
            self.assertNotIn("pixel_user", old)

    def test_build_keep(self):
        self.run_mode(False)

    def test_build_user(self):
        self.run_mode(True)

    def run_mode(self, user):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{s}-neon/receipt.json").exists()
                                      for s in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        case = CAP["PixelMapBinding"]()
        case.setUpClass()
        meta, _ = case.simulate(user)
        pair = COMPARE["pair"]
        flags = {k: v for k, v in meta.items() if k.startswith("swdecode_") or k == "muted_adsp"}
        step = "pxmove" if user else "pxstay"
        opts = dict(OPTS, pixel_user=user)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = BUILD["build_executable"](root/"host", host=True, **opts)
            raw = BUILD["build_executable"](root/"device", **opts).read_bytes()
            name, movie = BUILD["early_fixture"]()
            self.assertEqual((name, movie), (pair.HD_ASSET_NAME, pair.hd_asset()))

            def invoke(status):
                p = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8,
                                   env=SW["ENV"], cwd=root)
                self.assertEqual(p.returncode, status, (p.stderr, p.stdout[-1199:]))
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode_stream"](p.stdout)
                self.assertLessEqual(len(p.stdout), 4096)
                lines = p.stdout.splitlines(keepends=True)
                self.assertLess(len(lines[-1]), 1200)
                result = WIRE["_validate_progress"](p.stdout, host=True)
                self.assertEqual((result["version"], result["progress"][0]["step"]), (11, step))
                self.assertEqual(result["qos"], json.loads(lines[-1])["qos"])
                self.assertEqual(result["core"], json.loads(lines[-1])["core"])
                return result

            missing = invoke(1)
            self.assertEqual((missing["status"], missing["qos"]), ("asset_error", NONE))
            self.assertEqual(missing["core"], "."*60)
            self.assertEqual([c["stage"] for c in missing["clips"]], ["skipped", "skipped"])
            (root / name).write_bytes(movie)
            record = invoke(0)
            self.assertTrue(record["ok"])
            self.assertEqual(len(record["progress"]), 23)
            original, offset, during, after, *observed = record["qos"]
            self.assertTrue(-15 <= offset <= 0)
            self.assertEqual((during, after), (25, original or 9) if user else (original, original))
            self.assertRegex(record["core"], r"^[0-7?]{60}$")
            for i, clip in enumerate(record["clips"]):
                self.assertEqual((clip["codec"], clip["stage"], clip["frames"], clip["checked"]),
                                 (264+i, "ok", 30, 93312000))
                self.assertEqual(clip["crc32"], WIRE["HD_PREFIX"][i][30])
                self.assertEqual(clip["rgb_crc32"], (0xb862e2cc, 0x4e3d7a83)[i])
                self.assertEqual(len(clip["rgb_end_us"]), 30)
                thread, first, last = observed[3*i:3*i+3]
                self.assertTrue(-1 <= thread <= clip["elapsed_us"])
                self.assertTrue(first in range(-1, 8) and last in range(-1, 8))

            pair.verify_clips(raw, **opts)
            for other in (dict(pixel_map=False), dict(pixel_user=not user), dict(pixel_user=False, pixel_qos=False)):
                with self.assertRaises(ValueError):
                    pair.verify_clips(raw, **(opts | other))
            self.assertEqual(raw.count(b"\0"+step.encode()+b"\0"), 1)
            self.assertEqual(raw.count(b"TB321FU_SW_PIXEL_USER_112\0"), int(user))
            self.assertEqual(b"_pthread_set_qos_class_self_np" in raw, user)
            for token in (b"TB321FU_SW_PIXEL_MAP_113\0", b',"core":"%s"',
                          b"TB321FU_SW_PIXEL_QOS_112\0", b'"version":11', b'qos_error\0',
                          b',"qos":[', b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np'):
                self.assertIn(token, raw)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **opts)
            path = "wifi-bin/" + name
            blob, fixed = COMPARE["CompareTests"].addon_fixture(
                {pair.SW: 0o755, path: 0o644}, **{pair.SW: raw, path: movie})
            with patch.object(pair, "code_hash", return_value="5"*40):
                pair.addon(blob, fixed | flags, root)
                for delta in ({"swdecode_pixel_map": False}, {"swdecode_pixel_qos": False}, {"swdecode_pixel_user": not user},
                              {"swdecode_asset_pixels": False}, {"muted_adsp": False}):
                    with self.subTest(delta=delta), self.assertRaises(ValueError):
                        pair.addon(blob, fixed | flags | delta, root)


if __name__ == "__main__":
    unittest.main()
