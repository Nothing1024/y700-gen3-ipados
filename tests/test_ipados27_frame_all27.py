# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline end-to-end and first-error checks for the 60-frame v5 control."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

V4 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_compact27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, line, sample = (
    V4[k] for k in "APPLE BUILD ENV LAB TOOL WIRE line sample".split())
PARSE, MEMORY = WIRE["parse_frame_stream"], WIRE["parse_frame_memory"]
OPTIONS = dict(V4["OPTIONS"], all_frames=True)


def prefix(last="done", **options):
    return V4["prefix"](last, **options).replace(b'"v":4', b'"v":5')


def movie(i, stage="ok", n=30, packed=30, drawn=30, failure=-1):
    mismatch = int(stage == "readback")
    return dict(codec=264+i, stage=stage, error=0, frames=n, crc32=WIRE["PREFIX"][i][n], packed=packed,
                packed_bytes=WIRE["PACKED_PREFIX"][i][packed], source_crc32=WIRE["RGBA_PREFIX"][i][packed],
                drawn=drawn, readback_crc32=WIRE["RGBA_PREFIX"][i][drawn],
                checked=(drawn+mismatch)*921600, mismatches=mismatch, failed_frame=failure,
                decode_us=50000 if n else 0, draw_us=(drawn+mismatch)*22000,
                max_draw_us=22000 if drawn else 0, slow_frames=0)


def report():
    return dict(sample(), version=5, elapsed_us=1750000, clips=[movie(0), movie(1)])


