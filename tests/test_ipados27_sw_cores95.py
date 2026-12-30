# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only synthetic self-thread CPU observations, on verified software frame boundaries."""
from pathlib import Path
import runpy
import unittest


V4 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_cost94.py")))
WIRE, raw, parse = (V4[name] for name in ("WIRE", "raw", "parse"))
FRAMES = (1, 4, 8, 16, 24, 30)


def sample(*, status="ok", frames=16):
    rows = V4["sample"](status=status, frames=frames)
    rows[0]["step"] = "cores"
    final = rows[-1]
    final["version"] = 5
    clips = final.pop("clips")
    final["cores"] = "".join(
        label if frame <= c["frames"] else "."
        for c, labels in zip(clips, ("01234?", "7654?0"))
        for label, frame in zip(labels, FRAMES))
    final["clips"] = clips
    return rows


def avc_timeout(n):
    """Stop the first clip after n verified frames, before HEVC begins."""
    rows = sample(status="timeout", frames=n)
    final = rows[-1]
    c = final["clips"][1]
    c.update(codec=264, crc32=WIRE["HD_PREFIX"][0][n])
    final["clips"] = [c, sample(status="library")[-1]["clips"][1]]
    final["cores"] = "".join("?" if frame <= n else "." for frame in FRAMES) + "......"
    marks = [m for m in rows[:-1] if m["codec"] == 264 and m["step"] != "done" and m["n"] <= n]
    if not n:
        marks = marks[:1]
    marks.append(dict(rows[-2], codec=264, crc32=c["crc32"], us=marks[0]["us"]+c["elapsed_us"]))
    # Move the first clip into the same end-of-budget window as v4's second clip.
    delta = rows[-2]["us"] - marks[-1]["us"]
    final["prep_us"] += delta
    for m in marks:
        m["us"] += delta
    return [*rows[:2], *marks, final]


class Cores(unittest.TestCase):
    def accept(self, rows):
        self.assertEqual(parse(raw(rows)), dict(rows[-1], progress=rows[:-1]))

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_all_verified_lengths_in_both_clips(self):
        for n in range(31):
            for rows in (avc_timeout(n), sample(status="timeout", frames=n)):
                self.accept(rows)
                value = rows[-1]["cores"]
                for i, digit in enumerate(value):
                    # A missing query is allowed only at a reached checkpoint.
                    wrong = "?" if digit == "." else "."
                    bad = value[:i] + wrong + value[i+1:]
                    self.reject([*rows[:-1], dict(rows[-1], cores=bad)])
        self.assertEqual(sample(status="timeout", frames=15)[-1]["cores"], "01234?765...")
        self.assertEqual(sample(status="timeout", frames=16)[-1]["cores"], "01234?7654..")

    def test_fixed_ascii_no_cpu_inference(self):
        rows = sample()
        for digit in "01234567?":
            self.accept([*rows[:-1], dict(rows[-1], cores=digit * 12)])
        for value in (None, False, 123456701234, ["?"] * 12, "", "?" * 11, "?" * 13,
                      *("?" * 11 + c for c in ("8", "9", " ", "-", "a", "０", "\x00", "\n"))):
            self.reject([*rows[:-1], dict(rows[-1], cores=value)])
        for mark in rows[:-1]:
            mark.update(p="macos", t=0, cpu_mc=0)
        rows[-1].update(platform="macos", t=0, cpu_mc=0, cores="?" * 12)
        self.reject(rows)
        self.assertTrue(WIRE["_validate_progress"](raw(rows), host=True)["ok"])

    def test_early_stops_and_interrupted_prefixes(self):
        for status in ("library", "thermal", "snapshot", "asset_error"):
            rows = sample(status=status)
            self.assertEqual(rows[-1]["cores"], "." * 12)
            self.accept(rows)
            for fake in ("0", "?"):
                self.reject([*rows[:-1], dict(rows[-1], cores=fake + "." * 11)])
        for status, t, cpu in (("thermal", 55, 82000), ("snapshot", 0, 0)):
            first, _, final = sample(status=status)
            final.update(t=t, cpu_mc=cpu, prep_us=None)
            self.accept([first, final])
        rows = sample()
        for n in range(1, len(rows)):
            r = parse(raw(rows[:n]))
            self.assertEqual((r["version"], r["status"], r["ok"], r["progress"], r["clips"]),
                             (5, "interrupted", False, rows[:n], []))
            self.assertNotIn("cores", r)
            self.assertNotIn("prep_us", r)

    def test_never_mix_modes_or_extra_fields(self):
        rows, old = sample(), V4["sample"]()
        self.accept(rows)
        self.accept(old)
        self.reject(rows[-1:])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        for step in ("cost", "asset", "url", "parts", "memory", "hevc1", "init", "start"):
            self.reject([dict(rows[0], step=step), *rows[1:]])
        self.reject([rows[0], *old[1:]])
        self.reject([*old[:-1], dict(old[-1], cores=rows[-1]["cores"])])
        for v in (1, 2, 3, 4, 5.0, True, 6):
            self.reject([*rows[:-1], dict(rows[-1], version=v)])
        for key in ("cores", "prep_us"):
            self.reject([*rows[:-1], {k:v for k,v in rows[-1].items() if k != key}])
        self.reject([*rows[:-1], dict(rows[-1], core=0)])
        self.reject([dict(rows[0], cores="." * 12), *rows[1:]])
        with self.assertRaises(ValueError):
            parse(raw(rows).replace(b'"cores":', b'"cores":null,"cores":'))
        rows[-1]["clips"][1]["cores"] = "??????"
        self.reject(rows)

    def test_cost_order_gate_and_deadline_remain_required(self):
        for i, change in ((1, dict(cpu_mc=80000)), (6, dict(step="mark")), (8, dict(retry=True)),
                          (10, dict(crc32=1)), (-2, dict(us=2500001)), (-1, dict(prep_us=None))):
            rows = sample()
            rows[i].update(change)
            self.reject(rows)
        for change in (dict(cost_us=None), dict(prefix16_us=None), dict(cost_us=[0,0,0,302001])):
            rows = sample()
            rows[-1]["clips"][1].update(change)
            self.reject(rows)
        rows = sample()
        rows[-1]["clips"][1]["frame_end_us"][0] = 1
        self.reject(rows)

    def test_original_line_bounds_and_decimal_envelope(self):
        rows = sample()
        for i, limit in ((0,108), (4,156), (23,1200)):
            pad = raw([rows[i]])[:-1].ljust(limit-2) + b"\n"
            left, right = raw(rows[:i]), raw(rows[i+1:])
            self.assertTrue(parse(left + pad + right)["ok"])
            with self.assertRaises(ValueError):
                parse(left + b" " + pad + right)
        # Max decimal widths only. The combined row is intentionally unreachable.
        final = rows[-1]
        final.update(status="asset_error", ok=False, cpu_mc=150000, prep_us=39999999)
        for c in final["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     frame_end_us=[39999999]*30, cost_us=[39999999]*4, prefix16_us=[39999999]*4)
        terminal = len(raw([final]))
        self.assertLess(terminal, 1200)
        self.assertLessEqual(terminal + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
