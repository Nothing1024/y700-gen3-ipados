# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v4 software cost reports. Uses no media, host builds or devices."""
import json
from pathlib import Path
import runpy
import unittest


WIRE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27/protocol.py"))
parse = WIRE["parse_swdecode_stream"]


def raw(rows):
    return b"".join((json.dumps(r, separators=(",", ":")) + "\n").encode("ascii") for r in rows)


def sample(*, status="ok", frames=16):
    """Normal end, preflight stop, or timeout/count failure in the second clip."""
    rows, clips = [], []
    gate = 1000000
    prep = None if status == "library" else 200000
    if status == "timeout":
        prep = 1500000 - 314500 - frames * 10000

    def emit(step, us, codec=0, n=0):
        mark = dict(p="ipados", step=step, t=45 if rows else 0, cpu_mc=65000 if rows else 0,
                    codec=codec, n=n, crc32=WIRE["HD_PREFIX"][codec-264][n] if codec else 0, us=us)
        if step == "done" or codec == 264 and step not in ("open", "receive", "frame"):
            mark.update(kib=[5500, -1], retry=0)
        rows.append(mark)

    def cost(n):
        return [700 + (n-1)*5000, 100*n, 700*n, 7000*n + 100] if n else [0, 0, 0, None]

    emit("cost", 100)
    emit("gate", gate)
    start = gate + (prep or 0) + 10000
    for codec in (264, 265):
        c = dict(codec=codec, stage="skipped", error=0, frames=0, checked=0, crc32=0, elapsed_us=0,
                 frame_end_us=[], cost_us=None, prefix16_us=None)
        clips.append(c)
        if status not in ("ok", "timeout", "decode"):
            continue
        stage = "ok" if codec == 264 or status == "ok" else "count" if status == "decode" else "timeout"
        n = 30 if stage == "ok" else frames
        emit("open", start+500, codec)
        if n or status == "decode":
            emit("send", start+900, codec)
            if codec == 264:
                for step, offset in zip(("buffer", "ready", "slice", "mark", "sent"),
                                        (1000, 1100, 1400, 1600, 1800)):
                    emit(step, start+offset, codec)
            emit("receive", start+2000, codec)
        for j in (1, 10, 20, 30):
            if j <= n:
                emit("frame", start+j*10000+200, codec, j)
        elapsed = n*10000 + 2000
        emit("done", start+elapsed+500, codec, n)
        c.update(stage=stage, frames=n, checked=3110400*n, crc32=rows[-1]["crc32"],
                 elapsed_us=elapsed, frame_end_us=[j*10000 for j in range(1, n+1)],
                 cost_us=cost(n), prefix16_us=cost(16) if n >= 16 else None)
        start = rows[-1]["us"] + 500
    return rows + [dict(platform="ipados", version=4, engine=WIRE["ENGINES"][3], t=45,
                        cpu_mc=65000, status=status, ok=status == "ok", prep_us=prep, clips=clips)]


