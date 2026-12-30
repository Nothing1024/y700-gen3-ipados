# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the one HEVC file to v9 mode, raw observations and the two start samples."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
V8 = runpy.run_path(str(TESTS / "test_ipados27_av_hd_capture89.py"))
V9 = runpy.run_path(str(TESTS / "test_ipados27_av_hd90.py"))
FLAGS = (*V8["FLAGS"], "--av-hd-hevc")
summarize = V8["RAW"]["summarize"]


class HEVCCapture(unittest.TestCase):
    # Use the same synthetic 40/45/90s raw triples, live.json and raw AV file
    # as v8. replay() calls self.simulate() for the image being tested.
    replay = V8["Capture"].replay

    @classmethod
    def setUpClass(cls):
        V8["Capture"].setUpClass()
        cls.gates = V8["Capture"].gates
        cls.live = cls.gates.live
        cls.gate = cls.gates.pack["gate"]

    def simulate(self):
        payload = self.gate.hd_asset(hevc=True)
        staged = []
        stage = self.gates.pack["stage_live_tools"]

        def observe(entries, *args, **kw):
            out = stage(entries, *args, **kw)
            staged.extend(e for e in entries if e[0].lower().endswith(".mp4"))
            return out

        with (patch.object(self.gate, "hd_asset", return_value=payload) as load,
              patch.dict(self.gates.pack, stage_live_tools=observe)):
            args, report, opts = self.gates.simulate(*FLAGS, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True))
        name = "wifi-bin/" + self.gate.HD_HEVC_NAME
        self.assertEqual(staged, [(name, 0o644, payload)])
        self.assertEqual([f for f in report["addon_files"] if f.lower().endswith(".mp4")], [name])
        for obj in (report, opts):
            for key in ("av_local", "av_hd", "av_hd_hevc", "muted_adsp"):
                self.assertIs(obj[key], True)
            self.assertIs(obj["av_marker_stats"], False)
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        self.assertEqual(opts["seconds"], 95)
        return report, opts

    def test_arguments_and_exclusivity(self):
        base = V8["CLI"]["BASE"] + ["--av-probe", *FLAGS]
        for missing in ("--av-probe", "--av-local", "--av-hd", "--live-only", "--muted", "--live-telemetry"):
            self.gates.reject([f for f in base if f != missing])
        for flag in ("--autoreset=90", "--no-iris", "--vt-sequence", "--vt-fixture", "--app-probe",
                     "--extra-arg=tb-vf=1", "--extra-arg=vt-direct=2", "--perf-probe", "--cv-probe",
                     "--swdecode-probe", "--frame-probe", "--draw-probe", "--video-probe"):
            self.gates.reject([*base, flag])
        for change in (dict(local=False), dict(hd=False), dict(hd=1), dict(sequence=True),
                       dict(hd_hevc=1), dict(hd_hevc=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                V8["AV"]["build_executable"](None, **(dict(local=True, hd=True, hd_hevc=True) | change))

    def test_pinned_bytes_and_old_default(self):
        payload = self.gate.hd_asset(hevc=True)
        self.assertEqual(len(payload), 92580)
        self.assertEqual(self.gate.HD_HEVC_NAME, "tb321fu-av27-265-0be1a3eda669e1e8.mp4")
        self.assertEqual(self.gate.HD_HEVC_SHA, "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f")
        self.assertEqual(sha256(payload).hexdigest(), self.gate.HD_HEVC_SHA)
        self.assertEqual(self.gate.hd_asset(), self.gate.hd_asset(hevc=False))
        for value in (1, 0, None, "true"):
            with self.assertRaises(ValueError):
                self.gate.hd_asset(hevc=value)
        for bad in (payload[:-1], self.gate.hd_asset(), payload[:-1] + bytes([payload[-1] ^ 1])):
            with patch.object(Path, "read_bytes", return_value=bad), self.assertRaises(ValueError):
                self.gate.hd_asset(hevc=True)
        with patch.object(Path, "is_symlink", return_value=True), self.assertRaises(ValueError):
            self.gate.hd_asset(hevc=True)

    def test_modes_and_staged_names(self):
        report, opts = self.simulate()
        old, avc = V8["Capture"]().simulate()
        for o in (old, avc):
            self.assertNotIn("av_hd_hevc", o)
        for config, versions in ((opts, range(1, 9)), (avc, [9])):
            for version in versions:
                with self.subTest(version=version), self.assertRaises(ValueError):
                    self.live.check_probe_mode("av", dict(version=version, t=45), config)
        hevc, h264 = ("wifi-bin/" + n for n in (self.gate.HD_HEVC_NAME, self.gate.HD_ASSET_NAME))
        others = [f for f in report["addon_files"] if f != hevc]
        for files in ([], [h264], [hevc, hevc], [hevc, h264], [hevc, "other.MP4"]):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(addon_files=others + files))
        stage = self.gates.pack["stage_live_tools"]
        args = dict(video=False, av=True, av_local=True, av_hd=True, av_hd_hevc=True)
        for name in (hevc, h264, "other.Mp4", "wifi-bin/tb321fu-av27-rogue"):
            with self.assertRaisesRegex(ValueError, "pre-existing"):
                stage([(name, 0o644, b"")], None, **args)
        for change in (dict(av_hd=False), dict(av_local=False), dict(av_hd_hevc=1), dict(av_hd_hevc=None),
                       dict(vt_sequence=True), dict(swdecode_local_url=True)):
            with self.assertRaises(ValueError):
                self.gates.options(report | change)
            with self.assertRaises(ValueError):
                stage([], None, **(args | change))

    def test_marker_only_partial_and_complete(self):
        marks = [[i, 1, 16] for i in range(30)] + [[30, 2, 3], [31, 0, 0], [32, 3, 31]] * 2
        for stage, n in (("ok", 30), ("decoded_pts", 30), ("count", 0), ("count", 29)):
            row = V9["result"](stage, n, marks)
            _, _, summary = self.replay(V9["packet"](row, cpu_mc=55000))
            self.assertTrue(summary["av"]["temperature_matches"])
            self.assertEqual(summary["av"]["results"], [row])
            self.assertIs(summary["capture_and_probes_ok"], stage == "ok")
        empty = V9["result"]("count", 0)
        _, _, summary = self.replay(V9["packet"](empty, cpu_mc=55000))
        self.assertFalse(summary["capture_and_probes_ok"])
        self.assertEqual(summary["av"]["results"], [empty])

    def test_wire_must_match_archive_and_image(self):
        p = V9["packet"](V9["result"](), cpu_mc=55000)
        c, opts, _ = self.replay(p)
        for change in (dict(av_hd_hevc=False), dict(av_hd=False), dict(av_marker_stats=True),
                       dict(seconds=90), dict(muted_adsp=False), dict(app=True)):
            c.save("image", opts | change)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        _, avc = V8["Capture"]().simulate()
        c.save("image", avc)
        with self.assertRaises(ValueError):
            summarize(c.folder)
        c.save("image", opts)
        for bad in (p | dict(cpu_mc=54999), V9["packet"](V9["result"](info=[[0, 0, 0]]), cpu_mc=55000)):
            (c.folder / "av.jsonl").write_bytes(V9["wire"](bad))
            with self.assertRaises(ValueError):
                summarize(c.folder)
        # Both the file and live.json carry a valid AVC result under a HEVC image.
        old = V8["WIRE"]
        with self.assertRaises(ValueError):
            self.replay(old["packet"](old["result"](), cpu_mc=55000))

    def test_raw_and_live_must_both_survive(self):
        p = V9["packet"](V9["result"](info=[[0, 1, 16]]), cpu_mc=55000)
        c, _, summary = self.replay(p)
        self.assertTrue(summary["capture_and_probes_ok"])
        path = c.folder / "av.jsonl"
        path.unlink()
        with self.assertRaises(ValueError):
            summarize(c.folder)
        path.write_bytes(V9["wire"](p))
        live = json.loads((c.folder / "live.json").read_bytes())
        # JSON booleans must not be treated as equal to integer observations.
        live["probes"]["av"]["results"][0]["marker_info"][0][1] = True
        c.save("live", live)
        with self.assertRaises(ValueError):
            summarize(c.folder)
        c.save("live", live | dict(probes={}))
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_temperature_and_missing_observations(self):
        p = V9["packet"](V9["result"](), cpu_mc=55000)
        for report, args in ((p | dict(cpu_mc=55001), {}), (p, dict(points=(45, 90))),
                             (p, dict(gate=dict(thermalSamples=320))), (p, dict(gate=dict(speedLimitPct=76))),
                             (p, dict(gate=dict(thermalCritActive=1)))):
            _, _, summary = self.replay(report, **args)
            self.assertFalse(summary["av"]["temperature_matches"])
            self.assertFalse(summary["capture_and_probes_ok"])
        c, opts, summary = self.replay(None)
        self.assertIsNone(summary["av"])
        self.assertFalse(summary["capture_and_probes_ok"])
        for bad in (dict(av_hd_hevc="true"), dict(av_hd_hevc=1), dict(av_hd=False)):
            c.save("image", opts | bad)
            with self.assertRaises(ValueError):
                summarize(c.folder)


if __name__ == "__main__":
    unittest.main()
