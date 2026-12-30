# SPDX-License-Identifier: BSD-2-Clause-Patent
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tb321fu_ipados27_daily as daily
import tb321fu_ipados27_display as display


def sample(n=1, **kwargs):
    raw = struct.pack("<8s61I", b"TBG2SUM4", n * 5, *([0] * 60))
    row = daily.DECODER["decode_record"](raw + struct.pack("<I", zlib.crc32(raw)))
    row.update(sampleCount=n, elapsedMs=n * 5000, maxGapMs=5050, fp16Submit=n * 100, fp16Latch=n * 100,
               latchSpanMs=n * 4000, intervalLe9=n * 100 - 2, intervalGt100=1)
    row.update(kwargs)
    return row


class DailyTest(unittest.TestCase):
    def test_peaks_do_not_hide_mid_run_heat_or_count_the_terminal_twice(self):
        a, b = sample(1, cpuMaxMC=95500), sample(2, cpuMaxMC=47900, gpuMC=46100)
        for timeline in ([a], [a, b]):
            data = daily.describe(dict(compact=b, dailyTimeline=timeline))
            self.assertEqual(data["sampled_peaks"]["cpuMaxMC"],
                             dict(milliC=95500, nominal_s=5, observations=2))
            self.assertEqual(data["sampled_peaks"]["gpuMC"]["observations"], 1)
            self.assertNotIn("batteryMC", data["sampled_peaks"])
        self.assertIsNone(daily.describe(dict(compact=dict(b, cpuMaxMC=99000),
                                              dailyTimeline=[a, b]))["sampled_peaks"])

    def test_auxiliary_record_requires_matching_primary(self):
        def record(words):
            raw = struct.pack("<63I", *words)
            return raw + struct.pack("<I", zlib.crc32(raw))

        def line(prefix, raw):
            return b"[TB-G2-" + prefix + b"4] " + raw.hex().encode() + b"\n"

        primary = [0x32474254, 0x344d5553, 15, 15003] + [0] * 59
        primary[16] = (1200 << 16) | 0x8040
        p = record(primary)
        row = daily.DECODER["decode_record"](p)
        self.assertEqual((row["repeatConfirmed"], row["reasonMask"], row["best32DeciHz"]), (1, 64, 1200))
        aux = [0x32474254, 0x34585541, 15, 15003] + list(range(4, 63))
        aux[14], aux[16], aux[62] = 1, 0xffffffff, zlib.crc32(p[:252])
        a = record(aux)
        decode = daily.DECODER["decode_aux_timeline"]
        r, = decode(line(b"V", p) + line(b"A", a))
        self.assertEqual([r[k] for k in ("repeatCount", "wakeByRecheck", "irisStage", "irisError",
                          "decodePayload", "encodePayload", "hidSubmitted", "cpusOnline", "panel_mHz")],
                         [4, 7, 15, -1, 29, 35, 39, 47, 61])
        self.assertEqual(decode(line(b"A", a)), [])
        self.assertEqual(decode(line(b"V", p) + line(b"A", a[:-1] + bytes([a[-1] ^ 1]))), [])
        primary[6] += 1
        self.assertEqual(decode(line(b"V", record(primary)) + line(b"A", a)), [])
        aux[14] = 0
        quiet, = decode(line(b"V", p) + line(b"A", record(aux)))
        self.assertNotIn("encodePayload", quiet)

    def test_pack_and_decode(self):
        # Verify the kernel writer against the real decoder, including gaps
        # across a PID change, an initial missing service and clipped delays.
        src = r"""
#include <stdio.h>
#include "Tb321fuDaily27.h"
int main(void) {
    struct tb_daily_services s = {0};
    uint32_t v3[64] = {0x32474254}, v4[64] = {0};
    uint32_t pids[6] = {1, 7, 0, 0, 0, 0};
    for (unsigned i = 3; i < 63; ++i) v3[i] = i;
    v3[2] = 5;
    tb_daily_pack(v4,v3,pids,&s,5003);
    if (v4[4] != 0x303) return 1;
    v3[2] += 5;
    pids[1] = 0; pids[2] = 13;
    tb_daily_pack(v4,v3,pids,&s,10007);
    if (v4[4] != 0x20705) return 2;
    v3[2] += 5;
    pids[1] = 9;
    tb_daily_pack(v4,v3,pids,&s,15009);
    if (v4[4] != 0x2020707 || s.max_gap != 5004) return 3;
    if (fwrite(v4,252,1,stdout)!=1) return 4;
    if (tb_daily_update(&s,pids,92000)!=0x2020707 || s.max_gap!=65535) return 5;
    struct tb_daily_windows w = {0};
    for (unsigned i = 1; i <= 7; ++i) {
        v4[2] = 5*i;
        v4[3] = 5001*i;
        v4[5] = (5001u<<16) | i;
        v4[14] = i*i;
        v4[34] = 3;
        tb_daily_windows_update(&w, v4, 77);
    }
    if (fwrite(v4,252,1,stdout)!=1) return 6;
    v4[34]=1u<<5;
    v4[40]=0xfffeffff;
    v4[3]+=5000;
    tb_daily_windows_update(&w,v4,99);
    if (v4[34]!=(1u<<5) || v4[40]!=0xfffeffff) return 7;
    v4[3]+=65536; v4[34]=0;
    tb_daily_windows_update(&w,v4,0xffffffff);
    if (v4[41]!=0 || v4[34]!=0xfffff800) return 8;
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "daily")
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Ipackage",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c", "-", "-o", exe], input=src.encode(), check=True, cwd=ROOT, env=env)
            raw = subprocess.check_output([exe], env=env, timeout=20)
        raw, recent = raw[:252], raw[252:]
        row = daily.DECODER["decode_record"](raw + struct.pack("<I", zlib.crc32(raw)))
        history = daily.DECODER["decode_record"](recent + struct.pack("<I", zlib.crc32(recent)))
        self.assertEqual(history["powerValid"], 3)
        self.assertNotIn("batteryMC", history)
        self.assertEqual(history["repeatCount"], 77)
        self.assertEqual(history["recentWindows"], [[5001, n] for n in (5, 7, 9, 11, 13)])
        self.assertEqual([w["sample"] for w in daily.snapshot(history)["recent_windows"]], [3,4,5,6,7])
        self.assertEqual([row[k] for k in ("t", "sampleCount", "maxGapMs", "changedMask",
                          "missedMask", "dataErrors", "fp16Submit", "fp16Latch", "reasonMask",
                          "timeout", "hwMask", "fenceWaits", "transferStatus")],
                         [15, 3, 5004, 2, 2, 7, 53, 54, 47, 55, 58, 61, 16])
        self.assertEqual(daily.snapshot(row)["services"]["changedMask"], ["backboardd"])
        with self.assertRaises(ValueError):
            display.describe(row)

    def test_windows_and_terminal_are_independent(self):
        rows = [sample(1), sample(2, elapsedMs=10050), sample(4)]
        result = daily.describe(dict(compact=sample(4), dailyTimeline=rows))
        self.assertTrue(result["matching_terminal"])
        self.assertEqual(result["missing_text_before_last"], [3])
        self.assertEqual(len(result["adjacent_windows"]), 1)
        self.assertEqual(result["adjacent_windows"][0]["confirmations_per_second"], 19.802)
        self.assertEqual(result["terminal"]["intervals"]["counts"], [398, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(result["terminal"]["readings"], {})
        self.assertIsNone(daily.describe(dict(dailyTimeline=rows))["terminal"])
        self.assertEqual(daily.describe(dict(compact=sample()))["adjacent_windows"], [])
        self.assertFalse(daily.describe(dict(compact=sample(4, gpuMC=0), dailyTimeline=rows))["matching_terminal"])

    def test_invalid_or_interrupted(self):
        bad_clock = daily.snapshot(sample(26, elapsedMs=58, maxGapMs=55))
        self.assertFalse(bad_clock["timing_valid"])
        self.assertIsNone(bad_clock["elapsed_ms"])
        self.assertEqual(bad_clock["display"]["fp16Latch"], 2600)
        for rows in ([], [sample(1), sample(1)], [sample(1), sample(2, elapsedMs=5)],
                     [sample(1), sample(2, fp16Latch=1)], [sample(changedMask=1)]):
            with self.assertRaises(ValueError):
                daily.describe(dict(dailyTimeline=rows))
        data = daily.describe(dict(dailyTimeline=[sample(), sample(2, intervalLe9=0, intervalGt100=0)]))
        self.assertIsNone(data["text_samples"][-1]["intervals"])
        self.assertFalse(data["adjacent_windows"])
