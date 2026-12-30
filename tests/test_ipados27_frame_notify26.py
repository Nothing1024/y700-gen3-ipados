# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v9 completion notifications. Fault injection is confined to a disposable Mac build."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


V8 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_wait26.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, PARSE, MEMORY, line = (
    V8[k] for k in "APPLE BUILD ENV LAB TOOL WIRE PARSE MEMORY line".split())
OPTIONS = dict(V8["OPTIONS"], notify=True)
PLAN = ("adaptive264-0", "notify264-0", "notify264-15", "adaptive264-15",
        "notify265-0", "adaptive265-0", "adaptive265-15", "notify265-15")
STEPS = V8["STEPS"][:-9] + list(PLAN) + ["done"]


def prefix(last="done"):
    return V8["V7"]["prefix"](last, STEPS).replace(b'"v":7', b'"v":9')


def report(stop=None, offset=0):
    old = None if stop is None else V8["PLAN"][PLAN.index(stop)]
    result = dict(V8["report"](old, offset), version=9)
    for c in result["clips"]:
        for key in WIRE["SLEEP_FIELDS"]:
            del c[key]
        n = c["drawn"]
        c.update(notify_us=n*10000, notify_calls=n, max_notify_us=10000 if n else 0,
                 notify_timeouts=0, notify_immediate=0, notify_fallback=0)
    return result


class NotifyProtocol(unittest.TestCase):
    def test_pair_and_interruptions(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", notify=True)
        self.assertEqual(PARSE(V8["prefix"]()+line(V8["report"]()))["version"], 8)
        data = prefix()+line(report())
        self.assertEqual(PARSE(data), report())
        self.assertEqual(list(MEMORY(data)), STEPS)
        self.assertEqual(PARSE(data.rjust(4096)), report())
        with self.assertRaises(ValueError):
            PARSE(data.rjust(4097))
        for last in STEPS:
            interrupted = PARSE(prefix(last))
            self.assertEqual((interrupted["ok"], interrupted["stage"]), (False, last))
        for i, step in enumerate(PLAN):
            for j in range(15):
                obj = report(step, j)
                self.assertEqual(PARSE(prefix(step)+line(obj)), obj)
                with self.assertRaises(ValueError):
                    PARSE(prefix(PLAN[(i+1) % 8])+line(obj))
        first = report(PLAN[0])
        first.update(ok=False, status="metal", stage="pipeline")
        first["baseline"][0].update(stage="prepared", checked=0, failed_frame=-1,
                                    mismatches=0, draw_us=0)
        self.assertEqual(PARSE(prefix("metal")+line(first)), first)
        first["clips"][0]["notify_calls"] = 1
        with self.assertRaises(ValueError):
            PARSE(prefix("metal")+line(first))

    def test_full_stream_upper_bound(self):
        upper = report()
        for m in upper["clips"]+upper["baseline"]:
            for key in ("crc32", "source_crc32", "readback_crc32", "sleep_calls", "sleep_over_5ms",
                        "notify_calls", "notify_timeouts"):
                if key in m:
                    m[key] = 4294967295
            for key in ("decode_us", "draw_us", "max_draw_us", "prep_us", "submit_us", "wait_us",
                        "verify_us", "sleep_us", "notify_us"):
                if key in m:
                    m[key] = 37999999
            if "notify_us" in m:
                m.update(max_notify_us=999999, notify_immediate=30, notify_fallback=30)
            else:
                m["max_sleep_us"] = 999999
            m.update(stage="readback", error=-2147483648, packed_bytes=90968, mismatches=921600,
                     failed_frame=29, slow_frames=30, max_metal_us=999999, slow_metal_frames=30)
        upper.update(ok=False, status="readback", stage="framework", elapsed_us=37999999,
                     cpu_mc=150000, gpu_mc=150000)
        self.assertLessEqual(len(prefix()+line(upper)), 4096)

    def test_wait_counters(self):
        for fields in (dict(notify_immediate=30, notify_us=0, max_notify_us=0, notify_calls=0),
                       dict(notify_timeouts=30, notify_fallback=30),
                       dict(notify_calls=32, notify_timeouts=1, notify_fallback=1),
                       dict(notify_us=0, max_notify_us=0)):
            obj = report()
            obj["clips"][0].update(fields)
            self.assertEqual(PARSE(prefix()+line(obj)), obj)
        for fields in (dict(notify_calls=29), dict(notify_timeouts=1), dict(notify_timeouts=-1),
                       dict(notify_timeouts=31, notify_fallback=30), dict(notify_immediate=30),
                       dict(notify_us=420001), dict(notify_us=9000), dict(notify_calls=1921),
                       dict(max_notify_us=18001), dict(max_notify_us=9999), dict(notify_fallback=1),
                       dict(notify_fallback=True), dict(prefetched=1), dict(notify_calls=None),
                       dict(prefetch_us=1), dict(sleep_us=0), dict(notify_immediate=1.0)):
            obj = report()
            obj["clips"][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                PARSE(prefix()+line(obj))
        for group in ("clips", "baseline"):
            obj = report()
            del obj[group][1]["notify_us" if group == "clips" else "sleep_us"]
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(obj))
        for bad in (prefix()+line(V8["report"]()), V8["prefix"]()+line(report()),
                    prefix().replace(b"adaptive264-0", b"notify264-0")+line(report()),
                    prefix()+line(report()).replace(b'"notify_us":', b'"notify_us":1,"notify_us":'),
                    prefix()+line(dict(report(), elapsed_us=6000000))):
            with self.assertRaises(ValueError):
                PARSE(bad)


def cross_v9(temp):
    d = BUILD["DECODER"]
    work = d["LAB"] / "decoder-iphoneos-neon"
    d["verify_config"](work, neon=True)
    if json.loads((work / "receipt.json").read_bytes()) != d["receipt"](work, neon=True, host=False):
        raise ValueError("Unexpected decoder cache")
    (temp / "Fixtures.h").write_text(d["header"]())
    (temp / "FrameRefs.h").write_text(BUILD["frame_references"]())
    BUILD["SHADER"](temp, "iphoneos", ENV)
    exe = temp / "arm64e"
    flags = [f"-DTB_FRAME_{name}=1" for name in ("PROGRESS", "DEFERRED", "COMPACT", "ALL", "PROFILE", "PAIR", "POLL", "NOTIFY")]
    subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", *d["target_flags"](False, True), *flags,
                    "-O2", "-Wall", "-Wextra", "-Werror", "-fno-autolink", "-fobjc-arc",
                    "-Wl,-dead_strip", "-Wl,-dead_strip_dylibs", "-Wl,-no_adhoc_codesign",
                    "-I", temp, "-I", work, "-I", work / d["RELEASE"],
                    TOOL / "TbFrame27.c", TOOL / "TbFrameMetal27.m", *(work / x for x in d["ARCHIVES"]),
                    "-lz", "-o", exe], env=ENV, check=True, timeout=45)
    d["audit_neon"](exe, False)
    return exe


