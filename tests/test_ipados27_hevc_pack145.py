# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v15 pack selection. No firmware, media codec, signer or device."""
from hashlib import sha256
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

GATES = runpy.run_path(str(Path(__file__).with_name("test_ipados27_video_negotiation_gates26.py")))
CHAIN = "--av-local --av-hd --av-hd-hevc --av-idr --av-handoff --av-shared --av-eligibility".split()
OPT = "--av-main720"
LAB = "--av-hevc-main-lab"
PIN = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"
BODY = b"X" * 2735


class Main720Pack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = GATES["NegotiationGates"]
        parent.setUpClass()
        cls.gates = parent()
        cls.pack = parent.pack
        cls.gate = cls.pack["gate"]

    def simulate(self, enabled=True, lab=False, data=BODY):
        flags = CHAIN + ([OPT] if enabled else []) + ([LAB] if lab else [])
        kernel = self.gate.SILENT_KERNEL + (b" " + self.gate.HEVC_MAIN_MARKER if lab else b"")
        stage = Mock(wraps=self.pack["stage_live_tools"])
        with (patch.dict(self.pack, stage_live_tools=stage),
              patch.object(self.gate, "SILENT_KERNEL", kernel),
              patch.object(self.gate, "MAIN720_SHA", sha256(BODY).hexdigest()),
              patch.object(self.gate, "main720_asset", return_value=data) as load,
              patch.object(self.gate, "hd_asset", return_value=b"old") as old):
            build, report, opts = self.gates.simulate(*flags, kind="av")
        if enabled:
            old.assert_not_called()
            load.assert_called_once_with()
            self.assertIs(stage.call_args.kwargs["av_main720"], True)
            self.assertIs(build.pop("main720"), True)
            self.assertIs(report["av_main720"], True)
            name, payload = self.gate.MAIN720_NAME, BODY
        else:
            load.assert_not_called()
            old.assert_called_once_with(hevc=True)
            self.assertNotIn("av_main720", stage.call_args.kwargs)
            self.assertNotIn("main720", build)
            self.assertNotIn("av_main720", report)
            name, payload = self.gate.HD_HEVC_NAME, b"old"
        self.assertEqual(build, dict(local=True, hd=True, hd_hevc=True, idr=True,
                                     handoff=True, shared=True, eligibility=True))
        media = [row for row in stage.call_args.args[0] if row[0].lower().endswith(".mp4")]
        self.assertEqual(media, [("wifi-bin/" + name, 0o644, payload)])
        self.assertEqual(set(report["variants"]), {"live"})
        self.assertIs(report["muted_adsp"], True)
        self.assertIs(report["audio_workers_disabled"], True)
        if lab:
            self.assertIs(report["av_hevc_main_lab"], True)
        else:
            self.assertNotIn("av_hevc_main_lab", report)
        self.assertEqual(opts["seconds"], 95)
        self.assertIs(opts.get("av_main720", False), enabled)
        self.assertIs(self.gate.hevc_main_report(report), lab)
        return report

    def test_independent_input_and_lab(self):
        for lab in (False, True):
            with self.subTest(lab=lab):
                old = self.simulate(False, lab)
                new = self.simulate(True, lab)
                files = [f.replace(self.gate.HD_HEVC_NAME, self.gate.MAIN720_NAME)
                         for f in old["addon_files"]]
                self.assertEqual(new, dict(old, av_main720=True, addon_files=files))

    def test_pin_and_rejection_before_staging(self):
        self.assertEqual(self.gate.MAIN720_NAME, f"tb321fu-av27-265-{PIN[:16]}.mp4")
        self.assertEqual((self.gate.MAIN720_BYTES, self.gate.MAIN720_SHA), (2735, PIN))
        self.assertEqual(self.gate.av_fixtures()[self.gate.MAIN720_NAME], (2735, PIN))
        for corrupt in (BODY[:-1], BODY + b"X", b"Y" + BODY[1:], bytearray(BODY), None):
            with self.subTest(kind=type(corrupt)), self.assertRaisesRegex(ValueError, "HEVC Main 720p asset"):
                self.simulate(data=corrupt)

    def test_exclusive_95s_muted_live_cli(self):
        args = [*GATES["BASE"], "--av-probe", *CHAIN, OPT]
        for missing in args[:-1]:
            self.gates.reject([arg for arg in args if arg != missing])
        for conflict in ("--no-iris", "--vt-fixture", "--vt-sequence", "--av-delivery",
                         "--app-probe", "--cv-probe", "--swdecode-probe", "--frame-probe",
                         "--video-probe", "--perf-probe", "--draw-probe", "--autoreset=90",
                         "--extra-arg=vt-direct=1"):
            self.gates.reject(args + [conflict])

    def test_stage_rejects_wrong_types_and_surplus_clips(self):
        stage = self.pack["stage_live_tools"]
        flags = dict.fromkeys(("av", "av_local", "av_hd", "av_hd_hevc", "av_idr",
                               "av_handoff", "av_shared", "av_eligibility", "av_main720"), True)
        invalid = [{"av_main720": value} for value in (0, 1, "true", None)]
        invalid += [{key: value} for key in flags if key != "av_main720" for value in (False, 1)]
        invalid += [dict(av_delivery=True), dict(vt_sequence=True)]
        with patch.dict(self.pack, runpy=Mock(run_path=Mock(side_effect=AssertionError("unexpected build")))):
            for bad in invalid:
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    stage([], None, video=False, **(flags | bad))
            for name in (self.gate.MAIN720_NAME, self.gate.HD_HEVC_NAME, "extra.MP4"):
                with self.assertRaisesRegex(ValueError, "pre-existing HD movie"):
                    stage([("wifi-bin/" + name, 0o644, b"")], None, video=False, **flags)


if __name__ == "__main__":
    unittest.main()
