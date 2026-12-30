# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the one experimental kernel against the existing AV v14 probe."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
V14 = runpy.run_path(str(TESTS / "test_ipados27_av_eligibility_bind136.py"))
VERIFY = runpy.run_path(str(TESTS / "test_ipados27_governor_vote_binding99.py"))["VotePack"].verify
OPT = "--av-hevc-main-lab"
KEY = "av_hevc_main_lab"
TOKEN = "tb-hc143=1"


class MainPack(unittest.TestCase):
    replay = V14["EligibilityBinding"].replay

    @classmethod
    def setUpClass(cls):
        prev = V14["EligibilityBinding"]
        prev.setUpClass()
        cls.gates, cls.live, cls.gate = prev.gates, prev.live, prev.gate

    def simulate(self, flag=True, marker=True):
        mode = [OPT] if flag else []
        extra = b" " + self.gate.HEVC_MAIN_MARKER if marker else b""
        with (patch.object(self.gate, "hd_asset", return_value=b"mock") as load,
              patch.object(self.gate, "SILENT_KERNEL", self.gate.SILENT_KERNEL + extra)):
            args, report, opts = self.gates.simulate(*V14["FLAGS"], *mode, kind="av")
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, idr=True,
                                    handoff=True, shared=True, eligibility=True))
        return report, opts

    def test_mismatched_build(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled), self.assertRaisesRegex(SystemExit, "HEVC_MAIN_LAB"):
                self.simulate(enabled, not enabled)

    def test_only_an_unchanged_job(self):
        before, old = self.simulate(False, False)
        after, new = self.simulate()
        for r in (before, after):
            self.assertEqual(len(VERIFY(self, r)), 64)
        self.assertEqual({k for k in after if before.get(k) != after[k]}, {"variants", "kernel_sha256", KEY})
        self.assertEqual(new, dict(old, kernel_sha256=after["kernel_sha256"], av_hevc_main_lab=True))
        self.assertNotIn(KEY, old)
        self.assertEqual(after["variants"]["live"]["kernel_args"].replace(" " + TOKEN, ""),
                         before["variants"]["live"]["kernel_args"])
        self.assertEqual(self.live.enabled_probes(new), ["av"])

    def test_refuse_mixed_cli(self):
        args = ["--muted", "--live-only", "--live-telemetry", "--autoreset=95",
                "--extra-arg=tb-g2=2", "--av-probe", *V14["FLAGS"], OPT]
        for flag in ("--muted", "--live-only", "--live-telemetry", "--av-probe", *V14["FLAGS"]):
            self.gates.reject([k for k in args if k != flag])
        for flag in ("--vt-fixture", "--vt-sequence", "--no-iris", "--av-delivery", "--app-probe",
                     "--video-probe", "--swdecode-probe", "--frame-probe", "--autoreset=90",
                     "--extra-arg=vt-hevc=1", "--extra-arg=vt-hevc=0", "--extra-arg=vt-direct=2"):
            self.gates.reject(args + [flag])

    def test_report_and_capture(self):
        report, _ = self.simulate()
        before, _ = self.simulate(False, False)

        def reject(obj):
            with self.assertRaises(ValueError):
                self.gates.options(obj)
            with self.assertRaises(ValueError):
                VERIFY(self, obj)

        reject({k: v for k, v in report.items() if k != KEY})
        reject(before | {KEY: True})
        for field in ("av_eligibility", "av_probe", "av_local", "av_hd", "av_hd_hevc", "av_handoff",
                      "av_idr", "av_shared", "audio_workers_disabled", "muted_adsp", KEY):
            for value in (1, False, None, "yes"):
                with self.subTest(field=field, value=value):
                    reject(report | {field: value})
        for key in ("av_delivery", "av_marker_stats", "vt_fixture", "vt_sequence", "cv_probe", "app_probe"):
            with self.subTest(extra=key):
                reject(report | {key: True})
        reject(report | dict(variants=report["variants"] | dict(initdata={})))
        reject(report | dict(addon_files=report["addon_files"] + ["wifi-bin/tb321fu-app27"]))
        for key in (*self.gate.HEVC_MAIN_REQUIRED, "vt-hevc=0", "vt-direct=1", "tb-sf=0"):
            changed = deepcopy(report)
            changed["variants"]["live"]["kernel_args"] += " " + key
            with self.subTest(argument=key):
                reject(changed)

    def test_pixels_and_thermal_rules_unchanged(self):
        for status in ("ok", "vt", "thermal", "timeout", "counters", "reader"):
            record = V14["packet"](status)
            if record["results"] and record["results"][0]["reader"]["eligibility"]:
                record["results"][0]["reader"]["eligibility"]["hevc"] = status != "ok"
            _, _, result = self.replay(record)
            self.assertIs(result["capture_and_probes_ok"], status == "ok")
        c, opts, result = self.replay(None)
        self.assertIsNone(result["av"])
        self.assertFalse(result["capture_and_probes_ok"])
        for delta in ({KEY: False}, {KEY: 1}, {"av_eligibility": False}, {"av_shared": False},
                      {"av_idr": False}, {"av": False}, {"muted_adsp": False}, {"seconds": 90}):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                c.save("image", opts | delta)
                V14["summarize"](c.folder)


if __name__ == "__main__":
    unittest.main()
