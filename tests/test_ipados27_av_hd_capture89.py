# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind one fixed silent AVC file, the v8 report and both thermal samples."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
RAW = runpy.run_path(str(TESTS / "test_ipados27_results25.py"))
CLI = runpy.run_path(str(TESTS / "test_ipados27_video_negotiation_gates26.py"))
WIRE = runpy.run_path(str(TESTS / "test_ipados27_av_hd89.py"))
AV = runpy.run_path(str(TESTS.parent / "tools/tb321fu-av27/build.py"))
FLAGS = ("--av-local", "--av-hd")


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def simulate(self):
        gate = self.gates.pack["gate"]
        # Read the real pinned file before the simulator takes over Path I/O.
        payload = gate.hd_asset()
        self.assertEqual(len(payload), WIRE["P"]["HD_FILE_BYTES"])
        with patch.object(gate, "hd_asset", return_value=payload) as load:
            args, report, opts = self.gates.simulate(*FLAGS, kind="av")
        load.assert_called_once_with()
        self.assertEqual(args, dict(local=True, hd=True))
        self.assertEqual([s for s in report["addon_files"] if s.endswith(".mp4")],
                         ["wifi-bin/" + gate.HD_ASSET_NAME])
        self.assertTrue(self.live.av_hd_mode(opts))
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        return report, opts

    def test_arguments(self):
        base = CLI["BASE"] + ["--av-probe", *FLAGS]
        for missing in ("--av-probe", "--av-local", "--live-only", "--muted", "--live-telemetry"):
            self.gates.reject([s for s in base if s != missing])
        for flag in ("--autoreset=90", "--vt-sequence", "--vt-fixture", "--app-probe",
                     "--extra-arg=tb-vf=1", "--extra-arg=vt-direct=2", "--perf-probe", "--cv-probe",
                     "--swdecode-probe", "--frame-probe", "--draw-probe", "--video-probe"):
            self.gates.reject([*base, flag])
        for bad in (dict(local=False), dict(sequence=True), dict(hd=1), dict(hd=None)):
            with self.assertRaises(ValueError):
                AV["build_executable"](None, **(dict(hd=True, local=True) | bad))

    def test_cannot_mix_files_or_modes(self):
        report, opts = self.simulate()
        names = report["addon_files"]
        mp4, = [s for s in names if s.lower().endswith(".mp4")]
        for change in (dict(av_hd=0), dict(av_hd=False), dict(av_local=False), dict(av_marker_stats=True),
                       dict(muted_adsp=False), dict(vt_sequence=True), dict(swdecode_local_url=True),
                       dict(addon_files=names + [mp4]), dict(addon_files=names + ["other.MP4"]),
                       dict(addon_files=[s for s in names if s != mp4])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.gates.options(report | change)
        stage = self.gates.pack["stage_live_tools"]
        params = dict(av=True, av_local=True, av_hd=True, video=False)
        for bad in (dict(av_local=False), dict(av=False), dict(vt_sequence=True), dict(frame=True),
                    dict(swdecode=True), dict(app=True), dict(av_hd=1)):
            with self.assertRaises(ValueError):
                stage([], None, **(params | bad))
        for name in (mp4, "movie.Mp4", "wifi-bin/tb321fu-av27-rogue"):
            with self.assertRaisesRegex(ValueError, "pre-existing"):
                stage([(name, 0o644, b"")], None, **params)
        for version in range(1, 8):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("av", dict(version=version, t=45), opts)

    def replay(self, report, points=(40, 45, 90), gate=None):
        _, opts = self.simulate()
        c = RAW["Results"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.save("image", opts)
        def snap(t):
            aux = dict(thermalStage=2, thermalSamples=t*8, speedLimitPct=100)
            if t == 45:
                aux.update(gate or {})
            return RAW["snapshot"](t, aux=aux)
        c.capture(*(snap(t) for t in points))
        if report is not None:
            data = json.loads((c.folder / "live.json").read_bytes())
            raw = WIRE["wire"](report)
            (c.folder / "av.jsonl").write_bytes(raw)
            data["probes"] = dict(av=self.live.parse_probe("av", raw, opts))
            c.save("live", data)
        return c, opts, RAW["summarize"](c.folder)

    def test_strict_and_partial(self):
        for stage in ("ok", "decoded_pts", "count"):
            row = (WIRE["result"]("count", n=0, empty_markers=30) if stage == "count"
                   else WIRE["result"](stage))
            p = WIRE["packet"](row, cpu_mc=55000)
            c, opt, summary = self.replay(p)
            self.assertTrue(summary["av"]["temperature_matches"])
            self.assertIs(summary["capture_and_probes_ok"], stage == "ok")
            for bad in (dict(av_hd=False), dict(av_hd=1), dict(av_local=False), dict(av_marker_stats=True),
                        dict(muted_adsp=False), dict(seconds=90), dict(vt_sequence=True), dict(app=True)):
                c.save("image", opt | bad)
                with self.assertRaises(ValueError):
                    RAW["summarize"](c.folder)
            c.save("image", opt)
            (c.folder / "av.jsonl").write_bytes(WIRE["wire"](p | dict(cpu_mc=55900)))
            with self.assertRaises(ValueError):
                RAW["summarize"](c.folder)

    def test_gate_and_missing_data(self):
        p = WIRE["packet"](WIRE["result"](), cpu_mc=55000)
        for bad in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=76)),
                    dict(gate=dict(thermalSamples=320)), dict(gate=dict(thermalCritActive=1))):
            _, _, row = self.replay(p, **bad)
            self.assertFalse(row["capture_and_probes_ok"])
            self.assertFalse(row["av"]["temperature_matches"])
        c, opt, row = self.replay(None)
        self.assertFalse(row["capture_and_probes_ok"])
        self.assertIsNone(row["av"])
        c.save("image", opt | dict(av_hd="true"))
        with self.assertRaises(ValueError):
            RAW["summarize"](c.folder)
