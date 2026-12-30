# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One-boot service histories, decayed panic tags and redacted crash evidence."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tb321fu_ipados27_compat as compat


def frame(body):
    return (struct.pack("<8sII", b"T3BLOG01", len(body), ~len(body) & 0xffffffff)
            + body).ljust(32768, b"\0")


def daily(t, present, ever, missed=0, changed=0):
    flags = present | ever << 8 | missed << 16 | changed << 24
    raw = struct.pack("<8s61I", b"TBG2SUM4", t, t * 1000, flags, t // 5 | 5000 << 16,
                      *([0] * 57))
    raw += struct.pack("<I", zlib.crc32(raw))
    return b"[TB-G2-V4] " + raw.hex().encode() + b"\n"


class CompatibilityTests(unittest.TestCase):
    def test_pid_changes_need_two_positive_observations(self):
        # The same PID after a gap is not a restart. Skipped times are unknown.
        rows = [dict(t=t, Preferences=p, wifid=wifi, ReportCrash=crash)
                for t, p, wifi, crash in [(5, 0, 40, 0), (10, 19, 0, 0),
                                         (20, 0, 40, 45), (30, 21, 41, 0)]]
        report = compat.describe(b"", dict(radio_samples=rows))
        history = report["rad1"]
        self.assertEqual(history["Preferences"]["changed_s"], [30])
        self.assertEqual(history["Preferences"]["absent_after_seen_s"], [20])
        self.assertEqual(history["wifid"]["changed_s"], [30])
        self.assertEqual(history["wifid"]["absent_after_seen_s"], [10])
        self.assertEqual(history["ReportCrash"]["first_seen_s"], 20)
        self.assertNotIn("audiomxd", history)
        self.assertIsNone(report["exits"])
        self.assertIsNone(report["panic"])
        self.assertNotIn("pass", report)

    def test_probe_preserves_sibling_lines_and_never_echoes_identifiers(self):
        body = (b"[TB-G2] t=5 wifid=0 SpringBoard=30\n[TB-G2] t=5 bt=6/0/2/3\n"
                b"[TB-G2] t=15 wifid=65877 SpringBoard=0 secretProcess=31\n"
                b"[TB-G2] t=30 wifid=65877 SpringBoard=33\n"
                b"sheng-exit: SpringBoard[33] status 0x6 reason ns 6 code 0x1: secretLibrary\n"
                b"sheng-exit: secretApp[55] status 0x9 reason ns 9 code 0x1: secretPath\n"
                b"[TB321FU_PANIC] secretAddress\n")
        report = compat.capture(frame(body) * 31)
        self.assertEqual(report["text_pids"]["wifid"]["first_seen_s"], 15)
        self.assertEqual(report["text_pids"]["SpringBoard"]["changed_s"], [30])
        self.assertEqual(report["panic"], dict(accepted=1, disputed=0))
        self.assertEqual(report["exits"], [dict(process="SpringBoard", namespace="DYLD",
                                                signal=6, exit_code=None)])
        self.assertNotIn("secret", json.dumps(report))
        self.assertNotIn("65877", json.dumps(report))

    def test_disputed_panic_is_not_a_clean_log_or_a_verified_panic(self):
        a = frame(b"[TB321FU_PANIC] secret id 1\n" + b"x" * 110)
        b = frame(b"[TB321FU_PANIC] secret id 0\n" + b"x" * 110)
        report = compat.capture(a * 16 + b * 15)
        self.assertEqual(report["panic"], dict(accepted=0, disputed=1))
        self.assertIsNone(report["exits"])
        self.assertNotIn("secret", json.dumps(report))

    def test_crc_history_is_cumulative_and_not_a_restart_count(self):
        body = daily(5, 1, 1) + daily(15, 63, 63) + daily(20, 47, 63, 16)
        body += daily(30, 63, 63, 16, 16)
        report = compat.capture(frame(body) * 31)
        self.assertEqual(report["sum4"]["changed"], ["wifid"])
        self.assertEqual(report["sum4"]["missed"], ["wifid"])
        self.assertEqual(report["sum4"]["observed_until_s"], 30)
        self.assertEqual(report["sum4"]["text_rows"], 4)
        self.assertEqual(report["rad1"], {})
        self.assertIsNone(report["legacy_terminal"])

    def test_rejects_impossible_or_mixed_histories(self):
        for rows in ([dict(t=10, wifid=1), dict(t=5, wifid=3)],
                     [dict(t=10, wifid=1), dict(t=10, wifid=1)],
                     [dict(t=10, wifid=-1)], [dict(t=10, wifid=True)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                compat.describe(b"", dict(radio_samples=rows))
        for body in (daily(10, 63, 63) + daily(5, 1, 1),
                     daily(5, 1, 1) + daily(10, 0, 0), daily(10, 3, 1)):
            with self.subTest(body=body), self.assertRaises(ValueError):
                compat.capture(frame(body) * 31)

    def test_terminal_without_text_has_no_inferred_pid_history(self):
        end = dict(t=90, launchd=1, bluetoothd=0, wifid=33)
        report = compat.describe(b"", dict(compact=end))
        self.assertEqual(report["legacy_terminal"]["absent"], ["bluetoothd"])
        self.assertIsNone(report["panic"])
        self.assertEqual(report["text_pids"], {})
        self.assertIsNone(report["sum4"])
        self.assertIsNone(compat.describe(b"", dict(compact=dict(end, pairClipped=1)))["legacy_terminal"])

    def test_ips_uses_only_enumerated_evidence(self):
        header = b'{"bug_type":"309","name":"secretName","incident_id":"secretUUID"}\n'
        data = dict(procName="secretName", incident="secretUUID",
                    exception=dict(type="EXC_CRASH", signal="SIGKILL"),
                    termination=dict(namespace="FRONTBOARD", code=0x8badf00d, details="secretURL"),
                    threads=[dict(frames=["secretPath"])])
        result = compat.ips(header + json.dumps(data).encode())
        self.assertEqual(result, dict(process="other", exception="EXC_CRASH", signal="SIGKILL",
                                      namespace="FRONTBOARD", watchdog=True, lifetime_ms=None))
        data["termination"] = dict(namespace="secret", code=0x8badf00d)
        data["exception"] = dict(type="secret", signal="secret")
        result = compat.ips(header + json.dumps(data).encode())
        self.assertNotIn("secret", json.dumps(result))
        self.assertFalse(result["watchdog"])
        for raw in (b'{"bug_type":"288"}\n{}', header + b'{}', header + b'{"incident":"different"}',
                    b'[]\n{}', header + b'null', header + b'{"exception":[]}', header):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                compat.ips(raw)

    def test_launch_to_exit_duration_omits_absolute_time(self):
        header = b'{"bug_type":"309"}\n'
        data = dict(procName="Preferences", termination=dict(namespace="DYLD"),
                    procLaunch="2026-12-23 11:59:59.6000 +0800",
                    captureTime="2026-12-23 04:00:00.1000 +0000")
        result = compat.ips(header + json.dumps(data).encode())
        self.assertEqual(result["lifetime_ms"], 500)
        self.assertNotIn("2026", json.dumps(result))
        for timestamp in ("2026-12-22 04:00:00.1000 +0000", "bad timestamp", None):
            data["captureTime"] = timestamp
            self.assertIsNone(compat.ips(header + json.dumps(data).encode())["lifetime_ms"])

    def test_cli_failure_paths_are_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "secret-name.ips"
            for data in (None, b'{"bug_type":"309"}\n{"exception": "secret-text"}'):
                if data:
                    path.write_bytes(data)
                p = subprocess.run([sys.executable, compat.__file__, "--ips", str(path)],
                                   capture_output=True, text=True, timeout=10)
                self.assertEqual(p.returncode, 1)
                self.assertNotIn("secret", p.stdout + p.stderr)
                self.assertIn("error", json.loads(p.stdout))


if __name__ == "__main__":
    unittest.main()
