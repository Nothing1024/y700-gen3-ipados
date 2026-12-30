# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v8 isolates status polling using the same strictly verified 120 readbacks."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


V7 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_pair27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, PARSE, MEMORY, line = (
    V7[k] for k in "APPLE BUILD ENV LAB TOOL WIRE PARSE MEMORY line".split())
OPTIONS = dict(V7["OPTIONS"], poll=True)
PLAN = ("fixed264-0", "adaptive264-0", "adaptive264-15", "fixed264-15",
        "adaptive265-0", "fixed265-0", "fixed265-15", "adaptive265-15")
STEPS = V7["STEPS"][:-9] + list(PLAN) + ["done"]


def prefix(last="done"):
    return V7["prefix"](last, STEPS).replace(b'"v":7', b'"v":8')


def report(stop=None, offset=0):
    legacy = None if stop is None else V7["PLAN"][PLAN.index(stop)]
    result = dict(V7["report"](legacy, offset), version=8)
    for movie in result["clips"] + result["baseline"]:
        n = movie["drawn"]
        movie.update(prefetched=0, prefetch_us=0, sleep_us=n*10000, sleep_calls=n*6,
                     max_sleep_us=5500 if n else 0, sleep_over_5ms=n)
    return result


class PollProtocol(unittest.TestCase):
    def test_full_pair_and_stream_budget(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", poll=True)
        data = prefix()+line(report())
        self.assertEqual(PARSE(data), report())
        self.assertEqual(tuple(MEMORY(data)), tuple(STEPS))
        self.assertEqual(PARSE(data.rjust(4096)), report())
        with self.assertRaises(ValueError):
            PARSE(data.rjust(4097))
        self.assertEqual(PARSE(V7["prefix"]()+line(V7["report"]()))["version"], 7)
        # Even simultaneous upper digit counts, including impossible combinations,
        # leave room for the entire progress stream and terminal report.
        maximum = report()
        for m in maximum["clips"] + maximum["baseline"]:
            for key in ("crc32", "readback_crc32", "source_crc32", "sleep_calls", "sleep_over_5ms"):
                m[key] = 4294967295
            for key in ("decode_us", "draw_us", "max_draw_us", "prep_us", "submit_us", "wait_us",
                        "verify_us", "sleep_us"):
                m[key] = 37999999
            m.update(stage="readback", error=-2147483648, packed_bytes=90968, mismatches=921600,
                     failed_frame=29, slow_frames=30, max_metal_us=999999, max_sleep_us=999999,
                     slow_metal_frames=30)
        maximum.update(ok=False, status="readback", stage="framework", elapsed_us=37999999,
                       cpu_mc=150000, gpu_mc=150000)
        self.assertLessEqual(len(prefix()+line(maximum)), 4096)

    def test_missing_or_inconsistent_times(self):
        for field, value in (("sleep_us", 420001), ("sleep_us", 1), ("sleep_us", 0),
                             ("sleep_us", -1), ("sleep_calls", 0), ("sleep_calls", True),
                             ("sleep_calls", 5000000), ("sleep_calls", 31), ("sleep_over_5ms", 0),
                             ("sleep_over_5ms", 181), ("sleep_over_5ms", 100), ("sleep_over_5ms", 1.0),
                             ("max_sleep_us", 5000), ("max_sleep_us", 18001), ("max_sleep_us", None),
                             ("prefetched", 1), ("prefetch_us", 2), ("sleep_detail", "invalid")):
            for group in ("baseline", "clips"):
                bad = report()
                bad[group][0][field] = value
                with self.subTest(group=group, field=field, value=value), self.assertRaises(ValueError):
                    PARSE(prefix()+line(bad))
        obj = report()
        m = obj["baseline"][1]
        m.update(sleep_us=0, sleep_calls=0, sleep_over_5ms=0, max_sleep_us=0)
        self.assertEqual(PARSE(prefix()+line(obj)), obj)
        m.update(sleep_us=5000, sleep_calls=1, max_sleep_us=5000)
        self.assertEqual(PARSE(prefix()+line(obj)), obj)
        del m["sleep_over_5ms"]
        with self.assertRaises(ValueError):
            PARSE(prefix()+line(obj))
        for bad in (prefix()+line(V7["report"]()), V7["prefix"]()+line(report()),
                    prefix().replace(b"fixed264-0", b"adaptive264-0")+line(report()),
                    prefix()+line(report()).replace(b'"sleep_us":', b'"sleep_us":1,"sleep_us":'),
                    prefix()+line(dict(report(), elapsed_us=6000000))):
            with self.assertRaises(ValueError):
                PARSE(bad)

    def test_interruption_and_all_120_mismatch_positions(self):
        for last in STEPS:
            partial = PARSE(prefix(last))
            self.assertEqual((partial["ok"], partial["status"], partial["stage"]),
                             (False, "interrupted", last))
            self.assertNotIn("clips", partial)
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(prefix(last)+line(report()))
        for i, stop in enumerate(PLAN):
            for frame in range(15):
                obj = report(stop, frame)
                self.assertEqual(PARSE(prefix(stop)+line(obj)), obj)
                with self.assertRaises(ValueError):
                    PARSE(prefix(PLAN[(i+1) % 8])+line(obj))


def cross_v8(temp):
    d = BUILD["DECODER"]
    work = d["LAB"] / "decoder-iphoneos-neon"
    d["verify_config"](work, neon=True)
    if json.loads((work / "receipt.json").read_bytes()) != d["receipt"](work, neon=True, host=False):
        raise ValueError("Unexpected decoder cache")
    (temp / "Fixtures.h").write_text(d["header"]())
    (temp / "FrameRefs.h").write_text(BUILD["frame_references"]())
    BUILD["SHADER"](temp, "iphoneos", ENV)
    exe = temp / "arm64e"
    flags = [f"-DTB_FRAME_{name}=1" for name in ("PROGRESS", "DEFERRED", "COMPACT", "ALL", "PROFILE", "PAIR", "POLL")]
    subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", *d["target_flags"](False, True), *flags,
                    "-O2", "-Wall", "-Wextra", "-Werror", "-fno-autolink", "-fobjc-arc",
                    "-Wl,-dead_strip", "-Wl,-dead_strip_dylibs", "-Wl,-no_adhoc_codesign",
                    "-I", temp, "-I", work, "-I", work / d["RELEASE"],
                    TOOL / "TbFrame27.c", TOOL / "TbFrameMetal27.m", *(work / x for x in d["ARCHIVES"]),
                    "-lz", "-o", exe], env=ENV, check=True, timeout=45)
    d["audit_neon"](exe, False)
    return exe


