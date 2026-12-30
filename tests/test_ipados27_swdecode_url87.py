# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The fixed file check and AVURLAsset construction are distinct controls."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

P = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_parts70.py")))
SW = P["SW"]
BUILD = SW["BUILD"]
FLAGS = [*P["flags"], "--swdecode-local-url"]
URL = dict(neon=True, hd=True, progress=True, alloc=True, footprint=True, parts=True, local_url=True)


class LocalURL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = P["CLI"]["NegotiationGates"]()
        cls.g.setUpClass()

    def simulate(self, flags):
        # The generic pack simulator replaces Path.read_bytes for the entire
        # run. Validate the real fixture before it takes over filesystem I/O.
        gate = self.g.pack["gate"]
        fixture = gate.hd_asset()
        self.assertEqual(BUILD["early_fixture"](), (gate.HD_ASSET_NAME, fixture))
        with patch.object(gate, "hd_asset", return_value=fixture) as load:
            result = self.g.simulate(*flags, kind="swdecode")
        self.assertEqual(load.call_count, int("--swdecode-local-url" in flags or
                                              "--swdecode-early-asset" in flags))
        return result

    def test_dependencies(self):
        for changes in (dict(early_asset=True), dict(hevc_first=True), dict(base_dispatch=True),
                        *({key:False} for key in URL if key != "local_url"),
                        *(dict(local_url=v) for v in (0, 1, None, "yes"))):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, **(URL | changes))
        cli = subprocess.run([sys.executable, "-B", SW["TOOL"]/"build.py", "--host", "--local-url",
                              "--output", "unused"], capture_output=True, timeout=8)
        self.assertIn(b"--local-url requires --parts", cli.stderr)
        self.assertNotEqual(cli.returncode, 0)
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda *a, **kw: kw):
            self.assertIs(BUILD["build"](".", **URL).get("local_url"), True)
            self.assertNotIn("local_url", BUILD["build"](".", **(URL | dict(local_url=False))))

    def test_image_and_local_file(self):
        args = [*P["CLI"]["BASE"], "--swdecode-probe", *FLAGS]
        for flag in [*P["flags"], "--swdecode-probe", "--muted", "--live-only"]:
            self.g.reject([f for f in args if f != flag])
        for flag in ("--swdecode-early-asset", "--swdecode-hevc-first", "--swdecode-base-dispatch"):
            self.g.reject([*args, flag])
        base, old, prior = self.g.simulate(*P["flags"], kind="swdecode")
        built, report, opts = self.simulate(FLAGS)
        self.assertEqual(built, base | dict(local_url=True))
        self.assertEqual(opts, prior | dict(swdecode_local_url=True))
        self.assertEqual(old["variants"], report["variants"])
        gate = self.g.pack["gate"]
        file = "wifi-bin/" + gate.HD_ASSET_NAME
        self.assertEqual([f for f in report["addon_files"] if f.endswith(".mp4")], [file])
        for bad in (dict(swdecode_parts=False), dict(swdecode_early_asset=True),
                    *(dict(swdecode_local_url=v) for v in (0, 1, None, "on")),
                    *(dict(addon_files=v) for v in (old["addon_files"], report["addon_files"]+[file],
                                                   report["addon_files"]+["extra.MP4"]))):
            with self.assertRaises(ValueError):
                self.g.options(report | bad)
        stage = self.g.pack["stage_live_tools"]
        fields = {"swdecode_"+k:v for k,v in URL.items()}
        for bad in (dict(swdecode_early_asset=True), dict(swdecode_parts=False), dict(swdecode_local_url=1)):
            with self.assertRaises(ValueError):
                stage([], None, video=False, swdecode=True, **(fields | bad))
        with self.assertRaisesRegex(ValueError, "pre-existing"):
            stage([(file,0o644,b"")], None, video=False, swdecode=True, **fields)

    def test_prefix_matches_only_its_own_image(self):
        modes = {"url": FLAGS, "parts": P["flags"], "asset": [*P["flags"], "--swdecode-early-asset"]}
        options = {key:self.simulate(flags)[2] for key, flags in modes.items()}
        for first in modes:
            rows = P["marks"]()
            rows[0]["step"] = first
            for end in (1,2,3,len(rows)):
                parsed = P["parse"](P["raw"](rows[:end]))
                for key, opts in options.items():
                    if key == first:
                        self.g.live.check_probe_mode("swdecode", parsed, opts)
                    else:
                        with self.assertRaises(ValueError):
                            self.g.live.check_probe_mode("swdecode", parsed, opts)
                for bad in (0, 1, None):
                    with self.assertRaises(ValueError):
                        self.g.live.check_probe_mode("swdecode", parsed, options[first] | dict(swdecode_local_url=bad))

    def test_pinned_file_and_frames(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        with patch.object(sys, "path", [str(SW["TOOL"].parents[1]/"scripts"), *sys.path]):
            import tb321fu_ipados27_compare as comparison
        with TemporaryDirectory() as folder:
            root = Path(folder)
            name, movie = BUILD["early_fixture"]()
            path = root/name
            binary = BUILD["build_executable"](root/"mac", host=True, **URL)
            def invoke(ok):
                a = subprocess.run([binary, "--host-test"], capture_output=True, timeout=8, env=SW["ENV"])
                self.assertEqual(a.returncode == 0, ok, (a.stderr, a.stdout[-200:]))
                self.assertLessEqual(len(a.stdout),4096)
                v = P["WIRE"]["_validate_progress"](a.stdout, host=True)
                self.assertIs(v["ok"], ok)
                self.assertEqual(v["progress"][0]["step"], "url")
                if not ok:
                    self.assertEqual(v["status"], "url_error")
                    self.assertEqual([m["step"] for m in v["progress"]], ["url","gate"])
                    self.assertEqual([c["stage"] for c in v["clips"]], ["skipped"]*2)
                return v
            invoke(False)
            for bad in (movie[:-1],movie+b"x",movie[:512]+bytes([movie[512]^1])+movie[513:]):
                path.write_bytes(bad)
                invoke(False)
            (root/"original").write_bytes(movie)
            path.unlink()
            path.symlink_to(root/"original")
            invoke(False)
            path.unlink()
            path.write_bytes(movie)
            good = invoke(True)
            self.assertEqual([(c["frames"],c["checked"]) for c in good["clips"]], [(30,93312000)]*2)
            self.assertEqual(len(good["progress"]),23)
            code = BUILD["build_executable"](root/"device", **URL)
            raw = code.read_bytes()
            comparison.verify_clips(raw, **URL)
            for bad in (dict(parts=False),dict(early_asset=True),dict(local_url=False),
                        dict(local_url=False, early_asset=True),dict(local_url=1)):
                with self.assertRaises(ValueError):
                    comparison.verify_clips(raw, **(URL|bad))
            with self.assertRaises(ValueError):
                comparison.verify_clips(raw.replace(movie,bytes(len(movie))), **URL)
            deps = subprocess.check_output(["xcrun","otool","-L",code])
            symbols = subprocess.check_output(["xcrun","nm","-u",code])
            self.assertIn(b"/AVFoundation.framework/", deps)
            self.assertIn(b"_OBJC_CLASS_$_NSURL", symbols)
            for item in (b"AVURLAsset",b"AVPlayer",b"AVAssetReader",b"VTDecompression"):
                self.assertNotIn(item, symbols)
