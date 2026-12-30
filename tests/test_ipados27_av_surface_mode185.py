# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic mode, report, fixture, and executable checks for the single 720p surface request."""
from pathlib import Path
from hashlib import sha256
from unittest.mock import Mock, patch
import runpy
import unittest

TESTS = Path(__file__).resolve().parent
PACK = runpy.run_path(str(TESTS / "test_ipados27_hevc_pack145.py"))
GATE = runpy.run_path(str(TESTS / "test_ipados27_hevc_gate145.py"))
COMPARE = GATE["COMPARE"]
SURFACE = "--av-surface185"
KEY = "av_surface185"
BODY = PACK["BODY"]


class SurfaceMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for obj in (PACK["Main720Pack"], GATE["Main720Gate"]):
            obj.setUpClass()
        cls.mode = GATE["Main720Gate"]()
        cls.fixture = PACK["Main720Pack"]()

    def test_only_explicit_main720(self):
        f = self.fixture
        flags = [*PACK["GATES"]["BASE"], "--av-probe", *PACK["CHAIN"], PACK["OPT"], SURFACE]
        for missing in flags[:-1]:
            with self.subTest(missing=missing):
                f.gates.reject([k for k in flags if k != missing])
        for extra in ("--av-delivery", "--vt-sequence", "--vt-fixture", "--app-probe", "--cv-probe",
                      "--video-probe", "--perf-probe", "--frame-probe", "--swdecode-probe",
                      "--no-iris", "--autoreset=90", "--draw-probe"):
            with self.subTest(extra=extra):
                f.gates.reject([*flags, extra])
        required = dict.fromkeys(("av", "av_local", "av_hd", "av_hd_hevc", "av_idr", "av_handoff",
                                  "av_shared", "av_eligibility", "av_main720", KEY), True)
        with patch.dict(f.pack, runpy=Mock(run_path=Mock(side_effect=AssertionError("unexpected build")))):
            for field in required:
                for value in (None, 1, 0, "true", [], *(() if field == KEY else (False,))):
                    with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                        f.pack["stage_live_tools"]([], None, video=False, **(required | {field: value}))

    def test_single_fixed_clip_without_a_new_kernel_setting(self):
        f = self.fixture
        for lab in (False, True):
            kernel = f.gate.SILENT_KERNEL + (b" " + f.gate.HEVC_MAIN_MARKER if lab else b"")
            stack = PACK["CHAIN"] + [PACK["OPT"]] + ([PACK["LAB"]] if lab else [])
            with (patch.object(f.gate, "SILENT_KERNEL", kernel),
                  patch.object(f.gate, "MAIN720_SHA", sha256(BODY).hexdigest()),
                  patch.object(f.gate, "main720_asset", return_value=BODY)):
                ctrl, meta, mode = f.gates.simulate(*stack, kind="av")
                new, info, opts = f.gates.simulate(*stack, SURFACE, kind="av")
            self.assertNotIn("surface185", ctrl)
            self.assertNotIn(KEY, meta)
            self.assertNotIn(KEY, mode)
            self.assertEqual(new, dict(ctrl, surface185=True))
            self.assertEqual(info, dict(meta, av_surface185=True))
            self.assertEqual(opts, dict(mode, av_surface185=True))
            self.assertEqual([s for s in info["addon_files"] if s.lower().endswith(".mp4")],
                             ["wifi-bin/" + f.gate.MAIN720_NAME])

    def test_version_and_capture_must_match_even_without_results(self):
        m = self.mode
        for lab in (False, True):
            meta, opts = m.simulate(lab)
            target = meta | {KEY: True}
            new = m.gates.options(target)
            self.assertEqual(new, dict(opts, av_surface185=True))
            self.assertIs(m.gate.hevc_main_report(target), lab)
            self.assertEqual(m.live.enabled_probes(new), ["av"])
            self.assertEqual(len(GATE["PREV"]["VERIFY"](m, target)), 64)
            for v, source, other in ((16, new, opts), (15, opts, new)):
                m.live.check_probe_mode("av", {"version": v, "t": 45}, source)
                with self.assertRaises(ValueError):
                    m.live.check_probe_mode("av", {"version": v, "t": 45}, other)
            for k in (KEY, "av_main720", "av_eligibility", "av_shared", "av_idr", "av_handoff"):
                for val in (False, 1, 0, "true", None):
                    with self.subTest(k=k, val=val), self.assertRaises(ValueError):
                        m.gates.options(target | {k: val})
                    with self.assertRaises(ValueError):
                        m.gate.hevc_main_report(target | {k: val})
                    with self.assertRaises(ValueError):
                        m.live.av_hd_mode(new | {k: val})
            for key in ("av_main720", "av_eligibility", "av_shared"):
                with self.assertRaises(ValueError):
                    m.gate.hevc_main_report({k: v for k, v in target.items() if k != key})
                with self.assertRaises(ValueError):
                    m.live.av_hd_mode({k: v for k, v in new.items() if k != key})
            for delta in ({"app": True}, {"seconds": 90}, {"muted_adsp": False}, {"av_delivery": True}):
                with self.assertRaises(ValueError):
                    m.live.av_hd_mode(new | delta)

    def test_round_trip_missing_and_thermal_mismatch(self):
        make = runpy.run_path(str(TESTS / "test_ipados27_av_surface_protocol185.py"))["report"]
        m = self.mode
        entry = GATE["V14"]["summarize"]
        for lab in (False, True):
            meta, previous = m.simulate(lab)
            current = m.gates.options(meta | {KEY: True})
            with patch.object(m, "simulate", return_value=(meta | {KEY: True}, current)):
                for status in (None, "ok", "vt", "reader", "counters", "snapshot", "thermal",
                               "timeout", "reader_exception"):
                    extra = dict(shared_status=0, shared=True) if status == "vt" else {}
                    packet = dict(make(status, **extra), cpu_mc=55000) if status else None
                    fixture, opts, summary = m.replay(packet)
                    try:
                        self.assertEqual(opts, current)
                        self.assertIs(summary["capture_and_probes_ok"], status == "ok")
                        if status is None:
                            self.assertIsNone(summary["av"])
                        else:
                            self.assertEqual(summary["av"]["version"], 16)
                            self.assertEqual(summary["av"]["status"], status)
                        for k, v in (("av_main720", False), (KEY, 1), (KEY, False),
                                     ("muted_adsp", False), ("seconds", 90)):
                            fixture.save("image", opts | {k: v})
                            with self.assertRaises(ValueError):
                                entry(fixture.folder)
                        if packet:
                            fixture.save("image", previous)
                            with self.assertRaises(ValueError):
                                entry(fixture.folder)
                    finally:
                        fixture.doCleanups()
                for delta in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75))):
                    fixture, _, summary = m.replay(dict(make(), cpu_mc=55000), **delta)
                    self.assertFalse(summary["capture_and_probes_ok"])
                    self.assertFalse(summary["av"]["temperature_matches"])
                    fixture.doCleanups()
                with self.assertRaises(ValueError):
                    m.replay(dict(GATE["V15"]["report"](), cpu_mc=55000))
                m.doCleanups()

    def test_receipt_requires_worker_marker_and_both_imports(self):
        pair = COMPARE["pair"]
        orig, _ = self.mode.simulate()
        del orig["metal_executable_sha256"]
        binary = "wifi-bin/tb321fu-av27"
        movie = "wifi-bin/" + pair.MAIN720_NAME
        data = bytes(2735)
        digest = pair.sha(data)
        support = b"_VTIsHardwareDecodeSupported"
        surface = (b"TB321FU_AV_SURFACE_185", b"surface_requested", b"has_surface")
        imports = (b"_CVPixelBufferGetIOSurface", b"_kCVPixelBufferIOSurfacePropertiesKey")
        baseline = (b"AVAssetReaderTrackOutput", b"_VTDecompressionSessionDecodeFrameWithOutputHandler",
                    b"reader_us", b"vt_us", b"pixel_status", b"hardware_status", b"handoff", b"counters",
                    b"kern.tb321fu.vtraster27", b"kern.tb321fu.vtdelivery27", b"shared_status",
                    b"_kVTDecompressionPropertyKey_PixelBufferPoolIsShared", b"eligibility", b"decodable",
                    support, pair.MAIN720_NAME.encode(), digest.encode())

        def check(on=True, tokens=surface, names=imports):
            program = b"\0".join((*baseline, *tokens, *imports, b""))
            blob, info = COMPARE["CompareTests"].addon_fixture(
                {binary: 0o755, movie: 0o644}, **{binary: program, movie: data,
                                               "wifi-bin/tb321fu-telemetry27": b"reader"})
            meta = orig | info | ({KEY: True} if on else {})
            with (patch.object(pair, "code_hash", return_value="5"*40),
                  patch.object(pair, "MAIN720_SHA", digest),
                  patch.object(pair, "decoder_imports", return_value={support, *names})):
                pair.addon(blob, meta, None)

        check()
        for bad in (dict(on=False), dict(tokens=()), dict(tokens=surface+surface[:1]),
                    dict(tokens=(b"prefix"+surface[0], *surface[1:])),
                    *(dict(tokens=tuple(s for s in surface if s != k)) for k in surface),
                    dict(names=imports[:1]), dict(names=imports[1:]), dict(names=())):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(**bad)


if __name__ == "__main__":
    unittest.main()
