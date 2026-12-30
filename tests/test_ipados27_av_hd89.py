# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure Python slot-zero wire replay. No media, external files, frameworks or device."""
import json
from pathlib import Path
import runpy
import unittest
import zlib


P = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/tb321fu-av27/protocol.py"))
parse = P["parse_av"]


def wire(report):
    return json.dumps(report, separators=(",", ":")).encode("ascii") + b"\n"


def result(stage="ok", n=30, **changes):
    crcs = list(P["HD_CRC"][:n])
    r = dict(slot=0, codec=264, width=1920, height=1080, stage=stage, error=0,
             mp4_verified_bytes=116251, single_video_no_audio=True, completed=True,
             frames=n, empty_markers=0, nv12_bytes=n*3110400, pts_match=n, pts_absent=0,
             dts_match=n, dts_absent=0, duration_match=n, duration_invalid=0,
             strict_timing=int(n == 30), last_duration=[1000, 30000] if n else None,
             crc_match=n, crc=crcs, all=P["_hd_total"](crcs), setup_us=12829, start_us=89647,
             first_image_us=93331 if n else 0, copy_us=9197, verify_us=7567 if n else 0,
             reader_to_eof_us=106462, luma_verified=stage in ("ok", "decoded_pts"))
    if stage == "decoded_pts":
        r.update(dts_match=0, dts_absent=n, duration_match=0, duration_invalid=n,
                 strict_timing=0, last_duration=None)
    r.update(changes)
    return r


def packet(row=None, **changes):
    status = row["stage"] if row and row.get("stage") in ("ok", "decoded_pts") else "reader"
    r = dict(platform="ipados", version=8, status=status, ok=status == "ok",
             t=45, cpu_mc=69000, results=[] if row is None else [row])
    r.update(changes)
    return r


