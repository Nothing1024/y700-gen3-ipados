# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v6 software color records. No media, system queries or device access."""
from pathlib import Path
import runpy
import unittest


V5 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_cores95.py")))
WIRE, raw, parse = (V5[name] for name in ("WIRE", "raw", "parse"))
CRC = (0x96f3bfd6, 0x39f46def)
FAIL = ("input", "alloc", "guard", "pixels", "image")
HALT = ("snapshot", "thermal", "timeout")


def as_color(rows):
    """Change a fresh v5 synthetic stream to the v6 on-wire layout."""
    rows[0]["step"] = "color"
    rows[-1]["version"] = 6
    for i, clip in enumerate(rows[-1]["clips"]):
        clip["frame_end_hex"] = "".join(f"{v:07x}" for v in clip.pop("frame_end_us"))
        clip["rgba"] = ["ok", CRC[i], 500, 12345] if clip["frames"] else None
    return rows


def sample(*, status="ok", frames=16, color=None):
    """V6 fixture. Optional color failure during HEVC frame 1, before frame 2."""
    if color is None:
        return as_color(V5["sample"](status=status, frames=frames))
    rows = as_color(V5["sample"](status="timeout" if color == "timeout" else "decode", frames=1))
    final, clip = rows[-1], rows[-1]["clips"][1]
    if color in HALT:
        final["status"] = clip["stage"] = color
        clip["rgba"] = [color, 0, 0, -1]
    elif color in FAIL:
        clip["stage"] = "rgba"
        crc = CRC[1] if color == "image" else 1 if color == "pixels" else 0
        clip["rgba"] = [color, crc, 500, -1]
    else:
        raise ValueError("Unknown synthetic color outcome")
    return rows


def avc_failure(color="guard", *, halt_next=False):
    """A nonthermal AVC failure still permits the second clip under the usual gate."""
    head = sample()
    tail = sample(color="thermal") if halt_next else sample()
    final = tail[-1]
    first = sample(color=color)[-1]["clips"][1]
    first.update(codec=264, crc32=WIRE["HD_PREFIX"][0][1])
    if color == "image":
        first["rgba"][1] = CRC[0]
    final["clips"][0] = first
    final["cores"] = "0....." + final["cores"][6:]
    if not halt_next:
        final.update(status="decode", ok=False)
    markers = [m for m in head[:-1] if m["codec"] != 265 and m["n"] <= 1]
    end = next(m for m in head if m.get("step") == "done")
    shift = head[-1]["clips"][0]["elapsed_us"] - first["elapsed_us"]
    markers.append(dict(end, n=1, crc32=first["crc32"], us=end["us"]-shift))
    return markers + [dict(m, us=m["us"]-shift) for m in tail[:-1] if m["codec"] == 265] + [final]