def instrument(folder):
    cpu = (TOOL/"TbFrame27.c").read_text()
    gpu = (TOOL/"TbFrameMetal27.m").read_text()
    for before, after in (
            ("static uint8_t *rgba,", """int fault, cancel;
extern void verify_late_callback(void);
static uint8_t *rgba,"""),
            ("alarm(8);", 'alarm(8); fault = atoi(getenv("TEST_CASE"));'),
            ("if (stopped) return false;", 'if (cancel) stopped="timeout";\n    if (stopped) return false;'),
            ("tb_frame_metal_stop();", "tb_frame_metal_stop(); verify_late_callback();"),
            ("bool ok = compare_pixels(draw, pass.pixels);", """
        if (pass.pixels==readback || pass.pixels==rgba || pass.next || pass.attempted ||
            pass.prefetch_us || pass.fixed_poll || pass.use_notify==control ||
            (control && pass.notice.calls) || (!control && pass.sleep.calls)) abort();
        if (fault==8 && !control && j==16 && index==0) rgba[17] ^= 1;
        bool ok = compare_pixels(draw, pass.pixels);""")):
        if cpu.count(before) != 1:
            raise AssertionError(before)
        cpu = cpu.replace(before, after)

    # The held block is the original body. Invoke after command/queue teardown
    # and prove that only its own semaphore was retained, then released.
    prelude = r'''
extern int fault, cancel;
static MTLCommandBufferHandler held;
static __weak dispatch_semaphore_t retained;
static unsigned registrations;
void verify_late_callback(void) {
    if (fault==6 && registrations) abort();
    if (fault==4 && registrations!=1) abort();
    if (fault==1 || fault==2 || fault==3 || fault==7) {
        @autoreleasepool {
            if (!held || !retained) abort();
            id<MTLCommandBuffer> finished = nil;
            held(finished);
            held = nil;
        }
        if (retained) abort();
    }
}
'''
    for before, after in (
            ("static const char *stage", prelude+"\nstatic const char *stage"),
            ("[blit endEncoding];", """[blit endEncoding];
    if (fault==6 && info->use_notify) cancel=1;"""),
            ("[cb addCompletedHandler:^(id<MTLCommandBuffer> completed) {",
             """++registrations;
        MTLCommandBufferHandler handler = ^(id<MTLCommandBuffer> completed) {"""),
            ("dispatch_semaphore_signal(wake);\n        }];", """dispatch_semaphore_signal(wake);
        };
        if (registrations==1 && (fault==1 || fault==2 || fault==3 || fault==7)) {
            held = handler;
            retained = wake;
        } else [cb addCompletedHandler:handler];
        if (fault==4) cancel=1;"""),
            ("[cb commit];", """if (cancel) abort();
    [cb commit];
    if (wake && registrations==1 && fault==3) held(cb);
    if (wake && registrations==1 && fault==7) {
        for (unsigned j=0; j<100 && cb.status!=MTLCommandBufferStatusCompleted; ++j) usleep(1000);
    }"""),
            ("MTLCommandBufferStatus status = cb.status;", """MTLCommandBufferStatus status = cb.status;
        if (wake && registrations==1) {
            if (fault==5) status=MTLCommandBufferStatusError;
            // Never fabricate Completed. Delay visibility of the first real completion.
            if (status==MTLCommandBufferStatusCompleted && (fault==2 ||
                (fault==1 && info->notice.calls<1) || (fault==3 && info->notice.calls<2)))
                status = MTLCommandBufferStatusScheduled;
        }"""),
            ("const void *pixels = result.contents;", """if (wake && (fault==2 || fault==4 || fault==5 || fault==6)) abort();
    const void *pixels = result.contents;""")):
        if gpu.count(before) != 1:
            raise AssertionError(before)
        gpu = gpu.replace(before, after)
    (folder/"TbFrame27.c").write_text(cpu)
    (folder/"TbFrameMetal27.m").write_text(gpu)
    for name in ("TbFrameMetal27.h", "protocol.py"):
        shutil.copyfile(TOOL/name, folder/name)


