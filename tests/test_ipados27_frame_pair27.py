# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One decode, one queue, two readback paths and matched 15-frame blocks."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

V6 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_profile27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, line = (
    V6[k] for k in "APPLE BUILD ENV LAB TOOL WIRE line".split())
V5 = V6["V5"]
PARSE, MEMORY = WIRE["parse_frame_stream"], WIRE["parse_frame_memory"]
OPTIONS = dict(V6["OPTIONS"], pair=True)
PLAN = ("copy264-0", "direct264-0", "direct264-15", "copy264-15",
        "direct265-0", "copy265-0", "copy265-15", "direct265-15")
STEPS = ("main qualify sample allocate h264 h264-0 h264-15 h264-29 hevc hevc-0 hevc-15 "
         "hevc-29 closed metal target").split() + list(PLAN) + ["done"]


def prefix(last="done", steps=STEPS):
    data = []
    for name in steps:
        row = dict(v=7, step=name, kb=4294967295, us=25000000)
        if name == "main":
            row.update(p="ipados")
        if name == "sample":
            row.update(t=45, cpu_mc=74200, gpu_mc=63100)
        data.append(line(row))
        if name == last:
            break
    return b"".join(data)


def movie(i, copied, n, fail=False):
    stage = "readback" if fail else {0:"prepared", 15:"partial", 30:"ok"}[n]
    row = V5["movie"](i, stage=stage, drawn=n, failure=n if fail else -1)
    used = 0 if copied else max(0, n-1) - int(n > 15)
    row.update(prep_us=n*1200, submit_us=n*4000, wait_us=n*14000, verify_us=n*2000,
               prefetch_us=used*500, prefetched=used, max_metal_us=18000 if n else 0,
               slow_metal_frames=0)
    return row


def report(stop=None, offset=0):
    result = dict(V5["report"](), version=7, elapsed_us=3200000, clips=[], baseline=[])
    before = PLAN if stop is None else PLAN[:PLAN.index(stop)]
    if stop:
        result.update(status="readback", ok=False)
    for i in range(2):
        for group, label in (("clips", "direct"), ("baseline", "copy")):
            name = f"{label}{264+i}-"
            failed = bool(stop and stop.startswith(name))
            count = 15 * sum(v.startswith(name) for v in before) + (offset if failed else 0)
            result[group].append(movie(i, group == "baseline", count, failed))
    return result


