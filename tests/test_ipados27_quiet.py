# SPDX-License-Identifier: BSD-2-Clause-Patent
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import tb321fu_ipados27_quiet as quiet

SAMPLE = ("TB321FU\n_b\n1\n2\n0\n0\n0\n- STREAM_ALARM:\n   Muted: true\n"
          + "[V] volume is 0 in range [0..15]\n" * 5
          + "  level: 90\n  temperature: 326\n  mWakefulness=Dozing\n"
          + "  mWakefulnessChanging=false\n  mIsPowered=true\n")


class Quiet(unittest.TestCase):
    def test_require_all_quiet_idle_evidence(self):
        self.assertEqual(quiet.validate(SAMPLE, "_b"), (90, 326))
        for original, change in [("Dozing", "Awake"), ("_b", "_a"), ("\n2\n", "\n1\n"),
                                 ("\n0\n", "\n1\n"), ("Muted: true", "Muted: false"),
                                 ("volume is 0", "volume is 1"), ("326", "390"), ("90", "49"),
                                 ("Changing=false", "Changing=true"), ("Powered=true", "Powered=false"),
                                 ("Powered=true", "Powered=true\nmIsPowered=false")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                quiet.validate(SAMPLE.replace(original, change, 1), "_b")
        for i in range(len(SAMPLE.splitlines())):
            lines = SAMPLE.splitlines()
            del lines[i]
            with self.assertRaises(ValueError):
                quiet.validate("\n".join(lines), "_b")

    def test_only_retry_a_display_transition_with_complete_power_evidence(self):
        for transition in (SAMPLE.replace("Dozing", "Awake"),
                           SAMPLE.replace("Changing=false", "Changing=true")):
            with self.assertRaisesRegex(ValueError, "^Android not idle$"):
                quiet.validate(transition, "_b")
            for old, new in [("Powered=true", "Powered=false"), ("mIsPowered=true", ""),
                             ("Powered=true", "Powered=true\nmIsPowered=false"),
                             ("90", "49"), ("326", "390"), ("  temperature: 326", ""),
                             ("  level: 90", "")]:
                with self.subTest(old=old, new=new):
                    with self.assertRaises(ValueError) as error:
                        quiet.validate(transition.replace(old, new), "_b")
                    self.assertNotEqual(str(error.exception), "Android not idle")
        awake = SAMPLE.replace("Dozing", "Awake")
        for change in ("", "mWakefulnessChanging=false\nmWakefulnessChanging=true"):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Missing or conflicting"):
                quiet.validate(awake.replace("mWakefulnessChanging=false", change), "_b")

    def test_reject_conflicting_or_extra_mute_evidence(self):
        alarm = "- STREAM_ALARM:\n   Muted: true\n"
        audible = alarm.replace("true", "false")
        extended = SAMPLE.replace(alarm, alarm + "   Muted Internally: false\n   Min: 1\n")
        self.assertEqual(quiet.validate(extended, "_b"), (90, 326))
        for block in (alarm + audible, audible + alarm, alarm + "   Muted: false\n",
                      alarm + "[V] volume is 7\n", alarm + "[V] volume is unavailable\n"):
            with self.subTest(block=block), self.assertRaises(ValueError):
                quiet.validate(SAMPLE.replace(alarm, block), "_b")
