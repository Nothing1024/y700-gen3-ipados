# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v12 HEVC-first streams with AVC-only first-packet observations."""
from pathlib import Path
import runpy
import unittest


V11 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_map113.py")))
WIRE, raw, parse, pixels_to_wire = (V11[k] for k in ("WIRE", "raw", "parse", "pixels_to_wire"))


def _reverse(hevc, avc, status):
    # Keep clip-local observations by codec, moving only their progress clocks.
    start, gate = hevc[:2]
    out = [dict(start, step="pxhevc"), gate]
    a, h = avc[-1], hevc[-1]
    clips = [a["clips"][0], h["clips"][1]]
    for rows, clip in ((hevc, clips[1]), (avc, clips[0])):
        steps = [m for m in rows[:-1] if m["codec"] == clip["codec"]]
        if steps:
            shift = out[-1]["us"] + (211000 if len(out) == 2 else 1000) - steps[0]["us"]
            out.extend(dict(m, us=m["us"]+shift) for m in steps)
    if status == "timeout" and len(out) > 2:
        shift = gate["us"] + 1500000 - out[-1]["us"]
        for m in out[2:]:
            m["us"] += shift
    q = h["qos"][:4] + a["qos"][4:7] + h["qos"][7:]
    return out + [dict(h, version=12, clips=clips, status=status, ok=status=="ok", qos=q,
                       core=a["core"][:30]+h["core"][30:])]


def sample(*, status="ok", frames=16, pending=False):
    """Second clip (AVC) timeout or decode failure. Interrupt at its ready mark."""
    if status == "interrupted":
        rows = sample()
        return rows[:1+next(i for i, r in enumerate(rows) if r.get("step") == "ready")]
    if status in ("timeout", "decode"):
        return _reverse(V11["sample"](user=True),
                        V11["avc_partial"](frames, user=True, pending=pending, status=status), status)
    rows = V11["sample"](user=True, status=status)
    return _reverse(rows, rows, status)


def hevc_partial(frames, *, pending=False, status="timeout"):
    """First clip halt skips AVC. An ordinary decode failure still attempts AVC."""
    if status not in ("timeout", "thermal", "snapshot", "decode"):
        raise ValueError("Invalid partial result")
    h = V11["sample"](user=True, status="decode", frames=frames, pending=pending)
    if status != "decode":
        h[-1]["clips"][1]["stage"] = status
    a = V11["sample"](user=True, status="ok" if status == "decode" else "library")
    return _reverse(h, a, status)