class Paired(unittest.TestCase):
    def test_full_pair_and_interruptions(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", pair=True)
        raw = prefix()+line(report())
        self.assertLessEqual(len(raw), 4096)
        self.assertEqual(PARSE(raw), report())
        self.assertEqual(tuple(MEMORY(raw)), tuple(STEPS))
        for last in STEPS:
            r = PARSE(prefix(last))
            self.assertEqual((r["ok"], r["status"], r["stage"]), (False, "interrupted", last))
            self.assertNotIn("baseline", r)
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(report()))
        self.assertEqual(PARSE(V6["prefix"]()+line(V6["report"]()))["version"], 6)
        self.assertEqual(PARSE(V5["prefix"]()+line(V5["report"]()))["version"], 5)

    def test_reject_asymmetric_and_reordered_results(self):
        for group, field, value in (("baseline", "prefetched", 1), ("baseline", "prefetch_us", 1),
                                    ("clips", "prefetched", 29), ("clips", "decode_us", 50001),
                                    ("baseline", "checked", 27647999), ("baseline", "source_crc32", 0),
                                    ("clips", "readback_crc32", 1), ("baseline", "stage", "partial")):
            bad = report()
            bad[group][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                PARSE(prefix()+line(bad))
        for raw in (prefix()+line(dict(report(), baseline=[])), prefix()+line(dict(report(), elapsed_us=2700000)),
                    prefix()+line(dict(report(), elapsed_us=6000000)), prefix()+line(dict(V6["report"](), version=7)),
                    prefix().replace(b"copy264-0", b"direct264-0")+line(report()),
                    prefix().replace(b"direct265-15", b"copy265-15")+line(report())):
            with self.assertRaises(ValueError):
                PARSE(raw)

    def test_all_120_failure_positions(self):
        for stop in PLAN:
            for offset in range(15):
                data = report(stop, offset)
                self.assertEqual(PARSE(prefix(stop)+line(data)), data)
                with self.assertRaises(ValueError):
                    PARSE(prefix(PLAN[(PLAN.index(stop)+1)%len(PLAN)])+line(data))
                with self.assertRaises(ValueError):
                    PARSE(prefix()+line(data))

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_host(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp)/"pair", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            memory = {}
            result = WIRE["_parse_stream"](raw, host=True, memory=memory)
            self.assertEqual(list(memory), STEPS)
            self.assertTrue(result["ok"])
            self.assertEqual(result["version"], 7)
            for group in ("clips", "baseline"):
                rows = result[group]
                self.assertEqual(sum(c["checked"] for c in rows), 55296000)
                self.assertEqual([c["readback_crc32"] for c in rows], [0xeaec0d4d, 0xbbee3db5])
            for a, b in zip(result["baseline"], result["clips"]):
                self.assertEqual(a["decode_us"], b["decode_us"])
                self.assertEqual((a["prefetched"], a["prefetch_us"]), (0,0))
                self.assertLessEqual(b["prefetched"], 28)
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_host_reverse_order_and_two_fault_paths(self):
        # The alternate order and faults exist only in this temporary Mac copy.
        # The production wire parser must reject even a fully rendered reversed trace.
        source = (TOOL/"TbFrame27.c").read_text()
        for original, replacement in (
            ("static uint8_t *rgba,", "static int mode, decodes, starts, copies, directs;\nstatic uint8_t *rgba,"),
            ("alarm(8);", 'alarm(8); mode = atoi(getenv("TEST_CASE"));'),
            ("avcodec_free_context(&ctx);", "avcodec_free_context(&ctx); ++decodes;"),
            ("if (!tb_frame_metal_start()", """if (decodes!=2 || ++starts!=1) abort();
        if (!tb_frame_metal_start()"""),
            ("const struct Block *block = &plan[k];", "const struct Block *block = &plan[mode==1 ? k^1 : k];"),
            ("pass.pixels = readback;", """if (mode==2 && index==1 && j==19) readback[234] ^= 1;
            if (pass.attempted || pass.next || pass.prefetch_us) abort();
            ++copies;
            pass.pixels = readback;"""),
            ("bool ok = compare_pixels(draw, pass.pixels);", """if (!copy) {
            if (mode==3 && index==0 && j==16) rgba[123] ^= 1;
            if (pass.pixels == readback) abort();
            ++directs;
        }
        bool ok = compare_pixels(draw, pass.pixels);"""),
            ("if (!stopped) tb_frame_progress(\"done\");",
             """if (!stopped && (copies!=60 || directs!=60 || decodes!=2 || starts!=1)) abort();
        if (!stopped) tb_frame_progress("done");"""),
        ):
            self.assertEqual(source.count(original), 1)
            source = source.replace(original, replacement)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path/"TbFrame27.c").write_text(source)
            for name in ("protocol.py", "TbFrameMetal27.m", "TbFrameMetal27.h"):
                shutil.copyfile(TOOL/name, path/name)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=path):
                exe = builder(path/"reverse", host=True, **OPTIONS)
            for case in range(4):
                p = subprocess.run([exe, "--host-test"], capture_output=True, timeout=10,
                                   env=dict(ENV, TEST_CASE=str(case)))
                self.assertEqual(p.returncode, int(case>=2), p.stderr)
                raw = p.stdout.splitlines(keepends=True)
                order = [json.loads(row)["step"] for row in raw if b'"step"' in row]
                if case==1:
                    self.assertEqual(order[-9:-1], [PLAN[i^1] for i in range(8)])
                    result = WIRE["_validate"](raw[-1], host=True, version=7)
                    self.assertTrue(result["ok"])
                    with self.assertRaises(ValueError):
                        WIRE["_parse_stream"](p.stdout, host=True)
                    continue
                result = WIRE["_parse_stream"](p.stdout, host=True)
                self.assertEqual(result["ok"], case==0)
                if case>=2:
                    group, index, frame = ("baseline",1,19) if case==2 else ("clips",0,16)
                    row = result[group][index]
                    self.assertEqual((row["drawn"], row["failed_frame"], row["mismatches"]), (frame, frame, 1))
                    self.assertEqual(result["status"], "readback")

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iPad cache")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, **OPTIONS)
            imports = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_crc32", "_crc32_combine", "_accept", "_send", "_sysctlbyname"} <= imports)
            self.assertFalse(imports.intersection({"_recv", "_open", "_connect", "_execve", "_task_for_pid"}))
            self.assertNotIn(b"TEST_CASE", exe.read_bytes())


if __name__ == "__main__":
    unittest.main()
