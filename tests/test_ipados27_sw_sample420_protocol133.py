# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v14 420v system sample verification. Offline synthetic protocol streams only."""
from pathlib import Path
import runpy
import unittest


V13 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_prep_protocol121.py")))
WIRE, raw, parse, pixels_to_wire = (V13[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))


def as_sample420(rows):
    rows[0]["step"] = "px420v"
    if "version" in rows[-1]:
        rows[-1]["version"] = 14
        for i, clip in enumerate(rows[-1]["clips"]):
            clip["buf36"] = clip.pop("rgb36")
            del clip["rgb_crc32"]
            clip["buf_crc32"] = WIRE["HD_PREFIX"][i][len(clip["buf36"]) // 5]
            if clip["stage"] == "rgba":
                clip["stage"] = "sbuf"
    return rows


def sample(*, status="ok", frames=16, pending=False):
    return as_sample420(V13["sample"](status=status, frames=frames, pending=pending))


def hevc_partial(frames, *, pending=False, status="timeout"):
    return as_sample420(V13["hevc_partial"](frames, pending=pending, status=status))


class Sample420Protocol133(unittest.TestCase):
    def accept(self, rows, *, host=False):
        data = raw(rows)
        result = WIRE["_validate_progress"](data, host=True) if host else parse(data)
        self.assertEqual(result["version"], 14)
        self.assertEqual(result["progress"][0]["step"], "px420v")
        for c in result["clips"]:
            self.assertTrue({"buf_end_us", "buf_crc32", "frame_end_us"} <= c.keys())
            self.assertTrue({"buf36", "ends36", "rgb_end_us", "rgb_crc32", "rgb36"}.isdisjoint(c))
        clips = [pixels_to_wire(c, sample420=True) for c in result["clips"]]
        self.assertEqual(dict(result, clips=clips), dict(rows[-1], progress=rows[:-1]))
        return result

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_both_platforms_keep_the_preparation_vector_and_packet_order(self):
        rows = sample()
        result = self.accept(rows)
        self.assertTrue(result["ok"])
        self.assertEqual([c["codec"] for c in result["clips"]], [264, 265])
        self.assertEqual([c["buf_crc32"] for c in result["clips"]], [0xc23d2372, 0x77217939])
        self.assertEqual([m["codec"] for m in rows[:-1]], [0]*2+[265]*8+[264]*13)
        self.assertEqual([i for i, m in enumerate(rows) if "prep" in m], [2])
        self.assertEqual((rows[2]["codec"], rows[2]["step"]), (265, "open"))
        self.assertEqual([m["step"] for m in rows[:-1] if "kib" in m],
                         ["done", "send", "buffer", "ready", "slice", "mark", "sent", "done"])
        self.reject([*rows[:-1], dict(rows[-1], clips=rows[-1]["clips"][::-1])])
        for m in rows[:-1]:
            m.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0)
        self.reject(rows)
        self.accept(rows, host=True)

    def test_every_interrupted_prefix_and_preflight_failure(self):
        rows = sample()
        for n in range(1, len(rows)):
            result = parse(raw(rows[:n]))
            self.assertEqual((result["version"], result["status"], result["ok"], result["clips"]),
                             (14, "interrupted", False, []))
            self.assertEqual(result["progress"], rows[:n])
            self.assertTrue({"qos", "core", "prep"}.isdisjoint(result))
            self.reject(rows[:n-1]+rows[n:])
            self.reject(rows[:n]+[rows[n-1]])
        self.assertEqual(sample(status="interrupted"), rows[:14])
        for status in ("library", "qos_error", "asset_error", "snapshot", "thermal"):
            start, gate, final = sample(status=status)
            result = self.accept([start, gate, final])
            self.assertTrue(all((c["stage"], c["buf_end_us"], c["buf_crc32"]) == ("skipped", [], 0)
                                for c in result["clips"]))
            self.reject([start, gate, rows[2], final])
            self.reject([start, dict(gate, prep=rows[2]["prep"]), final])
        for status, t, cpu in (("thermal", 55, 90000), ("snapshot", 0, 0)):
            start, _, final = sample(status=status)
            self.accept([start, dict(final, t=t, cpu_mc=cpu)])

    def test_all_hevc_and_avc_source_and_buffer_prefixes(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for status in ("timeout", "thermal", "snapshot", "decode"):
                    rows = hevc_partial(n, pending=pending, status=status)
                    result = self.accept(rows)
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["clips"][0]["stage"], "ok" if status == "decode" else "skipped")
                    second = sample(status="decode", frames=n, pending=pending)
                    if status != "decode":
                        second[-1].update(status=status)
                        second[-1]["clips"][0]["stage"] = status
                    for index, current in enumerate((second, rows)):
                        final = self.accept(current)
                        c = final["clips"][index]
                        self.assertEqual(len(c["frame_end_us"]), n)
                        self.assertEqual(len(c["buf_end_us"]), n-int(pending))
                        self.assertEqual(c["buf_crc32"], WIRE["HD_PREFIX"][index][n-int(pending)])
                        if pending:
                            self.assertEqual(c["stage"], "sbuf" if status == "decode" else status)
                            self.assertEqual(final["core"][30*index+n-1], ".")
                        current[-1]["clips"][index]["buf_crc32"] ^= 1
                        self.reject(current)

    def test_failures_never_count_unchecked_samples(self):
        for pending in (False, True):
            rows = hevc_partial(10, status="decode", pending=pending)
            c = rows[-1]["clips"][1]
            for bad in ("rgba", "count" if pending else "sbuf"):
                c["stage"] = bad
                self.reject(rows)
        rows = sample(status="decode", frames=30, pending=True)
        self.accept(rows)
        c = rows[-1]["clips"][0]
        self.reject([*rows[:-1], dict(rows[-1], ok=True, status="ok")])
        c["error"] = -1
        self.reject(rows)
        c.update(error=0, buf_crc32=c["crc32"])
        self.reject(rows)
        c.update(buf_crc32=WIRE["HD_PREFIX"][0][28], buf36=c["buf36"][:-5])
        self.reject(rows)
        rows = hevc_partial(30, pending=True)
        result = self.accept(rows)
        self.assertFalse(result["ok"])
        rows[-1]["core"] = rows[-1]["core"][:-1]+"?"
        self.reject(rows)
        rows = sample()
        rows[-1]["clips"][1]["buf_crc32"] = WIRE["RGB_PREFIX"][1][30]
        self.reject(rows)
        rows = sample()
        rows[-1]["clips"][0]["crc32"] ^= 1
        self.reject(rows)

    def test_clock_shapes_and_one_start_fitting_every_marker(self):
        digits = WIRE["_frame36"]
        rows = sample()
        c = rows[-1]["clips"][1]
        for field in ("ends36", "buf36"):
            expected = c[field]
            for bad in (None, [], False, 0, "", expected[:-1], expected+"a", expected+"00000",
                        "00000", " "*5, "AA000", "-0001", digits(40000000)):
                c[field] = bad
                self.reject(rows)
            c[field] = expected
        buf = c["buf36"]
        for bad in (0, 9999, 10000, 20000, 20001, 40000000):
            c["buf36"] = digits(bad)+buf[5:]
            self.reject(rows)
        c["buf36"] = buf[:-5]+digits(c["elapsed_us"])
        self.accept(rows)
        c["buf36"] = buf[:-5]+digits(c["elapsed_us"]+1)
        self.reject(rows)
        c["buf36"] = buf
        # The other checkpoints bound the clip origin. One microsecond
        # of carry is possible between the clipped and stream clocks.
        origin = rows[6]["us"] - 100000
        rows[5]["us"] = origin + 11500 + 1
        self.accept(rows)
        rows[5]["us"] += 1
        parse(raw(rows[:-1]))
        self.reject(rows)

    def test_preparation_deadline_qos_and_thermal_bounds(self):
        rows = sample()
        first = rows[2]
        prep = first["prep"]
        for bad in (None, [], prep[:-1], [1, 1, 1, 0, 0, None], [1, 0, 0, 1, 0, 2],
                    [1, 0, 0, 1, 0, False], [1500000, 0, 0, 0, 0, None]):
            self.reject(rows[:2]+[dict(first, prep=bad)])
        no_prep = first.copy()
        del no_prep["prep"]
        self.reject(rows[:2]+[no_prep])
        self.reject(rows[:3]+[dict(rows[3], prep=prep)])
        prep[0] = first["us"]-rows[1]["us"]-300
        prep[5] = None
        self.accept(rows)
        prep[0] += 1
        self.reject(rows)
        for status in ("ok", "decode"):
            rows = sample(status=status)
            delta = 1500000 - (rows[-2]["us"]-rows[1]["us"])
            for m in rows[2:-1]:
                m["us"] += delta
            self.accept(rows)
            rows[-2]["us"] += 1
            self.reject(rows)
        rows = sample()
        for m in rows[1:-1]:
            m["cpu_mc"] = 80000
        rows[-1]["cpu_mc"] = 80000
        self.reject(rows)
        for pos, value in ((2, 21), (3, 9), (4, 40000000), (7, False), (8, 8)):
            rows = sample()
            rows[-1]["qos"][pos] = value
            self.reject(rows)

    def test_strict_sum_even_when_two_progress_floors_touch_the_deadline(self):
        for status in ("ok", "decode"):
            rows = sample(status=status)
            available = 1500000 - sum(c["elapsed_us"] for c in rows[-1]["clips"])
            origin = rows[1]["us"] + available
            for c in reversed(rows[-1]["clips"]):
                marks = [m for m in rows[:-1] if m["codec"] == c["codec"]]
                shift = origin + 300 - marks[0]["us"]
                for m in marks[:-1]:
                    m["us"] += shift
                origin += c["elapsed_us"]
                marks[-1]["us"] = origin
            self.assertEqual(rows[-2]["us"] - rows[1]["us"], 1500000)
            rows[2]["prep"][0] = available
            self.reject(rows)
            rows[2]["prep"][0] -= 1
            self.accept(rows)

    def test_no_cross_mode_reinterpretation_and_strict_fields(self):
        rows, old = sample(), V13["sample"]()
        self.assertTrue(parse(raw(old))["ok"])
        self.assertEqual(len(raw(rows)), len(raw(old)))
        for a, b in ((rows, old), (old, rows)):
            self.reject([a[0], *b[1:]])
            self.reject([*a[:-1], dict(b[-1], version=a[-1]["version"])])
            self.reject([*a[:-1], dict(a[-1], clips=[b[-1]["clips"][0], a[-1]["clips"][1]])])
        for version in (*range(1, 14), 14.0, True, 15):
            self.reject([*rows[:-1], dict(rows[-1], version=version)])
        for field in ("rgb_crc32", "rgb36", "buf_end_us", "sample420", "rgba"):
            wrong = sample()
            wrong[-1]["clips"][0][field] = 0
            self.reject(wrong)
        for field, bad in (("buf_crc32", True), ("buf_crc32", 0.0), ("buf36", None)):
            wrong = sample(status="library")
            wrong[-1]["clips"][0][field] = bad
            self.reject(wrong)
        for wire in (raw(rows).replace(b'"buf36":', b'"buf36":"", "buf36":', 1),
                     raw(rows).replace(b'"buf_crc32":', b'"buf_crc32":0,"buf_crc32":', 1)):
            with self.assertRaises(ValueError):
                parse(wire)
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        c = self.accept(rows)["clips"][0]
        with self.assertRaises(ValueError):
            pixels_to_wire(c)
        for bad in (None, 1, False, "true"):
            with self.assertRaises(ValueError):
                pixels_to_wire(c, sample420=bad)
        for key in ("ends36", "buf36", "rgb36", "rgb_crc32", "rgb_end_us"):
            with self.assertRaises(ValueError):
                pixels_to_wire(dict(c, **{key: None}), sample420=True)

    def test_worst_case_stream_and_length_caps(self):
        rows = sample()
        lines = []
        for mark in rows:
            limit = 1199 if "version" in mark else 155 if "kib" in mark or "prep" in mark else 107
            line = raw([mark])
            self.assertLessEqual(len(line), limit)
            lines.append(line[:-1].ljust(limit-1)+b"\n")
        widest = b"".join(lines)
        self.assertEqual((len(lines), len(widest)), (24, 9*155+14*107+1199))
        self.assertEqual(len(widest), 4092)
        self.assertTrue(parse(widest)["ok"])
        for i, line in enumerate(lines):
            with self.assertRaises(ValueError):
                parse(raw(rows[:i])+b" "+line+raw(rows[i+1:]))
        for bad in (b"", widest[:-1], widest[:-1]+b" "*5+b"\n", widest+b"\n", widest+lines[-1]):
            with self.assertRaises(ValueError):
                parse(bad)


if __name__ == "__main__":
    unittest.main()
