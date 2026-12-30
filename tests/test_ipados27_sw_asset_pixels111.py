# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v9 pixel streams with the fixed asset precheck. No media or system calls."""
from pathlib import Path
import runpy
import unittest


V8 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel110.py")))
WIRE, raw, parse, pixels_to_wire = (V8[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))


def as_asset_pixels(rows):
    rows[0]["step"] = "pxasset"
    rows[-1]["version"] = 9
    return rows


def sample(*, status="ok", frames=16, pending=False):
    """For an interruption, keep exactly the prefix ending at the first ready marker."""
    if status == "interrupted":
        rows = sample()
        return rows[:1+next(i for i, r in enumerate(rows) if r.get("step") == "ready")]
    return as_asset_pixels(V8["sample"](status=status, frames=frames, pending=pending))


def avc_partial(frames, *, pending=False, status="timeout"):
    return as_asset_pixels(V8["avc_partial"](frames, pending=pending, status=status))


class AssetPixels111(unittest.TestCase):
    def accept(self, rows):
        parsed = parse(raw(rows))
        clips = [pixels_to_wire(c) for c in parsed["clips"]]
        self.assertEqual(dict(parsed, clips=clips), dict(rows[-1], progress=rows[:-1]))
        self.assertNotIn("prep_us", parsed)
        return parsed

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_preflight_failure_is_gated_and_has_no_decoder_activity(self):
        rows = sample(status="asset_error")
        self.accept(rows)
        first, gate, terminal = rows
        self.assertEqual([first["step"], gate["step"]], ["pxasset", "gate"])
        self.reject([first, terminal])
        self.reject([first, gate, sample()[2], terminal])
        self.reject([*sample(status="interrupted"), terminal])
        self.reject([first, gate, dict(terminal, status="url_error")])
        self.reject([first, gate, dict(terminal, ok=True)])
        self.reject([first, gate, dict(terminal, prep_us=0)])
        self.reject([first, gate, dict(terminal, cpu_mc=66000)])
        self.reject([*sample()[:-1], terminal])
        for i in (0, 1):
            for field, value in (("stage", "alloc"), ("elapsed_us", 1), ("checked", 3110400),
                                 ("crc32", 1), ("rgb_crc32", 1), ("ends36", "00001"), ("rgb36", "00002")):
                bad = sample(status="asset_error")
                bad[-1]["clips"][i][field] = value
                self.reject(bad)
        for status in ("library", "thermal", "snapshot"):
            self.accept(sample(status=status))
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 85000)):
            start, _, terminal = sample(status=status)
            terminal.update(t=t, cpu_mc=cpu)
            self.accept([start, terminal])

    def test_marker_is_not_a_terminal_or_a_color_result(self):
        rows = sample()
        self.accept(rows)
        ready = sample(status="interrupted")
        self.assertEqual(ready[-1]["step"], "ready")
        self.assertEqual(ready[-1]["n"], 0)
        for n in range(1, len(rows)):
            report = parse(raw(rows[:n]))
            self.assertEqual((report["version"], report["status"], report["ok"], report["clips"]),
                             (9, "interrupted", False, []))
            self.assertEqual(report["progress"], rows[:n])
            for key in ("rgb_crc32", "prep_us", "cores"):
                self.assertNotIn(key, report)
        self.reject([*ready, rows[-1]])
        self.reject(rows[-1:])
        self.reject(rows[1:])
        self.reject([*rows[:10], *rows[11:]])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        for j, change in ((1, dict(cpu_mc=80000)), (5, dict(retry=True)), (6, dict(step="mark")),
                          (10, dict(crc32=1)), (13, dict(n=29)), (18, dict(us=1524702))):
            bad = sample()
            bad[j].update(change)
            self.reject(bad)

    def test_v8_pixel_results_are_preserved_for_partial_streams(self):
        # Compare both wire versions after stripping only the new selector.
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for status in ("timeout", "decode"):
                    for rows in (sample(status=status, frames=n, pending=pending),
                                 avc_partial(n, status=status, pending=pending)):
                        newer = self.accept(rows)
                        older = parse(raw([dict(rows[0], step="pixels"), *rows[1:-1],
                                           dict(rows[-1], version=8)]))
                        self.assertEqual(newer["clips"], older["clips"])
                        self.assertEqual(newer["status"], older["status"])
        for status in ("thermal", "snapshot"):
            self.accept(avc_partial(1, status=status, pending=True))
        for field in ("crc32", "rgb_crc32"):
            rows = sample(status="timeout", frames=16, pending=True)
            rows[-1]["clips"][1][field] ^= 1
            self.reject(rows)
        rows = sample()
        c = rows[-1]["clips"][1]
        c.update(rgb36=c["rgb36"][:-5], rgb_crc32=V8["RGB_PREFIX"][1][29])
        self.reject(rows)
        c["stage"] = "rgba"
        self.reject(rows)
        rows[-1].update(ok=False, status="decode")
        self.accept(rows)

    def test_gate_to_done_deadline_includes_preflight(self):
        for status in ("ok", "decode"):
            rows = sample(status=status)
            # Move all decoder work later without changing the gate,
            # individual clip times or any relative frame interval.
            shift = 1500000 - (rows[-2]["us"] - rows[1]["us"])
            for m in rows[2:-1]:
                m["us"] += shift
            self.accept(rows)  # independent floors can differ by 1500000 us
            for m in rows[2:-1]:
                m["us"] += 1
            self.reject(rows)

    def test_versions_modes_and_platforms(self):
        for status in ("ok", "asset_error", "library"):
            rows = sample(status=status)
            for first in ("parts", "pixels", "asset", "cost", "cores", "color", "spans", "url", "hevc1"):
                self.reject([dict(rows[0], step=first), *rows[1:]])
            for v in (3, 7, 8, 9.0, True, 10):
                self.reject([*rows[:-1], dict(rows[-1], version=v)])
            for key in ("prep_us", "cores", "asset"):
                self.reject([*rows[:-1], dict(rows[-1], **{key: None})])
            for m in rows[:-1]:
                m.update(p="macos", t=0, cpu_mc=0)
            rows[-1].update(platform="macos", t=0, cpu_mc=0)
            self.reject(rows)
            self.assertEqual(WIRE["_validate_progress"](raw(rows), host=True)["status"], status)
        self.reject(V8["sample"](status="asset_error"))
        for key in ("rgba", "prefix16_us", "cost_us", "frame_end_us", "rgb_end_us"):
            rows = sample()
            rows[-1]["clips"][0][key] = None
            self.reject(rows)

    def test_no_change_in_line_limits_or_duplicate_policy(self):
        rows = sample()
        for i, limit in ((0, 108), (4, 156), (23, 1200)):
            body = raw([rows[i]])[:-1].ljust(limit-2) + b"\n"
            left, right = raw(rows[:i]), raw(rows[i+1:])
            self.assertTrue(parse(left + body + right)["ok"])
            with self.assertRaises(ValueError):
                parse(left + b" " + body + right)
        for key in (b'"step":', b'"ends36":', b'"rgb36":', b'"rgb_crc32":'):
            with self.assertRaises(ValueError):
                parse(raw(rows).replace(key, key+b"null,"+key, 1))
        # Combine incompatible maximum widths for a conservative envelope.
        terminal = rows[-1]
        terminal.update(status="asset_error", ok=False, cpu_mc=150000)
        for c in terminal["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     rgb_crc32=2**32-1, ends36="ntc73"*30, rgb36="ntc73"*30)
        final = len(raw([terminal]))
        self.assertLess(final, 1200)
        self.assertLessEqual(final + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
