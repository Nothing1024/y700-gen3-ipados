# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic, independent SUM4 and AUX5 regions for a single pmsg capture."""
from pathlib import Path
import os
import random
import runpy
import struct
import subprocess
import tempfile
import unittest
import zlib


DAILY = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/tb321fu_ipados27_daily.py"))
DECODE = DAILY["DECODER"]["decode"]
FRAME = 32768


def record(tag, words):
    raw = struct.pack("<8s61I", tag, *words[2:63])
    return raw + struct.pack("<I", zlib.crc32(raw))


def summary(tag=b"TBG2SUM4", submitted=40):
    words = [0] * 63
    words[2:4] = [15, 15003]
    words[5] = (5005 << 16) | 3
    words[7] = submitted
    return record(tag, words)


def auxiliary(primary, tag=b"TBG2AUX5", t=15, elapsed=15003, iris=1):
    words = list(range(63))
    words[2:4] = [t, elapsed]
    words[14], words[16] = iris, 0xfffffffe
    words[53:57] = [0x80000001, 0, 98, 0xffffffff]
    words[62] = int.from_bytes(primary[252:], "little")
    return record(tag, words)


def region(raw, copies, tie=0):
    data = bytearray()
    for pair in range(copies // 2):
        # Both stored polarities can decay to zero, leaving a tied vote.
        offset = 4 * (13 * pair % 64)
        stored = raw[-offset:] + raw[:-offset]
        data.extend(stored)
        data[-256 + offset] &= ~tie
        data.extend(bytes(x ^ 255 for x in stored))
        data[-256 + offset] &= ~tie
    return bytes(data)


def text(primary):
    aux = auxiliary(primary, tag=b"TBG2AUX4")
    body = (b"[TB-G2-V4] " + primary.hex().encode() + b"\n"
            b"[TB-G2-A4] " + aux.hex().encode() + b"\n")
    return (struct.pack("<8sII", b"T3BLOG01", len(body), ~len(body) & 0xffffffff)
            + body).ljust(FRAME, b"\0")


class TerminalAuxTests(unittest.TestCase):
    def setUp(self):
        self.p = summary()
        self.aux = auxiliary(self.p)
        self.head = bytes(17 * FRAME)
        self.tail = region(self.p, 1536)

    def test_kernel_writer_and_decoder(self):
        # Run the deployed writer and reset-region layout on host memory.
        root = Path(__file__).resolve().parents[1]
        patch = (root / "patches/xnu-12377/ipados/tb321fu-ipados27-ramoops.patch").read_text()
        region_c = patch[patch.index("+static uint32_t tb321fu_g2_records"):
                         patch.index("+void\n+tb321fu_warm_reset(void)")]
        writer = "\n".join(line[1:] for line in region_c.splitlines() if "__asm__" not in line)
        progress = (root / "package/Tb321fuIpados27Progress.c").read_text()
        crc = progress[progress.index("static __attribute__((noinline)) void checksum"):
                       progress.index("static __attribute__((noinline)) uint32_t pair16")]
        producer = progress[progress.index("static __attribute__((noinline)) void publish_aux"):
                            progress.index("static __attribute__((noinline)) void publish_daily")]
        source = r"""
#include <stdio.h>
#include <stdint.h>
#include "Tb321fuLoad27.h"
#include <string.h>
#include <assert.h>
#define TB321FU_FRAME_SIZE 32768u
#define TB321FU_ECC_TOTAL (31u * TB321FU_FRAME_SIZE)
static uint32_t storage[TB321FU_ECC_TOTAL/4+4];
static uint32_t *zone=storage+3;
static uint32_t sample[64], native_touch_irq_stats[4]={11,12,13,14};
static uint32_t processor_avail_count=8;
static const uint32_t thermal[4]={2,31,0,0};
static uint32_t tb321fu_thermal_over_crit, tb321fu_thermal_crit_active;
static uint32_t tb321fu_cpu_speed_limit_pct=87, tb321fu_autoreset_deadline_sec=135;
static unsigned appended;
unsigned tb321fu_ipados27_repeat_count(void) { return 42; }
void tb321fu_ipados27_gpu_events(uint32_t *v) { v[2]=33; }
int tb321fu_ipados27_iris_stats(uint32_t *v) { v[0]=14; return 1; }
void tb321fu_ipados27_latch_stats(uint32_t *v) { for(unsigned i=0;i<4;++i)v[i]=90+i; }
void publish_radio(const uint32_t *p, const uint32_t *a) { assert(a[62]==p[63]); }
void append_daily(const uint32_t *v, char tag) {
    assert(tag=='A' && v[1]==0x34585541 && v[53]==11 && v[56]==14); ++appended;
}
""" + writer + crc + producer + r"""
int main(void) {
    uint32_t v4[64]={0x32474254,0x344d5553,10,10002,0,(5001u<<16)|2},v3[64]={0};
    storage[2]=storage[TB321FU_ECC_TOTAL/4+3]=0xbad0feed;
    for(unsigned i=0;i<3;++i) {
        memset(zone,0,TB321FU_ECC_TOTAL);
        checksum(v4);
        if (i==1) tb321fu_g2_publish(v4,NULL);
        else publish_aux(v4,v3,thermal);
        tb321fu_stamp_g2((uint8_t *)zone);
        assert(storage[2]==0xbad0feed && storage[TB321FU_ECC_TOTAL/4+3]==0xbad0feed);
        assert(fwrite(zone,TB321FU_ECC_TOTAL,1,stdout)==1);
        if(i==0) { v4[2]=15; v4[3]=15003; ++v4[5]; }
    }
    assert(appended==1);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "aux"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", root / "package", "-x", "c", "-", "-o", exe], env=env, input=source.encode(), check=True)
            raw = subprocess.check_output([exe], env=env, timeout=10)
        length = FRAME * 31
        self.assertEqual(len(raw), 3 * length)
        for i in range(3):
            block = raw[i*length:(i+1)*length]
            self.assertEqual(block[:17*FRAME], self.head)
            _, result = DECODE(block)
            aux = result["auxiliaryTerminal"]
            self.assertEqual(result["compact"]["t"], 10 if not i else 15)
            if i == 1:
                self.assertIsNone(aux)
                self.assertEqual(block[:19*FRAME], bytes(19*FRAME))
                continue
            self.assertEqual([aux[k] for k in ("t", "repeatCount", "wakeByRecheck", "irisStage",
                             "cpusOnline", "speedLimitPct", "latchMerged", "latchCallbacks",
                             "latchCoarse", "latchFine")], [10 if not i else 15, 42, 33, 14, 8, 87,
                                                          90, 91, 92, 93])
            self.assertEqual([aux[k] for k in ("thermalStage", "thermalSamples", "thermalOverCrit",
                                               "thermalCritActive")], [2, 31, 0, 0])

    def test_decay_without_text(self):
        block = region(self.aux, 256)
        rng = random.Random(27)
        bits = int.from_bytes(block, "little")
        for _ in range(3):  # Typical survival of 1/8 of stored ones.
            bits &= rng.getrandbits(8 * len(block))
        stats = {}
        _, report = DECODE(self.head + bits.to_bytes(len(block), "little") + self.tail, stats)
        self.assertEqual(stats["summary_region_tied_bits"], 0)
        self.assertEqual(stats["summary_region_set_bits"], 8 * len(self.tail) // 2)
        self.assertFalse(report["text_ok"])
        row = report["auxiliaryTerminal"]
        self.assertEqual([row[k] for k in ("t", "elapsedMs", "repeatCount", "wakeByGpu", "irisError",
                                           "decodePayload", "encodePayload", "hidSubmitted", "speedLimitPct",
                                           "latchMerged", "latchCallbacks", "latchCoarse", "latchFine",
                                           "dpuIrqs", "vsyncSent", "panel_mHz")],
                         [15, 15003, 4, 6, -2, 29, 35, 39, 52, 0x80000001, 0, 98, 0xffffffff, 57, 60, 61])
        self.assertNotIn("touchAttachRc", row)
        self.assertNotIn("latchMerged", report["compact"])
        daily = DAILY["describe"](report)
        self.assertEqual(daily["auxiliary_terminal"], row)
        self.assertEqual(daily["auxiliary_samples"], [])

    def test_only_global_tie_rules(self):
        # In the 'T' marker bit 0 is clear and bit 2 is set. Tying both
        # cannot be repaired by either global rule and must fail closed.
        for mask in (1, 4, 5):
            _, report = DECODE(self.head + region(self.aux, 256, tie=mask) + self.tail)
            self.assertEqual(report["auxiliaryTerminal"] is None, mask == 5)
            self.assertTrue(report["compact_ok"])

    def test_reject_other_samples_and_corruption(self):
        blocks = [region(raw, 256) for raw in (
            auxiliary(self.p, t=20), auxiliary(self.p, elapsed=15004),
            auxiliary(summary(submitted=41)), auxiliary(self.p, tag=b"TBG2AUX4"),
            auxiliary(self.p, iris=2), self.aux[:-1] + bytes([self.aux[-1] ^ 1]))]
        intact = region(self.aux, 256)
        blocks.extend([bytes(len(intact)), intact[256:] + intact[:256]])
        for index, block in enumerate(blocks):
            with self.subTest(index=index):
                _, report = DECODE(self.head + block + self.tail)
                self.assertEqual(report["compact"]["submitted"], 40)
                self.assertIsNone(report["auxiliaryTerminal"])
                self.assertIsNone(DAILY["describe"](report)["auxiliary_terminal"])

    def test_text_aux4_remains_separate(self):
        frame = text(self.p)
        block = region(auxiliary(self.p, iris=0), 256)
        _, report = DECODE(frame * 17 + block + self.tail)
        self.assertEqual(report["frames"], 17)
        self.assertNotIn("irisError", report["auxiliaryTerminal"])
        touch, = report["auxiliaryTimeline"]
        self.assertNotIn("latchFine", touch)
        self.assertEqual(touch["touchAttachRc"], -1)
        self.assertEqual(touch["irisError"], -2)
        # An intact text SUM4 cannot authorize AUX5 after loss of the primary.
        _, lost = DECODE(frame * 17 + block + bytes(len(self.tail)))
        self.assertEqual(lost["auxiliaryTimeline"], [touch])
        self.assertIsNone(lost["auxiliaryTerminal"])
        self.assertIsNone(DAILY["describe"](lost)["auxiliary_terminal"])

    def test_legacy_regions(self):
        _, old = DECODE(text(self.p) * 19 + self.tail)
        self.assertEqual(old["frames"], 19)
        self.assertIsNone(old["auxiliaryTerminal"])
        for tag in (b"TBG2SUM1", b"TBG2SUM2", b"TBG2SUM3"):
            p = summary(tag)
            _, legacy = DECODE(self.head + region(auxiliary(p), 256) + region(p, 1536))
            self.assertTrue(legacy["compact_ok"])
            self.assertIsNone(legacy["auxiliaryTerminal"])


if __name__ == "__main__":
    unittest.main()
