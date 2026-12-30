# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the decoder-first control, including corrupted in-process intermediate data."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

BASE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, clip, line, sample = (
    BASE[k] for k in "APPLE BUILD ENV LAB TOOL WIRE clip line sample".split())
PARSE = WIRE["parse_frame_stream"]
STEPS = ("main qualify sample allocate h264 find context open packet send receive verify "
         "h264-0 pack h264-15 h264-29 hevc hevc-0 hevc-15 hevc-29 closed "
         "metal device library pipeline target rgba264-0 upload draw commit status readback "
         "rgba264-15 rgba264-29 rgba265-0 rgba265-15 rgba265-29 done").split()


def prefix(end="done"):
    records = []
    for i, step in enumerate(STEPS):
        item = dict(v=3, step=step, us=1000*i)
        if i == 0:
            item["p"] = "ipados"
        if i == 2:
            item.update(t=45, cpu_mc=74200, gpu_mc=63100)
        records.append(line(item))
        if end == step:
            break
    return b"".join(records)


def prepared(index):
    result = clip(index, stage="prepared")
    for d in result["draws"]:
        d.update(readback_crc32=0, checked=0)
    return result


class Deferred(unittest.TestCase):
    def test_require_progress(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", deferred=True)

    def test_each_prefix_and_required_terminal(self):
        report = dict(sample(), version=3)
        self.assertEqual(PARSE(prefix()+line(report)), report)
        for last in STEPS:
            parsed = PARSE(prefix(last))
            self.assertEqual((parsed["version"], parsed["status"], parsed["ok"], parsed["stage"]),
                             (3, "interrupted", False, last))
            self.assertNotIn("clips", parsed)
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(report))
        for invalid in (prefix().replace(b'"v":3', b'"v":2', 1), prefix().replace(b"closed", b"metal"),
                        prefix().replace(b"verify", b"receive"), prefix().replace(b"pack", b"draw"),
                        prefix()+line(dict(report, version=2)), prefix()+line(dict(report, elapsed_us=6000000)),
                        prefix()+line(report).replace(b"921600", b"0"),
                        prefix()+line(report).replace(b"3414723557", b"0"),
                        prefix()+line(report).replace(b"2143915236", b"0")):
            with self.assertRaises(ValueError):
                PARSE(invalid)

    def test_stage_correspondence(self):
        for last, stage, error in (("context", "alloc", 0), ("open", "open", -12), ("packet", "packet", -12),
                                   ("send", "send", -1), ("receive", "receive", -1), ("verify", "crc", 0)):
            report = dict(sample(), version=3, ok=False, status="decode", stage="idle",
                          clips=[dict(clip(0, 0, stage), error=error), clip(1, 0, "skipped")])
            self.assertEqual(PARSE(prefix(last)+line(report)), report)
            with self.assertRaises(ValueError):
                PARSE(prefix("metal")+line(report))
        report = dict(sample(), version=3, ok=False, status="metal", stage="device",
                      clips=[prepared(0), prepared(1)])
        self.assertEqual(PARSE(prefix("device")+line(report)), report)
        for last in ("hevc-29", "closed", "rgba264-0", "done"):
            with self.assertRaises(ValueError):
                PARSE(prefix(last)+line(report))
        report.update(status="thermal", stage="idle")
        self.assertEqual(PARSE(prefix("closed")+line(report)), report)
        report["clips"][0]["draws"][0] = sample()["clips"][0]["draws"][0]
        with self.assertRaises(ValueError):
            PARSE(prefix("closed")+line(report))

    def test_draw_stop_after_decoding_all_sixty(self):
        for i in range(6):
            movie, pick = divmod(i, 3)
            last = f"rgba{264+movie}-{(0,15,29)[pick]}"
            for stop, gpu in (("unpack", "ok"), ("thermal", "gate"), ("metal", "driver"),
                              ("readback", "ok")):
                rows = [prepared(0), prepared(1)]
                if movie:
                    rows[0] = clip(0)
                rows[movie]["stage"] = stop
                draws = rows[movie]["draws"]
                for j in range(pick):
                    draws[j] = clip(movie)["draws"][j]
                if stop == "readback":
                    draws[pick].update(checked=921600, mismatches=1, readback_crc32=9191)
                report = dict(sample(), version=3, ok=False, status=stop, stage=gpu, clips=rows)
                mark = last if i else {"unpack": last, "thermal": "draw", "metal": "status",
                                       "readback": "readback"}[stop]
                self.assertEqual(PARSE(prefix(mark)+line(report)), report)
                with self.assertRaises(ValueError):
                    PARSE(prefix("done")+line(report))
                rows[1]["draws"][2]["source_crc32"] ^= 1
                with self.assertRaises(ValueError):
                    PARSE(prefix(mark)+line(report))

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx-neon/receipt.json").exists(), "No local Mac cache")
    def test_host(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp)/"mac", host=True, progress=True, deferred=True)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            result = WIRE["_parse_stream"](raw, host=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["clips"], sample()["clips"])
            self.assertEqual([json.loads(x)["step"] for x in raw.splitlines()[:-1]], STEPS)
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx-neon/receipt.json").exists(), "No local Mac cache")
    def test_host_faults_in_temporary_copy(self):
        # Only the transient Mac copy has fault injection. Never alter fixtures or cache archives.
        src = (TOOL/"TbFrame27.c").read_text()
        for original, replacement in (
            ("static uint8_t *rgba,", "static int freed, fault;\nstatic uint8_t *rgba,"),
            ("alarm(8);", 'alarm(8); fault = atoi(getenv("TEST_CASE"));'),
            ("avcodec_free_context(&ctx);", "avcodec_free_context(&ctx); if (ctx || frame || packet) abort(); ++freed;"),
            ("p->size = sizeof p->bytes;", "p->size = fault == 1 ? 1 : sizeof p->bytes;"),
            ("if (!tb_frame_metal_start()", """if (freed != 2) abort();
                if (fault == 2) saved[1][1].bytes[0] ^= 1;
                if (fault == 3) ++saved[0][1].size;
                if (!tb_frame_metal_start()"""),
            ("draw->output = (unsigned)crc32(0, pixels, RGBA);",
             "if (fault == 4) readback[17] ^= 1;\n    draw->output = (unsigned)crc32(0, pixels, RGBA);"),
        ):
            self.assertEqual(src.count(original), 1)
            src = src.replace(original, replacement)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path/"TbFrame27.c").write_text(src)
            for filename in ("TbFrameMetal27.m", "TbFrameMetal27.h"):
                shutil.copyfile(TOOL/filename, path/filename)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=path):
                exe = builder(path/"faults", host=True, progress=True, deferred=True)
            for case, status, mark in ((1, "pack", "pack"), (2, "unpack", "rgba265-15"),
                                       (3, "unpack", "rgba264-15"), (4, "readback", "readback")):
                proc = subprocess.run([exe, "--host-test"], env=dict(ENV, TEST_CASE=str(case)),
                                      timeout=10, capture_output=True)
                self.assertEqual(proc.returncode, 1)
                report = WIRE["_parse_stream"](proc.stdout, host=True)
                self.assertEqual((report["ok"], report["status"]), (False, status))
                self.assertEqual(json.loads(proc.stdout.splitlines()[-2])["step"], mark)
                self.assertEqual(sum(c["frames"] for c in report["clips"]), 1 if case == 1 else 60)

    @unittest.skipUnless(APPLE and (LAB / "decoder-iphoneos-neon/receipt.json").exists(), "No local device cache")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, progress=True, deferred=True)
            symbols = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_compress2", "_uncompress2", "_accept", "_send", "_sysctlbyname"} <= symbols)
            self.assertFalse(symbols.intersection({"_open", "_fopen", "_connect", "_recv", "_execve"}))
            self.assertFalse(any(s.startswith(("_IOSurface", "_CVPixel", "_VTDecompression")) for s in symbols))


if __name__ == "__main__":
    unittest.main()
