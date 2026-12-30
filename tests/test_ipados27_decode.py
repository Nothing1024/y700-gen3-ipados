# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic pmsg captures. Neither hardware nor local log files are required."""
import contextlib
import io
import json
from pathlib import Path
import random
import runpy
import struct
import unittest
from unittest.mock import patch
import zlib

script = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/decode-tb321fu-ipados27.py"))
decode = script["decode"]
MAGIC = b"T3BLOG01"
ZERO = bytes(32768)


def frame(body, inverse=None):
    value = len(body) ^ 0xFFFFFFFF if inverse is None else inverse
    return (struct.pack("<8sII", MAGIC, len(body), value) + body).ljust(32768, b"\0")


def summary(seconds=95, tag=b"TBG2SUM1", bad_crc=False, tie=0, extended=False, power_valid=0x7ff):
    counters = list(range(1, 61))
    counters[11] = 0xFFFFFFFD
    counters[47] = 0xFFFFFFFF
    counters[59] = 0xFFFFFFFF
    if tag == b"TBG2SUM2":
        counters[18] = 10 | (1 << 9) | ((4 | 512) << 11) | (15 << 21)
        counters[48] = 4 | (13 << 8)
        counters[53] = 6 | (7 << 8)
        counters[59] = 119988
        if extended:
            counters[48] |= (3 << 28) | (1 << 20) | (0x9c << 12)
            counters[53] |= (119900 << 12) | (1 << 11)
            counters[57] = (120100 << 12) | 120
    if tag in (b"TBG2SUM3", b"TBG2SUM4"):
        # Use absolute word indices, as in the kernel producer.
        v3 = list(range(63))
        v3[3:7] = (300 | (1 << 16), 63 | (30 << 16), 78 | (50 << 16),
                   87 | (2 << 16) | (3 << 24))
        v3[8] = 9 | (3 << 16)
        v3[11] = 10 | (1 << 9) | (516 << 11) | (15 << 21) | (1 << 26)
        v3[11] |= 23 << 27
        v3[16] = 0xFFFFFFFA
        v3[23] = (120100 << 12) | 120
        v3[24] = (3 << 28) | (1 << 20) | (0x9c << 12) | (15 << 8) | 4
        v3[25] = (119900 << 12) | (15 << 8) | 6
        v3[26] = 4 | (3 << 16) | (4 << 24)
        v3[27] = 0xFFFFFFFE
        v3[28] = 2 | (33 << 16)
        v3[29] = 0xFFFFFFFD
        v3[30:32] = (284285, 199911)
        v3[32] = 8 | (0xD6 << 8) | (1 << 24) | (117 << 25)
        v3[34] = 1868 | (65535 << 16)
        v3[36] = 0xFFFFFFFF
        v3[47] |= 1198 << 16  # best 32 consecutive flip intervals at 119.8 Hz
        v3[55] |= 10 << 16
        counters = v3[3:]
        if tag == b"TBG2SUM4":
            v4 = list(range(63))
            v4[3] = seconds * 1000 + 71
            v4[4] = 0x3b | (0x3f << 8) | (4 << 16) | (32 << 24)
            v4[5] = (seconds // 5) | (65535 << 16)
            v4[16] |= 1199 << 16
            v4[34:42] = (power_valid, 43000, 0, (-2100) & 0xffffffff, 4177,
                         (-311) & 0xffffffff, (-1299) & 0xffffffff, 91 | (1 << 8) | (5 << 9))
            for i in range(4):
                v4[42 + i] = ((999 + i) << 16) | (i * 31)
            v4[46:63] = [v3[i] for i in (11, 18, 21, 22, 23, 24, 25, 27, 29, 32, 34, 35,
                                         37, 55, 58, 61, 16)]
            counters = v4[3:]
    raw = struct.pack("<8s61I", tag, seconds, *counters)
    raw += struct.pack("<I", zlib.crc32(raw) ^ int(bad_crc))
    tail = bytearray(12 * 32768)
    for i in range(1536):
        for j, word in enumerate(struct.unpack("<64I", raw)):
            if i % 2:
                word ^= 0xFFFFFFFF
            if j == 0:
                word &= ~tie
            offset = i * 64 + ((j + 13 * (i // 2)) & 63)
            struct.pack_into("<I", tail, 4 * offset, word)
    return bytes(tail)


class DecodeTests(unittest.TestCase):
    def test_sibling_samples_and_partial_coverage(self):
        text = (b"boot\n[TB-G2] t=15 proc=44 SpringBoard=0\n"
                b"[TB-G2] t=15 usb=-3/0 prereq=1f new_value=-8\n"
                b"[TB-G2] t=20 gpu=1 gpu=2\n[TB-G2] t=notime display=5\n")
        body, report = decode(frame(text) * 31)
        self.assertEqual(body, text)
        self.assertFalse(report["compact_ok"])
        self.assertIsNone(report["compact"])
        self.assertEqual(report["samples"], [
            {"t": 15, "proc": "44", "SpringBoard": "0"},
            {"t": 15, "usb": "-3/0", "prereq": "1f", "new_value": "-8"},
        ])
        self.assertIn("display", report["unobserved"])
        self.assertIn("SpringBoard", report["observed"])
        self.assertEqual(report["skipped_lines"], 2)
        self.assertNotIn("pass", report)

    def test_asymmetric_bit_loss_and_overwritten_first_copy(self):
        text = b"[TB321FU_PANIC] offline scratch Data mount failed: 2 @kern_exec.c:9551\n"
        magic = int.from_bytes(MAGIC, "little")
        bits = [1 << i for i in range(64) if magic & (1 << i)]
        copies = [b"Android".ljust(32768, b"\0")]
        for i in range(30):
            item = bytearray(frame(text))
            missing = sum(bits[(i + j) % len(bits)] for j in range(4))
            struct.pack_into("<Q", item, 0, magic ^ missing)
            if i < 17:
                item[16] &= 0xFE  # A strict majority would corrupt the marker.
            copies.append(item)
        body, report = decode(b"".join(copies))
        self.assertEqual(body, text)
        self.assertEqual(report["frames"], 30)
        self.assertEqual(report["panic_lines"], ["offline scratch Data mount failed: 2 @kern_exec.c:9551"])
        self.assertEqual(report["samples"], [])

    def test_unreliable_inputs(self):
        good = frame(b"[TB-G2] t=5 gpu=4\n")
        decayed = bytearray(good)
        decayed[:8] = b"\x00\x00\x00" + MAGIC[3:]
        for raw in (good * 30, ZERO * 31, good * 15 + ZERO * 16,
                    bytes(decayed) * 31, frame(b"test", inverse=0) * 31,
                    frame(b"") * 31, frame(bytes(100)) * 31, frame(b"\xff" * 100) * 31):
            with self.subTest(header=raw[:16]), self.assertRaises(ValueError):
                decode(raw)

    def test_disputed_value_is_not_reported(self):
        v1 = frame(b"[TB-G2] t=15 display=1\n[TB-G2] t=15 hid=3\n")
        v2 = frame(b"[TB-G2] t=15 display=0\n[TB-G2] t=15 hid=3\n")
        _, report = decode(v1 * 16 + v2 * 15)
        self.assertEqual(report["samples"], [{"t": 15, "hid": "3"}])
        self.assertEqual(report["skipped_lines"], 1)
        self.assertIn("display", report["unobserved"])

    def test_compact_and_text_have_independent_quorums(self):
        tail = summary()
        text = b"[TB-G2] t=5 proc=10\n"
        for copies in (0, 15, 16, 19):
            body, report = decode(frame(text) * copies + ZERO * (19 - copies) + tail)
            self.assertTrue(report["compact_ok"])
            self.assertEqual(report["text_ok"], copies >= 16)
            self.assertEqual(body, text if copies >= 16 else b"")
            compact = report["compact"]
            self.assertEqual(len(compact), 61)
            self.assertEqual(compact["t"], 95)
            self.assertEqual(compact["proc"], 1)
            self.assertEqual(compact["SpringBoard"], 4)
            self.assertEqual(compact["addonStatus"], -3)
            self.assertEqual(compact["touch_rc"], -1)
            self.assertEqual(compact["vsyncLate"], 0xFFFFFFFF)
            if copies < 16:
                self.assertIn("quorum", report["text_error"])
                self.assertEqual(report["samples"], [])

    def test_asymmetric_decay_of_compact_only(self):
        # Only 1/16 of the original one bits survive on average.
        tail = summary(seconds=180)
        value = int.from_bytes(tail, "little")
        rng = random.Random(24)
        for _ in range(4):
            value &= rng.getrandbits(len(tail) * 8)
        _, report = decode(ZERO * 19 + value.to_bytes(len(tail), "little"))
        self.assertFalse(report["decoded"])
        self.assertEqual(report["compact"]["t"], 180)
        self.assertEqual(report["compact"]["vsyncSent"], 59)

    def test_both_tie_rules(self):
        # The 'T' in TBG2SUM1 has bit 0 clear and bit 2 set. Forcing the
        # stored bit low in all copies leaves exactly 768 votes after inversion.
        for bit in (1, 4):
            _, report = decode(ZERO * 19 + summary(seconds=5, tie=bit))
            self.assertEqual(report["compact"]["t"], 5)

    def test_summary_region_health_never_supplies_counters(self):
        stats = {}
        with self.assertRaises(ValueError):
            decode(ZERO * 31, stats)
        self.assertEqual(stats, {"summary_region_tied_bits": 2048, "summary_region_set_bits": 0})
        _, report = decode(ZERO * 19 + summary(seconds=5, tie=1), stats)
        self.assertEqual(stats["summary_region_tied_bits"], 1)
        self.assertEqual(report["compact"]["t"], 5)
        self.assertNotIn("summary_region_tied_bits", report["compact"])

    def test_invalid_compact_never_supplies_counters(self):
        for args in (dict(bad_crc=True), dict(tag=b"TBG2SUM5"), dict(seconds=4), dict(seconds=181),
                     dict(tag=b"TBG2SUM3", bad_crc=True), dict(tag=b"TBG2SUM4", bad_crc=True)):
            tail = summary(**args)
            with self.subTest(args=args), self.assertRaises(ValueError):
                decode(ZERO * 19 + tail)
            _, report = decode(frame(b"legacy text") * 19 + tail)
            self.assertFalse(report["compact_ok"])
            self.assertIsNone(report["compact"])

    def test_v2_display_format_and_radio_bits(self):
        _, report = decode(ZERO * 19 + summary(tag=b"TBG2SUM2"))
        row = report["compact"]
        self.assertEqual((row["display"], row["wifi"], row["bt"]), (10, 4, 6))
        self.assertEqual(row["formatMask"], 516)
        self.assertEqual(row["panel_mHz"], 119988)
        self.assertNotIn("vsyncLate", row)
        for key in ("irqEnabled", "sampled", "nonBlack", "varied", "changed",
                    "en0", "wifiSession", "wifiDispatched", "btControl", "btChannel", "btActive"):
            self.assertEqual(row[key], 1, key)
        for key in ("panelOff", "surfaceFence", "asleep", "wifiControlOpened"):
            self.assertEqual(row[key], 0, key)

    def test_summary_only_cli(self):
        capture = ZERO * 19 + summary()
        for options in ([], ["--text"]):
            out = io.StringIO()
            with patch.object(Path, "open", return_value=io.BytesIO(capture)), contextlib.redirect_stdout(out):
                self.assertEqual(script["main"](["fixture"] + options), 0)
            if options:
                self.assertTrue(out.getvalue().startswith("[TB-G2-SUM] t=95 proc=1 "))
                self.assertIn("text_ok=0", out.getvalue())
            else:
                report = json.loads(out.getvalue())
                self.assertFalse(report["text_ok"])
                self.assertTrue(report["compact_ok"])

    def test_extended_link_report(self):
        _, basic = decode(ZERO * 19 + summary(tag=b"TBG2SUM2"))
        self.assertNotIn("linkStatus", basic["compact"])
        _, report = decode(ZERO * 19 + summary(tag=b"TBG2SUM2", extended=True))
        row = report["compact"]
        self.assertEqual((row["linkStatus"], row["linkMask"]), (1, 3))
        self.assertEqual((row["link1_mHz"], row["link2_mHz"]), (120100, 119900))
        self.assertEqual((row["vsyncHz"], row["scan_rc"]), (120, -100))
        self.assertEqual((row["btActive"], row["wifiSession"]), (1, 1))

    def test_v3_preserves_link_radio_and_display_counters(self):
        _, report = decode(ZERO * 19 + summary(tag=b"TBG2SUM3"))
        row = report["compact"]
        self.assertEqual(row["best32DeciHz"], 1198)
        self.assertEqual(row["pipeCheck"], 10)
        self.assertEqual(row["reasonMask"], 47)
        self.assertEqual(row["usbHalt"], 117)
        self.assertEqual([row[k] for k in ("fpSampled", "fpNonBlack", "fpVaried", "fpChanged", "fpNonOpaque")],
                         [1, 1, 1, 0, 1])
        for keys, values in (
            ("proc launchd backboardd SpringBoard lockdownd wifid bluetoothd", [300, 1, 63, 30, 78, 50, 87]),
            ("dataState dataErrors gpuStage opened closed submitted retired", [2, 7, 3, 9, 3, 9, 10]),
            ("display accepted rejected retire transfer transferStatus direct mapFailure irq hits storm scanOverlap",
             [10, 12, 13, 14, 15, -6, 17, 18, 19, 20, 21, 22]),
            ("formatMask sampled nonBlack varied changed pairClipped", [516, 1, 1, 1, 1, 1]),
            ("vsyncHz linkMask linkStatus link1_mHz link2_mHz", [120, 3, 1, 120100, 119900]),
            ("wifi wifiDriver wifiSession scans bss wifiError scan_rc", [4, 4, 1, 2, 33, -2, -100]),
            ("bt btError btActive btTx btRx", [6, -3, 1, 284285, 199911]),
            ("usb usbIrqs bl brightness blWrites adsp", [8, 33, -42, 1868, 65535, 0]),
            ("hid hidReady touch touchFrames touch_rc touchError", [3, 1, 4, 35, -1, 37]),
            ("hidSubmitted hidFailed hidReleases hidMulti hidPeak edgeInstalled edgeStarts bottomStarts",
             list(range(38, 46))),
            ("mode reasonMask cpuCount cpuAvgUs cpuMaxUs cpuWithin8ms cpuWithin16ms fp16Submit fp16Latch "
             "timeout latchAvgUs latchMaxUs hwMask stride allocation fenceWaits touchSent", list(range(46, 63))),
        ):
            self.assertEqual([row[k] for k in keys.split()], values, keys)
        self.assertNotIn("panel_mHz", row)

    def test_supplemental_crc_and_timestamp_are_independent(self):
        tail = summary(tag=b"TBG2SUM3")
        for corrupt in (False, True):
            raw = summary(tag=b"TBG2SUM2", seconds=90, bad_crc=corrupt)[:256]
            text = b"[TB-G2-V2] " + raw.hex().encode() + b"\n"
            _, report = decode(frame(text) * 19 + tail)
            self.assertEqual(report["compact"]["t"], 95)
            if corrupt:
                self.assertIsNone(report.get("supplemental_v2"))
            else:
                self.assertEqual(report["supplemental_v2"]["t"], 90)
                self.assertEqual(report["supplemental_v2"]["panel_mHz"], 119988)

    def test_v4_timing_services_and_v3_shared_words(self):
        _, report = decode(ZERO * 19 + summary(tag=b"TBG2SUM4"))
        row = report["compact"]
        self.assertEqual(report["dailyTimeline"], [])
        self.assertEqual(len(script["SUMMARY_FIELDS_V4"]), 60)
        for keys, values in (
            ("t version elapsedMs sampleCount maxGapMs", [95, 4, 95071, 19, 65535]),
            ("presentMask everMask missedMask changedMask", [59, 63, 4, 32]),
            ("dataErrors submitted retired accepted retire rejected transfer fp16Submit fp16Latch cpuCount "
             "reasonMask cpuAvgUs latchAvgUs latchMaxUs", list(range(6, 20))),
            ("intervalLe9 interval9to12 interval12to17 interval17to25 interval25to34 interval34to50 "
             "interval50to100 intervalGt100 latchSpanMs maxIntervalUs fallbackSameSlot fallbackSameAddress "
             "fallbackPinned fallbackOther", list(range(20, 34))),
            ("best32DeciHz formatMask sampled fpNonOpaque mapFailure storm scanOverlap", [1199, 516, 1, 1, 18, 21, 22]),
            ("link1_mHz link2_mHz vsyncHz wifi bt wifiError btError", [120100, 119900, 120, 4, 6, -2, -3]),
            ("usb usbHalt bl adsp brightness blWrites touchFrames touchError", [8, 117, -42, 0, 1868, 65535, 35, 37]),
            ("timeout pipeCheck hwMask fenceWaits transferStatus", [55, 10, 58, 61, -6]),
        ):
            self.assertEqual([row[k] for k in keys.split()], values, keys)
        self.assertNotIn("SpringBoard", row)  # Service bits are not PIDs.
        self.assertNotIn("hidSubmitted", row)

    def test_v4_power_sign_validity_and_zero(self):
        _, report = decode(ZERO * 19 + summary(tag=b"TBG2SUM4"))
        row = report["compact"]
        keys = "powerValid cpuMaxMC gpuMC batteryMC batteryMV batteryMA batteryMW batteryPercent online fwStatus"
        self.assertEqual([row[k] for k in keys.split()], [2047, 43000, 0, -2100, 4177, -311, -1299, 91, 1, 5])
        for i in range(4):
            self.assertEqual((row[f"d{i}MHz"], row[f"d{i}Busy"]), (999 + i, i * 31))
        _, partial = decode(ZERO * 19 + summary(tag=b"TBG2SUM4", power_valid=2 | (1 << 7)))
        row = partial["compact"]
        self.assertEqual((row["gpuMC"], row["d0Busy"], row["d0MHz"]), (0, 0, 999))
        for key in "cpuMaxMC batteryMC batteryMV batteryMA batteryMW batteryPercent online fwStatus d1MHz d3Busy".split():
            self.assertNotIn(key, row)

    def test_v4_timeline_crc_tag_length_and_independent_tail(self):
        def line(t, tag=b"TBG2SUM4", bad=False):
            raw = summary(seconds=t, tag=tag, bad_crc=bad)[:256]
            return b"[TB-G2-V4] " + raw.hex().encode() + b"\n"
        body = (line(5) + line(10, bad=True) + line(15, tag=b"TBG2SUM3") + line(20) +
                line(25)[:-6] + b"\n" + line(30)[:-1] + b"aa\n" + line(35)[:-1])
        for tail in (summary(seconds=105, tag=b"TBG2SUM4"), ZERO * 12):
            _, report = decode(frame(body) * 19 + tail)
            self.assertEqual([r["t"] for r in report["dailyTimeline"]], [5, 20])
            self.assertEqual(report["samples"], [])
            if report["compact_ok"]:
                self.assertEqual(report["compact"]["t"], 105)
            else:
                self.assertIsNone(report["compact"])


if __name__ == "__main__":
    unittest.main()
