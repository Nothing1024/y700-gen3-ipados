# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v10 thread observations for the fixed asset and software image pass."""
from pathlib import Path
import runpy
import unittest


V9 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_asset_pixels111.py")))
WIRE, raw, parse, pixels_to_wire = (V9[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))
ABSENT = [-1, 0] + [-1] * 8


def as_pixel_qos(rows, user):
    rows[0]["step"] = "pxuser" if user else "pxkeep"
    if "version" in rows[-1]:
        terminal = rows[-1]
        q = [21, 0, 25 if user else 21, 21]
        for i, c in enumerate(terminal["clips"]):
            q += [-1] * 3 if c["stage"] == "skipped" else [c["elapsed_us"] * 3 // 4, 2+i, 5+i]
        absent = all(c["stage"] == "skipped" for c in terminal["clips"])
        terminal.update(version=10, qos=ABSENT.copy() if absent else q)
    return rows


def sample(*, user=False, status="ok", frames=16, pending=False):
    """Interrupted ends at ready. A timeout can leave the last HEVC image pending."""
    return as_pixel_qos(V9["sample"](status=status, frames=frames, pending=pending), user)


def avc_partial(frames, *, user=False, pending=False, status="timeout"):
    return as_pixel_qos(V9["avc_partial"](frames, pending=pending, status=status), user)


class PixelQoS112(unittest.TestCase):
    def accept(self, rows, host=False):
        data = raw(rows)
        r = WIRE["_validate_progress"](data, host=True) if host else parse(data)
        clips = [pixels_to_wire(c) for c in r["clips"]]
        self.assertEqual(dict(r, clips=clips), dict(rows[-1], progress=rows[:-1]))
        return r

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_thread_class_readback_and_restore(self):
        for user in (False, True):
            for original in (0, 9, 17, 21, 25, 33):
                for relative in ((0,) if original == 0 else (-15, -1, 0)):
                    rows = sample(user=user)
                    q = rows[-1]["qos"]
                    q[:4] = [original, relative, 25 if user else original, original or (9 if user else 0)]
                    self.accept(rows)
                    for j, value in ((1, -16), (1, 1), (2, -1), (3, -1)):
                        saved, q[j] = q[j], value
                        self.reject(rows)
                        q[j] = saved
                    if original == 0:
                        q[1] = -1
                        self.reject(rows)
                        q[1], q[3] = 0, 0 if user else 9
                        self.reject(rows)
            for original in (-1, 1, 8, 10, 16, 20, 24, 26, 32, 34):
                rows = sample(user=user)
                rows[-1]["qos"][:4] = [original, 0, 25 if user else original, original]
                self.reject(rows)
            # These rows start at 21. The other mode would give different readbacks.
            rows = sample(user=user)
            self.reject([dict(rows[0], step="pxkeep" if user else "pxuser"), *rows[1:]])

    def test_strict_vector_and_clip_observations(self):
        rows = sample()
        final = rows[-1]
        q = final["qos"]
        for invalid in (None, 0, "[]", {}, [], q[:-1], q + [-1], ABSENT):
            self.reject([*rows[:-1], dict(final, qos=invalid)])
        for j in range(len(q)):
            for invalid in (None, True, False, float(q[j]), str(q[j]), [], {}):
                self.reject([*rows[:-1], dict(final, qos=q[:j]+[invalid]+q[j+1:])])
        for i, base in enumerate((4, 7)):
            maximum = final["clips"][i]["elapsed_us"]
            for vector in ([-1, -1, -1], [0, 7, 0], [maximum, 0, -1], [-1, -1, 7]):
                q[base:base+3] = vector
                self.accept(rows)
            for vector in ([-2, 0, 0], [maximum+1, 0, 0], [0, -2, 7], [0, 7, -2], [0, 8, -1], [0, -1, 8]):
                q[base:base+3] = vector
                self.reject(rows)
            q[base:base+3] = [-1] * 3
        self.accept(rows)  # Endpoints and CPU can all be unavailable after work.
        for j in range(7, 10):
            partial = avc_partial(0)
            partial[-1]["qos"][j] = 0
            self.reject(partial)
        # A decoder can begin and halt before producing any frames.
        partial = avc_partial(0)
        self.accept(partial)
        partial[-1]["qos"] = ABSENT
        self.reject(partial)

    def test_preflight_gate_and_absent_observations(self):
        for user in (False, True):
            for status in ("library", "qos_error", "asset_error", "snapshot", "thermal", "timeout"):
                start, gate, final = sample(user=user, status="qos_error")
                final["status"] = status
                self.assertEqual(self.accept([start, gate, final])["qos"], ABSENT)
                for j in range(10):
                    altered = ABSENT.copy()
                    altered[j] = -1 if j == 1 else 0
                    self.reject([start, gate, dict(final, qos=altered)])
                self.reject([start, gate, dict(final, qos=sample()[-1]["qos"])])
                self.reject([start, gate, dict(final, ok=True)])
                self.reject([start, gate, dict(final, status="url_error")])
                self.reject([start, gate, sample()[2], final])
                self.reject([start, final])
            for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 80000)):
                start, _, final = sample(user=user, status=status)
                final.update(t=t, cpu_mc=cpu)
                self.accept([start, final])
                self.reject([start, dict(final, status="qos_error")])
            for rows in (sample(user=user), avc_partial(1, user=user), sample(user=user, status="decode")):
                self.reject([*rows[:-1], dict(rows[-1], status="qos_error", ok=False)])

    def test_every_prefix_requires_declared_mode_and_no_cpu_claim(self):
        for user in (False, True):
            rows = sample(user=user)
            self.assertEqual(len(rows), 24)
            self.assertEqual(rows[0]["step"], "pxuser" if user else "pxkeep")
            for length in range(1, len(rows)):
                report = parse(raw(rows[:length]))
                self.assertEqual((report["version"], report["status"], report["ok"], report["clips"]),
                                 (10, "interrupted", False, []))
                self.assertEqual(report["progress"], rows[:length])
                self.assertNotIn("qos", report)
                self.reject([*rows[:length-1], dict(rows[length-1], qos=ABSENT)])
            self.assertEqual(sample(user=user, status="interrupted"), rows[:6])
            self.reject([*rows[:6], rows[-1]])
            for j in range(len(rows)-1):
                self.reject(rows[:j] + rows[j+1:])
            data = raw(rows)
            for invalid in (b"", b"\n", data[:-1], data + b"\n", raw([rows[0]]) + data,
                            data.replace(b'"qos":', b'"qos":null,"qos":', 1),
                            data.replace(b'"qos":', b'"qos":false,"qos":', 1),
                            data.replace(b'"step":', b'"step":"pxasset","step":', 1)):
                with self.assertRaises(ValueError):
                    parse(invalid)

    def test_no_downgrade_or_undeclared_qos(self):
        for status in ("ok", "asset_error", "qos_error"):
            rows = sample(status=status)
            first, terminal = rows[0], rows[-1]
            for version in (*range(1, 10), 10.0, True, 11):
                self.reject([*rows[:-1], dict(terminal, version=version)])
            for step in ("start", "parts", "asset", "url", "pixels", "pxasset", "spans", "pxUser", None):
                self.reject([dict(first, step=step), *rows[1:]])
            for field in ("prep_us", "cores", "pixel_user", "q", "progress"):
                self.reject([*rows[:-1], dict(terminal, **{field: None})])
            self.reject([terminal])
            with self.assertRaises(ValueError):
                WIRE["parse_swdecode"](raw([terminal]))
            del terminal["qos"]
            self.reject(rows)
            self.reject([*rows[:-1], dict(terminal, version=9)])
        for v in (V9, V9["V8"]):
            rows = v["sample"]()
            self.accept(rows)
            self.reject([*rows[:-1], dict(rows[-1], qos=sample()[-1]["qos"])])
            self.reject(v["sample"](status="qos_error"))
            self.reject([dict(rows[0], step="pxuser"), *rows[1:]])

    def test_single_line_v1_and_v2_still_exclude_v10(self):
        for version in (1, 2):
            clips = [dict(codec=264+i, stage="ok", error=0, frames=30, checked=41472000,
                          crc32=crc, elapsed_us=31000) for i, crc in enumerate(WIRE["CRC"])]
            row = dict(platform="ipados", version=version, engine=WIRE["ENGINES"][version],
                       t=45, cpu_mc=70000, ok=True, status="ok", clips=clips)
            self.assertEqual(WIRE["parse_swdecode"](raw([row])), row)
            for bad in (dict(row, qos=ABSENT), dict(row, version=10),
                        dict(row, status="qos_error", ok=False)):
                with self.assertRaises(ValueError):
                    WIRE["parse_swdecode"](raw([bad]))

    def test_partial_clocks_and_checksums_match_v9(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for rows in (avc_partial(n, pending=pending),
                             sample(user=True, status="timeout", frames=n, pending=pending)):
                    report = self.accept(rows)
                    legacy = dict(rows[-1], version=9)
                    del legacy["qos"]
                    control = parse(raw([dict(rows[0], step="pxasset"), *rows[1:-1], legacy]))
                    self.assertEqual(report["clips"], control["clips"])
        for status in ("decode", "thermal", "snapshot"):
            self.accept(avc_partial(1, pending=True, status=status))
        rows = sample(user=True, status="timeout", frames=29, pending=True)
        c = self.accept(rows)["clips"][1]
        self.assertEqual((c["frames"], len(c["rgb_end_us"])), (29, 28))
        for key in ("crc32", "rgb_crc32"):
            rows[-1]["clips"][1][key] ^= 1
            self.reject(rows)
            rows[-1]["clips"][1][key] ^= 1
        for key in ("ends36", "rgb36"):
            bad = sample()
            c = bad[-1]["clips"][0]
            c[key] = c[key][:-1] + "Z"
            self.reject(bad)
        rows = sample()
        c = rows[-1]["clips"][0]
        c["rgb36"] = c["ends36"]
        self.reject(rows)

    def test_gate_includes_asset_and_thread_setup(self):
        for status in ("ok", "decode"):
            rows = sample(status=status)
            shift = 1500000 - (rows[-2]["us"] - rows[1]["us"])
            for m in rows[2:-1]:
                m["us"] += shift
            self.accept(rows)  # Independent floored times can differ by exactly the budget.
            for m in rows[2:-1]:
                m["us"] += 1
            self.reject(rows)
        for i, fields in ((1, dict(cpu_mc=80000)), (4, dict(retry=True)), (5, dict(us=40000000)),
                          (10, dict(us=1202000)), (11, dict(n=9)), (18, dict(us=1524702))):
            rows = sample()
            rows[i].update(fields)
            self.reject(rows)
        for user in (False, True):
            for status in ("ok", "timeout", "qos_error", "asset_error"):
                rows = sample(status=status, user=user)
                for m in rows[:-1]:
                    m.update(p="macos", t=0, cpu_mc=0)
                rows[-1].update(platform="macos", t=0, cpu_mc=0)
                self.reject(rows)
                self.accept(rows, host=True)

    def test_line_caps_and_conservative_full_width(self):
        rows = sample()
        for i, limit in ((0, 108), (4, 156), (23, 1200)):
            body = raw([rows[i]])[:-1].ljust(limit-2) + b"\n"
            prefix, suffix = raw(rows[:i]), raw(rows[i+1:])
            self.assertTrue(parse(prefix + body + suffix)["ok"])
            with self.assertRaises(ValueError):
                parse(prefix + b" " + body + suffix)
        # Independent worst widths deliberately combine mutually exclusive states.
        terminal = rows[-1]
        terminal.update(status="asset_error", ok=False, cpu_mc=150000,
                        qos=[33, -15, 25, 33] + [39999999, -1, -1] * 2)
        for c in terminal["clips"]:
            c.update(stage="snapshot", error=-(2**31), crc32=2**32-1, elapsed_us=39999999,
                     rgb_crc32=2**32-1, ends36="ntc73"*30, rgb36="ntc73"*30)
        width = len(raw([terminal]))
        self.assertEqual(width, 1124)
        self.assertLess(width, 1200)
        self.assertLessEqual(width + 8*155 + 15*107, 4096)


if __name__ == "__main__":
    unittest.main()
