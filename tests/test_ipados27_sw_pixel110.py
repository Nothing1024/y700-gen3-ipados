# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v8 offscreen streams. No media decode, display or device access."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import unittest


V4 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_cost94.py")))
WIRE, raw, parse = (V4[name] for name in ("WIRE", "raw", "parse"))
pixels_to_wire = WIRE["pixels_to_wire"]
RGB_PREFIX = WIRE["RGB_PREFIX"]
HD_PREFIX = WIRE["HD_PREFIX"]


def digits(x):
    text = ""
    for _ in range(5):
        x, d = divmod(x, 36)
        text = "0123456789abcdefghijklmnopqrstuvwxyz"[d] + text
    if x:
        raise ValueError("Clock out of range")
    return text


def sample(*, status="ok", frames=16, pending=False):
    """Wire rows with a full pass, preflight stop or partial second clip.

    Set pending=True to leave the final source frame without a released image.
    """
    rows = V4["sample"](status=status, frames=frames)
    rows[0]["step"] = "pixels"
    final = rows[-1]
    final["version"] = 8
    del final["prep_us"]
    for i, c in enumerate(final["clips"]):
        del c["cost_us"], c["prefix16_us"]
        ends = c.pop("frame_end_us")
        if i and pending and (not ends or status not in ("decode", "timeout")):
            raise ValueError("Expected a final source without a verified image")
        if i and pending and status == "decode":
            c["stage"] = "rgba"
        rgb = [t+1500 for t in ends[:len(ends)-int(i and pending)]]
        c.update(ends36="".join(map(digits, ends)), rgb36="".join(map(digits, rgb)),
                 rgb_crc32=RGB_PREFIX[i][len(rgb)])
    return rows


def avc_partial(frames, *, pending=False, status="timeout"):
    """AVC halt or nonthermal failure. Only the latter continues to HEVC."""
    if status not in ("timeout", "thermal", "snapshot", "decode"):
        raise ValueError("Invalid partial result")
    full = sample()
    final = full[-1]
    c = sample(status="decode", frames=frames, pending=pending)[-1]["clips"][1]
    c.update(codec=264, crc32=HD_PREFIX[0][frames], rgb_crc32=RGB_PREFIX[0][frames-int(pending)])
    final.update(status=status, ok=False)
    final["clips"][0] = c
    tail = [m for m in full[:-1] if m["codec"] == 265]
    if status != "decode":
        c["stage"] = status
        final["clips"][1] = sample(status="library")[-1]["clips"][1]
        tail = []
    head = [m for m in full[:-1] if m["codec"] != 265 and m["step"] != "done" and m["n"] <= frames]
    done = next(m for m in full if m.get("step") == "done")
    return head + [dict(done, n=frames, crc32=c["crc32"], us=done["us"]-(30-frames)*10000)] + tail + [final]


