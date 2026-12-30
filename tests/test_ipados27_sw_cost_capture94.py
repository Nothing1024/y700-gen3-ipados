# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v4 cost streams, image gates and replay. No device or decoder required."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
CLI = runpy.run_path(str(TESTS / "test_ipados27_video_negotiation_gates26.py"))
RAW = runpy.run_path(str(TESTS / "test_ipados27_results25.py"))
snapshot = runpy.run_path(str(TESTS / "test_ipados27_app_repeat53.py"))["sample"]
asset = runpy.run_path(str(TESTS / "test_ipados27_swdecode_asset85.py"))["sample"]
V4 = runpy.run_path(str(TESTS / "test_ipados27_sw_cost94.py"))
sample, raw, summarize = V4["sample"], V4["raw"], RAW["summarize"]
STEPS = ("neon", "hd", "progress", "alloc", "footprint", "parts", "early_asset")
FLAGS = tuple("--swdecode-" + k.replace("_", "-") for k in STEPS)
MODE = "--swdecode-cost"


class CostCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live, cls.gate = cls.gates.live, cls.gates.pack["gate"]

    def simulate(self, cost=True):
        flags = (*FLAGS, MODE) if cost else FLAGS
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, report, opts = self.gates.simulate(*flags, kind="swdecode")
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys((*STEPS, "cost") if cost else STEPS, True))
        self.assertEqual(self.live.enabled_probes(opts), ["swdecode"])
        return report, opts

    def replay(self, opts, rows, *, end="eof", cpu=65000, speed=100):
        c = RAW["Results"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.save("image", opts)
        c.capture(*(snapshot(t, cpu=cpu, speed=speed) for t in (40, 45, 90)))
        if rows:
            wire = raw(rows)
            (c.folder / "swdecode.jsonl").write_bytes(wire)
            live = json.loads((c.folder / "live.json").read_bytes())
            live["probes"] = dict(swdecode=self.live.parse_probe("swdecode", wire, opts))
            live["transport"] = dict(swdecode=dict(end=end, first_line_us=5, last_line_us=50, elapsed_us=51))
            c.save("live", live)
        return c, summarize(c.folder)

    def test_same_payload_and_old_defaults(self):
        report, opts = self.simulate()
        old, before = self.simulate(False)
        for value in (report, opts):
            self.assertIs(value["swdecode_cost"], True)
        for value in (old, before):
            self.assertNotIn("swdecode_cost", value)
        self.assertEqual(opts, before | dict(swdecode_cost=True))
        self.assertEqual(self.gates.options(old | dict(swdecode_cost=False)), before)
        self.assertEqual(report["variants"], old["variants"])
        self.assertEqual(report["addon_files"], old["addon_files"])
        files = [f for f in report["addon_files"] if not f.endswith(".mp4")]
        self.assertEqual([f for f in report["addon_files"] if f.endswith(".mp4")],
                         ["wifi-bin/" + self.gate.HD_ASSET_NAME])
        for bad in (files, files + ["wifi-bin/" + self.gate.HD_HEVC_NAME]):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(addon_files=bad))

    def test_strict_prerequisites_even_before_first_line(self):
        full = CLI["BASE"] + ["--swdecode-probe", *FLAGS, MODE]
        for key in ("--swdecode-probe", *FLAGS, "--live-only", "--live-telemetry", "--muted"):
            self.gates.reject([f for f in full if f != key])
        for extra in ("--swdecode-local-url", "--swdecode-hevc-first", "--swdecode-base-dispatch",
                      "--autoreset=90", "--av-probe", "--video-probe", "--frame-probe"):
            self.gates.reject([*full, extra])
        report, opts = self.simulate()
        c, summary = self.replay(opts, None)
        self.assertIsNone(summary["swdecode"])
        self.assertFalse(summary["capture_and_probes_ok"])
        settings = dict(video=False, swdecode=True, swdecode_cost=True)
        settings.update({"swdecode_" + k: True for k in STEPS})
        for change in ([dict(swdecode_cost=v) for v in (0, 1, None, [], "yes")] +
                       [{"swdecode_" + k: False} for k in STEPS] +
                       [dict(swdecode_early_asset=1), dict(swdecode_local_url=True),
                        dict(swdecode_hevc_first=True), dict(swdecode_base_dispatch=True)]):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.gates.pack["stage_live_tools"]([], None, **(settings | change))
                with self.assertRaises(ValueError):
                    self.gates.options(report | change)
                c.save("image", opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_v4_and_v3_cannot_substitute_at_any_prefix(self):
        _, opts = self.simulate()
        _, old = self.simulate(False)
        for rows, expected, wrong, version in ((sample(), opts, old, 4), (asset(), old, opts, 3)):
            for n in range(1, len(rows)+1):
                p = self.live.parse_probe("swdecode", raw(rows[:n]), expected)
                self.live.check_probe_mode("swdecode", p, expected)
                self.assertEqual(p["version"], version)
                if n < len(rows):
                    self.assertEqual((p["status"], p["ok"], p["clips"]), ("interrupted", False, []))
                    self.assertNotIn("prep_us", p)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("swdecode", p, wrong)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("swdecode", p | dict(version=3 if version == 4 else 4), expected)
            self.assertTrue(self.replay(expected, rows)[1]["capture_and_probes_ok"])
            for fragment in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(wrong, fragment)

    def test_monitor_transport_and_byte_limit(self):
        _, opts = self.simulate()
        for rows, visible in ((sample(), True), (asset(), False)):
            monitor = self.live.FrameProgress(opts, "swdecode")
            payload = raw(rows)
            source, receipt, text = Mock(), {}, StringIO()
            source.recv.side_effect = [payload[:3], payload[3:111], payload[111:], b""]
            self.assertEqual(self.live.read_probe(source, "swdecode", receipt, monitor), payload)
            with redirect_stdout(text):
                monitor.flush()
            self.assertTrue(monitor.closed)
            self.assertEqual(receipt["end"], "eof")
            self.assertEqual(len(text.getvalue().splitlines()), len(rows)-1 if visible else 0)
            self.assertEqual(text.getvalue().startswith("Software progress cost "), visible)
        source = Mock()
        source.recv.side_effect = [raw(sample()[:-1]) + b'{"v', b""]
        data = self.live.read_probe(source, "swdecode", receipt)
        self.assertEqual((receipt["end"], data), ("truncated", raw(sample()[:-1])))
        source.recv.side_effect = [bytes(4097)]
        with self.assertRaises(ValueError):
            self.live.read_probe(source, "swdecode", {})

    def test_replay_retains_costs_and_rechecks_status_temperature_and_raw_types(self):
        _, opts = self.simulate()
        for rows in (sample(), sample(status="asset_error"), sample(status="timeout", frames=27),
                     sample(status="timeout", frames=16), sample(status="timeout", frames=15), sample()[:-1]):
            _, summary = self.replay(opts, rows)
            obs = summary["swdecode"]
            expected = self.live.parse_probe("swdecode", raw(rows), opts)
            self.assertEqual(obs, expected | dict(temperature_matches=True))
            self.assertIs(summary["capture_and_probes_ok"], expected["status"] == "ok")
        for change in (dict(cpu=65001), dict(speed=75), dict(end="timeout"), dict(end="reset"),
                       dict(end="truncated")):
            _, summary = self.replay(opts, sample(), **change)
            self.assertFalse(summary["capture_and_probes_ok"])
        c, _ = self.replay(opts, sample())
        live = json.loads((c.folder / "live.json").read_bytes())
        cost = live["probes"]["swdecode"]["clips"][0]["cost_us"]
        cost[0] = float(cost[0])
        c.save("live", live)
        with self.assertRaises(ValueError):
            summarize(c.folder)


if __name__ == "__main__":
    unittest.main()