class AVHD(unittest.TestCase):
    def good(self, row=None, **changes):
        r = packet(row, **changes)
        self.assertEqual(parse(wire(r)), r)

    def bad(self, row=None, **changes):
        with self.assertRaises(ValueError):
            parse(wire(packet(row, **changes)))

    def test_full_and_partial_metadata(self):
        self.good(result())
        self.good(result(last_duration=[1, 30]))
        self.good(result("decoded_pts"))
        self.good(result("decoded_pts", dts_match=30, dts_absent=0, duration_match=29, duration_invalid=1))
        self.good(result("decoded_pts", dts_match=29, dts_absent=1, duration_match=30,
                         duration_invalid=0, last_duration=[2, 60]))
        for stage in ("ok", "decoded_pts"):
            self.bad(result(stage, luma_verified=False))
            self.bad(result(stage, strict_timing=stage == "ok"))
            self.bad(result(stage), status="reader", ok=False)
            self.bad(result(stage), ok=stage != "ok")
            self.bad(result(stage, completed=False))
            for k in ("setup_us", "first_image_us", "verify_us", "reader_to_eof_us"):
                self.bad(result(stage, **{k: 0}))
        self.bad(result("decoded_pts", duration_invalid=0, duration_match=30))
        self.bad(result(last_duration=[1, 29]))
        for last in ([0, 0], [1, -30], [True, 30], [1 << 63, 30], [1, 1 << 31], [], None):
            self.bad(result(last_duration=last))

    def test_crc_of_actual_frames_not_just_count(self):
        self.assertEqual(P["_hd_total"](P["HD_CRC"]), 0xc23d2372)
        block = bytes(3110400)
        first = zlib.crc32(block)
        self.assertEqual(P["_hd_total"]([first, first]), zlib.crc32(block, first))
        self.good(result("count", 2, crc=[first, first], all=zlib.crc32(block, first), crc_match=0))
        crcs = list(P["HD_CRC"])
        crcs[-1] ^= 1
        self.good(result("crc", crc=crcs, crc_match=29, all=0xc23d2373))
        self.bad(result("crc", crc=crcs, crc_match=29))
        self.bad(result("crc", crc=crcs, all=0xc23d2373))
        self.bad(result("crc"))
        self.bad(result(crc=crcs, crc_match=29, all=0xc23d2373))
        self.bad(result("count", 1, all=0))
        self.bad(result("count", 1, crc=[True]))
        self.bad(result("count", 1, crc=[-1]))
        self.bad(result("count", 1, crc=[2**32]))

    def test_completed_stage_precedence(self):
        self.good(result("count", 0, empty_markers=38, verify_us=100))
        self.good(result("count", 0))
        self.good(result("count", 29, pts_match=0, pts_absent=29))
        self.good(result("pts", strict_timing=0, pts_match=29, pts_absent=1, dts_match=29))
        self.good(result("dts", strict_timing=0, dts_match=29))
        self.good(result("duration", strict_timing=0, duration_match=29, last_duration=[1, 31]))
        self.good(result("duration", strict_timing=0, duration_match=28, duration_invalid=1, last_duration=None))
        for stage in ("count", "pts", "dts", "duration", "read"):
            self.bad(result(stage))
        self.bad(result("count", 0, empty_markers=39))
        self.bad(result("count", 1, last_duration=None))
        self.bad(result("count", 0, last_duration=[0, 0]))
        self.bad(result("pts", strict_timing=0, pts_match=28, pts_absent=3))
        self.bad(result("duration", strict_timing=0, duration_match=29, dts_match=29))
        self.bad(result("dts", strict_timing=0, dts_match=29, dts_absent=1))
        self.bad(result("dts", strict_timing=0, pts_match=0, dts_match=29))

    def test_early_stages_and_exception_after_cleanup(self):
        zero = dict(completed=False, start_us=0, setup_us=0, copy_us=0, reader_to_eof_us=0)
        before_track = dict(zero, single_video_no_audio=False)
        for stage in ("manifest", "local_file", "sha256", "thumbnail", "exception"):
            self.good(result(stage, 0, mp4_verified_bytes=0, **before_track))
        self.good(result("local_file", 0, mp4_verified_bytes=0, error=2, **before_track))
        self.bad(result("local_file", 0, mp4_verified_bytes=0, error=-1, **before_track))
        for stage in ("asset", "reference_policy", "load_tracks", "track_count", "format", "exception"):
            self.good(result(stage, 0, **before_track))
        for stage in ("init", "output", "exception"):
            self.good(result(stage, 0, **zero))
        self.good(result("start", 0, completed=False, error=-11800, copy_us=0, reader_to_eof_us=0))
        self.good(result("read", 0, completed=False, error=-11800, empty_markers=8, verify_us=80))
        self.good(result("read", 30, completed=False))
        self.good(result("thumbnail"))
        self.good(result("exception"))
        self.good(result("exception", 1, completed=False, reader_to_eof_us=0, first_image_us=0))
        self.bad(result("output", 0, **before_track))
        self.bad(result("start", 0, completed=False, reader_to_eof_us=0))
        self.bad(result("exception", 1, completed=False, mp4_verified_bytes=0))
        self.bad(result("thumbnail", 29))
        self.bad(result("thumbnail", pts_match=29, strict_timing=0))

    def test_incomplete_and_marker_paths(self):
        for stage in ("marker", "sample", "nv12", "exception"):
            for n in (0, 1, 29):
                r = result(stage, n, completed=False, empty_markers=38, reader_to_eof_us=0)
                self.good(r)
                self.bad(dict(r, empty_markers=39))
                self.bad(dict(r, nv12_bytes=r["nv12_bytes"]+1))
        self.good(result("marker", 30, completed=False, empty_markers=38, reader_to_eof_us=0))
        self.good(result("nv12", 0, completed=False, error=-6661, reader_to_eof_us=0))
        self.bad(result("nv12", 30, completed=False, reader_to_eof_us=0))
        self.bad(result("marker", 0, completed=False, error=-1, reader_to_eof_us=0))
        self.bad(result("sample", 0, completed=False))
        for stage in ("deadline", "thermal", "cancelled", "call_limit", "incomplete", "invalid_call"):
            self.bad(result(stage, 0, completed=False, reader_to_eof_us=0))

    def test_time_intervals(self):
        self.good(result(start_us=0, copy_us=0))
        self.good(result(setup_us=5999999-106462))
        for kw in (dict(setup_us=6000000-106462), dict(first_image_us=89646),
                   dict(first_image_us=106463), dict(copy_us=9249),
                   dict(reader_to_eof_us=106410), dict(verify_us=-1), dict(setup_us=True)):
            self.bad(result(**kw))
        self.bad(result("count", 0, first_image_us=1))
        self.bad(result("count", 0, verify_us=1))
        self.bad(result("sample", 1, completed=False, reader_to_eof_us=0, setup_us=5999999))

    def test_outer_stops_and_start_sample(self):
        for status in ("thermal", "timeout", "reader_exception", "snapshot"):
            self.good(status=status)
            self.good(status=status, t=50, cpu_mc=1)
            self.good(status=status, t=55, cpu_mc=79999)
            self.bad(result(), status=status, ok=False)
            self.bad(status=status, ok=True)
            self.bad(status=status, t=45, cpu_mc=80000)
            self.bad(status=status, t=40)
            if status != "thermal":
                self.bad(status=status, t=55, cpu_mc=80000)
            if status != "snapshot":
                self.bad(status=status, t=0, cpu_mc=0)
        self.good(status="snapshot", t=0, cpu_mc=0)
        for t in (0, 80000, 150000):
            self.good(status="thermal", t=55, cpu_mc=t)
            self.bad(result(), t=55, cpu_mc=t)
        self.bad(status="thermal", t=55, cpu_mc=150001)
        for status in ("reader", "decoded_pts", "ok", "exception"):
            self.bad(status=status, ok=status == "ok")

    def test_wire_shape_no_thumbnail_or_host(self):
        for k, v in (("slot", 1), ("width", 1280), ("height", 720), ("codec", 265),
                     ("single_video_no_audio", 1), ("completed", 1), ("luma_verified", 1),
                     ("mp4_verified_bytes", 92580), ("strict_timing", 2), ("error", 1),
                     ("frames", 31), ("luma160", "forbidden"), ("crc", [])):
            self.bad(result(**{k: v}))
        for k in result():
            r = result()
            del r[k]
            self.bad(r)
        for kw in (dict(platform="macos"), dict(t=True), dict(cpu_mc=69000.0), dict(version=7),
                   dict(version=8.0), dict(sequence=[]), dict(ok=1), dict(results=[result(), result()])):
            self.bad(result(), **kw)
        buf = wire(packet(result()))
        self.assertTrue(parse(buf[:-1].ljust(4094)+b"\n")["ok"])
        for raw in (buf[:-1], buf*2, buf[:-1].ljust(4095)+b"\n", buf.replace(b'"slot":0', b'"slot":0,"slot":0')):
            with self.assertRaises(ValueError):
                parse(raw)


if __name__ == "__main__":
    unittest.main()
