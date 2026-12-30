# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v13 preparation clocks on the first HEVC open only."""
from pathlib import Path
import runpy
import unittest


V12 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_hevc118.py")))
WIRE, raw, parse, pixels_to_wire = (V12[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))


def with_prep(rows):
    rows[0]["step"] = "pxprep"
    if len(rows) > 2 and rows[2].get("step") == "open":
        rows[2]["prep"] = [200000, 1000, 5000, 190000, 2000, 66000]
    if "version" in rows[-1]:
        rows[-1]["version"] = 13
    return rows


def sample(*, status="ok", frames=16, pending=False):
    return with_prep(V12["sample"](status=status, frames=frames, pending=pending))


def hevc_partial(frames, *, pending=False, status="timeout"):
    return with_prep(V12["hevc_partial"](frames, pending=pending, status=status))


class Prep121(unittest.TestCase):
    def accept(self, rows, *, host=False):
        wire = raw(rows)
        r = WIRE["_validate_progress"](wire, host=True) if host else parse(wire)
        clips = [pixels_to_wire(c) for c in r["clips"]]
        self.assertEqual(dict(r, clips=clips), dict(rows[-1], progress=rows[:-1]))
        return r

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_only_first_open_changes_and_preserves_null(self):
        baseline = V12["parse"](raw(V12["sample"]()))
        rows = sample()
        self.assertEqual([i for i, m in enumerate(rows) if "prep" in m], [2])
        self.assertEqual((rows[2]["step"], rows[2]["codec"]), ("open", 265))
        self.assertEqual([m["codec"] for m in rows if m.get("step") == "open"], [265, 264])
        self.assertEqual([m["codec"] for m in rows if m.get("step") in ("buffer", "ready", "slice", "mark", "sent")],
                         [264]*5)
        self.assertEqual(sum("kib" in m for m in rows), 8)
        for cpu in (None, 0, 190000):
            rows[2]["prep"][-1] = cpu
            result = self.accept(rows)
            self.assertEqual(result["progress"][2]["prep"][-1], cpu)
            self.assertNotIn("prep", result)
            self.assertNotIn("prep_us", result)
            self.assertEqual(dict(result, version=12, progress=baseline["progress"]), baseline)
        for row in rows[:-1]:
            row.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0)
        self.reject(rows)
        self.accept(rows, host=True)

    def test_every_prefix_and_early_precheck_outcome(self):
        rows = sample()
        for n in range(1, len(rows)):
            result = parse(raw(rows[:n]))
            self.assertEqual((result["version"], result["ok"], result["status"], result["clips"]),
                             (13, False, "interrupted", []))
            self.assertEqual(result["progress"], rows[:n])
            self.assertTrue({"prep", "prep_us", "qos", "core"}.isdisjoint(result))
            self.reject(rows[:n-1]+rows[n:])
            self.reject(rows[:n]+[rows[n-1]])
        self.assertEqual(sample(status="interrupted"), rows[:14])
        for status in ("asset_error", "qos_error", "library", "snapshot", "thermal"):
            start, gate, final = sample(status=status)
            result = self.accept([start, gate, final])
            self.assertTrue(all("prep" not in m for m in result["progress"]))
            self.reject([start, gate, rows[2], final])
            self.reject([start, dict(gate, prep=rows[2]["prep"]), final])
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 83000)):
            start, _, final = sample(status=status)
            self.accept([start, dict(final, t=t, cpu_mc=cpu)])

    def test_shape_types_and_placement(self):
        rows = sample()
        probe = rows[2]
        prep = probe["prep"]
        empty = {k: v for k, v in probe.items() if k != "prep"}
        self.reject([*rows[:2], empty])
        self.reject([*rows[:2], empty, *rows[3:]])
        for bad in (None, [], 0, False, {}, "", prep[:-1], prep + [0]):
            self.reject([*rows[:2], dict(probe, prep=bad)])
        for i in range(6):
            for x in (True, False, 0.0, "0", [], {}, -1, 1500000, *([None] if i < 5 else [])):
                bad = prep.copy()
                bad[i] = x
                self.reject([*rows[:2], dict(probe, prep=bad)])
        for i, mark in enumerate(rows):
            if i != 2:
                self.reject(rows[:i] + [dict(mark, prep=prep)] + rows[i+1:])
        for extra in (dict(codec=264), dict(step="send"), dict(kib=[100, 100]), dict(retry=0), dict(prep_us=0)):
            self.reject([*rows[:2], probe | extra])
        wire = raw(rows)
        for extra in (b'"prep":null,', b'"prep":[0,0,0,0,0,0],'):
            with self.assertRaises(ValueError):
                parse(wire.replace(b'"prep":', extra + b'"prep":'))

    def test_independent_wall_and_nested_thread_bounds(self):
        start, gate, first = sample()[:3]
        probe = dict(first, us=gate["us"] + 1499999)
        for parts in ([0, 0, 0, 0, 0, None], [0]*6, [1499999, 100000, 200000, 1100000, 99999, 1100000],
                      *[[1499999, *[1499999 if i == j else 0 for i in range(4)], None] for j in range(4)]):
            got = parse(raw([start, gate, dict(probe, prep=parts)]))
            self.assertEqual(got["progress"][2]["prep"], parts)
        self.reject([start, gate, dict(probe, us=probe["us"]+1, prep=[1500000, 0, 0, 0, 0, None])])
        self.reject([start, gate, dict(probe, prep=[1499999, 100000, 200000, 1100000, 100000, None])])
        self.reject([start, gate, dict(probe, prep=[1, 0, 1, 0, 0, 1])])
        self.reject([start, gate, dict(probe, prep=[1, 0, 0, 1, 0, 2])])
        self.reject([start, gate, dict(first, prep=[first["us"]-gate["us"]+1, 0, 0, 0, 0, None])])

    def test_preparation_limits_the_first_feasible_clip_start(self):
        rows = sample()
        # The source timestamp at frame one bounds HEVC's start 300 us before open.
        last = rows[2]["us"] - rows[1]["us"]
        rows[2]["prep"][0] = last - 300
        self.accept(rows)
        rows[2]["prep"][0] += 1
        parse(raw(rows[:-1]))  # still within gate-to-open before per-clip times arrive
        self.reject(rows)
        for status in ("ok", "decode"):
            rows = sample(status=status)
            # Floor-to-us subintervals may add up to at most 1499999 us.
            cost = 1500000 - sum(c["elapsed_us"] for c in rows[-1]["clips"])
            start = rows[1]["us"] + cost
            for clip in reversed(rows[-1]["clips"]):
                marks = [m for m in rows[:-1] if m["codec"] == clip["codec"]]
                original = marks[0]["us"]
                for m in marks[:-1]:
                    m["us"] = start + 300 + (m["us"] - original)
                start += clip["elapsed_us"]
                marks[-1]["us"] = start
            self.assertEqual(rows[-2]["us"]-rows[1]["us"], 1500000)
            rows[2]["prep"][0] = cost
            self.reject(rows)
            rows[2]["prep"][0] = cost - 1
            self.accept(rows)  # two markers may differ by the full budget
            rows[-2]["us"] += 1
            self.reject(rows)

    def test_partial_color_prefixes_still_follow_run_order(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for status in ("timeout", "thermal", "snapshot", "decode"):
                    first = self.accept(hevc_partial(n, pending=pending, status=status))
                    self.assertEqual(first["clips"][0]["stage"], "ok" if status == "decode" else "skipped")
                    self.assertEqual(len(first["clips"][1]["rgb_end_us"]), n - int(pending))
                for status in ("timeout", "decode"):
                    second = self.accept(sample(status=status, pending=pending, frames=n))
                    self.assertEqual(second["clips"][1]["stage"], "ok")
                    self.assertEqual(len(second["clips"][0]["rgb_end_us"]), n - int(pending))
        # A failed HEVC open still requires its prep vector. No send follows it.
        rows = hevc_partial(0, status="decode")
        rows[-1]["clips"][1].update(stage="open", error=-1)
        rows = [m for m in rows if m.get("codec") != 265 or m["step"] not in ("send", "receive")]
        self.accept(rows)
        del rows[2]["prep"]
        self.reject(rows)

    def test_no_downgrade_or_cross_mode(self):
        rows = sample()
        old = V12["sample"]()
        self.accept(old)
        self.reject([*rows[:-1], old[-1]])
        self.reject([*old[:-1], rows[-1]])
        self.reject([rows[0], *old[1:-1], rows[-1]])
        self.reject([old[0], *rows[1:-1], old[-1]])
        for legacy in ("pxhevc", "pxmove", "pxstay", "pxkeep", "pxuser", "pixels", "pxasset", "hevc1"):
            self.reject([dict(rows[0], step=legacy), *rows[1:3]])
        for v in (*range(1, 13), 13.0, True, 14):
            self.reject([*rows[:-1], dict(rows[-1], version=v)])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        for key, bad in (("core", "."*60), ("qos", [21, 0, 21, 21]+rows[-1]["qos"][4:])):
            self.reject([*rows[:-1], dict(rows[-1], **{key:bad})])
        for i in (0, 1):
            for field in ("crc32", "rgb_crc32"):
                bad = sample()
                bad[-1]["clips"][i][field] ^= 1
                self.reject(bad)

    def test_exact_line_and_stream_limits(self):
        def pad(mark, n):
            data = raw([mark])
            self.assertLessEqual(len(data), n)
            return data[:-1].ljust(n-1) + b"\n"

        rows = sample()
        self.assertEqual(len(rows), 24)
        lines = [pad(m, 155 if "kib" in m or "prep" in m else 107) for m in rows[:-1]]
        lines.append(pad(rows[-1], 1199))
        widest = b"".join(lines)
        self.assertEqual(len(widest), 8*155+155+14*107+1199)
        self.assertEqual(len(widest), 4092)
        self.assertTrue(parse(widest)["ok"])
        wire = raw(rows)
        self.assertLess(len(wire)+1, 4096)
        for i in range(len(lines)):
            oversized = raw(rows[:i])+b" "+lines[i]+raw(rows[i+1:])
            with self.assertRaises(ValueError):
                parse(oversized)
        for bad in (b"", wire[:-1], wire+b"\n", wire.ljust(4096)+b"\n", wire+lines[-1]):
            with self.assertRaises(ValueError):
                parse(bad)


if __name__ == "__main__":
    unittest.main()
