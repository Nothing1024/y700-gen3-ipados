# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v7 color intervals and packed frame timestamps, without device access."""
from pathlib import Path
import runpy
import unittest


V6 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_color104.py")))
WIRE, raw, parse = (V6[name] for name in ("WIRE", "raw", "parse"))
color_to_wire = WIRE["color_to_wire"]


def frame36(x):
    digits = ""
    for _ in range(5):
        x, digit = divmod(x, 36)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"[digit] + digits
    if x:
        raise ValueError("Timestamp does not fit five digits")
    return digits


def as_spans(rows):
    """Adapt a fresh v6 wire sample, keeping first-packet and core milestones intact."""
    rows[0]["step"] = "spans"
    rows[-1]["version"] = 7
    for i, c in enumerate(rows[-1]["clips"]):
        h = c.pop("frame_end_hex")
        c["ends36"] = "".join(frame36(int(h[j:j+7], 16)) for j in range(0, len(h), 7))
        rgba = c["rgba"]
        if rgba is not None:
            detail = None
            if rgba[0] == "ok":
                detail = [45, 90, 240, 65, 25, 15, 17, None if i else 440]
            rgba.append(detail)
    return rows


def sample(*, status="ok", frames=16, color=None):
    return as_spans(V6["sample"](status=status, frames=frames, color=color))


def avc_failure(color="guard", *, halt_next=False):
    return as_spans(V6["avc_failure"](color, halt_next=halt_next))


