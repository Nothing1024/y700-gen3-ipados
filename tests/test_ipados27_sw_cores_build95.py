# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check v5 at both ends, including real tool output and packaged program bytes."""
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

T = Path(__file__).resolve().parent
BASE = runpy.run_path(str(T / "test_ipados27_sw_cost_build94.py"))
CAPTURE = runpy.run_path(str(T / "test_ipados27_sw_cores_capture95.py"))
BUILD, SW, WIRE = (BASE[k] for k in ("BUILD", "SW", "WIRE"))
OPTS = BASE["OPTS"] | dict(cores=True)


class CPUCheckpoints(unittest.TestCase):
    def test_requires_explicit_timing(self):
        for change in [dict(cores=v) for v in (1, 0, [], None)] + [
                dict(cost=False), dict(cost=1), dict(early_asset=False), dict(parts=False),
                dict(hevc_first=True), dict(base_dispatch=True), dict(local_url=True)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(OPTS | change))
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **OPTS)["cores"], True)
            self.assertNotIn("cores", BUILD["build"](".", **BASE["OPTS"]))

    def test_actual_progress_and_program(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{s}-neon/receipt.json").exists()
                                      for s in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        pair = BASE["COMPARE"]["pair"]
        case = CAPTURE["CoreCapture"]()
        case.setUpClass()
        report, _ = case.simulate()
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
                self.assertEqual(proc.returncode, 0 if loaded else 1, (proc.stderr, raw[-600:]))
                self.assertLessEqual(len(raw), 4096)
                self.assertLess(len(raw.splitlines(keepends=True)[-1]), 1200)
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode_stream"](raw)
                row = WIRE["_validate_progress"](raw, host=True)
                self.assertEqual((row["version"], row["progress"][0]["step"]), (5, "cores"))
                self.assertEqual(row["status"], "ok" if loaded else "asset_error")
                self.assertRegex(row["cores"], r"^[0-7?]{12}$" if loaded else r"^\.{12}$")
                self.assertEqual([(c["frames"], c["checked"]) for c in row["clips"]],
                                 ([(30, 93312000)] if loaded else [(0, 0)]) * 2)
            raw = BUILD["build_executable"](root/"device", **OPTS).read_bytes()
            pair.verify_clips(raw, **OPTS)
            for token in (b'\0cores\0', b'"version":5', b'"cores":"%s"', b'_pthread_cpu_number_np',
                          b'"prefix16_us"', b'"prep_us"', b'"cost_us"'):
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            for opts in ({"cores": False}, {"cores": 1}, {"cost": False}, {"parts": False}):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    pair.verify_clips(raw, **(OPTS | opts))
            payload, meta = BASE["COMPARE"]["CompareTests"].addon_fixture(
                {pair.SW: 0o755}, **{pair.SW: raw, "wifi-bin/" + name: fixture})
            with patch.object(pair, "code_hash", return_value="5"*40):
                pair.addon(payload, meta | flags, root)
                for key in ("swdecode_cores", "swdecode_cost", "swdecode_hd", "muted_adsp"):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pair.addon(payload, meta | flags | {key: False}, root)