class FullFrame(unittest.TestCase):
    def test_full_report(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", all_frames=True)
        data = report()
        raw = prefix(kb=4294967295, us=25000000)+line(data)
        self.assertLessEqual(len(raw), 4096)
        self.assertEqual(PARSE(raw), data)
        self.assertEqual(list(MEMORY(raw)), V4["STEPS"])
        for last in V4["STEPS"]:
            incomplete = PARSE(prefix(last))
            self.assertEqual((incomplete["version"], incomplete["ok"], incomplete["status"], incomplete["stage"]),
                             (5, False, "interrupted", last))
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(data))
        data["clips"][1].update(max_draw_us=35000, slow_frames=1)
        self.assertEqual(PARSE(prefix()+line(data)), data)
        for key, value in (("frames", 29), ("crc32", 0), ("packed", 29), ("packed_bytes", 0),
                           ("source_crc32", 1), ("drawn", 29), ("readback_crc32", 2),
                           ("checked", 27647999), ("mismatches", 1), ("failed_frame", 22),
                           ("decode_us", -1), ("draw_us", 2000000), ("max_draw_us", 33334),
                           ("slow_frames", 1), ("error", True), ("draws", [])):
            bad = report()
            bad["clips"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(prefix()+line(bad))
        with self.assertRaises(ValueError):
            PARSE(prefix()+line(dict(data, elapsed_us=6000000)))

    def test_first_error_all_positions(self):
        for i, codec in enumerate(("h264", "hevc")):
            for n in range(30):
                checkpoint = 29 if n == 29 else 15 if n >= 15 else 0
                last = f"{codec}-{checkpoint}"
                if i == 0 and n < 15:
                    last = "frame2" if n else "pack"
                clips = [movie(0, "prepared", drawn=0), movie(1, "skipped", 0, 0, 0)]
                clips[i] = movie(i, "pack", n+1, n, 0, n)
                failed = dict(report(), status="pack", ok=False, stage="idle", clips=clips)
                self.assertEqual(PARSE(prefix(last)+line(failed)), failed)
                clips[i]["failed_frame"] = -1
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(failed))
                last = "readback" if i == 0 and n < 15 else f"rgba{264+i}-{checkpoint}"
                clips = [movie(0), movie(1, "prepared", drawn=0)]
                clips[i] = movie(i, "readback", drawn=n, failure=n)
                failed.update(status="readback", stage="ok", clips=clips)
                self.assertEqual(PARSE(prefix(last)+line(failed)), failed)
                clips[i]["mismatches"] = 0
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(failed))

    @unittest.skipUnless(shutil.which("ffmpeg"), "Offline FFmpeg required")
    def test_independent_reference(self):
        tables = runpy.run_path(str(TOOL/"reference.py"))["generate"](all_frames=True)
        for i, (images, prefixes, lengths) in enumerate(tables):
            self.assertEqual(images, WIRE["RGBA_FRAME"][i])
            self.assertEqual(prefixes, WIRE["RGBA_PREFIX"][i])
            self.assertEqual(lengths, WIRE["PACKED_SIZES"][i])
            self.assertLessEqual(max(lengths), 4096)
            self.assertEqual(sum(lengths), (1548, 89420)[i])
            self.assertEqual(prefixes[-1], (0xeaec0d4d, 0xbbee3db5)[i])
        self.assertEqual(len({n for series in tables for n in series[0]}), 60)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_mac(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp)/"full", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            memory = {}
            result = WIRE["_parse_stream"](raw, host=True, memory=memory)
            self.assertTrue(result["ok"])
            self.assertEqual(list(memory), V4["STEPS"])
            self.assertEqual(sum(c["checked"] for c in result["clips"]), 55296000)
            for i, c in enumerate(result["clips"]):
                self.assertEqual((c["frames"], c["drawn"], c["packed"]), (30, 30, 30))
                self.assertEqual(c["source_crc32"], WIRE["RGBA_PREFIX"][i][-1])
                self.assertEqual(c["readback_crc32"], c["source_crc32"])
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_real_failures_between_progress_markers(self):
        # Alter only an isolated host source copy. Do not edit the two source movies.
        src = (TOOL/"TbFrame27.c").read_text()
        for old, replacement in (
            ("static uint8_t *rgba,", "static int fault, drawIndex;\nstatic uint8_t *rgba,"),
            ("alarm(8);", 'alarm(8); fault = atoi(getenv("TEST_CASE"));'),
            ("if (crc != clip->crc", "if (fault==1 && r->frames==7) crc ^= 1;\n    if (crc != clip->crc"),
            ("if (!span(index, pick, &begin, &length)", """if (fault==2 && index==1 && pick==12) --p->size;
    if (!span(index, pick, &begin, &length)"""),
            ("const struct Packed *p = &scratch;", """if (fault==3 && index==1 && pick==11) scratch.bytes[0] ^= 1;
    const struct Packed *p = &scratch;"""),
            ("draw->output = (unsigned)crc32(0, pixels, RGBA);", """if (fault==4 && drawIndex++==43) readback[1] ^= 1;
    draw->output = (unsigned)crc32(0, pixels, RGBA);"""),
        ):
            self.assertEqual(src.count(old), 1)
            src = src.replace(old, replacement)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path/"TbFrame27.c").write_text(src)
            for filename in ("TbFrameMetal27.m", "TbFrameMetal27.h", "protocol.py"):
                shutil.copyfile(TOOL/filename, path/filename)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=path):
                exe = builder(path/"faults", host=True, **OPTIONS)
            for case, stage, mark, index, failure in ((1, "crc", "frame2", 0, 7),
                                                       (2, "pack", "hevc-0", 1, 12),
                                                       (3, "unpack", "rgba265-0", 1, 11),
                                                       (4, "readback", "rgba265-0", 1, 13)):
                proc = subprocess.run([exe, "--host-test"], env=dict(ENV, TEST_CASE=str(case)),
                                      timeout=10, capture_output=True)
                self.assertEqual(proc.returncode, 1)
                result = WIRE["_parse_stream"](proc.stdout, host=True)
                self.assertFalse(result["ok"])
                self.assertEqual(json.loads(proc.stdout.splitlines()[-2])["step"], mark)
                c = result["clips"][index]
                self.assertEqual((c["stage"], c["failed_frame"]), (stage, failure))
                if case >= 3:
                    self.assertEqual(c["drawn"], failure)
                    self.assertEqual(c["mismatches"], int(case == 4))

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No device cache")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, **OPTIONS)
            symbols = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_crc32", "_crc32_combine", "_accept", "_send", "_sysctlbyname"} <= symbols)
            self.assertFalse(symbols.intersection({"_compress2", "_uncompress2", "_open", "_fopen", "_connect",
                                                   "_task_for_pid", "_recv", "_execve"}))
            self.assertFalse(any(s.startswith(("_IOSurface", "_CVPixel", "_VTDecompression")) for s in symbols))


if __name__ == "__main__":
    unittest.main()
