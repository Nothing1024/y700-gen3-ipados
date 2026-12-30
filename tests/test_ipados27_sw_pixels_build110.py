# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Execute the fixed offscreen control and verify the two SDK targets separately."""
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

T = Path(__file__).resolve().parent
BASE = runpy.run_path(str(T / "test_ipados27_sw_cost_build94.py"))
CAP = runpy.run_path(str(T / "test_ipados27_sw_pixels_binding110.py"))
BUILD, SW, WIRE, COMPARE = (BASE[k] for k in ("BUILD", "SW", "WIRE", "COMPARE"))
OPTS = dict.fromkeys((*CAP["PARTS"], "pixels"), True)


class AllImages110(unittest.TestCase):
    def test_plain_parts_are_required(self):
        invalid = [dict(pixels=v) for v in (0, 1, "", [], None)]
        invalid += [{key: v} for key in CAP["PARTS"] for v in (1, False)]
        invalid += [{key: v} for key in CAP["OTHER"] for v in (True, 0)]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **OPTS)["pixels"], True)
            self.assertNotIn("pixels", BUILD["build"](".", **dict.fromkeys(CAP["PARTS"], True)))

    def test_references_shared_with_player(self):
        hd = runpy.run_path(str(SW["TOOL"] / "hd.py"))
        app = SW["TOOL"].parent / "tb321fu-check27"
        player = runpy.run_path(str(app / "hd_build.py"))
        headers = BUILD["pixel_headers"](hd)
        self.assertEqual(headers, {"TbColor720.h": (app / "TbColor720.h").read_bytes(),
                                   "HDColorChecks.h": player["color_checks"](hd)})
        for change in ({"CHECKS": "0"*64}, {"_movies": lambda: reversed(list(hd["_movies"]()))}):
            with self.assertRaises(ValueError):
                BUILD["pixel_headers"]({**hd, **change})

    def test_executable_and_bundled_payload(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{s}-neon/receipt.json").exists()
                                      for s in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        case = CAP["PixelBinding"]()
        case.setUpClass()
        meta, _ = case.simulate()
        pair = COMPARE["pair"]
        flags = {k: v for k, v in meta.items() if k.startswith("swdecode_") or k == "muted_adsp"}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            def reject_asset():
                raise AssertionError("pure software check must use only its own pair")
            with patch.dict(BUILD["build_executable"].__globals__, early_fixture=reject_asset):
                binary = BUILD["build_executable"](root/"host", host=True, **OPTS)
                raw = BUILD["build_executable"](root/"device", **OPTS).read_bytes()
            proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8,
                                  env=SW["ENV"], cwd=root)
            self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout[-1050:]))
            stream = proc.stdout
            lines = stream.splitlines(keepends=True)
            self.assertLessEqual(len(stream), 4096)
            self.assertEqual(len(lines), 24)
            self.assertLess(len(lines[-1]), 1200)
            with self.assertRaises(ValueError):
                WIRE["parse_swdecode_stream"](stream)
            row = WIRE["_validate_progress"](stream, host=True)
            self.assertEqual((row["version"], row["progress"][0]["step"], row["status"], row["ok"]),
                             (8, "pixels", "ok", True))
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
            for token in (b"\0pixels\0", b"TB321FU_SW_PIXELS_110\0", b'"version":8', b'"rgb36":"',
                          b'"rgb_crc32":', b'"ends36":"'):
                self.assertEqual(raw.count(token), 1)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            for token in (b"TB321FU_SW_PIXELS_110\0", b'\0pixels\0', b'"rgb36":"', b'"rgb_crc32":'):
                with self.subTest(extra=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw + token, **OPTS)
            self.assertNotIn(b"AVFoundation.framework/", raw)
            self.assertIn(b"CoreGraphics.framework/", raw)
            payload, fixture = COMPARE["CompareTests"].addon_fixture({pair.SW: 0o755}, **{pair.SW: raw})
            with patch.object(pair, "code_hash", return_value="5"*40):
                pair.addon(payload, fixture | flags, root)
                for key in ("swdecode_pixels", "swdecode_parts", "swdecode_hd", "muted_adsp"):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pair.addon(payload, fixture | flags | {key: False}, root)

    def test_mac_stops_after_yuv_do_not_claim_an_image(self):
        # Exercise actual CoreGraphics ownership boundaries on a temporary
        # host-only copy. Neither the production source nor the iOS build has
        # a test selector or configurable data source.
        if not SW["APPLE"] or not (SW["LAB"]/"decoder-macosx-neon/receipt.json").exists():
            self.skipTest("No local Mac NEON cache")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = SW["TOOL"]
            isolated = root/"sw"
            isolated.mkdir()
            for name in ("TbSwDecode27.c", "Progress27.h"):
                (isolated/name).write_bytes((source/name).read_bytes())
            code = (source/"Pixels110.h").read_text()
            edits = {
                "#pragma once": """#pragma once
#if TARGET_OS_IOS
#error "Host test alone"
#endif""",
                "const unsigned n = r->rgb_frames;": """
    const unsigned n = r->rgb_frames;
    const char *mode = getenv("TB_MAC_110");
    const unsigned target = index*30 + n + 1;
    const int selected = mode && atoi(mode+1) == (int)target;
    const char stop_kind = selected ? *mode : 0;""",
                "    if (!guards110(base)) goto done;": """
    if (stop_kind == 'c') pixels[0] ^= 1;
    if (stop_kind == 'g') base[0] ^= 1;
    if (!guards110(base)) goto done;""",
                "    image = CGImageCreate(": """
    if (stop_kind == 't') end = 0;
    if (stop_kind != 'i') image = CGImageCreate(""",
            }
            for before, after in edits.items():
                self.assertEqual(code.count(before), 1)
                code = code.replace(before, after)
            (isolated/"Pixels110.h").write_text(code)
            (isolated/"hd.py").write_text(
                "import runpy\nglobals().update(runpy.run_path(" + repr(str(source/"hd.py")) + "))\n")
            frozen = BUILD["pixel_headers"](runpy.run_path(str(source/"hd.py")))
            with patch.dict(BUILD["build_executable"].__globals__, HERE=isolated,
                            pixel_headers=lambda _: frozen):
                binary = BUILD["build_executable"](root/"host-stops", host=True, **OPTS)
            for mode, target in [("i", 1), ("c", 10), ("g", 20), ("i", 30),
                                 ("t", 1), ("t", 30), ("t", 31), ("t", 60), ("i", 60)]:
                with self.subTest(mode=mode, target=target):
                    proc = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8,
                                          env=SW["ENV"] | {"TB_MAC_110": mode + str(target)}, cwd=root)
                    self.assertEqual(proc.returncode, 1, (proc.stderr, proc.stdout[-1050:]))
                    row = WIRE["_validate_progress"](proc.stdout, host=True)
                    i, n = divmod(target-1, 30)
                    timeout = mode == "t"
                    self.assertFalse(row["ok"])
                    self.assertEqual(row["status"], "timeout" if timeout else "decode")
                    clip, other = row["clips"][i], row["clips"][1-i]
                    self.assertEqual(clip["stage"], "timeout" if timeout else "rgba")
                    self.assertEqual(clip["frames"], n+1)
                    self.assertEqual(len(clip["rgb_end_us"]), n)
                    self.assertEqual(clip["rgb_crc32"], WIRE["RGB_PREFIX"][i][n])
                    self.assertEqual(clip["crc32"], WIRE["HD_PREFIX"][i][n+1])
                    self.assertEqual(other["stage"], "skipped" if timeout and i == 0 else "ok")

if __name__ == "__main__":
    unittest.main()
