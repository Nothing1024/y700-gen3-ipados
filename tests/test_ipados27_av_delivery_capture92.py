# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v10 binding on the v9 path. All packaging, inputs and transport are simulated."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / "test_ipados27_av_hd_capture90.py"))
V10 = runpy.run_path(str(TESTS / "test_ipados27_av_delivery92.py"))
V9, V8 = OLD["V9"], OLD["V8"]["WIRE"]
wire, packet, result = (V10[k] for k in ("wire", "packet", "result"))
FLAGS = (*OLD["FLAGS"], "--av-delivery")
summarize = OLD["summarize"]


class DeliveryCapture(unittest.TestCase):
    replay = OLD["HEVCCapture"].replay

    @classmethod
    def setUpClass(cls):
        OLD["HEVCCapture"].setUpClass()
        cls.gates = OLD["HEVCCapture"].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack["gate"]

    def simulate(self):
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, report, opts = self.gates.simulate(*FLAGS, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, delivery=True))
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        for item in (report, opts):
            for field in ("av_delivery", "av_hd_hevc", "av_hd", "av_local", "muted_adsp"):
                self.assertIs(item[field], True)
        return report, opts

    def test_one_hevc_file_and_previous_defaults(self):
        report, opts = self.simulate()
        self.assertEqual([n for n in report["addon_files"] if n.lower().endswith(".mp4")],
                         ["wifi-bin/" + self.gate.HD_HEVC_NAME])
        with patch.object(self.gate, "hd_asset", return_value=b"mock"):
            args, old, prior = self.gates.simulate(*OLD["FLAGS"], kind="av")
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True))
        self.assertNotIn("av_delivery", old)
        self.assertNotIn("av_delivery", prior)
        self.assertEqual(opts, prior | dict(av_delivery=True))
        self.assertEqual(self.gates.options(old | dict(av_delivery=False)), prior)
        self.assertEqual(report["addon_files"], old["addon_files"])
        self.assertEqual(report["variants"], old["variants"])
        files = [n for n in report["addon_files"] if not n.endswith(".mp4")]
        with self.assertRaises(ValueError):
            self.gates.options(report | dict(addon_files=files + ["wifi-bin/" + self.gate.HD_ASSET_NAME]))

    def test_prerequisites_even_without_observations(self):
        args = OLD["V8"]["CLI"]["BASE"] + ["--av-probe", *FLAGS]
        for key in ("--av-probe", *OLD["FLAGS"], "--muted", "--live-only", "--live-telemetry"):
            self.gates.reject([k for k in args if k != key])
        for extra in ("--autoreset=90", "--no-iris", "--vt-fixture", "--vt-sequence", "--app-probe",
                      "--video-probe", "--extra-arg=vt-direct=2", "--extra-arg=tb-vf=1"):
            self.gates.reject([*args, extra])
        c, opts, summary = self.replay(None)
        self.assertIsNone(summary["av"])
        self.assertFalse(summary["capture_and_probes_ok"])
        report, _ = self.simulate()
        stage = self.gates.pack["stage_live_tools"]
        settings = dict(video=False, av=True, av_local=True, av_hd=True, av_hd_hevc=True, av_delivery=True)
        for change in ([dict(av_delivery=v) for v in (0, 1, "true", None, [])] +
                       [dict(av_hd_hevc=False), dict(av_hd_hevc=1), dict(av_hd=False), dict(av_local=False),
                        dict(vt_sequence=True), dict(swdecode_local_url=True)]):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    stage([], None, **(settings | change))
                with self.assertRaises(ValueError):
                    self.gates.options(report | change)
                c.save("image", opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_cross_version_record_and_live_stream(self):
        _, opts = self.simulate()
        previous = {k: v for k, v in opts.items() if k != "av_delivery"}
        raw = wire(packet(result(), cpu_mc=55000))
        source = Mock()
        source.recv.side_effect = [raw[:7], raw[7:], b""]
        parsed = self.live.parse_probe("av", self.live.read_probe(source, "av"), opts)
        self.live.check_probe_mode("av", parsed, opts)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode("av", parsed, previous)
        for old in (V8, V9):
            p = old["packet"](old["result"](), cpu_mc=55000)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("av", p, opts)
            with self.assertRaises(ValueError):
                self.replay(p)
        c, _, summary = self.replay(parsed)
        self.assertTrue(summary["capture_and_probes_ok"])
        self.assertEqual(summary["av"]["results"][0]["delivery"], [None]*3)
        for image in (previous, opts | dict(av_delivery=False)):
            c.save("image", image)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_preserve_counters_without_promoting_empty_markers(self):
        markers = [[i, 1, 16] for i in range(30)]
        counters = [[0]*21, [30]*21, [30]*21]
        for stage, n in (("ok", 30), ("decoded_pts", 30), ("count", 0)):
            row = result(stage, n, markers, delivery=counters)
            _, _, summary = self.replay(packet(row, cpu_mc=55000))
            self.assertEqual(summary["av"]["results"], [row])
            self.assertTrue(summary["av"]["temperature_matches"])
            self.assertIs(summary["capture_and_probes_ok"], stage == "ok")
        stopped = packet(status="timeout", cpu_mc=55000)
        _, _, summary = self.replay(stopped)
        self.assertFalse(summary["capture_and_probes_ok"])
        self.assertEqual(summary["av"]["results"], [])

    def test_thermal_binding_and_raw_counter_integrity(self):
        row = result(delivery=[[1]*21, None, [0]*21])
        p = packet(row, cpu_mc=55000)
        for value, args in ((p | dict(cpu_mc=55001), {}), (p, dict(points=(45, 90))),
                            (p, dict(gate=dict(speedLimitPct=76))), (p, dict(gate=dict(thermalSamples=320)))):
            _, _, summary = self.replay(value, **args)
            self.assertFalse(summary["av"]["temperature_matches"])
            self.assertFalse(summary["capture_and_probes_ok"])
        c, _, summary = self.replay(p)
        self.assertEqual(summary["av"]["results"], [row])
        self.assertTrue(summary["capture_and_probes_ok"])
        live = json.loads((c.folder / "live.json").read_bytes())
        changed = live["probes"]["av"]["results"][0]["delivery"]
        for bad in (True, 2):
            changed[0][0] = bad
            c.save("live", live)
            with self.assertRaises(ValueError):
                summarize(c.folder)


if __name__ == "__main__":
    unittest.main()