class Color(unittest.TestCase):
    def accept(self, rows):
        parsed = parse(raw(rows))
        self.assertEqual(parsed["progress"], rows[:-1])
        packed = []
        for clip in parsed["clips"]:
            self.assertNotIn("frame_end_hex", clip)
            self.assertIsInstance(clip["frame_end_us"], list)
            packed.append(WIRE["color_to_wire"](clip))
            self.assertIn("frame_end_us", clip)
        self.assertEqual(dict(parsed, clips=packed), dict(rows[-1], progress=rows[:-1]))

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_all_frame_counts_and_prefixes(self):
        for n in range(31):
            for rows in (sample(status="timeout", frames=n), as_color(V5["avc_timeout"](n))):
                self.accept(rows)
                for index, c in enumerate(rows[-1]["clips"]):
                    self.assertEqual(c["rgba"] is None, not c["frames"])
                    self.assertEqual(len(c["frame_end_hex"]), 7*c["frames"])
                    saved = c["rgba"]
                    c["rgba"] = None if saved else ["ok", CRC[index], 1, -1]
                    self.reject(rows)
                    c["rgba"] = saved
        rows = sample()
        whole = parse(raw(rows))
        self.assertEqual(whole["clips"][0]["frame_end_us"], list(range(10000, 300001, 10000)))
        for n in range(1, len(rows)):
            cut = parse(raw(rows[:n]))
            self.assertEqual((cut["version"], cut["status"], cut["ok"], cut["clips"]),
                             (6, "interrupted", False, []))
            self.assertEqual(cut["progress"], rows[:n])
            for key in ("cores", "prep_us", "rgba"):
                self.assertNotIn(key, cut)

    def test_modes_gates_and_legacy_compatibility(self):
        for status in ("asset_error", "library", "snapshot", "thermal"):
            self.accept(sample(status=status))
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 85000)):
            first, _, final = sample(status=status)
            final.update(prep_us=None, t=t, cpu_mc=cpu)
            self.accept([first, final])
        new, old = sample(), V5["sample"]()
        self.assertEqual(parse(raw(old)), dict(old[-1], progress=old[:-1]))
        self.reject([new[0], *old[1:]])
        self.reject([old[0], *new[1:]])
        self.reject(new[-1:])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(new[-1:]))
        for key in ("frame_end_hex", "rgba"):
            rows = V5["sample"]()
            rows[-1]["clips"][0][key] = new[-1]["clips"][0][key]
            self.reject(rows)
            rows = sample()
            del rows[-1]["clips"][0][key]
            self.reject(rows)
        legacy = V5["sample"](status="decode", frames=1)
        legacy[-1]["clips"][1]["stage"] = "rgba"
        self.reject(legacy)
        for i, change in ((1, dict(cpu_mc=80000)), (5, dict(retry=True)), (6, dict(step="mark")),
                          (10, dict(crc32=1)), (-2, dict(us=2500001)), (-1, dict(prep_us=None)),
                          (-1, dict(cores="."*12)), (-1, dict(version=5)), (-1, dict(version=6.0))):
            rows = sample()
            rows[i].update(change)
            self.reject(rows)
        for m in new[:-1]:
            m.update(p="macos", t=0, cpu_mc=0)
        new[-1].update(platform="macos", t=0, cpu_mc=0)
        self.reject(new)
        self.assertTrue(WIRE["_validate_progress"](raw(new), host=True)["ok"])

    def test_only_lowercase_wire_and_normalized_replay(self):
        rows = sample()
        clip = rows[-1]["clips"][0]
        h = clip["frame_end_hex"]
        norm = parse(raw(rows))["clips"][0]
        for invalid in (None, False, [], 0, h.upper(), h[1:], h+"0", h[:-7], h[7:14]+h[7:],
                        *[t+h[7:] for t in ("0000000", "0000001", "2625a00", "fffffff", "+002710",
                                            "0x02710", "0_02710", " 002710", "０002710")]):
            clip["frame_end_hex"] = invalid
            self.reject(rows)
        clip["frame_end_hex"] = h
        clip["frame_end_us"] = norm["frame_end_us"]
        self.reject(rows)
        del clip["frame_end_hex"]
        self.reject(rows)
        for invalid in (None, [], clip["frame_end_us"][:-1], *([x]*30 for x in (1., True, -1, 0, 40000000))):
            with self.assertRaises(ValueError):
                WIRE["color_to_wire"](dict(norm, frame_end_us=invalid))
        with self.assertRaises(ValueError):
            WIRE["color_to_wire"](dict(norm, frame_end_hex=h))
        self.assertEqual(WIRE["color_to_wire"](dict(norm, frames=1, frame_end_us=[39999999]))["frame_end_hex"],
                         "26259ff")

    def test_rgba_success_shape_and_crc(self):
        for i in range(2):
            rows = sample()
            clip = rows[-1]["clips"][i]
            valid = clip["rgba"]
            for kib in (-1, 1, 2147483647):
                clip["rgba"] = ["ok", CRC[i], 1, kib]
                self.accept(rows)
            for invalid in (None, [], {}, valid[:3], valid + [0], "ok", *(
                    valid[:j]+[v]+valid[j+1:] for j in range(4)
                    for v in (None, True, [], {}, float(j), "0")),
                    ["ok", CRC[1-i], 1, 1], ["ok", CRC[i], 0, 1], ["ok", CRC[i], -1, 1],
                    *[["ok", CRC[i], 10, k] for k in (-2, 0, 2147483648)],
                    ["pixels", 0, 1, -1], ["thermal", 0, 0, -1]):
                clip["rgba"] = invalid
                self.reject(rows)

    def test_failed_color_before_second_frame(self):
        for step in FAIL:
            self.accept(avc_failure(step))
            self.accept(avc_failure(step, halt_next=True))
            rows = sample(color=step)
            self.accept(rows)
            clip = rows[-1]["clips"][1]
            crc = clip["rgba"][1]
            for bad in (-1, 2**32, CRC[1] if step != "image" else 0):
                clip["rgba"][1] = bad
                self.reject(rows)
            if step == "pixels":
                clip["rgba"][1] = 0
                self.accept(rows)
            clip["rgba"] = [step, crc, 0, -1]
            self.accept(rows)
            for key, value in (("stage", "count"), ("error", -1), ("rgba", [step, crc, 1, 1]),
                               ("rgba", ["ok", CRC[1], 1, -1]), ("rgba", ["unknown", 0, 0, -1])):
                changed = sample(color=step)
                changed[-1]["clips"][1][key] = value
                self.reject(changed)
            for frames in (0, 2, 30):
                changed = sample(status="decode", frames=frames)
                changed[-1]["clips"][1].update(stage="rgba", rgba=clip["rgba"] if frames else None)
                self.reject(changed)
        for halt in HALT:
            rows = sample(color=halt)
            self.accept(rows)
            self.reject([*rows[:-1], dict(rows[-1], status="decode")])
            clip = rows[-1]["clips"][1]
            for bad in ([halt, 0, 1, -1], [halt, 1, 0, -1], [halt, 0, 0, 1], ["guard", 0, 0, -1]):
                clip["rgba"] = bad
                self.reject(rows)
            # A later stop is compatible with a complete, published first image.
            clip["rgba"] = ["ok", CRC[1], 1, -1]
            self.accept(rows)

    def test_disjoint_cost_and_two_time_origins(self):
        # Frame 1 completes at 10000 us, frame 2 at 20000 us. Other
        # markers bound the common clip origin to at most start+200 us.
        rows = sample()
        first = rows[-1]["clips"][0]
        first["rgba"][2] = 10000
        rows[10]["us"] += 1
        self.accept(rows)
        rows[10]["us"] += 1
        self.reject(rows)
        rows[10]["us"] -= 2
        first["rgba"][2] += 1
        self.reject(rows)
        # A one-frame clip ends at 12000 us. Both progress marks use the
        # stream clock, so no carry is available between frame and done.
        rows = sample(color="image")
        last = rows[-1]["clips"][1]
        last["rgba"][2] = 2000
        rows[-3]["us"] = rows[-2]["us"] - 2000
        self.accept(rows)
        rows[-3]["us"] += 1
        self.reject(rows)
        rows[-3]["us"] -= 2
        last["rgba"][2] += 1
        self.reject(rows)
        rows = sample()
        c = rows[-1]["clips"][0]
        c["prefix16_us"] = [137500, 2000, 20000, 160000]
        c["cost_us"] = [278500, 3000, 20000, 302000]
        self.accept(rows)
        for k in ("prefix16_us", "cost_us"):
            c[k][0] += 1
            self.reject(rows)
            c[k][0] -= 1

    def test_stream_envelope_and_duplicate_keys(self):
        rows = sample()
        for j, limit in ((0,108), (4,156), (23,1200)):
            one = raw([rows[j]])[:-1].ljust(limit-2) + b"\n"
            left, right = raw(rows[:j]), raw(rows[j+1:])
            self.assertTrue(parse(left + one + right)["ok"])
            with self.assertRaises(ValueError):
                parse(left + b" " + one + right)
        for key in (b'"rgba":', b'"frame_end_hex":'):
            with self.assertRaises(ValueError):
                parse(raw(rows).replace(key, key+b"null,"+key, 1))
        # Conservative decimal widths only, not an attainable report.
        final = rows[-1]
        final.update(status="asset_error", ok=False, cpu_mc=150000, prep_us=39999999)
        for c in final["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     frame_end_hex="26259ff"*30, cost_us=[39999999]*4, prefix16_us=[39999999]*4,
                     rgba=["snapshot", 2**32-1, 39999999, 2147483647])
        terminal = len(raw([final]))
        self.assertLess(terminal, 1200)
        self.assertLessEqual(terminal + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