class PixelHEVC118(unittest.TestCase):
    def accept(self, rows, *, host=False):
        data = raw(rows)
        r = WIRE["_validate_progress"](data, host=True) if host else parse(data)
        clips = [pixels_to_wire(c) for c in r["clips"]]
        self.assertEqual(dict(r, clips=clips), dict(rows[-1], progress=rows[:-1]))
        return r

    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_reorder_only_not_report_slots(self):
        rows = sample()
        r = self.accept(rows)
        original = parse(raw(V11["sample"](user=True)))
        self.assertEqual((r["version"], r["progress"][0]["step"]), (12, "pxhevc"))
        for k in ("engine", "clips", "qos", "core"):
            self.assertEqual(r[k], original[k])
        self.assertEqual([c["codec"] for c in r["clips"]], [264, 265])
        self.assertEqual([m["codec"] for m in r["progress"]], [0]*2 + [265]*8 + [264]*13)
        for m in rows[:-1]:
            measured = m["step"] == "done" or m["step"] in ("buffer", "ready", "slice", "mark", "sent") or (
                m["codec"] == 264 and m["step"] == "send")
            self.assertEqual(("kib" in m, "retry" in m), (measured, measured))
            wrong = dict(m, retry=0, kib=[-1, -1])
            if measured:
                del wrong["kib"], wrong["retry"]
            self.reject([wrong if item is m else item for item in rows])
        self.reject([*rows[:-1], dict(rows[-1], clips=rows[-1]["clips"][::-1])])
        for mark in rows[:-1]:
            mark.update(p="macos", cpu_mc=0, t=0)
        rows[-1].update(platform="macos", cpu_mc=0, t=0)
        self.reject(rows)
        self.accept(rows, host=True)

    def test_stops_at_either_clip_and_all_source_and_image_prefixes(self):
        for n in range(31):
            for pending in ((False, True) if n else (False,)):
                for status in ("timeout", "thermal", "snapshot", "decode"):
                    rows = hevc_partial(n, pending=pending, status=status)
                    r = self.accept(rows)
                    self.assertEqual(r["clips"][0]["stage"], "ok" if status == "decode" else "skipped")
                    self.assertEqual(len(r["clips"][1]["rgb_end_us"]), n - pending)
                    avc = V11["avc_partial"](n, user=True, pending=pending, status=status)
                    r = self.accept(_reverse(V11["sample"](user=True), avc, status))
                    self.assertEqual(r["clips"][1]["stage"], "ok")
                    self.assertEqual(len(r["clips"][0]["rgb_end_us"]), n - pending)
        for i, rows in enumerate((sample(status="timeout", frames=10, pending=True),
                                   hevc_partial(10, pending=True))):
            terminal = rows[-1]
            self.assertEqual(terminal["core"][i*30+9], ".")
            self.assertEqual(rows[-3]["n"], 10)  # last YUV checkpoint, no tenth RGBA image
            core, q = terminal["core"], terminal["qos"]
            self.reject([*rows[:-1], dict(terminal, core=core[30:]+core[:30])])
            self.reject([*rows[:-1], dict(terminal, qos=q[:4]+q[7:]+q[4:7])])
            for k in ("crc32", "rgb_crc32"):
                terminal["clips"][i][k] ^= 1
                self.reject(rows)
                terminal["clips"][i][k] ^= 1
        # HALT stops future work. No such stop may have a second active decoder.
        rows = hevc_partial(12, status="decode")
        rows[-1]["status"] = rows[-1]["clips"][1]["stage"] = "timeout"
        self.reject(rows)
        # Running out of time immediately after the first completed clip.
        rows = hevc_partial(30)
        rows[-1]["clips"][1]["stage"] = "ok"
        self.accept(rows)
        rows[-1]["status"] = "decode"
        self.reject(rows)

    def test_first_hevc_errors_and_second_avc_observer(self):
        # A first HEVC send failure has no dedicated allocation or reject step.
        rows = hevc_partial(0, status="decode")
        rows[-1]["clips"][1].update(stage="send", error=-1)
        rows = [m for m in rows if m.get("codec") != 265 or m["step"] != "receive"]
        self.accept(rows)
        self.reject([*rows[:4], dict(rows[4], step="reject"), *rows[4:]])
        self.reject([*rows[:4], dict(rows[4], step="buffer"), *rows[4:]])
        rows[-1]["clips"][1].update(stage="open")
        self.accept(rows[:3]+rows[4:])
        self.reject(rows)
        # AVC may reject before allocation, after denial, or during any part.
        for observed in ((), ("buffer", "denied"), ("buffer", "ready"),
                         ("buffer", "ready", "slice"), ("buffer", "ready", "slice", "mark")):
            rows = sample(status="decode", frames=0)
            terminal = rows[-1]
            terminal["clips"][0].update(stage="send", error=-1)
            steps = [dict(rows[12+i], step=step) for i, step in enumerate((*observed, "reject"))]
            result = rows[:12]+steps+rows[-2:]
            self.accept(result)
            terminal["clips"][0].update(stage="timeout", error=0)
            terminal["status"] = "timeout"
            self.reject(result)  # rejected AVC send cannot be relabelled a timeout
        rows = sample()
        rows[9]["retry"] = 1
        self.reject(rows)  # the HEVC done mark consumes the shared retry
        for m in rows[10:-1]:
            if "retry" in m:
                m["retry"] = 1
        self.accept(rows)
        for bad in (True, -1, 2, 1.0):
            self.reject([*rows[:9], dict(rows[9], retry=bad), *rows[10:]])

    def test_progress_is_never_a_terminal(self):
        rows = sample()
        self.assertEqual(sample(status="interrupted"), rows[:14])
        for n in range(1, len(rows)):
            r = parse(raw(rows[:n]))
            self.assertEqual((r["version"], r["status"], r["ok"], r["clips"]),
                             (12, "interrupted", False, []))
            self.assertEqual(r["progress"], rows[:n])
            self.assertNotIn("qos", r)
            self.assertNotIn("core", r)
            self.reject(rows[:n-1]+rows[n:])  # dropped mark inside a complete stream
            self.reject(rows[:n]+[rows[n-1]])
        for first in ("pxmove", "pxstay", "pxuser", "hevc1", "pxasset", "pixels", "pxHEVC", [], {}):
            self.reject([dict(rows[0], step=first), *rows[1:]])
        for version in (*range(1, 12), True, 12.0, 13):
            self.reject([*rows[:-1], dict(rows[-1], version=version)])
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(rows[-1:]))
        prior = V11["sample"](user=True)
        self.reject([rows[0], *prior[1:-1], rows[-1]])
        self.reject([*rows[:-1], prior[-1]])
        self.reject([*prior[:-1], rows[-1]])

    def test_preflight_and_priority(self):
        for status in ("library", "qos_error", "asset_error", "thermal", "snapshot"):
            start, gate, terminal = rows = sample(status=status)
            self.accept(rows)
            self.assertEqual(terminal["core"], "."*60)
            self.assertEqual(terminal["qos"], [-1, 0]+[-1]*8)
            self.reject([start, terminal])
            self.reject([start, gate, sample()[2], terminal])
            self.reject([start, gate, dict(terminal, status="url_error")])
            self.reject([start, gate, dict(terminal, qos=sample()[-1]["qos"])])
            self.reject([start, gate, dict(terminal, core="."*30+"?"*30)])
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 83000)):
            first, _, final = sample(status=status)
            self.accept([first, dict(final, t=t, cpu_mc=cpu)])
        rows = sample()
        for trans in ([0, 0, 25, 9], [9, -15, 25, 9], [25, 0, 25, 25], [33, 0, 25, 33]):
            rows[-1]["qos"][:4] = trans
            self.accept(rows)
        for trans in ([0, 0, 25, 0], [9, -16, 25, 9], [21, 0, 21, 21], [21, 0, 25, True]):
            rows[-1]["qos"][:4] = trans
            self.reject(rows)

    def test_legacy_hevc1_still_observes_hevc_only(self):
        v3 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_asset85.py")))
        fixture = v3["sample"](mode="hevc1")
        rows = [m for m in fixture[:-1] if m["step"] not in ("slice", "mark")]
        for m in rows[2:]:
            m["codec"] = 529 - m["codec"]
            m["crc32"] = WIRE["HD_PREFIX"][m["codec"]-264][m["n"]]
            m.pop("retry", None)
        self.assertEqual(parse(raw(rows+[fixture[-1]])), dict(fixture[-1], progress=rows))
        self.assertEqual([m["codec"] for m in rows if "kib" in m], [265]*5+[264])
        for n in range(1, len(rows)+1):
            self.assertEqual(parse(raw(rows[:n]))["version"], 3)
        self.reject([dict(rows[0], step="pxhevc"), *rows[1:]])
        self.reject([*rows, sample()[-1]])
        self.reject([*sample()[:-1], fixture[-1]])

    def test_both_clocks_and_wire_limits(self):
        rows = sample()
        for idx in (5, 18):
            self.reject([*rows[:idx], dict(rows[idx], us=rows[idx-1]["us"]), *rows[idx+1:]])
            self.reject([*rows[:idx], dict(rows[idx], us=rows[idx]["us"]+2000), *rows[idx+1:]])
        for m in rows[10:-1]:
            m["us"] -= 700
        self.accept(rows)  # the first AVC checkpoint could just fit
        for m in rows[10:-1]:
            m["us"] -= 1
        self.reject(rows)  # second clip would have to start before HEVC done
        rows = sample()
        shift = 1500000 - (rows[-2]["us"]-rows[1]["us"])
        for m in rows[2:-1]:
            m["us"] += shift
        self.accept(rows)
        for m in rows[2:-1]:
            m["us"] += 1
        self.reject(rows)
        rows = sample()
        data = raw(rows)
        for invalid in (b"", b"\n", data[:-1], data+b"\n", data.replace(b'"core":', b'"core":null,"core":')):
            with self.assertRaises(ValueError):
                parse(invalid)

        def pad(m, n):
            return raw([m])[:-1].ljust(n-1) + b"\n"

        marks = b"".join(pad(m, 155 if "kib" in m else 107) for m in rows[:-1])
        self.assertEqual(len(marks), 8*155+15*107)
        widest = marks + pad(rows[-1], 1199)
        self.assertEqual(len(widest), 4044)
        self.assertTrue(parse(widest)["ok"])
        for invalid in (b" "+widest, marks+pad(rows[-1], 1200), data.ljust(4096)+b"\n"):
            with self.assertRaises(ValueError):
                parse(invalid)


if __name__ == "__main__":
    unittest.main()
