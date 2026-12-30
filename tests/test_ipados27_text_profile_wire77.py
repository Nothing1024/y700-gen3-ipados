# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the five text intervals to v19 without any audio or HEIC option."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


V16 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_power_state56.py")))
APP, MUTED, FRAME = (V16[k] for k in ("APP", "MUTED", "FRAME"))
FLAGS = dict(V16["FLAGS"], app_text_profile=True)
TOOL = dict(V16["TOOL"], text_profile=True)


class TextProfileBinding(unittest.TestCase):
    def test_cli_and_stage(self):
        cli = MUTED["MutedVariants"]()
        harness = FRAME["pack"]["LOCAL"]["HARNESS"]["PrefetchPack"]
        harness.setUpClass()
        cli.module = harness.pack
        opts = dict(video=False, app=True, **{"app_" + k: v for k, v in TOOL.items()})
        args = MUTED["APP"][:-1] + ["--app-orientation", "--app-early-repeat",
                                    "--app-power-state", "--app-text-profile"]
        cli.validate(args)
        for bad in (args[:-2] + args[-1:], args + ["--app-image-pair"],
                    args + ["--app-image-pair", "--app-image-eager"]):
            cli.validate(bad, "--app-text-profile requires")
        stage = cli.module["stage_live_tools"]
        for bad in ([dict(app_text_profile=v) for v in (1, 0, None, "yes")] +
                    [{k: False} for k in opts if k not in ("video", "app_text_profile")] +
                    [{k: True} for k in ("app_pcm", "app_rate", "app_text_timing",
                                         "app_image_pair", "app_image_eager")]):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | bad))

        class Built(Exception):
            pass

        compiler = Mock(side_effect=Built)
        modules = {
            "scripts": dict(verified_cdhash=Mock()),
            "tb321fu-telemetry27": dict(build=lambda path: dict(binary=path/"reader")),
            "tb321fu-app27": dict(build=compiler),
        }
        loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
        with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
            stage([], None, **opts)
        self.assertEqual(compiler.call_args.kwargs, TOOL)

    def test_bound_record_and_power_observations(self):
        t = APP["TimingCapture"]()
        t.setUp()
        self.addCleanup(t.doCleanups)
        opts, old = t.image(**FLAGS), t.image(**V16["FLAGS"])
        self.assertEqual(opts, old | {"app_text_profile": True})
        for wrong in ([dict(app_text_profile=v) for v in (0, 1, [], None, "true")] +
                      [{k: False} for k in ("app_power_state", "app_early_repeat", "app_orientation",
                                            "app_mtu", "app_text_steps", "muted_adsp")] +
                      [{k: True} for k in ("app_pcm", "app_text_timing", "app_image_pair", "app_image_eager")]):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | wrong))

        def replay(settings, row):
            data = t.fixture(settings, row)
            folder = t.capture.folder
            times = [40, 45, 50, 55] + V16["TIMES"]
            data["snapshots"] = [s for s in data["snapshots"] if s["compact"]["t"] not in times]
            for second in times:
                raw = V16["OLD"]["RAW_SAMPLE"](second, cpu=55000)
                (folder / f"t{second:03}.bin").write_bytes(raw)
                data["snapshots"].append(APP["RAW"]["DECODER"]["decode_live"](raw))
            data["snapshots"].sort(key=lambda s: s["compact"]["t"])
            t.capture.save("live", data)
            return APP["summarize"](folder)

        measured = V16["record"](version=19, text_timing=[[200, 30], [15, None], [760, 74], [10, 8], [10, 8]])
        self.assertTrue(replay(old, V16["record"]())["capture_and_probes_ok"])
        report = replay(opts, measured)
        self.assertTrue(report["capture_and_probes_ok"])
        self.assertTrue(report["app_power_state"]["complete"])
        self.assertEqual(report["app"]["text_timing"], measured["text_timing"])
        for settings, row in ((old, measured), (opts, V16["record"]()),
                              (dict(opts, app_image_pair=True), measured),
                              (dict(opts, app_power_state=False), measured),
                              (dict(opts, app_text_profile=1), measured)):
            with self.assertRaises(ValueError):
                replay(settings, row)