class Pixel110(unittest.TestCase):
    def accept(self, rows):
        report = parse(raw(rows))
        packed = [pixels_to_wire(c) for c in report["clips"]]
        self.assertEqual(dict(report, clips=packed), dict(rows[-1], progress=rows[:-1]))
        for c in report["clips"]:
            self.assertNotIn("ends36", c)
            self.assertNotIn("rgb36", c)
            self.assertIn("frame_end_us", c)
            self.assertIn("rgb_end_us", c)

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_pinned_prefix_tables(self):
        checks = Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27/hd/checks.json"
        data = checks.read_bytes()
        self.assertEqual(sha256(data).hexdigest(),
                         "0e15ffcdee972096fecbc041006d85e7d8a141931b5d5610faea64d2a66354da")
        refs = json.loads(data)
        self.assertEqual([row["codec"] for row in refs], [264, 265])
        self.assertEqual(HD_PREFIX, tuple(tuple(row["nvPrefix"]) for row in refs))
        self.assertEqual(RGB_PREFIX, tuple(tuple(row["rgbPrefix"]) for row in refs))
        self.assertEqual(tuple(c[1] for c in RGB_PREFIX), WIRE["RGBA_CRC"])
        self.assertEqual(tuple(c[-1] for c in RGB_PREFIX), (0xb862e2cc, 0x4e3d7a83))

    def test_all_source_and_color_prefixes(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for i, rows in enumerate((avc_partial(n, pending=pending),
                                          sample(status="timeout", frames=n, pending=pending))):
                    self.accept(rows)
                    c = rows[-1]["clips"][i]
                    self.assertEqual(len(c["ends36"]), n*5)
                    self.assertEqual(len(c["rgb36"]), (n-pending)*5)
                    self.assertEqual(c["rgb_crc32"], RGB_PREFIX[i][n-pending])
                    c["rgb_crc32"] ^= 1
                    self.reject(rows)
                    c["rgb_crc32"] ^= 1
                    # Even when the marker agrees, the pinned NV12 prefix is mandatory.
                    c["crc32"] ^= 1
                    for m in rows[:-1]:
                        if m["codec"] == c["codec"] and m["n"] == n:
                            m["crc32"] = c["crc32"]
                    self.reject(rows)
                for status in ("snapshot", "thermal", "decode"):
                    self.accept(avc_partial(n, pending=pending, status=status))
                    if status == "decode":
                        self.accept(sample(status=status, frames=n, pending=pending))
        self.accept(sample())

    def test_only_one_outstanding_and_no_synthetic_completion(self):
        for pending in (False, True):
            rows = sample(status="decode", frames=10, pending=pending)
            c = rows[-1]["clips"][1]
            c["stage"] = "count" if pending else "rgba"
            self.reject(rows)
        for status in ("decode", "timeout"):
            rows = sample(status=status, frames=10, pending=True)
            c = rows[-1]["clips"][1]
            c.update(rgb36=c["rgb36"][:-5], rgb_crc32=RGB_PREFIX[1][8])
            self.reject(rows)
        rows = sample()
        c = rows[-1]["clips"][1]
        c.update(rgb36=c["rgb36"][:-5], rgb_crc32=RGB_PREFIX[1][29])
        self.reject(rows)
        c.update(stage="rgba")
        self.reject(rows)
        rows[-1].update(status="decode", ok=False)
        self.accept(rows)
        c["error"] = -1
        self.reject(rows)
        rows = sample(status="timeout", frames=0)
        rows[-1]["clips"][1].update(rgb36=digits(1), rgb_crc32=RGB_PREFIX[1][1])
        self.reject(rows)
        rows = sample(status="library")
        rows[-1]["clips"][0]["rgb_crc32"] = False
        self.reject(rows)

    def test_strict_clocks_and_wire_shapes(self):
        rows = sample()
        reg = parse(raw(rows))["clips"][0]
        self.assertEqual(reg["frame_end_us"], [n*10000 for n in range(1, 31)])
        self.assertEqual(reg["rgb_end_us"], [n*10000+1500 for n in range(1, 31)])
        c = rows[-1]["clips"][0]
        for field in ("ends36", "rgb36"):
            h = c[field]
            for bad in (None, False, [], {}, h[:-1], h+"0", h.upper(), h[5:10]+h[5:],
                        *(x+h[5:] for x in ("00000", "ntc74", "zzzzz", "+001a", "0_01a", " 001a", "１000a"))):
                c[field] = bad
                self.reject(rows)
            c[field] = h
        for bad in (10000, 20000, 20001):
            c["rgb36"] = digits(bad) + c["rgb36"][5:]
            self.reject(rows)
        c["rgb36"] = digits(11500) + c["rgb36"][5:-5] + digits(c["elapsed_us"])
        self.accept(rows)
        c["rgb36"] = c["rgb36"][:-5] + digits(c["elapsed_us"]+1)
        self.reject(rows)
        for bad in (None, [], [1]*28, [1]*31, *([x]*30 for x in (0, 1.0, True, 40000000))):
            with self.assertRaises(ValueError):
                pixels_to_wire(dict(reg, rgb_end_us=bad))
        for key in ("ends36", "rgb36", "frame_end_hex"):
            with self.assertRaises(ValueError):
                pixels_to_wire(dict(reg, **{key: None}))

    def test_frame_markers_and_interruption(self):
        rows = sample()
        for n in range(1, len(rows)):
            partial = parse(raw(rows[:n]))
            self.assertEqual((partial["version"], partial["status"], partial["ok"], partial["clips"]),
                             (8, "interrupted", False, []))
            self.assertEqual(partial["progress"], rows[:n])
            self.assertNotIn("rgb_crc32", partial)
        for i in (10, 11, 12, 13, 18, 19, 20, 21):
            rows = sample()
            # One carry when the marker and clip use different time origins.
            rows[i]["us"] += 1501
            self.accept(rows)
            rows[i]["us"] += 1
            self.reject(rows)
            rows = sample()
            rows[i]["crc32"] = RGB_PREFIX[rows[i]["codec"]-264][rows[i]["n"]]
            self.reject(rows)
        for n in (1, 10, 20, 30):
            rows = sample(status="decode", frames=n, pending=True)
            self.assertEqual(rows[-3]["step"], "frame")
            self.accept(rows)
            self.reject(rows[:-3] + rows[-2:])
        rows = sample()
        rows[1]["us"] = 1210000
        rows[10]["us"] = 1219999
        self.reject(rows)

    def test_versions_gates_and_limits(self):
        for status in ("thermal", "snapshot", "library"):
            self.accept(sample(status=status))
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 85000)):
            first, _, terminal = sample(status=status)
            terminal.update(t=t, cpu_mc=cpu)
            self.accept([first, terminal])
        for first in ("parts", "asset", "url", "hevc1", "base8", "cost", "cores", "color", "spans"):
            rows = sample()
            rows[0]["step"] = first
            self.reject(rows)
        for key in ("cost_us", "prefix16_us", "frame_end_us", "rgb_end_us", "rgba"):
            rows = sample()
            rows[-1]["clips"][0][key] = None
            self.reject(rows)
        for key in ("cores", "prep_us", "rgb_crc32"):
            rows = sample()
            rows[-1][key] = None
            self.reject(rows)
        for key in ("ends36", "rgb36", "rgb_crc32"):
            rows = sample()
            del rows[-1]["clips"][1][key]
            self.reject(rows)
        for i, change in ((1, dict(cpu_mc=80000)), (5, dict(retry=True)), (6, dict(step="mark")),
                          (-1, dict(version=7)), (-1, dict(version=8.0)), (-2, dict(us=2500001))):
            rows = sample()
            rows[i].update(change)
            self.reject(rows)
        for status in ("url_error", "asset_error"):
            self.reject(sample(status=status))
        rows = sample()
        self.reject(rows[-1:])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        for m in rows[:-1]:
            m.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0)
        self.reject(rows)
        self.assertTrue(WIRE["_validate_progress"](raw(rows), host=True)["ok"])

    def test_stream_and_decimal_envelope(self):
        rows = sample()
        for j, limit in ((0,108), (4,156), (23,1200)):
            one = raw([rows[j]])[:-1].ljust(limit-2) + b"\n"
            left, right = raw(rows[:j]), raw(rows[j+1:])
            self.assertTrue(parse(left + one + right)["ok"])
            with self.assertRaises(ValueError):
                parse(left + b" " + one + right)
        for key in (b'"rgb36":', b'"ends36":', b'"rgb_crc32":'):
            with self.assertRaises(ValueError):
                parse(raw(rows).replace(key, key+b"null,"+key, 1))
        # Deliberately combine mutually exclusive maximum decimal widths.
        final = rows[-1]
        final.update(status="snapshot", ok=False, cpu_mc=150000)
        for c in final["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     rgb_crc32=2**32-1, ends36="ntc73"*30, rgb36="ntc73"*30)
        terminal = len(raw([final]))
        self.assertLess(terminal, 1200)
        self.assertLessEqual(terminal + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
