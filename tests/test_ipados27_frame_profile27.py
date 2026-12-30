# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v6 shared-buffer visibility, CPU lookahead and timing checks."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

V5 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_all27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, line = (
    V5[k] for k in "APPLE BUILD ENV LAB TOOL WIRE line".split())
PARSE, MEMORY = WIRE["parse_frame_stream"], WIRE["parse_frame_memory"]
OPTIONS = dict(V5["OPTIONS"], profile=True)


def prefix(last="done", **options):
    return V5["prefix"](last, **options).replace(b'"v":5', b'"v":6')


def report():
    sample = dict(V5["report"](), version=6)
    for row in sample["clips"]:
        row.update(prep_us=3100, submit_us=186000, wait_us=390000, verify_us=54000,
                   prefetch_us=29000, prefetched=29, max_metal_us=21000, slow_metal_frames=0)
    return sample


class Profile(unittest.TestCase):
    def test_stream(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", profile=True)
        data = report()
        raw = prefix(kb=4294967295, us=25000000)+line(data)
        self.assertLessEqual(len(raw), 4096)
        self.assertEqual(PARSE(raw), data)
        self.assertEqual(list(MEMORY(raw)), list(WIRE["STEPS_V6"]))
        for last in WIRE["STEPS_V6"]:
            r = PARSE(prefix(last))
            self.assertEqual((r["status"], r["stage"], r["ok"]), ("interrupted", last, False))
            self.assertNotIn("clips", r)
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(data))
        for raw in (V5["prefix"]()+line(data), prefix()+line(V5["report"]()),
                    prefix()+line(dict(V5["report"](), version=6))):
            with self.assertRaises(ValueError):
                PARSE(raw)
        for name, value in (("prep_us", False), ("submit_us", 0), ("wait_us", -1), ("verify_us", 100000),
                            ("prefetch_us", 390001), ("prefetched", 30), ("max_metal_us", 23000),
                            ("max_metal_us", 19000), ("slow_metal_frames", 1), ("checked", 0)):
            bad = report()
            bad["clips"][1][name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                PARSE(prefix()+line(bad))
        data["clips"][0].update(max_metal_us=33334, slow_metal_frames=1, max_draw_us=37500, slow_frames=2)
        self.assertEqual(PARSE(prefix()+line(data)), data)
        data["clips"][0]["max_metal_us"] = 33333
        with self.assertRaises(ValueError):
            PARSE(prefix()+line(data))
        data["clips"][0].update(max_metal_us=1000000, max_draw_us=1100000, draw_us=1600000,
                                wait_us=1200000)
        with self.assertRaises(ValueError):
            PARSE(prefix()+line(dict(data, elapsed_us=3000000)))

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_host_actual(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp)/"host", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            result = WIRE["_parse_stream"](raw, host=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["version"], 6)
            for index, c in enumerate(result["clips"]):
                self.assertEqual((c["frames"], c["drawn"], c["checked"]), (30, 30, 27648000))
                self.assertEqual(c["readback_crc32"], WIRE["RGBA_PREFIX"][index][-1])
                self.assertLessEqual(c["prefetch_us"], c["wait_us"])
                self.assertLessEqual(c["slow_metal_frames"], c["slow_frames"])
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_visibility_and_prefetch_faults(self):
        # Instrument only a transient Mac source copy. Never fake a successful
        # completion. The forced pending samples must still wait for the real GPU.
        cpu = (TOOL/"TbFrame27.c").read_text()
        gpu = (TOOL/"TbFrameMetal27.m").read_text()
        for old, replacement in (
            ("static uint8_t *rgba,", "int fault, force_gate;\nstatic uint8_t *rgba,"),
            ("alarm(8);", 'alarm(8); fault = atoi(getenv("TEST_CASE"));'),
            ("if (stopped) return false;", 'if (force_gate) stopped="timeout";\n    if (stopped) return false;'),
            ("return index < 2 && frame", """if (fault==5 && index==1 && frame==12) return false;
    if (fault==7 && (dest==rgba || dest!=readback || frame==0 || frame>=30)) abort();
    return index < 2 && frame"""),
            ("bool ok = compare_pixels(draw, pass.pixels);", """if (fault==6 && index==0 && j==12) rgba[17] ^= 1;
        bool ok = compare_pixels(draw, pass.pixels);"""),
            ("const uint64_t prepared = now_us();", """const uint64_t prepared = now_us();
        if (fault==9) pass.spare=rgba;"""),
        ):
            self.assertEqual(cpu.count(old), 1)
            cpu = cpu.replace(old, replacement)
        gpu = "extern int fault, force_gate;\n"+gpu
        for old, replacement in (
            ("MTLCommandBufferStatus status = cb.status;", """MTLCommandBufferStatus status = cb.status;
        if (fault==1) status = MTLCommandBufferStatusError;
        if (fault==2 || (fault>=5 && fault<=8 && info->next && !info->attempted))
            status = MTLCommandBufferStatusScheduled;"""),
            ("if (info->next && !info->attempted) {", """if (info->next && !info->attempted) {
            if (fault==8) force_gate=1;"""),
            ("if (cb.error) return", "if (fault==4 || cb.error) return"),
            ("const void *pixels = result.contents;", """const void *pixels = result.contents;
    if (fault==3) pixels=(const uint8_t *)pixels+1;"""),
        ):
            self.assertEqual(gpu.count(old), 1)
            gpu = gpu.replace(old, replacement)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path/"TbFrame27.c").write_text(cpu)
            (path/"TbFrameMetal27.m").write_text(gpu)
            for f in ("TbFrameMetal27.h", "protocol.py"):
                shutil.copyfile(TOOL/f, path/f)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=path):
                exe = builder(path/"faults", host=True, **OPTIONS)
            cases = (
                (1, "metal", "driver", "status", 0, 0),
                (2, "metal", "timeout", "status", 0, 0),
                (3, "metal", "readback", "readback", 0, 0),
                (4, "metal", "driver", "status", 0, 0),
                (5, "unpack", "ok", "rgba265-0", 1, 12),
                (6, "readback", "ok", "readback", 0, 12),
                (7, "ok", "ok", "done", 1, 30),
                (8, "timeout", "gate", "status", 0, 0),
                (9, "metal", "upload", "upload", 0, 0),
            )
            for case, status, stage, last, index, drawn in cases:
                with self.subTest(case=case):
                    start = time.monotonic()
                    proc = subprocess.run([exe, "--host-test"], env=dict(ENV, TEST_CASE=str(case)),
                                          timeout=5, capture_output=True)
                    wall = time.monotonic()-start
                    self.assertEqual(proc.returncode, 0 if case==7 else 1, proc.stderr)
                    r = WIRE["_parse_stream"](proc.stdout, host=True)
                    self.assertEqual((r["status"], r["stage"], r["ok"]), (status, stage, case==7))
                    self.assertEqual(json.loads(proc.stdout.splitlines()[-2])["step"], last)
                    c = r["clips"][index]
                    self.assertEqual(c["drawn"], drawn)
                    self.assertEqual(c["checked"], 921600*(drawn + (case==6)))
                    self.assertEqual(c["mismatches"], int(case==6))
                    self.assertEqual(c["failed_frame"], -1 if case==7 else drawn)
                    if case==2:
                        self.assertGreaterEqual(c["draw_us"], 1000000)
                        self.assertLess(c["draw_us"], 1500000)
                        self.assertLess(wall, 4)
                    if case==7:
                        self.assertEqual([c["prefetched"] for c in r["clips"]], [29,29])
                        self.assertEqual(sum(c["checked"] for c in r["clips"]), 55296000)

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iPad cache")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, **OPTIONS)
            imports = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_accept", "_send", "_sysctlbyname", "_crc32", "_crc32_combine"} <= imports)
            self.assertFalse(imports.intersection({"_open", "_recv", "_connect", "_execve", "_task_for_pid"}))
            data = exe.read_bytes()
            for name in (b"waitUntilCompleted", b"presentDrawable:", b"IOSurface", b"AudioQueue"):
                self.assertNotIn(name, data)


if __name__ == "__main__":
    unittest.main()
