# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v19 single-frame schedule. All inputs are synthetic or bundled silent MP4s."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

local = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_local26.py")))
wire, build, line = (local[k] for k in ("wire", "build", "line"))
parse, memory = wire["parse_frame_stream"], wire["parse_frame_memory"]
flags = dict(local["flags"], paced=True)


def clip(i, count=30, *, stage="ok", decoded=None):
    raw = count if decoded is None else decoded
    times = []
    for j in range(count):
        start = (30*i+j)*1000000//30
        times.append([start, start+10000])
    return dict(codec=264+i, stage=stage, error=0, frames=raw, crc32=wire["PREFIX"][i][raw],
                drawn=count, source_crc32=wire["FULL_RGBA_PREFIX"][i][count],
                output_crc32=wire["FULL_RGBA_PREFIX"][i][count], checked=count*3686400,
                commands=count*8, phase_us=[count*n for n in (900, 500, 1200, 3800, 1100)], slots=times)


def report():
    return dict(platform="ipados", version=19, ok=True, t=45, cpu_mc=62000, gpu_mc=47000,
                status="ok", stage="ok", elapsed_us=2100000, clips=[clip(0), clip(1)],
                stripes=8, base_us=30000, local=[local["local"](i) for i in range(2)])


def prefix(last="done", **replace):
    steps = wire["STEPS_V19"]
    times = dict(zip(steps[:9], (0, 100, 1000, 2000, 4000, 6000, 8000, 12000, 14000), strict=True))
    times.update(hevc=1014000, done=2040000)
    for i in range(2):
        for j in wire["PACE_PICKS"]:
            times[f"pace{264+i}-{j}"] = 20000+(30*i+j)*1000000//30
    rows = []
    for name in steps:
        row = dict(v=19, step=name, us=replace.get(name, times[name]), kb=8100)
        if name == "main":
            row["p"] = "ipados"
        if name == "sample":
            row.update(t=45, cpu_mc=62000, gpu_mc=47000)
        rows.append(line(row))
        if name == last:
            return b"".join(rows)
    raise ValueError(last)


class PacedStream(unittest.TestCase):
    def test_verified_and_interrupted(self):
        q = report()
        data = prefix() + line(q)
        self.assertEqual(parse(data), q)
        self.assertEqual(tuple(memory(data)), wire["STEPS_V19"])
        for name in wire["STEPS_V19"]:
            partial = prefix(name)
            r = parse(partial)
            self.assertEqual((r["ok"], r["status"], r["stage"]), (False, "interrupted", name))
            if name != "done":
                with self.assertRaises(ValueError):
                    parse(partial + line(q))
        # A late final frame is a verified image and a missed slot.
        q["clips"][1]["slots"][-1][1] = 2000001
        self.assertTrue(parse(prefix()+line(q))["ok"])
        self.assertLess(len(data), 4096)

    def test_time_order_and_work_clock(self):
        for name, at in (("done", 3000000), ("done", 1990000),
                         ("pace264-1", 20000), ("pace265-0", 1040000),
                         ("mp265", 2700), ("allocate", 4500)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse(prefix(**{name: at}) + line(report()))
        for key, value in (("base_us", 0), ("base_us", 1000), ("base_us", 70000),
                           ("stripes", 4), ("elapsed_us", 2000000), ("version", 18)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(prefix()+line(dict(report(), **{key: value})))
        for i in range(2):
            for j in range(30):
                for field in (0, 1):
                    q = report()
                    slot = q["clips"][i]["slots"][j]
                    slot[field] = slot[0] - 1
                    with self.assertRaises(ValueError):
                        parse(prefix()+line(q))
        # Do not reset the schedule on the codec boundary.
        q = report()
        q["clips"][1]["slots"] = q["clips"][0]["slots"]
        with self.assertRaises(ValueError):
            parse(prefix()+line(q))

    def test_no_partial_commit_or_unverified_source(self):
        for i in range(2):
            for key in ("commands", "checked", "drawn", "frames", "source_crc32", "output_crc32", "crc32"):
                for value in (True, 0, -1, None):
                    q = report()
                    q["clips"][i][key] = value
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        parse(prefix()+line(q))
            for n in range(30):
                q = report()
                q["local"][i] = local["local"](i, n)
                with self.assertRaises(ValueError):
                    parse(prefix()+line(q))
            for arr in ([1]*4, [1]*6, [False]*5, [0]*5, [60001]*5):
                q = report()
                q["clips"][i]["phase_us"] = arr
                with self.assertRaises(ValueError):
                    parse(prefix()+line(q))

    def test_failure_after_one_packet(self):
        for i in range(2):
            for status in ("timeout", "snapshot", "thermal", "convert", "readback", "metal"):
                q = dict(report(), ok=False, status=status)
                if status == "metal":
                    q["stage"] = "driver"
                if not i:
                    q["clips"][1] = clip(1, 0, stage="skipped")
                q["clips"][i] = clip(i, 1, stage=status, decoded=2)
                marker = f"pace{264+i}-1"
                self.assertEqual(parse(prefix(marker)+line(q)), q)
                with self.assertRaises(ValueError):
                    parse(prefix(f"pace{264+i}-5")+line(q))
                with self.assertRaises(ValueError):
                    parse(prefix(f"pace{264+i}-0")+line(q))


class PacedBuild(unittest.TestCase):
    def test_paced_dependencies(self):
        for value in (1, "yes", None):
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {"paced": value}))
        for k in flags.keys() - {"paced"}:
            with self.subTest(key=k), self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {k: False}))
        for k in ("nv12_prefetch", "neon_pair", "row_pair", "color_pair", "yuv_gpu"):
            with self.subTest(key=k), self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {k: True}))

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-iphoneos-neon/receipt.json").exists(),
                         "Requires Apple SDK and verified offline libraries")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = build["build_executable"](Path(tmp) / "device", **flags)
            self.assertIn(b'"base_us":', path.read_bytes())

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-macosx-neon/receipt.json").exists(),
                         "Requires Apple SDK and verified offline libraries")
    def test_real_slots_and_fail_closed_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = build["build_executable"](folder / "host", host=True, **flags)

            def run(rc):
                proc = subprocess.run([path, "--host-test"], env=local["BASE"]["ENV"],
                                      capture_output=True, timeout=12)
                self.assertEqual(proc.returncode, rc, (proc.stderr, proc.stdout[-280:]))
                return wire["_parse_stream"](proc.stdout, host=True)

            for i, (name, data) in enumerate(sorted(build["fixtures"]().items())):
                for mutation in (None, data[:-1] + bytes([data[-1] ^ 1])):
                    if mutation is not None:
                        (folder/name).write_bytes(mutation)
                    bad = run(1)
                    self.assertEqual(bad["clips"][i]["stage"], "demux")
                    self.assertEqual([c["frames"] for c in bad["clips"]], [0, 0])
                    self.assertEqual(bad["base_us"], 0)
                (folder/name).write_bytes(data)
            r = run(0)
            self.assertEqual((r["version"], r["ok"]), (19, True))
            self.assertEqual(sum(c["commands"] for c in r["clips"]), 480)
            self.assertEqual(sum(c["checked"] for c in r["clips"]), 221184000)
            slots = [times for row in r["clips"] for times in row["slots"]]
            self.assertEqual(len(slots), 60)
            for i, (start, end) in enumerate(slots):
                self.assertGreaterEqual(start, i*1000000//30)
                self.assertGreater(end, start)
                if i:
                    self.assertGreaterEqual(start, slots[i-1][1])


if __name__ == "__main__":
    unittest.main()
