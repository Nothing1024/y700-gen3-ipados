# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind synthetic decoder CPU observations to one explicit v5 image and capture."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / "test_ipados27_sw_cost_capture94.py"))
V5 = runpy.run_path(str(TESTS / "test_ipados27_sw_cores95.py"))
sample, raw, summarize = V5["sample"], V5["raw"], OLD["summarize"]
FLAGS = (*OLD["FLAGS"], OLD["MODE"])
MODE = "--swdecode-cores"


class CoreCapture(unittest.TestCase):
    replay = OLD["CostCapture"].replay

    @classmethod
    def setUpClass(cls):
        OLD["CostCapture"].setUpClass()
        cls.gates = OLD["CostCapture"].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack["gate"]

    def simulate(self):
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, report, opts = self.gates.simulate(*FLAGS, MODE, kind="swdecode")
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys((*OLD["STEPS"], "cost", "cores"), True))
        self.assertEqual(self.live.enabled_probes(opts), ["swdecode"])
        for value in (report, opts):
            self.assertIs(value["swdecode_cores"], True)
            self.assertIs(value["swdecode_cost"], True)
        return report, opts

    def test_same_asset_and_kernel_old_defaults(self):
        report, opts = self.simulate()
        before, old = OLD["CostCapture"].simulate(self)
        self.assertNotIn("swdecode_cores", before)
        self.assertNotIn("swdecode_cores", old)
        self.assertEqual(opts, old | dict(swdecode_cores=True))
        self.assertEqual(self.gates.options(before | dict(swdecode_cores=False)), old)
        for key in ("addon_files", "variants"):
            self.assertEqual(report[key], before[key])
        self.assertEqual([f for f in report["addon_files"] if f.endswith(".mp4")],
                         ["wifi-bin/" + self.gate.HD_ASSET_NAME])

    def test_requires_cost_and_entire_existing_chain_before_sampling(self):
        full = OLD["CLI"]["BASE"] + ["--swdecode-probe", *FLAGS, MODE]
        for key in ("--swdecode-probe", *FLAGS, "--live-only", "--live-telemetry", "--muted"):
            self.gates.reject([f for f in full if f != key])
        for extra in ("--swdecode-local-url", "--swdecode-hevc-first", "--swdecode-base-dispatch",
                      "--autoreset=90", "--av-probe", "--frame-probe"):
            self.gates.reject([*full, extra])
        report, opts = self.simulate()
        c, summary = self.replay(opts, None)
        self.assertIsNone(summary["swdecode"])
        self.assertFalse(summary["capture_and_probes_ok"])
        settings = dict(video=False, swdecode=True, swdecode_cores=True, swdecode_cost=True)
        settings.update({"swdecode_" + k: True for k in OLD["STEPS"]})
        for change in ([dict(swdecode_cores=v) for v in (0, 1, "yes", [], None)] +
                       [dict(swdecode_cost=False), dict(swdecode_cost=1), dict(swdecode_early_asset=False),
                        dict(swdecode_local_url=True), dict(swdecode_hevc_first=True)]):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.gates.pack["stage_live_tools"]([], None, **(settings | change))
                with self.assertRaises(ValueError):
                    self.gates.options(report | change)
                c.save("image", opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_prefixes_and_terminals_are_not_interchangeable(self):
        _, opts = self.simulate()
        old = {k: v for k, v in opts.items() if k != "swdecode_cores"}
        for rows, expected, wrong, version in ((sample(), opts, old, 5), (OLD["sample"](), old, opts, 4)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe("swdecode", raw(rows[:n]), expected)
                self.live.check_probe_mode("swdecode", parsed, expected)
                self.assertEqual(parsed["version"], version)
                if n < len(rows):
                    self.assertEqual((parsed["status"], parsed["ok"]), ("interrupted", False))
                    self.assertNotIn("cores", parsed)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("swdecode", parsed, wrong)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("swdecode", parsed | dict(version=4 if version == 5 else 5), expected)
            self.assertTrue(self.replay(expected, rows)[1]["capture_and_probes_ok"])
            for fragment in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(wrong, fragment)

    def test_observer_and_incomplete_transport(self):
        _, opts = self.simulate()
        for rows, visible in ((sample(), True), (OLD["sample"](), False)):
            monitor = self.live.FrameProgress(opts, "swdecode")
            source, receipt, text = Mock(), {}, StringIO()
            payload = raw(rows)
            source.recv.side_effect = [payload[:7], payload[7:130], payload[130:], b""]
            self.assertEqual(self.live.read_probe(source, "swdecode", receipt, monitor), payload)
            with redirect_stdout(text):
                monitor.flush()
            self.assertEqual(len(text.getvalue().splitlines()), len(rows)-1 if visible else 0)
            self.assertEqual(text.getvalue().startswith("Software progress cores "), visible)
        source.recv.side_effect = [bytes(4097)]
        with self.assertRaises(ValueError):
            self.live.read_probe(source, "swdecode", {})
        for change in (dict(end="reset"), dict(end="timeout"), dict(speed=75), dict(cpu=65001)):
            self.assertFalse(self.replay(opts, sample(), **change)[1]["capture_and_probes_ok"])
        _, interrupted = self.replay(opts, sample()[:-1], end="truncated")
        self.assertFalse(interrupted["capture_and_probes_ok"])
        self.assertEqual(interrupted["swdecode"]["status"], "interrupted")
        self.assertNotIn("cores", interrupted["swdecode"])

    def test_replay_binds_samples_to_verified_frames_and_live_record(self):
        _, opts = self.simulate()
        for n in range(31):
            rows = sample(status="timeout", frames=n)
            _, summary = self.replay(opts, rows)
            obs = summary["swdecode"]
            self.assertEqual(obs["clips"], rows[-1]["clips"])
            self.assertEqual(obs["cores"], rows[-1]["cores"])
            self.assertEqual(obs["cores"][6:].count("."), sum(n < f for f in (1, 4, 8, 16, 24, 30)))
            self.assertFalse(summary["capture_and_probes_ok"])
        _, failed = self.replay(opts, sample(status="asset_error"))
        self.assertEqual(failed["swdecode"]["cores"], "."*12)
        self.assertFalse(failed["capture_and_probes_ok"])
        for bad in ("?"*12, "."*12, "0"*11, "8"*10+"..", "０"*10+"..", None):
            early = sample(status="timeout", frames=16)
            early[-1]["cores"] = bad
            with self.subTest(cores=bad), self.assertRaises(ValueError):
                self.replay(opts, early)
        rows = sample()
        rows[-1]["cores"] = "?"*12
        c, summary = self.replay(opts, rows)
        self.assertTrue(summary["capture_and_probes_ok"])
        self.assertEqual(summary["swdecode"]["cores"], "?"*12)
        live = json.loads((c.folder / "live.json").read_bytes())
        live["probes"]["swdecode"]["cores"] = "0"*12
        c.save("live", live)
        with self.assertRaises(ValueError):
            summarize(c.folder)


if __name__ == "__main__":
    unittest.main()
