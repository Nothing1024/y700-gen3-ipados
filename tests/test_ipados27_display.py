# SPDX-License-Identifier: BSD-2-Clause-Patent
import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/tb321fu_ipados27_display.py"))
describe = module["describe"]


def sample(**changes):
    row = dict(t=100, mode=2, hwMask=0x6ff3f3f, reasonMask=0, cpuCount=49,
               cpuAvgUs=9000, cpuMaxUs=11000, cpuWithin8ms=2, cpuWithin16ms=49,
               fp16Submit=300, fp16Latch=300, direct=300, timeout=0,
               stride=12800, allocation=32768000, latchAvgUs=7902, latchMaxUs=15000,
               best32DeciHz=1197, link1_mHz=120030, link2_mHz=120031,
               storm=0, rejected=0, pairClipped=0, scanOverlap=0, mapFailure=0,
               transferStatus=0, dataErrors=0)
    row.update(changes)
    return row


class DisplaySummary(unittest.TestCase):
    def test_invalid_records_stay_separate(self):
        with tempfile.TemporaryDirectory() as d:
            capture = Path(d) / "lost.bin"
            capture.write_bytes(bytes(31 * 32768))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(module["main"]([str(capture), str(capture.with_name("missing"))]), 1)
            bad, missing = json.loads(out.getvalue())
            self.assertEqual(bad["summary_region_tied_bits"], 2048)
            self.assertFalse(bad["compact_ok"])
            self.assertNotIn("fp16_confirmed", bad)
            self.assertEqual(missing["error"], "FileNotFoundError")
            self.assertNotIn(d, out.getvalue())

    def test_distinguish_link_rate_from_latch_rate(self):
        d = describe(sample(fp16Latch=299))
        self.assertTrue(d["clean_switch_and_return_observed"])
        self.assertEqual(d["panel_hz"], [120.03, 120.031])
        self.assertEqual(d["best_32_latch_intervals_hz"], 119.7)
        self.assertEqual(d["outstanding_at_sample"], 1)

    def test_submission_is_not_confirmation(self):
        d = describe(sample(fp16Latch=0, fp16Submit=1))
        self.assertFalse(d["confirmed_hardware_path"])
        self.assertIsNone(d["flush_to_readback_avg_ms"])
        self.assertIsNone(d["best_32_latch_intervals_hz"])
        for fault in ("scanOverlap", "timeout", "storm", "rejected", "dataErrors",
                      "pairClipped", "transferStatus", "mapFailure", "reasonMask"):
            self.assertFalse(describe(sample(**{fault: 1}))["clean_switch_and_return_observed"])
        for bit in (0, 10, 18, 20, 21, 22, 23, 25, 26):
            d = describe(sample(hwMask=sample()["hwMask"] & ~(1 << bit)))
            self.assertFalse(d["clean_switch_and_return_observed"])
        self.assertFalse(describe(sample(mode=1))["confirmed_hardware_path"])
        self.assertFalse(describe(sample(fp16Latch=298))["clean_switch_and_return_observed"])

    def test_older_or_racing_sample(self):
        for row in ({}, sample(cpuCount=0), sample(fp16Latch=301)):
            with self.assertRaises(ValueError):
                describe(row)

    def test_no_warmup_and_csc10(self):
        r = sample(mode=3, cpuCount=0, cpuWithin8ms=0, cpuWithin16ms=0,
                   hwMask=0x67f3f3f, pipeCheck=10, fpSampled=1, fpNonBlack=1, fpVaried=1, fpChanged=1)
        info = describe(r)
        self.assertTrue(info["no_full_frame_cpu_conversion_observed"])
        self.assertTrue(info["source_nonblack_varied_changed"])
        self.assertFalse(info["clean_switch_and_return_observed"])
        self.assertEqual(info["csc10_left_right"], [2, 2])
        self.assertEqual(info["pipe_mismatches"], [])
        self.assertIsNone(info["cpu_conversion_avg_ms"])
        r.update(reasonMask=16, pipeCheck=1 << 13)
        self.assertEqual(describe(r)["pipe_mismatches"], ["flush_pending"])
        self.assertFalse(describe(r)["no_full_frame_cpu_conversion_observed"])
