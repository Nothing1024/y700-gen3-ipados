# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline AV v14 binding with synthetic IDR reports, mock tools and no devices."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_shared_bind126.py")))
summarize, line = OLD["summarize"], OLD["V13"]["line"]
FLAGS = (*OLD["FLAGS"], "--av-eligibility")
OBSERVED = dict(hevc=True, asset=True, track=True, decodable=True, us=41)


def packet(status="ok", **vt):
    report = OLD["packet"](status, **vt)
    report["version"] = 14
    if report["results"]:
        reader = report["results"][0]["reader"]
        reader["eligibility"] = OBSERVED.copy() if reader["tracks"] else None
    return report


class EligibilityBinding(unittest.TestCase):
    replay = OLD["SharedBinding"].replay

    @classmethod
    def setUpClass(cls):
        prev = OLD["SharedBinding"]
        prev.setUpClass()
        cls.gates, cls.live, cls.gate = prev.gates, prev.live, prev.gate

    def simulate(self):
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, meta, opts = self.gates.simulate(*FLAGS, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, idr=True,
                                    handoff=True, shared=True, eligibility=True))
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        return meta, opts

    def test_explicit_extension_of_one_muted_shared_job(self):
        before, original = OLD["SharedBinding"].simulate(self)
        meta, opts = self.simulate()
        for old, new in ((before, meta), (original, opts)):
            self.assertNotIn("av_eligibility", old)
            self.assertIs(new["av_eligibility"], True)
            self.assertEqual(new, dict(old, av_eligibility=True))
        cli = OLD["PREV"]["OLD"]["HD"]["V8"]["CLI"]
        full = cli["BASE"] + ["--av-probe", *FLAGS]
        for flag in ("--muted", "--live-only", "--live-telemetry", "--av-probe", *OLD["FLAGS"]):
            self.gates.reject([k for k in full if k != flag])
        for flag in ("--av-delivery", "--autoreset=90", "--vt-sequence", "--vt-fixture", "--no-iris",
                     "--app-probe", "--frame-probe", "--video-probe", "--swdecode-probe", "--perf-probe",
                     "--draw-probe", "--cv-probe", "--extra-arg=vt-direct=2", "--extra-arg=tb-vf=1"):
            self.gates.reject(full + [flag])

    def test_dependencies_before_any_observation(self):
        meta, _ = self.simulate()
        c, opts, summary = self.replay(None)
        self.assertIsNone(summary["av"])
        self.assertFalse(summary["capture_and_probes_ok"])
        stage = dict(video=False, av=True, av_local=True, av_hd=True, av_hd_hevc=True,
                     av_idr=True, av_handoff=True, av_shared=True, av_eligibility=True)
        invalid = [dict(av_eligibility=v) for v in (False, 0, 1, 1.0, "true", None, [])]
        invalid += [{k: v} for k in ("av_local", "av_hd", "av_hd_hevc", "av_idr", "av_handoff", "av_shared")
                    for v in (False, 1)]
        invalid += [dict(av_delivery=True), dict(vt_sequence=True), dict(swdecode_local_url=True)]
        for delta in invalid:
            with self.subTest(change=delta):
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                if delta.get("av_eligibility") is not False:
                    with self.assertRaises(ValueError):
                        self.gates.pack["stage_live_tools"]([], None, **(stage | delta))
                c.save("image", opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for delta in (dict(seconds=90), dict(seconds=95.0), dict(muted_adsp=False), dict(av=False)):
            c.save("image", opts | delta)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        live = meta["variants"]["live"]
        args = live["kernel_args"]
        for key in ("autoreset=95", "audio=0", "adsp=2", "battery=1", "tb321fu-iris33=1"):
            live["kernel_args"] = args + " " + key
            with self.assertRaises(ValueError):
                self.gates.options(meta)

    def test_two_versions_bind_even_on_empty_or_unsuccessful_reports(self):
        _, old = OLD["SharedBinding"].simulate(self)
        _, new = self.simulate()
        for status in ("ok", "vt", "reader", "counters", "snapshot", "thermal", "reader_exception", "timeout"):
            for obj, yes, no in ((OLD["packet"](status), old, new), (packet(status), new, old)):
                source = Mock()
                raw = line(obj)
                source.recv.side_effect = [raw[:7], raw[7:24], raw[24:], b""]
                parsed = self.live.parse_probe("av", self.live.read_probe(source, "av"), yes)
                self.live.check_probe_mode("av", parsed, yes)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("av", parsed, no)
            with self.assertRaises(ValueError):
                self.replay(OLD["packet"](status))
            c, _, result = self.replay(packet(status))
            self.assertEqual(result["av"]["status"], status)
            self.assertIs(result["capture_and_probes_ok"], status == "ok")
            c.save("image", old)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_observations_neither_replace_pixels_nor_override_thermal_gates(self):
        for status in ("ok", "vt", "reader", "counters"):
            obj = packet(status, **(dict(shared_status=0, shared=False) if status == "vt" else {}))
            row = obj["results"][0]
            for flag in (True, False, None):
                row["reader"]["eligibility"] = dict(hevc=flag is True, asset=flag, track=flag,
                                                   decodable=flag, us=row["reader_us"])
                _, _, result = self.replay(obj)
                self.assertEqual(result["av"]["results"], [row])
                self.assertIs(result["capture_and_probes_ok"], status == "ok")
        for change in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75)), dict(gate=dict(thermalSamples=320))):
            _, _, result = self.replay(packet(), **change)
            self.assertFalse(result["av"]["temperature_matches"])
            self.assertFalse(result["capture_and_probes_ok"])
        obj = packet("reader")
        obj["results"][0]["reader"].update(status="tracks", tracks=False, samples=0, markers=0,
                                           timing=False, eligibility=None)
        _, _, result = self.replay(obj)
        self.assertFalse(result["capture_and_probes_ok"])
        self.assertIsNone(result["av"]["results"][0]["reader"]["eligibility"])
        obj["results"][0]["reader"]["eligibility"] = OBSERVED
        with self.assertRaises(ValueError):
            self.replay(obj)

    def test_archive_rechecks_types_and_raw_reader_bounds(self):
        c, _, _ = self.replay(packet())
        original = (c.folder / "live.json").read_bytes()
        for key, bad in (("hevc", 1), ("asset", None), ("track", 1), ("decodable", False), ("us", 41.0)):
            live = json.loads(original)
            live["probes"]["av"]["results"][0]["reader"]["eligibility"][key] = bad
            c.save("live", live)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        for key, bad in (("hevc", None), ("track", 0), ("us", True), ("us", 11857), ("extra", True)):
            obj = packet()
            obj["results"][0]["reader"]["eligibility"][key] = bad
            live = json.loads(original)
            live["probes"]["av"] = obj
            c.save("live", live)
            (c.folder / "av.jsonl").write_bytes(line(obj))
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_payload_binds_both_fields_and_the_import(self):
        pair = OLD["COMPARE"]["pair"]
        binary, clip = "wifi-bin/tb321fu-av27", "wifi-bin/" + pair.HD_HEVC_NAME
        media = b"synthetic-hevc"
        meta, _ = self.simulate()
        base = {k: v for k, v in meta.items() if k.startswith("av_") or k == "muted_adsp"}
        del base["av_eligibility"]
        old = (pair.HD_HEVC_NAME.encode(), pair.sha(media).encode(), b"AVAssetReaderTrackOutput",
               b"_VTDecompressionSessionDecodeFrameWithOutputHandler", b"reader_us", b"vt_us",
               b"pixel_status", b"hardware_status", b"handoff", b"counters", b"kern.tb321fu.vtraster27",
               b"kern.tb321fu.vtdelivery27", b"shared_status", b"_kVTDecompressionPropertyKey_PixelBufferPoolIsShared")
        symbol = b"_VTIsHardwareDecodeSupported"
        extra = (b"eligibility", b"decodable", symbol)
        new = old + extra

        def check(tokens, *, enabled=True, imports=symbol, code=0, mode=0o755, **delta):
            body = b"".join(token + b"\0" for token in tokens)
            fixture = OLD["COMPARE"]["CompareTests"].addon_fixture
            blob, info = fixture({binary: mode}, **{binary: body, clip: media})
            opts = base | (dict(av_eligibility=True) if enabled else {})
            nm = Mock(returncode=code, stdout=imports + b"\n")
            with (patch.object(pair, "code_hash", return_value="5"*40),
                  patch.object(pair, "HD_HEVC_SHA", pair.sha(media)),
                  patch.object(pair.subprocess, "run", return_value=nm) as run):
                pair.addon(blob, opts | info | delta, None)
            if enabled:
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][:-1], ["nm", "-arch", "arm64e", "-uj"])
            else:
                run.assert_not_called()

        check(new)
        check(old, enabled=False)
        for key in new:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                check(tuple(k for k in new if k != key))
        for key in extra:
            with self.assertRaises(ValueError):
                check(old + (key,), enabled=False)
        for key in extra[:2]:
            with self.assertRaises(ValueError):
                check(new + (key,))
            with self.assertRaises(ValueError):
                check(tuple(b"prefix" + k if k == key else k for k in new))
        for delta in (dict(enabled=False), dict(mode=0o644), dict(code=1), dict(imports=symbol+b"Other"),
                      dict(av_shared=False), dict(av_handoff=1), dict(av_delivery=True), dict(muted_adsp=False)):
            with self.assertRaises(ValueError):
                check(new, **delta)
        with self.assertRaises(ValueError):
            check(old, enabled=False, av_eligibility=False)


if __name__ == "__main__":
    unittest.main()
