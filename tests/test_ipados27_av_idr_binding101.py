# SPDX-License-Identifier: BSD-2-Clause-Patent
"""In-memory HEVC IDR image, binary-marker, capture and replay binding."""
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / "test_ipados27_av_delivery_capture92.py"))
V11 = runpy.run_path(str(TESTS / "test_ipados27_av_idr_protocol101.py"))
with patch.object(sys, "path", [str(TESTS), *sys.path]):
    COMPARE = runpy.run_path(str(TESTS / "test_ipados27_compare25.py"))
HD = OLD["OLD"]
FLAGS = HD["FLAGS"]
MODE = "--av-idr"
summarize = OLD["summarize"]


def report(status="ok"):
    return V11["report"](status) | dict(cpu_mc=55000)


class IDRBinding(unittest.TestCase):
    replay = OLD["DeliveryCapture"].replay

    @classmethod
    def setUpClass(cls):
        OLD["DeliveryCapture"].setUpClass()
        cls.gates = OLD["DeliveryCapture"].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack["gate"]

    def simulate(self):
        with patch.object(self.gate, "hd_asset", return_value=b"mock") as load:
            args, meta, opts = self.gates.simulate(*FLAGS, MODE, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, idr=True))
        self.assertEqual(self.live.enabled_probes(opts), ["av"])
        for value in (meta, opts):
            for k in ("av_idr", "av_hd_hevc", "av_hd", "av_local", "muted_adsp"):
                self.assertIs(value[k], True)
            self.assertNotIn("av_delivery", value)
        return meta, opts

    def test_same_hevc_file_and_gov2_independence(self):
        meta, opts = self.simulate()
        self.assertEqual([k for k in meta["addon_files"] if k.endswith(".mp4")],
                         ["wifi-bin/" + self.gate.HD_HEVC_NAME])
        for delivery in (True, False):
            with patch.object(self.gate, "hd_asset", return_value=b"mock"):
                args, before, old = self.gates.simulate(*(OLD["FLAGS"] if delivery else FLAGS), kind="av")
            self.assertNotIn("av_idr", before)
            self.assertNotIn("av_idr", old)
            self.assertNotIn("idr", args)
            self.assertEqual(meta["variants"], before["variants"])
            self.assertEqual(meta["addon_files"], before["addon_files"])
            self.assertEqual(self.gates.options(before | dict(av_idr=False)), old)
            self.assertEqual(opts, {k:v for k,v in old.items() if k != "av_delivery"} | dict(av_idr=True))
        chain = ("early_telemetry sensor_stats load_stats kernel_time startup_stats host_vm host_sched "
                 "host_sched_on_tick governor_stats thermal_peaks idle_detail idle_pairs thermal_runs "
                 "bt_timing bt_accept bt_commit gpu_fences ddr_votes")
        meta.update(dict.fromkeys(chain.split(), True))
        meta["variants"]["live"]["kernel_args"] += (
            " tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1 tb-go=2 tb-tp=1 tb-gi=2 tb-th=1 tb-bm=3 tb-fn=1")
        combined = self.gates.options(meta)
        self.assertIs(self.live.selected_histories(combined)["governor"], self.live.gov_stats.DDR)
        self.live.check_probe_mode("av", report(), combined)

    def test_gate_requires_one_muted_hd_hevc_job_even_if_no_receipt(self):
        full = HD["V8"]["CLI"]["BASE"] + ["--av-probe", *FLAGS, MODE]
        for key in ("--av-probe", *FLAGS, "--muted", "--live-only", "--live-telemetry"):
            self.gates.reject([k for k in full if k != key])
        for extra in ("--av-delivery", "--autoreset=90", "--no-iris", "--vt-sequence", "--vt-fixture",
                      "--app-probe", "--frame-probe", "--video-probe", "--extra-arg=vt-direct=2"):
            self.gates.reject([*full, extra])
        meta, _ = self.simulate()
        c, opts, summary = self.replay(None)
        self.assertIsNone(summary["av"])
        self.assertFalse(summary["capture_and_probes_ok"])
        settings = dict(av=True, av_local=True, av_hd=True, av_hd_hevc=True, av_idr=True, video=False)
        for change in ([dict(av_idr=v) for v in (0, 1, None, [], "yes")] +
                       [dict(av_delivery=True), dict(av_hd_hevc=False), dict(av_hd_hevc=1), dict(av_local=False),
                        dict(av_hd=False), dict(vt_sequence=True), dict(swdecode_local_url=True)]):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.gates.pack["stage_live_tools"]([], None, **(settings | change))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | change)
                c.save("image", opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_reject_cross_version_even_for_empty_results(self):
        _, opts = self.simulate()
        previous = {k:v for k,v in opts.items() if k != "av_idr"}
        payload = V11["line"](report())
        s = Mock()
        s.recv.side_effect = [payload[:5], payload[5:], b""]
        parsed = self.live.parse_probe("av", self.live.read_probe(s, "av"), opts)
        self.live.check_probe_mode("av", parsed, opts)
        for version in (8, 9, 10):
            source = OLD["V" + str(version)]
            for old in (source["packet"](source["result"](), cpu_mc=55000),
                        source["packet"](status="timeout", cpu_mc=55000)):
                with self.assertRaises(ValueError):
                    self.replay(old)
        c, _, _ = self.replay(report("timeout"))
        for image in (previous, previous | dict(av_delivery=True)):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("av", parsed, image)
            c.save("image", image)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_raw_receipt_preservation_and_two_sample_gate(self):
        for status in ("reader", "vt", "ok", "thermal", "snapshot", "timeout"):
            receipt = report(status)
            _, _, summary = self.replay(receipt)
            self.assertEqual(summary["av"]["results"], receipt["results"])
            self.assertIs(summary["capture_and_probes_ok"], status == "ok")
        for args in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75)), dict(gate=dict(thermalSamples=320))):
            _, _, summary = self.replay(report(), **args)
            self.assertFalse(summary["capture_and_probes_ok"])
            self.assertFalse(summary["av"]["temperature_matches"])
        c, _, summary = self.replay(report())
        self.assertTrue(summary["av"]["temperature_matches"])
        live = json.loads((c.folder / "live.json").read_bytes())
        live["probes"]["av"]["results"][0]["vt"]["matched"] = 1
        c.save("live", live)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_synthetic_addon_idr_manifest_and_no_delivery(self):
        pair = COMPARE["pair"]
        binary, clip = "wifi-bin/tb321fu-av27", "wifi-bin/" + pair.HD_HEVC_NAME
        media = b"mock-hevc"
        meta, _ = self.simulate()
        opts = {k:v for k,v in meta.items() if k.startswith("av_") or k in ("muted_adsp", "vt_sequence", "vt_fixture")}
        pins = (pair.HD_HEVC_NAME.encode(), pair.sha(media).encode())
        tokens = (*pins, b"AVAssetReaderTrackOutput", b"_VTDecompressionSessionDecodeFrameWithOutputHandler",
                  b"reader_us", b"vt_us", b"pixel_status", b"hardware_status")
        code = b"".join(k + b"\0" for k in tokens)

        def check(program=code, file=media, mode=0o755, **flags):
            blob, data = COMPARE["CompareTests"].addon_fixture({binary: mode}, **{binary: program, clip: file})
            with (patch.object(pair, "code_hash", return_value="5"*40),
                  patch.object(pair, "HD_HEVC_SHA", pair.sha(media))):
                pair.addon(blob, opts | data | flags, None)

        check()
        for key in tokens:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(code.replace(key + b"\0", key + b"x\0"))
        for unexpected in (b"marker_info", b"luma_verified", b"delivery", b"kern.tb321fu.vtdelivery27"):
            with self.assertRaises(ValueError):
                check(code + unexpected + b"\0")
        for bad in (dict(av_idr=False), dict(av_idr=1), dict(av_delivery=True), dict(av_local=False),
                    dict(av_hd_hevc=False), dict(av_probe=False), dict(muted_adsp=False),
                    dict(mode=0o644), dict(file=b"wrong")):
            with self.assertRaises(ValueError):
                check(**bad)


if __name__ == "__main__":
    unittest.main()