class Spans(unittest.TestCase):
    def accept(self, rows):
        report = parse(raw(rows))
        packed = [color_to_wire(c, spans=True) for c in report["clips"]]
        self.assertEqual(dict(report, clips=packed), dict(rows[-1], progress=rows[:-1]))
        for c in report["clips"]:
            self.assertNotIn("ends36", c)
            self.assertIn("frame_end_us", c)

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_all_prefixes_and_partial_clips(self):
        rows = sample()
        self.accept(rows)
        for n in range(1, len(rows)):
            r = parse(raw(rows[:n]))
            self.assertEqual((r["version"], r["status"], r["ok"], r["clips"], r["progress"]),
                             (7, "interrupted", False, [], rows[:n]))
            self.assertNotIn("cores", r)
        for n in range(31):
            for case in (sample(status="timeout", frames=n),
                         as_spans(V6["as_color"](V6["V5"]["avc_timeout"](n)))):
                self.accept(case)
                for clip in case[-1]["clips"]:
                    self.assertEqual(clip["rgba"] is None, clip["frames"] == 0)
                    self.assertEqual(len(clip["ends36"]), 5*clip["frames"])
        for status in ("asset_error", "library", "snapshot", "thermal"):
            self.accept(sample(status=status))
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 85000)):
            first, _, terminal = sample(status=status)
            terminal.update(t=t, cpu_mc=cpu, prep_us=None)
            self.accept([first, terminal])

    def test_seven_exclusive_totals_and_overlapping_thread(self):
        rows = sample()
        rgba = rows[-1]["clips"][0]["rgba"]
        for lost in range(7):
            for thread in (0, None, 500):
                rgba[4] = [500-lost] + [0]*6 + [thread]
                self.accept(rows)
        # Sub-microsecond spans can all round to zero while summing to 6 us.
        rgba[2], rgba[4] = 6, [0]*7 + [6]
        self.accept(rows)
        rgba[2] = 7
        self.reject(rows)
        rgba[2] = 500
        for detail in (None, {}, "500", [500]+[0]*6, [500]+[0]*8, [493]+[0]*7, [501]+[0]*7,
                       [500]+[0]*6+[501], [500, 1, -1, 0, 0, 0, 0, 0]):
            rgba[4] = detail
            self.reject(rows)
        for i in range(8):
            for v in (True, False, "0", 0.0, [], {}, -1, None):
                if i == 7 and v is None:
                    continue
                # Only change a zero slot, so loosely typed 0 and False
                # would otherwise preserve an admissible sum.
                detail = [0]*8
                detail[(i+1) % 7] = 500
                detail[i] = v
                rgba[4] = detail
                self.reject(rows)
        rgba.pop()
        self.reject(rows)

    def test_only_completed_images_publish_spans(self):
        for step in V6["FAIL"] + V6["HALT"]:
            rows = sample(color=step)
            self.accept(rows)
            rgba = rows[-1]["clips"][1]["rgba"]
            self.assertIsNone(rgba[4])
            for detail in ([rgba[2]] + [0]*7, [], False, 0):
                rgba[4] = detail
                self.reject(rows)
            rgba.pop()
            self.reject(rows)
        for failed in V6["FAIL"]:
            self.accept(avc_failure(failed))
            self.accept(avc_failure(failed, halt_next=True))
        # A stop after a successful first image retains the full detail.
        rows = sample(status="timeout", frames=1)
        self.accept(rows)
        rows[-1]["clips"][1]["rgba"][4] = None
        self.reject(rows)
        rows = sample(status="library")
        rows[-1]["clips"][0]["rgba"] = ["timeout", 0, 0, -1, None]
        self.reject(rows)

    def test_base36_width_range_order_and_replay(self):
        rows = sample()
        norm = parse(raw(rows))["clips"][0]
        self.assertEqual(norm["frame_end_us"], list(range(10000, 300001, 10000)))
        for x, digits in ((1, "00001"), (35, "0000z"), (36, "00010"), (39999999, "ntc73")):
            clip = dict(norm, frames=1, frame_end_us=[x])
            self.assertEqual(color_to_wire(clip, spans=True)["ends36"], digits)
            self.assertEqual(color_to_wire(clip)["frame_end_hex"], f"{x:07x}")
        for x in (None, True, False, -1, 0, 1.0, 40000000):
            with self.assertRaises(ValueError):
                color_to_wire(dict(norm, frames=1, frame_end_us=[x]), spans=True)
        for bad in (dict(norm, ends36=None), dict(norm, frame_end_hex=""), dict(norm, frames=29)):
            with self.assertRaises(ValueError):
                color_to_wire(bad, spans=True)
        with self.assertRaises(ValueError):
            color_to_wire(norm, spans=1)
        clip = rows[-1]["clips"][0]
        h = clip["ends36"]
        for bad in (None, True, [], {}, "", h[1:], h+"0", h[:-5], h.upper(), h[5:10]+h[5:],
                    *(digit+h[5:] for digit in (" 0001", "0_001", "00０01", "+0001", "00000",
                                                 "00001", "ntc74", "zzzzz"))):
            clip["ends36"] = bad
            self.reject(rows)

    def test_never_mix_versions_or_skip_v6_checks(self):
        old, rows = V6["sample"](), sample()
        self.reject([old[0], *rows[1:]])
        self.reject([rows[0], *old[1:]])
        self.reject(rows[-1:])
        for version in (True, 6, 7.0, 8):
            self.reject([*rows[:-1], dict(rows[-1], version=version)])
        for target, key in ((old, "ends36"), (rows, "frame_end_hex"), (rows, "frame_end_us")):
            target[-1]["clips"][0][key] = ""
            self.reject(target)
            del target[-1]["clips"][0][key]
        old[-1]["clips"][0]["rgba"].append(None)
        self.reject(old)
        for idx, change in ((1, dict(cpu_mc=80000)), (5, dict(retry=True)), (6, dict(step="mark")),
                            (10, dict(crc32=1)), (-2, dict(us=2500001)), (-1, dict(prep_us=None)),
                            (-1, dict(cores="."*12))):
            rows = sample()
            rows[idx].update(change)
            self.reject(rows)
        for i, value in ((0, "pixels"), (1, V6["CRC"][1]), (2, 0), (3, 0)):
            rows = sample()
            rows[-1]["clips"][0]["rgba"][i] = value
            self.reject(rows)
        rows = sample()
        rows[-1]["clips"][0]["rgba"][2:] = [10001, -1, [10001]+[0]*7]
        self.reject(rows)
        for m in rows[:-1]:
            m.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0)
        rows[-1]["clips"][0]["rgba"] = sample()[-1]["clips"][0]["rgba"]
        self.reject(rows)
        self.assertTrue(WIRE["_validate_progress"](raw(rows), host=True)["ok"])

    def test_wire_limits_and_decimal_envelope(self):
        rows = sample()
        for j, limit in ((0,108), (4,156), (23,1200)):
            one = raw([rows[j]])[:-1].ljust(limit-2) + b"\n"
            left, right = raw(rows[:j]), raw(rows[j+1:])
            self.assertTrue(parse(left + one + right)["ok"])
            with self.assertRaises(ValueError):
                parse(left + b" " + one + right)
        for key in (b'"rgba":', b'"ends36":'):
            with self.assertRaises(ValueError):
                parse(raw(rows).replace(key, key+b"null,"+key, 1))
        # Maximum widths, including mutually exclusive outcomes.
        final = rows[-1]
        final.update(status="asset_error", ok=False, cpu_mc=150000, prep_us=39999999)
        for c in final["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     ends36="ntc73"*30, cost_us=[39999999]*4, prefix16_us=[39999999]*4,
                     rgba=["snapshot", 2**32-1, 39999999, 2147483647, [39999999]*8])
        terminal = len(raw([final]))
        self.assertLess(terminal, 1200)
        self.assertLessEqual(terminal + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