class Cost(unittest.TestCase):
    def accept(self, rows):
        self.assertEqual(parse(raw(rows)), dict(rows[-1], progress=rows[:-1]))

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_cost_requires_progress_and_terminal_version(self):
        rows = sample()
        self.accept(rows)
        for n in range(1, len(rows)):
            r = parse(raw(rows[:n]))
            self.assertEqual((r["status"], r["ok"], r["version"], r["progress"], r["clips"]),
                             ("interrupted", False, 4, rows[:n], []))
            self.assertNotIn("prep_us", r)
        self.reject(rows[-1:])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        for step in ("asset", "url", "parts", "memory", "hevc1", "init", "start"):
            self.reject([dict(rows[0], step=step), *rows[1:]])
        for changes in (dict(version=3), dict(status="url_error", ok=False),
                        dict(engine=WIRE["ENGINES"][1]), dict(cpu_mc=80000)):
            self.reject([*rows[:-1], dict(rows[-1], **changes)])
        for mark in rows[:-1]:
            mark.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0)
        self.reject(rows)
        self.assertTrue(WIRE["_validate_progress"](raw(rows), host=True)["ok"])

    def test_initial_gate_and_preparation(self):
        for status, t, cpu in (("thermal", 55, 82000), ("snapshot", 0, 0)):
            first, _, final = sample(status=status)
            final.update(t=t, cpu_mc=cpu, prep_us=None)
            self.accept([first, final])
            self.reject([first, dict(final, prep_us=0)])
        for status in ("library", "asset_error", "snapshot", "thermal", "timeout"):
            rows = sample(status=status)
            rows = rows[:2] + [dict(rows[-1], clips=sample(status="library")[-1]["clips"])]
            self.accept(rows)
            self.reject([*rows[:-1], dict(rows[-1], prep_us=0 if status == "library" else None)])
            for field in ("cost_us", "prefix16_us"):
                rows[-1]["clips"][0][field] = [0, 0, 0, None]
                self.reject(rows)
                rows[-1]["clips"][0][field] = None
        rows = sample(status="asset_error")
        self.accept([*rows[:-1], dict(rows[-1], prep_us=0)])
        self.reject([*rows[:-1], dict(rows[-1], status="url_error")])
        self.reject([*rows[:-1], dict(rows[-1], prep_us=40000000)])

    def test_timeout_prefixes_and_independent_cpu_clocks(self):
        for n in range(31):
            rows = sample(status="timeout", frames=n)
            c = rows[-1]["clips"][1]
            self.accept(rows)
            self.assertEqual(c["prefix16_us"] is None, n < 16)
            c["prefix16_us"] = [0, 0, 0, None] if n < 16 else None
            self.reject(rows)
        rows = sample()
        c = rows[-1]["clips"][1]
        for prefix, total in ((None, None), (0, None), (None, 0), (160000, 302000), (0, 0)):
            c["prefix16_us"][3], c["cost_us"][3] = prefix, total
            self.accept(rows)
        for prefix, total in ((1, 0), (160001, None), (None, 302001), (False, 0), (None, -1)):
            c["prefix16_us"][3], c["cost_us"][3] = prefix, total
            self.reject(rows)

    def test_exact_fields_vectors_and_suffix_rounding(self):
        for key in ("prep_us", "cost_us", "prefix16_us"):
            rows = sample()
            del (rows[-1] if key == "prep_us" else rows[-1]["clips"][0])[key]
            self.reject(rows)
        for field in ("cost_us", "prefix16_us"):
            for v in (None, [], [1] * 3, [1] * 5, [0, None, 0, None], [1, 2.0, 3, None],
                      [-1, 0, 0, None], [True, 0, 0, 0], [1, 2, 3, False],
                      [1, 2, 3, 1.5], [150000, 100000, 60000, None]):
                rows = sample()
                rows[-1]["clips"][1][field] = v
                self.reject(rows)
        rows = sample(status="timeout", frames=16)
        c = rows[-1]["clips"][1]
        for i in range(3):
            c["cost_us"][i] -= 1
            self.reject(rows)
            c["cost_us"][i] += 1
        for i, inc in enumerate((2001, 1, 1)):
            c["cost_us"][i] += inc
        self.accept(rows)
        c["cost_us"][2] += 1
        self.reject(rows)

    def test_milestone_clock_intersection_and_budget(self):
        rows = sample()
        for prep in (None, True, -1, 1.0, 210501, 40000000):
            self.reject([*rows[:-1], dict(rows[-1], prep_us=prep)])
        # A frame end is relative to clip start. Even with the 1 us carry,
        # it cannot precede the first receive marker.
        rows[-1]["clips"][1]["frame_end_us"][0] = 1
        self.reject(rows)
        rows = sample()
        for j in (9, 10):
            rows[j]["us"] = rows[11]["us"] - 90000 + 1
        self.accept(rows)
        for j in (9, 10):
            rows[j]["us"] += 1
        self.reject(rows)
        rows = sample()
        rows[-2]["us"] = rows[1]["us"] + 1500000
        self.accept(rows)
        rows[-2]["us"] += 1
        self.reject(rows)
        rows[-1].update(status="timeout", ok=False)
        self.accept(rows)

    def test_stop_before_send_and_first_rejection(self):
        rows = sample(status="timeout", frames=0)
        rows[-1]["clips"][1]["cost_us"][0] = 1
        self.reject(rows)
        rows = sample(status="timeout", frames=0)
        close = dict(rows[-2], codec=264, us=rows[2]["us"] + 3000)
        rows[-1]["clips"] = [dict(rows[-1]["clips"][1], codec=264),
                             sample(status="library")[-1]["clips"][1]]
        self.accept([*rows[:3], close, rows[-1]])
        c = rows[-1]["clips"][0]
        c.update(stage="send", error=-1)
        reject = dict(rows[8], step="reject")
        self.accept([*rows[:4], reject, close, rows[-1]])
        full = [*rows[:8], reject, close, rows[-1]]
        for cost in ([599, 0, 0, None], [900, 0, 0, 0]):
            c["cost_us"] = cost
            self.accept(full)
        for cost in ([598, 0, 0, None], [901, 0, 0, 0], [700, 1, 0, None], [700, 0, 1, None]):
            c["cost_us"] = cost
            self.reject(full)
        # A frame may reach verify() and fail without advancing the CRC.
        c.update(stage="crc", error=0, cost_us=[700, 1, 1, None])
        self.accept([*rows[:10], close, rows[-1]])

    def test_line_caps_crc_and_duplicates(self):
        rows = sample()
        for i, limit in ((0, 108), (4, 156), (23, 1200)):
            line = raw([rows[i]])
            data = raw(rows[:i]) + line[:-1].ljust(limit-2) + b"\n" + raw(rows[i+1:])
            self.assertTrue(parse(data)["ok"])
            with self.assertRaises(ValueError):
                parse(raw(rows[:i]) + b" " + data[len(raw(rows[:i])):])
        for data in (raw(rows).replace(b'"prep_us":', b'"prep_us":1,"prep_us":'),
                     raw(rows).ljust(4097, b"\n"), raw(rows)[:-1]):
            with self.assertRaises(ValueError):
                parse(data)
        rows[-1]["clips"][0]["crc32"] ^= 1
        self.reject(rows)

    def test_old_terminals_keep_old_clocks_and_shapes(self):
        rows = sample()
        rows[0]["step"] = "asset"
        final = rows[-1]
        final["version"] = 3
        del final["prep_us"]
        for c in final["clips"]:
            del c["cost_us"], c["prefix16_us"]
            c["frame_end_us"][0] = 1
        self.accept(rows)
        self.assertEqual(WIRE["parse_swdecode"](raw([final])), final)
        self.reject([dict(rows[0], step="cost"), *rows[1:]])
        for c, crc in zip(final["clips"], WIRE["CRC"]):
            del c["frame_end_us"]
            c.update(crc32=crc, checked=1382400*30)
        for version in (1, 2):
            final.update(version=version, engine=WIRE["ENGINES"][version])
            self.assertEqual(WIRE["parse_swdecode"](raw([final])), final)


if __name__ == "__main__":
    unittest.main()
