# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v20 app packing and replay. No SDK, media, firmware or device."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
CLI = runpy.run_path(str(TESTS / "test_ipados27_video_negotiation_gates26.py"))
RAW = runpy.run_path(str(TESTS / "test_ipados27_results25.py"))
sample = runpy.run_path(str(TESTS / "test_ipados27_app_repeat53.py"))["sample"]
RGB = runpy.run_path(str(TESTS / "test_ipados27_app_rgb91.py"))
packet, line = RGB["packet"], RGB["line"]
SUITE = "suite phases mtu text_steps orientation early_repeat power_state".split()
APP = ["--app-probe", *("--app-" + k.replace("_", "-") for k in SUITE)]
PAIR, MODE = "--app-image-pair", "--app-heic-rgb"


class RGBCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()

    def pack(self, *flags):
        # Exercise CLI -> stage_live_tools -> report -> live.config. No external tools.
        pack = self.gates.pack
        build = Mock(side_effect=lambda path, **kw: path / "bin/tb321fu-app27")
        tools = {
            "scripts": dict(verified_cdhash=Mock(), sign_launchd_cache=Mock(),
                            merge_launchd_cache=Mock(return_value=dict(original_entries_preserved=True,
                                                                       added_jobs=["reader", "app"]))),
            "tb321fu-telemetry27": dict(build=lambda path: dict(binary=path / "bin/tb321fu-telemetry27")),
            "tb321fu-app27": dict(build=build),
        }
        addon = Mock()
        def collect(*_):
            return dict(addon_files=[e[0] for e in addon.call_args.args[1]], addon_bytes=0,
                        addon_sha256="a"*64, metal_executable_sha256="b"*64, addon_cdhashes=[])
        def read(path):
            if path == pack["KERNEL_PATH"]:
                return pack["gate"].SILENT_KERNEL + b" MOCK snapshot27 early27"
            return b'{"signed_executable_sha256":"' + b'b'*64 + b'"}' if path.name == "bundle-receipt.json" else b""

        fake = dict(metal_lab=Mock(CACHE=Path("cache"), VARIANTS=("small",), revision=Mock(return_value="mock"),
                                   verify=Mock(return_value=Path("cache/metal"))),
                    runpy=Mock(run_path=lambda f: tools[Path(f).parent.name]),
                    pack_lock=lambda _: nullcontext(), FD_SIZE=0, add_dir_entries=Mock(),
                    tempfile=Mock(TemporaryDirectory=Mock(return_value=nullcontext("mock"))),
                    resolve_pack_build_id=lambda: "mock", sha_file=lambda _: "a"*64,
                    write_ngpuadd2=addon, verify_and_collect_cdhashes=collect,
                    build_bootshim=Mock(return_value=b""), build_owner_trust=Mock(return_value=(
                        dict(final_modules=0, appended_cdhashes=[]), "a"*64)),
                    build_variant=lambda kind, args, *a, **kw: dict(image_bytes=0, image_mib=0,
                        image_sha256="a"*64, kernel_args=" ".join(args), kernel_args_len=1))
        with (patch.dict(sys.modules, self.gates.external), patch.dict(pack, fake), redirect_stdout(StringIO()),
              patch.object(sys, "argv", ["pack", *CLI["BASE"], *APP, *flags]),
              patch.object(Path, "exists", return_value=True), patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "is_dir", return_value=False), patch.object(Path, "mkdir"),
              patch.object(Path, "read_text", side_effect=['CONFIG_XNU_OWNER_DATA_VOLUME_UUID="MOCK"',
                                                            '{"directories":{}}', '{"directories":{}}']),
              patch.object(Path, "read_bytes", read), patch.object(Path, "write_bytes"),
              patch.object(Path, "write_text", autospec=True) as saved):
            pack["main"]()
        build.assert_called_once()
        saved.assert_called_once()
        report = json.loads(saved.call_args.args[1])
        return build.call_args.kwargs, report, self.gates.options(report)

    def test_version_selection_and_default_compatibility(self):
        for version, extra in ((16, []), (17, [PAIR]), (18, [PAIR, "--app-image-eager"]),
                               (19, ["--app-text-profile"]), (20, [PAIR, MODE])):
            args, report, opts = self.pack(*extra)
            keys = SUITE + [k[6:].replace("-", "_") for k in extra]
            self.assertEqual(args, dict.fromkeys(keys, True))
            for obj in (report, opts):
                if version == 20:
                    self.assertIs(obj["app_heic_rgb"], True)
                    self.assertIs(obj["app_image_pair"], True)
                else:
                    self.assertNotIn("app_heic_rgb", obj)
                    self.assertEqual(self.gates.options(report | dict(app_heic_rgb=False)), opts)
            for v in range(1, 21):
                with self.subTest(version=version, received=v):
                    with nullcontext() if version == v else self.assertRaises(ValueError):
                        self.gates.live.check_probe_mode("app", dict(version=v, t=45), opts)

    def test_reject_missing_types_and_conflicts(self):
        full = CLI["BASE"] + APP + [PAIR, MODE]
        for flag in [*APP, PAIR, "--muted", "--live-telemetry"]:
            self.gates.reject([k for k in full if k != flag])
        for extra in ("--app-image-eager", "--app-text-profile", "--app-pcm", "--autoreset=90",
                      "--video-probe", "--av-probe", "--cv-probe", "--frame-probe", "--swdecode-probe"):
            self.gates.reject(full + [extra])
        args, report, opts = self.pack(PAIR, MODE)
        stage = self.gates.pack["stage_live_tools"]
        params = dict(video=False, app=True, **{"app_" + k: True for k in args})
        c, _ = self.replay(opts, None)
        for bad in ([dict(app_heic_rgb=v) for v in (1, 0, None, "true", [])] +
                    [{k: False} for k in params if k not in ("app_heic_rgb", "video", "app")] +
                    [{k: True} for k in ("app_pcm", "app_image_eager", "app_text_profile")]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | bad))
                with self.assertRaises(ValueError):
                    self.gates.options(report | bad)
                c.save("image", opts | bad)
                with self.assertRaises(ValueError):
                    RAW["summarize"](c.folder)

    def replay(self, opts, row, bad_t=None):
        c = RAW["Results"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.save("image", opts)
        c.capture(*(sample(t, cpu=65001 if t == bad_t else 65000, gpu=55000)
                    for t in range(40, 91, 5)))
        if row is not None:
            live = json.loads((c.folder / "live.json").read_bytes())
            raw = line(row)
            (c.folder / "app.jsonl").write_bytes(raw)
            live["probes"] = dict(app=self.gates.live.parse_probe("app", raw, opts))
            c.save("live", live)
        return c, RAW["summarize"](c.folder)

    def test_raw_success_failure_and_absence(self):
        _, _, opts = self.pack(PAIR, MODE)
        for stage in ("rgbOK", "rgbPixels", "budget", "stopped", "skipped", "rgbLayout", "copy"):
            row = packet(stage)
            _, report = self.replay(opts, row)
            self.assertIs(report["capture_and_probes_ok"], stage == "rgbOK")
            self.assertEqual(report["app"]["heic_rgb"], row["heic_rgb"])
            self.assertEqual(report["app"]["status"], row["status"])
            self.assertNotIn("heic", report["app"])
            self.assertIs(report["app_power_state"]["complete"], stage == "rgbOK")
        _, missing = self.replay(opts, None)
        self.assertIsNone(missing["app"])
        self.assertFalse(missing["capture_and_probes_ok"])
        for t in (45, 55):
            _, bad = self.replay(opts, packet(), t)
            self.assertFalse(bad["app"]["temperature_matches"])
            self.assertFalse(bad["capture_and_probes_ok"])
        _, mismatch = self.replay(opts, packet(), 70)
        self.assertEqual(mismatch["app_power_state"]["mismatch_s"], [70])

    def test_cross_version_and_archive_changes(self):
        _, _, opts = self.pack(PAIR, MODE)
        _, _, old = self.pack(PAIR)
        legacy = packet()
        del legacy["heic_rgb"]
        legacy.update(version=17, heic=dict(legacy["webp"], checked=8192))
        self.assertTrue(self.replay(old, legacy)[1]["capture_and_probes_ok"])
        for settings, row in ((old, packet()), (opts, legacy)):
            with self.assertRaises(ValueError):
                self.replay(settings, row)
        c, _ = self.replay(opts, packet())
        changed = packet()
        changed["heic_rgb"]["copy_us"] -= 1
        (c.folder / "app.jsonl").write_bytes(line(changed))
        with self.assertRaises(ValueError):
            RAW["summarize"](c.folder)


if __name__ == "__main__":
    unittest.main()
