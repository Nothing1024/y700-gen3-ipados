# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v20 one-shot clock and paired controls. No device operations."""
from pathlib import Path
import json
import runpy
import subprocess
import tempfile
import unittest

base = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_paced26.py")))
wire, build, line, local = (base[k] for k in ("wire", "build", "line", "local"))
parse = wire["parse_frame_stream"]
flags = dict(base["flags"], deadlines=True)


def report():
    q = dict(base["report"](), version=20, elapsed_us=2370000,
             timer_us=[30, 300000, 301500, 302100, 10070, 50, 20, 0],
             pairs_us=[[12000, 10050, 10100] for _ in range(4)])
    # Keep a 185 ms cold first image. Only the next 59 use the ready clock.
    q["clips"][0]["slots"][0][1] = 185000
    for i in range(1, 60):
        start = 185000 + (i-1)*1000000//30
        q["clips"][i//30]["slots"][i%30] = [start, start+10000]
    return q


def progress(last="done"):
    records = [json.loads(s) for s in base["prefix"]().splitlines()]
    for row in records:
        row["v"] = 20
        if row["step"] == "hevc":
            row["us"] += 150000
        if row["step"].startswith("pace") and row["step"] != "pace264-0":
            codec, frame = map(int, row["step"][4:].split("-"))
            i = (codec - 264)*30 + frame
            row["us"] = 1500 + 30000 + 185000 + (i-1)*1000000//30
    records[-1]["us"] = 2310000
    records.insert(-1, dict(v=20, step="timers", us=2200000, kb=5400))
    return records[:wire["STEPS_V20"].index(last)+1]


def data(r, records=None):
    return b"".join(map(line, progress() if records is None else records)) + line(r)


class Deadlines(unittest.TestCase):
    def test_complete_prefix_and_cold_time(self):
        q = report()
        self.assertEqual(parse(data(q)), q)
        self.assertEqual(len(wire["parse_frame_memory"](data(q))), 28)
        for n in wire["STEPS_V20"]:
            raw = b"".join(map(line, progress(n)))
            self.assertEqual(parse(raw)["stage"], n)
            self.assertFalse(parse(raw)["ok"])
            if n != "done":
                with self.assertRaises(ValueError):
                    parse(raw+line(q))
        self.assertLess(len(data(q)), 4096)
        for k in (1, 2, 29, 30, 59):
            q = report()
            q["clips"][k//30]["slots"][k%30][0] -= 1
            with self.assertRaises(ValueError):
                parse(data(q))

    def test_counter_types_and_bounds(self):
        for i in range(8):
            for n in (False, -1, 1 << 32, None):
                q = report()
                q["timer_us"][i] = n
                with self.assertRaises(ValueError):
                    parse(data(q))
        for i, n in enumerate((29, 300001, 302101, 301499, 10069, 49, 19, 31)):
            q = report()
            q["timer_us"][i] = n
            with self.assertRaises(ValueError):
                parse(data(q))
        for n in ([], [0]*7, [0]*9, [50, 1000, 1200, 1250, 25, 100, 1, 0]):
            with self.assertRaises(ValueError):
                parse(data(dict(report(), timer_us=n)))

    def test_comparison_is_after_work(self):
        for n in range(4):
            q = report()
            q["pairs_us"] = q["pairs_us"][:n]
            with self.assertRaises(ValueError):
                parse(data(q))
            for cause in ("clock", "thermal", "timeout", "snapshot"):
                fail = dict(q, status=cause, ok=False)
                self.assertEqual(parse(data(fail, progress("timers"))), fail)
                with self.assertRaises(ValueError):
                    parse(data(fail))
        for row in ([0, 10000, 10000], [10000, 12000, 11000], [10000, True, 2],
                    [10000, 1], [900000, 800000, 800001]):
            q = report()
            q["pairs_us"][-1] = row
            with self.assertRaises(ValueError):
                parse(data(q))
        for at in (2070000, 2290000):
            steps = progress()
            steps[-2]["us"] = at
            with self.assertRaises(ValueError):
                parse(data(report(), steps))

    def test_real_stop_before_timer_controls(self):
        stop = dict(report(), status="thermal", ok=False, pairs_us=[])
        self.assertEqual(parse(data(stop, progress("pace265-29"))), stop)
        stop["pairs_us"].append([12000, 10050, 10100])
        with self.assertRaises(ValueError):
            parse(data(stop, progress("pace265-29")))

    def test_options_require_paced(self):
        for bad in (1, None, "yes"):
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {"deadlines": bad}))
        for key in flags.keys() - {"deadlines"}:
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {key: False}))

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-macosx-neon/receipt.json").exists(),
                         "Requires local Apple tools and verified NEON libraries")
    def test_all_frames_and_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            exe = build["build_executable"](d/"host", host=True, **flags)
            for name, raw in build["fixtures"]().items():
                (d/name).write_bytes(raw)
            raw = subprocess.run([exe, "--host-test"], env=local["BASE"]["ENV"],
                                 check=True, capture_output=True, timeout=12).stdout
            q = wire["_parse_stream"](raw, host=True)
            self.assertEqual((q["version"], q["ok"], len(q["pairs_us"])), (20, True, 4))
            self.assertEqual(sum(c["checked"] for c in q["clips"]), 221184000)
            slots = [t for c in q["clips"] for t in c["slots"]]
            self.assertEqual(len(slots), 60)
            for i, (a, b) in enumerate(slots[1:]):
                self.assertGreaterEqual(a, slots[0][1] + i*1000000//30)
                self.assertGreaterEqual(a, slots[i][1])
                self.assertGreater(b, a)

    @unittest.skipUnless(local["BASE"]["APPLE"], "Requires Apple dispatch and clang")
    def test_late_handler_cannot_release_the_next_wait(self):
        include = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
        src = (include / "TbFrameTimer27.m").read_text()
        entry = "        dispatch_source_set_event_handler(timer, ^{"
        self.assertEqual(src.count(entry), 1)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"late"
            code = src.replace(entry, """
        const bool stall = hold;
        dispatch_source_set_event_handler(timer, ^{
            if (stall) {
                dispatch_semaphore_signal(entered);
                dispatch_semaphore_wait(unblock, dispatch_time(DISPATCH_TIME_NOW, 300000000));
            }
""").replace("static uint64_t timer_us(void)", """
static bool hold;
static dispatch_semaphore_t entered, unblock;
static uint64_t timer_us(void)""") + r"""
#include <assert.h>
int main(void) {
    @autoreleasepool {
        entered = dispatch_semaphore_create(0);
        unblock = dispatch_semaphore_create(0);
        struct TbFrameWake w;
        for (unsigned i = 0; i < 6; ++i) {
            uint64_t now = timer_us();
            assert(!tb_frame_wait_until(now+1000, now, &w));
            assert(!w.requested && !w.fired && !w.resumed);
            assert(tb_frame_wait_until(now, now+1000000, &w) && !w.requested);
            hold = true;
            assert(!tb_frame_wait_until(0, timer_us()+1000000, &w));
            assert(!w.requested && !w.fired && !w.resumed);
            assert(!dispatch_semaphore_wait(entered, dispatch_time(DISPATCH_TIME_NOW, 1000000000)));
            hold = false;
            dispatch_semaphore_signal(unblock);
            assert(tb_frame_wait_until(0, timer_us()+1000000, &w));
            assert(w.requested == 10000 && w.fired > 0 && w.resumed >= w.fired);
        }
        return 0;
    }
}
"""
            env = local["BASE"]["ENV"]
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "objective-c", "-",
                            "-fblocks", "-fobjc-arc", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", include, "-lobjc", "-o", exe], input=code.encode(),
                           env=env, check=True, timeout=30)
            subprocess.run([exe], check=True, env=env, timeout=12)

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-iphoneos-neon/receipt.json").exists(),
                         "Requires Apple SDK and verified libraries")
    def test_device_link_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = build["build_executable"](Path(tmp)/"device", **flags)
            self.assertIn(b'"timer_us":', exe.read_bytes())


if __name__ == "__main__":
    unittest.main()