class PollBuild(unittest.TestCase):
    @unittest.skipUnless(APPLE, "requires Xcode")
    def test_delays_and_strict_overrun_threshold(self):
        code = r"""
        #include "TbFrameMetal27.h"
        #include <assert.h>
        int main(void) {
            assert(tb_frame_poll_delay(true, 0) == 1000);
            assert(tb_frame_poll_delay(false, 0) == 250);
            assert(tb_frame_poll_delay(false, 7999) == 250);
            assert(tb_frame_poll_delay(false, 8000) == 1000);
            assert(tb_frame_poll_delay(true, 8000) == 1000);
            struct TbFrameSleep s = {0};
            tb_frame_note_sleep(&s, 5000);
            tb_frame_note_sleep(&s, 5001);
            tb_frame_note_sleep(&s, 250);
            assert(s.total_us == 10251 && s.calls == 3 && s.max_us == 5001 && s.over_5ms == 1);
            return 0;
        }
        """
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "boundaries"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-Wall", "-Wextra", "-Werror",
                            "-DTB_FRAME_PAIR=1", "-DTB_FRAME_POLL=1", "-I", TOOL, "-x", "c", "-", "-o", exe],
                           check=True, input=code, text=True, env=ENV)
            subprocess.run([exe], check=True, env=ENV, timeout=3)

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iPad cache")
    def test_unsigned_iphoneos_link(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = cross_v8(Path(folder))
            self.assertEqual(subprocess.check_output(["xcrun", "lipo", "-archs", binary], env=ENV).strip(), b"arm64e")
            self.assertNotIn(b"LC_CODE_SIGNATURE", subprocess.check_output(["xcrun", "otool", "-l", binary], env=ENV))
            self.assertNotIn(b"_tb_frame_prefetch", subprocess.check_output(["xcrun", "nm", binary], env=ENV))

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_real_metal(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = BUILD["build_executable"](Path(folder)/"poll", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            memory = {}
            result = WIRE["_parse_stream"](raw, host=True, memory=memory)
            self.assertEqual(list(memory), STEPS)
            self.assertTrue(result["ok"])
            self.assertEqual(result["version"], 8)
            for group in ("baseline", "clips"):
                rows = result[group]
                self.assertEqual(sum(c["checked"] for c in rows), 55296000)
                self.assertEqual([c["readback_crc32"] for c in rows], [0xeaec0d4d, 0xbbee3db5])
                for c in rows:
                    self.assertEqual((c["prefetch_us"], c["prefetched"]), (0, 0))
                    self.assertLessEqual(c["sleep_us"], c["wait_us"])
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_mac_faults_and_no_speculative_work(self):
        # Faults exist only in a transient Mac copy, never in the device source.
        source = (TOOL/"TbFrame27.c").read_text()
        for before, after in (
                ("static uint8_t *rgba,", "static int fault, decodes, starts, fixed, adaptive;\nstatic uint8_t *rgba,"),
                ("alarm(8);", 'alarm(8); fault = atoi(getenv("TEST_CASE"));'),
                ("avcodec_free_context(&ctx);", "avcodec_free_context(&ctx); ++decodes;"),
                ("if (!tb_frame_metal_start()", """if (decodes!=2 || ++starts!=1) abort();
        if (!tb_frame_metal_start()"""),
                ("const uint64_t prepared = now_us();", """const uint64_t prepared = now_us();
        if (fault==3 && index==0 && j==9) stopped="timeout";"""),
                ("bool ok = compare_pixels(draw, pass.pixels);", """
        if (pass.next || pass.attempted || pass.valid || pass.prefetch_us ||
            pass.fixed_poll!=control || pass.pixels==readback || pass.pixels==rgba) abort();
        if (control) ++fixed; else ++adaptive;
        if ((fault==1 && control && index==1 && j==19) ||
            (fault==2 && !control && index==0 && j==16)) rgba[123] ^= 1;
        bool ok = compare_pixels(draw, pass.pixels);"""),
                ('if (!stopped) tb_frame_progress("done");', """
        if (!stopped && (fixed!=60 || adaptive!=60 || starts!=1 || decodes!=2)) abort();
        if (!stopped) tb_frame_progress("done");""")):
            self.assertEqual(source.count(before), 1)
            source = source.replace(before, after)
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            (temp/"TbFrame27.c").write_text(source)
            for name in ("TbFrameMetal27.m", "TbFrameMetal27.h", "protocol.py"):
                shutil.copyfile(TOOL/name, temp/name)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=temp):
                binary = builder(temp/"injected", host=True, **OPTIONS)
            for case, group, i, frame in ((0, "baseline", 1, 30), (1, "baseline", 1, 19),
                                          (2, "clips", 0, 16), (3, "baseline", 0, 9)):
                p = subprocess.run([binary, "--host-test"], env=dict(ENV, TEST_CASE=str(case)),
                                   timeout=10, capture_output=True)
                self.assertEqual(p.returncode, int(bool(case)), p.stderr)
                result = WIRE["_parse_stream"](p.stdout, host=True)
                c = result[group][i]
                self.assertEqual(result["status"], ("ok", "readback", "readback", "timeout")[case])
                self.assertEqual((c["drawn"], c["failed_frame"], c["mismatches"]),
                                 (frame, frame if case else -1, int(case in (1, 2))))
                if case == 3:
                    self.assertEqual(result["stage"], "gate")


if __name__ == "__main__":
    unittest.main()
