# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the opt-in pool observation to the v12 IDR test's sample, counters and stop conditions."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
PREV = runpy.run_path(str(HERE / "test_ipados27_av_handoff_bind109.py"))
V13 = runpy.run_path(str(HERE / "test_ipados27_av_shared_protocol126.py"))
COMPARE = PREV["OLD"]["COMPARE"]
summarize = PREV["summarize"]
FLAGS = (*PREV["FLAGS"], "--av-shared")


def packet(stage="ok", **extra):
    return dict(V13["report"](stage, **extra), cpu_mc=55000)


class SharedBinding(unittest.TestCase):
    replay = PREV["HandoffBinding"].replay

    @classmethod
    def setUpClass(cls):
        prev = PREV["HandoffBinding"]
        prev.setUpClass()
        cls.gates, cls.live, cls.gate = prev.gates, prev.live, prev.gate

    def simulate(self):
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, meta, opts = self.gates.simulate(*FLAGS, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, idr=True, handoff=True, shared=True))
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        return meta, opts

    def test_explicit_only(self):
        before, original = PREV["HandoffBinding"].simulate(self)
        meta, opts = self.simulate()
        self.assertNotIn("av_shared", before)
        self.assertEqual(meta, dict(before, av_shared=True))
        self.assertEqual(opts, dict(original, av_shared=True))
        self.assertIs(meta["av_shared"], True)
        self.assertIs(opts["av_shared"], True)
        self.assertEqual(self.gates.options(dict(before, av_shared=False)), original)
        full = PREV["OLD"]["HD"]["V8"]["CLI"]["BASE"] + ["--av-probe", *FLAGS]
        for mode in ("--av-probe", *FLAGS[:-1], "--muted", "--live-only", "--live-telemetry"):
            self.gates.reject([k for k in full if k != mode])
        for mode in ("--av-delivery", "--autoreset=90", "--app-probe", "--frame-probe", "--no-iris"):
            self.gates.reject(full + [mode])

    def test_absent_result_and_strict_dependencies(self):
        meta, _ = self.simulate()
        c, opts, result = self.replay(None)
        self.assertIsNone(result["av"])
        self.assertFalse(result["capture_and_probes_ok"])
        stage = dict(av=True, av_local=True, av_hd=True, av_hd_hevc=True, av_idr=True,
                     av_handoff=True, av_shared=True, video=False)
        for key in ("av_shared", "av_handoff", "av_idr", "av_hd_hevc", "av_hd", "av_local"):
            for bad in ((0, 1, "true", None, []) if key == "av_shared" else (False, 1)):
                change = {key: bad}
                with self.subTest(key=key, value=bad):
                    with self.assertRaises(ValueError):
                        self.gates.options(meta | change)
                    with self.assertRaises(ValueError):
                        self.gates.pack["stage_live_tools"]([], None, **(stage | change))
                    c.save("image", opts | change)
                    with self.assertRaises(ValueError):
                        summarize(c.folder)

    def test_version_and_observation_are_bound_to_raw_line(self):
        _, old = PREV["HandoffBinding"].simulate(self)
        for extra in ({}, {"shared_status": 0}, {"shared_status": -123},
                      {"shared_status": 0, "shared": False}, {"shared_status": 0, "shared": True}):
            sample = packet("vt", **extra)
            c, opts, result = self.replay(sample)
            self.assertFalse(result["capture_and_probes_ok"])
            self.assertEqual(result["av"]["results"], sample["results"])
            self.assertEqual(result["av"]["status"], "vt")
            source = Mock()
            raw = V13["line"](sample)
            source.recv.side_effect = [raw[:15], raw[15:], b""]
            parsed = self.live.parse_probe("av", self.live.read_probe(source, "av"), opts)
            self.live.check_probe_mode("av", parsed, opts)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("av", parsed, old)
            c.save("image", old)
            with self.assertRaises(ValueError):
                summarize(c.folder)
            c.save("image", opts)
            saved = json.loads((c.folder / "live.json").read_bytes())
            saved["probes"]["av"]["results"][0]["vt"].update(shared_status=0, shared=not extra.get("shared", False))
            c.save("live", saved)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        for status in ("ok", "vt", "timeout"):
            with self.assertRaises(ValueError):
                self.replay(PREV["report"](status))
        for status in ("reader", "counters", "snapshot", "thermal", "timeout", "reader_exception", "ok"):
            _, _, r = self.replay(packet(status))
            self.assertEqual(r["av"]["status"], status)
            self.assertIs(r["capture_and_probes_ok"], status == "ok")
        for change in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75)), dict(gate=dict(thermalSamples=320))):
            _, _, result = self.replay(packet(), **change)
            self.assertFalse(result["av"]["temperature_matches"])
            self.assertFalse(result["capture_and_probes_ok"])

    def test_image_payload_binding(self):
        pair = COMPARE["pair"]
        binary, clip = "wifi-bin/tb321fu-av27", "wifi-bin/" + pair.HD_HEVC_NAME
        media = b"mock-hevc"
        meta, _ = self.simulate()
        opts = {k: v for k, v in meta.items()
                if k.startswith("av_") or k in ("muted_adsp", "vt_sequence", "vt_fixture")}
        original = (pair.HD_HEVC_NAME.encode(), pair.sha(media).encode(), b"AVAssetReaderTrackOutput",
                    b"_VTDecompressionSessionDecodeFrameWithOutputHandler", b"reader_us", b"vt_us",
                    b"pixel_status", b"hardware_status", b"handoff", b"counters", b"kern.tb321fu.vtraster27",
                    b"kern.tb321fu.vtdelivery27")
        markers = (b"shared_status", b"_kVTDecompressionPropertyKey_PixelBufferPoolIsShared")

        def check(tokens, **overrides):
            body = b"".join(k + b"\0" for k in tokens)
            blob, info = COMPARE["CompareTests"].addon_fixture({binary: 0o755}, **{binary: body, clip: media})
            with patch.object(pair, "code_hash", return_value="5"*40), patch.object(pair, "HD_HEVC_SHA", pair.sha(media)):
                return pair.addon(blob, opts | info | overrides, None)

        check(original, av_shared=False)
        check(original + markers)
        for value in (False, 0, 1, None, []):
            with self.assertRaises(ValueError):
                check(original + markers, av_shared=value)
        for marker in markers:
            with self.assertRaises(ValueError):
                check(original + (marker,))
            with self.assertRaises(ValueError):
                check(original + (marker,), av_shared=False)
        with self.assertRaises(ValueError):
            check(original + markers, av_handoff=False)


if __name__ == "__main__":
    unittest.main()
