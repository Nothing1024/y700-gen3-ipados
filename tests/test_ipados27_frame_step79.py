# SPDX-License-Identifier: BSD-2-Clause-Patent
"""No hardware, image assets or decoder needed for the first-picture wire."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
WIRE = runpy.run_path(str(TOOL / "protocol.py"))
STEPS = WIRE["STEPS_V31"]
PARSE = WIRE["parse_frame_stream"]
MEMORY = WIRE["parse_frame_memory"]


def wire(rows):
    return b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in rows)


def example():
    # Artificial timeline. Only the fixed clip references come from the protocol.
    t0, base = 14000000, 140000
    data = dict(platform="ipados", version=31, ok=True, t=45, cpu_mc=68000, gpu_mc=59000,
                status="ok", stage="ok", elapsed_us=3000000, clips=[], stripes=3, base_us=base,
                local=[[64164, 30, 62960, 62960, 12000], [62636, 30, 61320, 61407, 3000]],
                audit_us=[400000, 40000], reader_us=[[50000]*8, [5000]*8],
                asset_us=[[20000, 20000, 10000]*2, [2000, 2000, 1000]*2],
                timer_us=[57, 380000, 380000, 380000, 7000, 0, 0, 0], pairs_us=[[10000]*3]*4)
    stamps = dict(mp264=100, mp265=12500, allocate=16000, metal=16500, target=130000,
                  h264=135000, p0=base+100, s0=base+65000, pic=base+75000, raw=base+80011,
                  drawn=base+100001, hevc=base+1053000, av264=2250000, av265=2660000,
                  timers=2710000, done=2800000)
    for i in range(2):
        slots = []
        for n in range(30):
            ordinal = i*30+n
            begin = 100200+(ordinal-1)*1000000//30 - (12000 if ordinal == 30 else 0)
            slots.append([begin, begin+(18000 if ordinal == 29 else 26000)] if ordinal else [10, 100000])
            if n in WIRE["PACE_PICKS"]:
                stamps[f"pace{264+i}-{n}"] = base + (begin-50 if ordinal else -100)
        first = [13000 if i else 80000, 1000, 2000, 2000, 4000]
        if i:
            data["switch_us"] = [slots[0][0]+first[0]]*2
        rgb = WIRE["REORDER_RGBA_PREFIX"][i][30]
        data["clips"].append(dict(codec=264+i, stage="ok", error=0, frames=30,
                                  crc32=WIRE["REORDER_YUV_PREFIX"][i][30], drawn=30,
                                  source_crc32=rgb, output_crc32=rgb, checked=110592000, commands=90,
                                  phase_us=[300000, 30000, 60000, 60000, 120000], slots=slots,
                                  first_us=first, submitted=31, b_frames=14, eof=True))
    rows = [dict(v=31, step="main", us=100, kb=810, p="ipados"),
            dict(v=31, step="qualify", us=110, kb=810),
            dict(v=31, step="sample", us=t0-10, kb=810, t=45, cpu_mc=68000, gpu_mc=59000)]
    rows.extend(dict(v=31, s=[i, t0+stamps[name], 1000+i*200]) for i, name in enumerate(STEPS) if i>=3)
    return rows+[data]


def failed(name, stage, sent, frames=0, drawn=0):
    rows = example()
    r = rows[-1]
    r.update(ok=False, status="decode" if stage in WIRE["DECODE"] else stage,
             stage="commit" if stage == "metal" else "ok", elapsed_us=6000001 if stage == "timeout" else 300000,
             audit_us=[0, 0], pairs_us=[], asset_us=[[0]*6]*2, reader_us=[[0]*8]*2,
             timer_us=[0]*8, switch_us=[0, 0])
    for i, c in enumerate(r["clips"]):
        f, d = (0, 0) if i else (frames, drawn)
        c.update(stage="skipped" if i else stage, frames=f, drawn=d, submitted=0 if i else sent,
                 b_frames=0, eof=False, error=-12 if not i and stage in {"packet", "send", "receive"} else 0,
                 crc32=WIRE["REORDER_YUV_PREFIX"][i][f], source_crc32=WIRE["REORDER_RGBA_PREFIX"][i][d],
                 output_crc32=WIRE["REORDER_RGBA_PREFIX"][i][d], slots=c["slots"][:d],
                 checked=3686400*d, commands=3*d, phase_us=c["first_us"] if d else [0]*5,
                 first_us=c["first_us"] if d else [0]*5)
    return rows[:STEPS.index(name)+1]+[r]


class FirstImage(unittest.TestCase):
    def test_flags(self):
        build = runpy.run_path(str(TOOL / "build.py"))
        for bad in (0, 1, None, "yes", True):
            with self.assertRaises(ValueError):
                build["build_executable"](None, first_step=bad, verified_read=bad is not True)
        with self.assertRaises(ValueError):
            build["build_executable"](None, first_step=True, verified_read=True, asset_parts=False)
        for enabled in (False, True):
            with patch.dict(build["build"].__globals__, build_executable=lambda *a, **kw: kw):
                args = build["build"](".", verified_read=enabled, first_step=enabled)
            self.assertIs(args.get("first_step"), True if enabled else None)
        cli = subprocess.run([sys.executable, "-B", TOOL / "build.py", "--host", "--first-step", "--output", "unused"],
                             capture_output=True, timeout=8)
        self.assertNotEqual(cli.returncode, 0)
        self.assertIn(b"--first-step requires --verified-read", cli.stderr)

    def test_order_and_prefixes(self):
        rows = example()
        self.assertEqual(len(STEPS), 35)
        self.assertEqual(STEPS[9:16], ("pace264-0", "p0", "s0", "pic", "raw", "drawn", "pace264-1"))
        self.assertEqual(PARSE(wire(rows)), rows[-1])
        self.assertEqual(list(MEMORY(wire(rows))), list(STEPS))
        for i, step in enumerate(STEPS):
            raw = wire(rows[:i+1])
            item = PARSE(raw)
            self.assertEqual((item["status"], item["ok"], item["stage"]), ("interrupted", False, step))
            self.assertNotIn("clips", item)
            if i >= 3:
                self.assertEqual((item["elapsed_us"], MEMORY(raw)[step]), tuple(rows[i]["s"][1:]))
                with self.assertRaises(ValueError):
                    PARSE(wire(rows[:i]+rows[i+1:]))
        for location, bad in ((0, True), (0, -1), (0, 11), (1, 0), (1, 38000000),
                              (1, True), (2, None), (2, False), (2, 2**32), (2, -1)):
            other = deepcopy(rows)
            other[10]["s"][location] = bad
            with self.assertRaises(ValueError):
                PARSE(wire(other))
        for extra in ({"v": 31, "s": [10, 14140100]}, {"v": 30, "s": rows[10]["s"]},
                      {"v": 31, "s": rows[10]["s"], "kb": 0},
                      {"v": 31, "step": "p0", "us": 14140100, "kb": 100}):
            with self.assertRaises(ValueError):
                PARSE(wire(rows[:10]+[extra]))
        for invalid in (wire(rows)[:-1], wire(rows)+b" "*700+b"\n",
                        wire(rows).replace(b'"v":31,"s":[10,', b'"v":31,"v":31,"s":[10,')):
            with self.assertRaises(ValueError):
                PARSE(invalid)

    def test_failures(self):
        cases = {
            "pace264-0": [("packet", 0), ("snapshot", 0)],
            "p0": [("send", 0), ("thermal", 0)],
            "s0": [("packet", 1), ("send", 1), ("receive", 1), ("count", 1), ("receive", 2),
                   ("count", 2), ("timeout", 1), ("thermal", 2)],
            "pic": [(s, 2) for s in ("order", "layout", "crc")],
            "raw": [(s, 2, 1) for s in ("thermal", "metal", "readback", "convert", "timeout")],
            "drawn": [(s, 2, 1, 1) for s in ("snapshot", "count", "receive")],
        }
        for name, events in cases.items():
            for event in events:
                with self.subTest(marker=name, event=event):
                    rows = failed(name, *event)
                    self.assertEqual(PARSE(wire(rows)), rows[-1])
                    if event[0] not in WIRE["HALT"]:
                        for wrong in cases.keys() - {name}:
                            with self.assertRaises(ValueError):
                                PARSE(wire(example()[:STEPS.index(wrong)+1] + [rows[-1]]))

    def test_no_mixed_versions_or_fake_clocks(self):
        for step, bad_clock in (("p0", 14139900), ("pic", 14220111), ("raw", 14216000),
                                ("raw", 14260000), ("drawn", 14230000)):
            rows = example()
            rows[STEPS.index(step)]["s"][1] = bad_clock
            if step == "pic":
                rows[STEPS.index("raw")]["s"][1] = bad_clock + 1
            with self.assertRaises(ValueError):
                PARSE(wire(rows))
        for field, value in (("version", 30), ("audit_us", [0, 0]), ("stage", "blit")):
            rows = example()
            rows[-1][field] = value
            with self.assertRaises(ValueError):
                PARSE(wire(rows))
        for version in (29, 30):
            rows = example()
            old = [dict(row, v=version) for row in rows[:3]]
            for i, step in enumerate(STEPS[3:], 3):
                if step not in WIRE["_STREAM_STEPS"][version]:
                    continue
                _, us, kb = rows[i]["s"]
                old.append(dict(v=version, step=step, us=us, kb=kb))
            result = dict(rows[-1], version=version)
            if version == 29:
                del result["audit_us"]
                result["reader_us"] = [[1500]*8, [375]*8]
                result["asset_us"] = [[500]*6, [125]*6]
            self.assertEqual(PARSE(wire(old + [result])), result)
            old[3] = dict(v=version, s=rows[3]["s"])
            with self.assertRaises(ValueError):
                PARSE(wire(old + [result]))

    def test_decimal_bound(self):
        # Independent field maxima, including both negative errors and all
        # sixty completed slots even though they cannot coexist on the wire.
        u, k, slot = 37999999, 4294967295, 5999999
        rows = example()
        for i, row in enumerate(rows[:-1]):
            if i < 3:
                row.update(us=u, kb=k)
            else:
                row["s"] = [i, u, k]
        rows[2].update(t=55, cpu_mc=150000, gpu_mc=-40000)
        r = rows[-1]
        r.update(status="x"*9, stage="x"*9, elapsed_us=u, base_us=u, ok=False, cpu_mc=150000, gpu_mc=-40000,
                 audit_us=[u]*2, reader_us=[[u]*8]*2, asset_us=[[u]*6]*2, timer_us=[k]*8,
                 switch_us=[u]*2, pairs_us=[[slot]*3]*4)
        for source in r["local"]:
            source[4] = u
        for c in r["clips"]:
            c.update(stage="x"*8, error=-2147483648, eof=False, slots=[[slot]*2]*30,
                     crc32=k, source_crc32=k, output_crc32=k, phase_us=[slot]*5, first_us=[slot]*5)
        self.assertLessEqual(len(wire(rows[:2])), 192)
        self.assertLess(max(len(wire([v])) for v in rows[:-1]), 144)
        self.assertEqual((len(wire(rows[:-1])), len(wire([r]))), (1425, 2587))
        self.assertLessEqual(len(wire(rows)), 4096)


if __name__ == "__main__":
    unittest.main()
