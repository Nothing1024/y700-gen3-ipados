# SPDX-License-Identifier: BSD-2-Clause-Patent
import runpy
import sys
import unittest
from pathlib import Path

from test_ipados27_daily import sample

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
MODULE = runpy.run_path(str(SCRIPTS / "compare-tb321fu-ipados27.py"))
summarize, compare = MODULE["summarize"], MODULE["compare"]


def terminal(**kw):
    data = sample(26, presentMask=63, everMask=63, hwMask=0xeff3f3f, pipeCheck=10,
                  linkMask=3, linkStatus=1, link1_mHz=120040, link2_mHz=120040,
                  accepted=2620, retire=2620)
    data.update(kw)
    return {"compact": data}


class DisplayCompareTests(unittest.TestCase):
    def test_independent_display_clock_and_missing_counts(self):
        first = summarize(terminal(elapsedMs=58, maxGapMs=55, reasonMask=64, fallbackSameSlot=29,
                                   cpuCount=29, cpuAvgUs=27616))
        second = summarize(terminal(repeatConfirmed=1, repeatCount=91))
        delta = compare(first, second)["observed_display_deltas"]
        self.assertIsNone(first["elapsed_ms"])
        self.assertIsNone(first["repeated"])
        self.assertIsNone(first["panic_lines"])
        self.assertIsNone(first["timer_callbacks"])
        self.assertEqual(first["fallback_reasons"], ["slot_still_in_use"])
        self.assertEqual((delta["same_slot_refusals"], delta["cpu_copies"],
                          delta["estimated_copy_ms"]), (-29, -29, -800.864))

    def test_do_not_compare_faults_or_incomplete_intervals(self):
        normal = summarize(terminal())
        for fault in (dict(dataErrors=1), dict(adsp=1), dict(hwMask=0), dict(linkStatus=-1),
                      dict(repeatCount=1), dict(repeatCount=9000, repeatConfirmed=1),
                      dict(missedMask=2), dict(timeout=1), dict(retire=2619), dict(panelOff=1),
                      dict(accepted=0, retire=0), dict(storm=1), dict(pipeCheck=0x10)):
            with self.subTest(fault=fault):
                row = summarize(terminal(**fault))
                self.assertTrue(row["issues"])
                self.assertIsNone(compare(normal, row)["observed_display_deltas"])
        for report in (terminal(intervalLe9=12), dict(dailyTimeline=[sample()]),
                       dict(**terminal(), dailyTimeline=[sample(26)])):
            with self.assertRaises(ValueError):
                summarize(report)
        with self.assertRaises(ValueError):
            compare(normal, dict(normal, nominal_s=125))
