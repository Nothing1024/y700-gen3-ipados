# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reader-window diagnostics and help only. No external commands or I/O with a device."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import os
import runpy
import sys
import unittest
from unittest.mock import patch


TESTS = Path(__file__).resolve().parent
V15 = runpy.run_path(str(TESTS / "test_ipados27_av_main720_protocol145.py"))


class AVMessages151(unittest.TestCase):
    def window(self, main720, lab, status="ok"):
        # The existing fake return fixture blocks subprocess.run, replaces
        # transport and leaves one snapshot. The two-point start window must fail.
        with patch.object(sys, "path", sys.path.copy()):
            fixture = runpy.run_path(str(TESTS / "test_ipados27_live25.py"))
        case = fixture["LiveReturnTests"]()
        try:
            case.setUp()
            case.action = "ok"
            options = case.config.return_value
            options.update(av=True, av_local=True, av_hd=True, av_hd_hevc=True,
                           av_idr=True, av_handoff=True, av_shared=True, av_eligibility=True,
                           muted_adsp=True, seconds=95)
            if main720:
                options["av_main720"] = True
            if lab:
                options["av_hevc_main_lab"] = True
            source = V15 if main720 else V15["V14"]
            report = source["parse_av"](source["line"](source["report"](status)))
            fixture["live"].check_probe_mode("av", report, options)
            result = case.observe.return_value
            result["probes"] = {"av": report}
            result["snapshots"][0]["compact"] = {"t": report["t"]}
            with self.assertRaises(ValueError) as raised:
                case.trial()
            case.observe.assert_called_once()
            return str(raised.exception)
        finally:
            case.doCleanups()

    def test_window_tracks_the_clip_independently_of_the_lab_descriptor(self):
        for main720, label in ((False, "1080p"), (True, "720p")):
            for lab in (False, True):
                with self.subTest(main720=main720, lab=lab):
                    self.assertEqual(self.window(main720, lab),
                                     f"{label} AVFoundation reader window not verified")

    def test_no_image_keeps_the_original_probe_failure(self):
        for main720 in (False, True):
            self.assertEqual(self.window(main720, True, "vt"), "Check skipped or failed probes")

    def test_help_distinguishes_the_default_and_single_main720_idr(self):
        gates = runpy.run_path(str(TESTS / "test_ipados27_video_negotiation_gates26.py"))["NegotiationGates"]
        gates.setUpClass()
        tool = TESTS.parent / "tools/tb321fu-av27/build.py"
        for command, option in ((gates.pack["main"], "--av-main720"),
                                (lambda: runpy.run_path(str(tool), run_name="__main__"), "--main720")):
            out = StringIO()
            with (patch.object(sys, "argv", ["tool", "--help"]), patch.dict(os.environ, COLUMNS="120"),
                  redirect_stdout(out),
                  self.assertRaises(SystemExit) as end):
                command()
            self.assertEqual(end.exception.code, 0)
            help_text = " ".join(out.getvalue().split())
            self.assertIn(f"1080p HEVC unless {option}", help_text)
            self.assertIn("720p HEVC Main IDR (AV v15)", help_text)
            prefix = option.removesuffix("main720")
            self.assertIn(f"1080p HEVC unless {option}, {prefix}reader329 or {prefix}player349 is set", help_text)