class NotifyBuild(unittest.TestCase):
    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iPad cache")
    def test_arm64e_unsigned(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = cross_v9(Path(folder))
            self.assertEqual(subprocess.check_output(["xcrun", "lipo", "-archs", binary], env=ENV).strip(), b"arm64e")
            self.assertNotIn(b"LC_CODE_SIGNATURE", subprocess.check_output(["xcrun", "otool", "-l", binary], env=ENV))
            imports = subprocess.check_output(["xcrun", "nm", "-u", binary], env=ENV)
            for name in (b"create", b"wait", b"signal"):
                self.assertIn(b"_dispatch_semaphore_"+name, imports)
            self.assertNotIn(b"TEST_CASE", binary.read_bytes())

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_real_metal(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = BUILD["build_executable"](Path(folder)/"notify", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            memory = {}
            result = WIRE["_parse_stream"](raw, host=True, memory=memory)
            self.assertTrue(result["ok"])
            self.assertEqual(result["version"], 9)
            self.assertEqual(tuple(memory), tuple(STEPS))
            self.assertTrue(all(0 <= k < 2**32 for k in memory.values()))
            for group in ("baseline", "clips"):
                rows = result[group]
                self.assertEqual(sum(c["checked"] for c in rows), 55296000)
                self.assertEqual([c["readback_crc32"] for c in rows], [0xeaec0d4d, 0xbbee3db5])
                self.assertTrue(all(not c["prefetched"] and not c["prefetch_us"] for c in rows))
            with self.assertRaises(ValueError):
                PARSE(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_late_signal_retention_faults_and_real_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            instrument(temp)
            builder = BUILD["build_executable"]
            with patch.dict(builder.__globals__, HERE=temp):
                exe = builder(temp/"fault", host=True, **OPTIONS)
            for case, status, stage in ((0, "ok", "ok"), (1, "ok", "ok"), (2, "metal", "timeout"),
                                        (3, "ok", "ok"), (4, "timeout", "gate"), (5, "metal", "driver"),
                                        (6, "timeout", "gate"), (7, "ok", "ok"), (8, "readback", "ok")):
                with self.subTest(case=case):
                    p = subprocess.run([exe, "--host-test"], env=dict(ENV, TEST_CASE=str(case)),
                                       timeout=9, capture_output=True)
                    self.assertEqual(p.returncode, int(status!="ok"), p.stderr)
                    r = WIRE["_parse_stream"](p.stdout, host=True)
                    self.assertEqual((r["status"], r["stage"]), (status, stage))
                    c = r["clips"][0]
                    if case in (1, 3):
                        self.assertGreaterEqual(c["notify_fallback"], 1)
                        self.assertGreaterEqual(c["notify_timeouts"], 1)
                        self.assertGreaterEqual(c["notify_us"], 19000)
                        if case == 3:
                            self.assertGreater(c["notify_calls"], c["drawn"] - c["notify_immediate"])
                    if case in (2, 4, 5, 6):
                        self.assertEqual((c["drawn"], c["checked"], c["failed_frame"]), (0, 0, 0))
                        self.assertEqual(r["baseline"][0]["drawn"], 15)
                        self.assertEqual(json.loads(p.stdout.splitlines()[-2])["step"], "notify264-0")
                    if case == 2:
                        self.assertGreaterEqual(c["draw_us"], 1000000)
                        self.assertLess(c["draw_us"], 1500000)
                    if case == 7:
                        self.assertGreaterEqual(c["notify_immediate"], 1)
                    if case == 8:
                        self.assertEqual((c["failed_frame"], c["mismatches"]), (16, 1))


if __name__ == "__main__":
    unittest.main()
