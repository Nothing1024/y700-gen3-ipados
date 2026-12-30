# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v11 software pixel maps. Synthetic progress and terminals only."""
from pathlib import Path
import runpy
import unittest


V10 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_qos112.py")))
WIRE, raw, parse, pixels_to_wire = (V10[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))


def as_pixel_map(rows, user):
    rows[0]["step"] = "pxmove" if user else "pxstay"
    if "version" in rows[-1]:
        parts = []
        for i, c in enumerate(rows[-1]["clips"]):
            n = len(c["rgb36"]) // 5
            pattern = "76543?210" if i else "01234567?"
            parts.append((pattern * 4)[:n].ljust(30, "."))
        rows[-1].update(version=11, core="".join(parts))
    return rows


def sample(*, user=False, status="ok", frames=16, pending=False):
    """Interrupt at ready, or optionally leave the last HEVC image pending on a stop."""
    return as_pixel_map(V10["sample"](user=user, status=status, frames=frames, pending=pending), user)


def avc_partial(frames, *, user=False, pending=False, status="timeout"):
    return as_pixel_map(V10["avc_partial"](frames, user=user, pending=pending, status=status), user)


class PixelMap113(unittest.TestCase):
    def accept(self, rows, host=False):
        data = raw(rows)
        report = WIRE["_validate_progress"](data, host=True) if host else parse(data)
        clips = [pixels_to_wire(c) for c in report["clips"]]
        self.assertEqual(dict(report, clips=clips), dict(rows[-1], progress=rows[:-1]))
        return report

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_core_map_shape_and_unavailable_samples(self):
        rows = sample()
        final = rows[-1]
        self.accept(rows)
        for ch in "01234567?":
            self.accept([*rows[:-1], dict(final, core=ch*60)])
        for value in (None, False, 1, 0.0, {}, list("0"*60), "", "0"*59, "0"*61, "."*60):
            self.reject([*rows[:-1], dict(final, core=value)])
        for i in range(60):
            bad = "?"*i + "." + "?"*(59-i)
            self.reject([*rows[:-1], dict(final, core=bad)])
        for ch in ("8", "9", "-", "x", " ", "\n", "\x00", "０", "？", "٠"):
            self.reject([*rows[:-1], dict(final, core="7"*29+ch+"?"*30)])
        # A failed endpoint query neither invalidates a frame sample nor
        # forces any relationship between the endpoint and the frame core.
        final["qos"][4:] = [-1] * 6
        self.accept(rows)

    def test_packed_pixels_and_v10_clocks_match_every_prefix(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for rows, index in ((avc_partial(n, pending=pending), 0),
                                    (sample(user=True, status="timeout", frames=n, pending=pending), 1)):
                    report = self.accept(rows)
                    new = report["clips"][index]
                    self.assertEqual((new["frames"], len(new["rgb_end_us"])), (n, n-int(pending)))
                    older = dict(rows[-1], version=10)
                    del older["core"]
                    step = "pxuser" if index else "pxkeep"
                    control = parse(raw([dict(rows[0], step=step), *rows[1:-1], older]))
                    self.assertEqual(control["clips"], report["clips"])
                    self.assertEqual(control["qos"], report["qos"])
                    core = report["core"]
                    count = n-int(pending)
                    self.assertEqual(core[index*30+count:index*30+30], "."*(30-count))
                    for pos, marker in ((count, "?"), (count, "0"), (count-1, ".")):
                        if 0 <= pos < 30:
                            j = index*30+pos
                            bad = core[:j]+marker+core[j+1:]
                            self.reject([*rows[:-1], dict(rows[-1], core=bad)])
        for status in ("snapshot", "thermal", "decode"):
            report = self.accept(avc_partial(1, user=True, pending=True, status=status))
            self.assertEqual(report["core"][:30], "."*30)
            self.assertEqual(report["core"][30:] == "."*30, status != "decode")
        for status in ("decode", "timeout"):
            rows = sample(user=True, status=status, frames=30, pending=True)
            report = self.accept(rows)
            self.assertEqual(report["core"][-1], ".")
            self.assertEqual(rows[-3]["n"], 30)  # the last YUV marker already went out
            self.reject([*rows[:-1], dict(rows[-1], core=report["core"][:-1]+"7")])

    def test_stops_before_work_cannot_claim_samples(self):
        for user in (False, True):
            for status in ("asset_error", "qos_error", "library", "timeout", "thermal", "snapshot"):
                start, gate, final = sample(user=user, status="qos_error")
                final["status"] = status
                report = self.accept([start, gate, final])
                self.assertEqual(report["qos"], V10["ABSENT"])
                self.assertEqual(report["core"], "."*60)
                for pos in (0, 29, 30, 59):
                    for marker in "0?":
                        self.reject([start, gate, dict(final, core="."*pos+marker+"."*(59-pos))])
                self.reject([start, gate, dict(final, qos=sample(user=user)[-1]["qos"])])
                self.reject([start, final])
            for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 82000)):
                start, _, final = sample(user=user, status=status)
                self.accept([start, dict(final, t=t, cpu_mc=cpu)])

    def test_all_interruptions_use_only_the_requested_mode(self):
        for user in (False, True):
            rows = sample(user=user)
            self.assertEqual(rows[0]["step"], "pxmove" if user else "pxstay")
            self.assertEqual(sample(user=user, status="interrupted"), rows[:6])
            for n in range(1, len(rows)):
                prefix = rows[:n]
                report = parse(raw(prefix))
                self.assertEqual((report["version"], report["status"], report["ok"], report["clips"]),
                                 (11, "interrupted", False, []))
                self.assertEqual(report["progress"], prefix)
                for name in ("core", "cores", "qos"):
                    self.assertNotIn(name, report)
                    self.reject([*prefix[:-1], dict(prefix[-1], **{name: None})])
                self.reject(rows[:n-1] + rows[n:])

    def test_versions_modes_and_terminal_required_fields(self):
        for user in (False, True):
            for status in ("ok", "qos_error", "asset_error", "timeout"):
                rows = sample(user=user, status=status, frames=29)
                old = V10["sample"](user=user, status=status, frames=29)
                self.accept(old)
                self.accept(rows)
                first, final = rows[0], rows[-1]
                self.reject([final])
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode"](raw([final]))
                for version in (*range(1, 11), 11.0, True, 12):
                    self.reject([*rows[:-1], dict(final, version=version)])
                for step in ("pxkeep", "pxuser", "pxasset", "pixels", "cores", "pxMove", "pxstay ", [], {}):
                    self.reject([dict(first, step=step), *rows[1:]])
                for extra in ("cores", "prep_us", "cpu", "pixel_map"):
                    self.reject([*rows[:-1], dict(final, **{extra: final["core"]})])
                self.reject([*old[:-1], dict(old[-1], core=final["core"])])
                self.reject([*rows[:-1], old[-1]])
                for missing in ("core", "qos"):
                    self.reject([*rows[:-1], {k: v for k, v in final.items() if k != missing}])
                for mark in rows[:-1]:
                    mark.update(p="macos", t=0, cpu_mc=0)
                final.update(platform="macos", t=0, cpu_mc=0)
                self.reject(rows)
                self.accept(rows, host=True)

    def test_class_restore_and_interval_limits(self):
        for user in (False, True):
            rows = sample(user=user)
            self.reject([dict(rows[0], step="pxstay" if user else "pxmove"), *rows[1:]])
            q = rows[-1]["qos"]
            q[:4] = [0, 0, 25, 9] if user else [0, 0, 0, 0]
            self.accept(rows)
            for pos, bad in ((0, False), (1, -1), (2, -1), (3, 0 if user else 9),
                             (4, rows[-1]["clips"][0]["elapsed_us"]+1), (6, 8), (9, True)):
                saved, q[pos] = q[pos], bad
                self.reject(rows)
                q[pos] = saved
            shift = 1500000 - (rows[-2]["us"] - rows[1]["us"])
            for m in rows[2:-1]:
                m["us"] += shift
            self.accept(rows)
            for m in rows[2:-1]:
                m["us"] += 1
            self.reject(rows)
        for key in ("crc32", "rgb_crc32"):
            rows = sample()
            rows[-1]["clips"][1][key] ^= 1
            self.reject(rows)
        for i, change in ((1, dict(cpu_mc=80000)), (4, dict(retry=True)), (18, dict(us=1524702))):
            rows = sample()
            rows[i].update(change)
            self.reject(rows)

    def test_wire_limits_and_widest_conservative_terminal(self):
        rows = sample()
        data = raw(rows)
        for invalid in (b"", b"\n", data[:-1], data+b"\n", data.replace(b'"core":', b'"core":null,"core":', 1)):
            with self.assertRaises(ValueError):
                parse(invalid)
        # Pad all 23 milestones and the terminal to their individual limits.
        def pad(row, width):
            return raw([row])[:-1].ljust(width-1) + b"\n"

        marks = b"".join(pad(m, 155 if "kib" in m else 107) for m in rows[:-1])
        self.assertEqual(len(marks), 8*155 + 15*107)
        self.assertTrue(parse(marks + pad(rows[-1], 1199))["ok"])
        with self.assertRaises(ValueError):
            parse(marks + pad(rows[-1], 1200))
        # Combine mutually exclusive maxima to overestimate compact wire sizes.
        terminal = rows[-1]
        terminal.update(status="asset_error", ok=False, cpu_mc=150000,
                        qos=[33, -15, 25, 33] + [39999999, -1, -1] * 2)
        for c in terminal["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     rgb_crc32=2**32-1, ends36="ntc73"*30, rgb36="ntc73"*30)
        width = len(raw([terminal]))
        self.assertEqual(width, 1194)
        self.assertLess(width, 1200)
        self.assertLessEqual(width + len(marks), 4096)


if __name__ == "__main__":
    unittest.main()
