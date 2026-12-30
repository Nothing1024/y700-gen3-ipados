# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline AV v15 input, kernel selection and capture binding. No codec or device."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
PREV = runpy.run_path(str(TESTS / "test_ipados27_hevc_pack143.py"))
V14 = PREV["V14"]
V15 = runpy.run_path(str(TESTS / "test_ipados27_av_main720_protocol145.py"))
COMPARE = V14["OLD"]["COMPARE"]
PIN = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"


class Main720Gate(unittest.TestCase):
    replay = PREV["MainPack"].replay

    @classmethod
    def setUpClass(cls):
        prev = PREV["MainPack"]
        prev.setUpClass()
        cls.gates, cls.live, cls.gate = prev.gates, prev.live, prev.gate

    def simulate(self, lab=False):
        meta, old = PREV["MainPack"].simulate(self, lab, lab)
        for obj in (meta, old):
            self.assertNotIn("av_main720", obj)
        meta["av_main720"] = True
        meta["addon_files"] = [name.replace(self.gate.HD_HEVC_NAME, self.gate.MAIN720_NAME)
                               for name in meta["addon_files"]]
        opts = self.gates.options(meta)
        self.assertEqual(opts, dict(old, av_main720=True))
        self.assertIs(self.gate.hevc_main_report(meta), lab)
        return meta, opts

    def test_only_the_pinned_second_movie_is_requested(self):
        gate = self.gate
        fixed = runpy.run_path(str(TESTS.parent / "scripts/make-tb321fu-video-mp4.py"))
        entry = json.loads(fixed["CLIPS"].read_bytes())[1]
        self.assertEqual((gate.MAIN720_BYTES, gate.MAIN720_SHA), (2735, PIN))
        self.assertEqual(gate.MAIN720_NAME, "tb321fu-av27-265-60aebc80a64f2d8b.mp4")
        self.assertEqual(fixed["EXPECTED"][1], (2735, PIN))
        self.assertEqual((entry["codec"], entry["width"], entry["height"], entry["frame_crc32"][0]),
                         (265, 1280, 720, 0x877301ad))
        media = bytes(2735)
        expected = (len(media), sha256(media).hexdigest())
        make = Mock(side_effect=lambda *args: print("progress") or media)
        fixed.update(make=make, EXPECTED=[None, expected])
        with (patch.object(gate.runpy, "run_path", return_value=fixed),
              patch.object(gate, "MAIN720_SHA", expected[1]), redirect_stdout(StringIO()) as output):
            self.assertEqual(gate.main720_asset(), media)
            self.assertEqual(output.getvalue(), "")
            make.assert_called_once_with(entry, expected)
            make.side_effect = None
            for bad in (None, bytearray(media), b"X"+media[1:], media[:-1], media+b"X"):
                make.return_value = bad
                with self.assertRaises(ValueError):
                    gate.main720_asset()
            make.reset_mock()
            for bad in (dict(EXPECTED=[None, (2735, PIN)]), dict(EXPECTED=[]),
                        dict(CLIPS=Mock(read_bytes=Mock(return_value=b"[]")))):
                with patch.dict(fixed, bad), self.assertRaises(ValueError):
                    gate.main720_asset()
            make.assert_not_called()

    def test_sidecar_requires_one_muted_95s_input_with_or_without_lab(self):
        def reject(meta):
            with self.assertRaises(ValueError):
                PREV["VERIFY"](self, meta)
            with self.assertRaises(ValueError):
                self.gates.options(meta)
        for lab in (False, True):
            meta, opts = self.simulate(lab)
            self.assertEqual(len(PREV["VERIFY"](self, meta)), 64)
            self.assertIs(opts.get("av_hevc_main_lab", False), lab)
            self.assertEqual(self.live.enabled_probes(opts), ["av"])
            reject({k: v for k, v in meta.items() if k != "av_main720"})
            for key in ("av_main720", "av_eligibility", "av_shared", "av_handoff", "av_idr",
                        "av_hd_hevc", "av_hd", "av_local", "av_probe", "muted_adsp", "audio_workers_disabled"):
                for bad in (False, 1, None, "true"):
                    with self.subTest(key=key, bad=bad, lab=lab):
                        reject(meta | {key: bad})
            for key in ("av_delivery", "av_marker_stats", "app_probe", "frame_probe", "vt_sequence", "vt_fixture"):
                reject(meta | {key: True})
            files = meta["addon_files"]
            clip = "wifi-bin/" + self.gate.MAIN720_NAME
            for bad in (files+[clip], files+["extra.MP4"], [x for x in files if x != clip],
                        [x.replace(self.gate.MAIN720_NAME, self.gate.HD_HEVC_NAME) for x in files]):
                reject(meta | dict(addon_files=bad))
            reject(meta | dict(variants=meta["variants"] | dict(initdata={})))
            for arg in (*self.gate.HEVC_MAIN_REQUIRED, "tb-vf=0", "vt-direct=1"):
                changed = deepcopy(meta)
                changed["variants"]["live"]["kernel_args"] += " " + arg
                reject(changed)

    def test_archive_and_mode_before_and_after_receipt(self):
        _, old = PREV["MainPack"].simulate(self, False, False)
        c, opts, result = self.replay(None)
        self.assertIsNone(result["av"])
        self.assertFalse(result["capture_and_probes_ok"])
        for delta in (dict(av_main720=False), dict(av_main720=1), dict(av_eligibility=False),
                      dict(av_shared=1), dict(seconds=90), dict(seconds=95.0), dict(muted_adsp=False)):
            c.save("image", opts | delta)
            with self.assertRaises(ValueError):
                V14["summarize"](c.folder)
        for status in ("snapshot", "thermal", "timeout", "reader_exception", "ok", "reader", "counters", "vt"):
            extra = dict(shared_status=0, shared=True) if status == "vt" else {}
            packet = dict(V15["report"](status, **extra), cpu_mc=55000)
            if packet["results"]:
                packet["results"][0]["reader"]["eligibility"]["hevc"] = status != "ok"
            ctrl = V14["packet"](status, **extra)
            for raw, yes, no in ((packet, opts, old), (ctrl, old, opts)):
                parsed = self.live.parse_probe("av", V15["line"](raw), yes)
                self.live.check_probe_mode("av", parsed, yes)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode("av", parsed, no)
            c, _, summary = self.replay(packet)
            self.assertEqual(summary["av"]["status"], status)
            self.assertIs(summary["capture_and_probes_ok"], status == "ok")
            c.save("image", old)
            with self.assertRaises(ValueError):
                V14["summarize"](c.folder)
        for delta in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75))):
            _, _, summary = self.replay(dict(V15["report"](), cpu_mc=55000), **delta)
            self.assertFalse(summary["av"]["temperature_matches"])
            self.assertFalse(summary["capture_and_probes_ok"])

    def test_addon_binds_binary_and_exact_media_separately(self):
        pair = COMPARE["pair"]
        meta, _ = self.simulate()
        del meta["metal_executable_sha256"]
        binary = "wifi-bin/tb321fu-av27"
        clip = "wifi-bin/" + pair.MAIN720_NAME
        media = bytes(2735)
        digest = pair.sha(media)
        symbol = b"_VTIsHardwareDecodeSupported"
        tokens = (b"AVAssetReaderTrackOutput", b"_VTDecompressionSessionDecodeFrameWithOutputHandler",
                  b"reader_us", b"vt_us", b"pixel_status", b"hardware_status", b"handoff", b"counters",
                  b"kern.tb321fu.vtraster27", b"kern.tb321fu.vtdelivery27", b"shared_status",
                  b"_kVTDecompressionPropertyKey_PixelBufferPoolIsShared", b"eligibility", b"decodable", symbol)
        refs = (pair.MAIN720_NAME.encode(), digest.encode())

        def check(ref=refs, data=media, mode=0o644):
            program = b"\0".join((*tokens, *ref, b""))
            blob, info = COMPARE["CompareTests"].addon_fixture(
                {binary: 0o755, clip: mode}, **{binary: program, clip: data, "wifi-bin/tb321fu-telemetry27": b"reader"})
            with (patch.object(pair, "code_hash", return_value="5"*40),
                  patch.object(pair, "MAIN720_SHA", digest),
                  patch.object(pair, "decoder_imports", return_value={symbol})):
                pair.addon(blob, meta | info, None)
        check()
        for bad in (refs[:1], refs[1:], refs+refs, refs+(pair.HD_HEVC_SHA.encode(),),
                    refs+(pair.HD_HEVC_NAME.encode(),), (b"extra"+refs[0], refs[1])):
            with self.assertRaises(ValueError):
                check(ref=bad)
        for bad in (dict(data=media[:-1]), dict(data=b"X"+media[1:]), dict(mode=0o755)):
            with self.assertRaises(ValueError):
                check(**bad)


if __name__ == "__main__":
    unittest.main()
