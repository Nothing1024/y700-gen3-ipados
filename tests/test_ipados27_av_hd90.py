# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic HEVC reader reports. Markers are observations, never decoded frames."""
from pathlib import Path
import re
import runpy
import unittest


OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_hd89.py")))
P, wire, parse = (OLD[k] for k in ("P", "wire", "parse"))


def result(stage="ok", n=30, info=(), **changes):
    r = OLD["result"](stage, n)
    crcs = list(P["HD_HEVC_CRC"][:n])
    r.update(slot=1, codec=265, mp4_verified_bytes=92580, crc=crcs, all=P["_hd_total"](crcs),
             marker_info=list(info), empty_markers=len(info))
    r.update(changes)
    return r


def packet(row=None, **changes):
    return OLD["packet"](row, **{"version": 9, **changes})


class AVHEVC(unittest.TestCase):
    def good(self, row=None, **changes):
        q = packet(row, **changes)
        self.assertEqual(parse(wire(q)), q)

    def bad(self, row=None, **changes):
        with self.assertRaises(ValueError):
            parse(wire(packet(row, **changes)))

    def test_slot_one_reference_and_cross_version_rejection(self):
        header = (Path(__file__).resolve().parents[1] / "tools/tb321fu-check27/HDMedia82.h").read_text()
        block = header.split("HDMedia82CRC1[30] = {")[1].split("};")[0]
        crcs = tuple(int(v, 16) for v in re.findall(r"0x([0-9a-fA-F]+)u", block))
        self.assertEqual(len(crcs), 30)
        self.assertEqual(P["HD_REFERENCE"][9], (1, 265, 92580, crcs, 0x77217939))
        self.assertEqual(P["_hd_total"](crcs), 0x77217939)
        self.good(result())
        self.good(OLD["result"](), version=8)
        self.bad(OLD["result"]())
        self.bad(OLD["result"](marker_info=[]), version=8)
        self.bad(result(), version=8)
        for kw in (dict(slot=0), dict(slot=True), dict(codec=264), dict(mp4_verified_bytes=116251),
                   dict(width=1280), dict(height=720), dict(all=P["HD_ALL"]),
                   dict(crc=list(P["HD_CRC"]), all=P["HD_ALL"])):
            self.bad(result(**kw))
        # A legitimate pixel mismatch is retained when all counters agree.
        self.good(result("crc", crc=list(P["HD_CRC"]), crc_match=0, all=P["HD_ALL"]))
        self.bad(result("crc"))

    def test_all_marker_classes_order_and_multiplicity(self):
        # Include out-of-order and repeated ticks, EOF, invalid and other.
        info = [[i, i % 4, i % 32] for i in range(32, -1, -1)] + [[30, 2, 31]]*5
        self.assertEqual(len(info), 38)
        for n in range(39):
            self.good(result(info=info[:n]))
        self.bad(result(info=info + [[0, 0, 0]]))
        self.good(result("decoded_pts", info=info))
        self.bad(result("decoded_pts", info=info), ok=True)
        self.bad(result("decoded_pts", info=info, luma_verified=False))

    def test_empty_images_and_partial_counts(self):
        info = [[i, 1, 16] for i in range(30)] + [[30, 2, 3], [31, 0, 0]]
        self.good(result("count", 0, info, verify_us=80))
        self.bad(result("count", 0, info), status="ok", ok=True)
        self.bad(result("ok", 0, info))
        self.bad(result("count", 0, info, nv12_bytes=3110400))
        self.bad(result("count", 0, info, pts_match=30))
        self.good(result("count", 1, info, all=0x848353e4))
        self.bad(result("count", 1, info, all=0x5398afa8))
        self.good(result("marker", 0, info, completed=False, reader_to_eof_us=0))
        self.good(result("exception", 1, info, completed=False, reader_to_eof_us=0))
        self.good(result("read", 29, info, completed=False, error=-11800))
        self.bad(result("marker", 0, info, completed=False, reader_to_eof_us=0, empty_markers=31))
        early = dict(completed=False, single_video_no_audio=False, mp4_verified_bytes=0,
                     setup_us=0, start_us=0, copy_us=0, reader_to_eof_us=0)
        self.good(result("local_file", 0, error=2, **early))
        self.bad(result("local_file", 0, [[31, 0, 0]], **early))

    def test_strict_shape_values_types_and_size(self):
        r = result()
        del r["marker_info"]
        self.bad(r)
        for bad in (None, {}, 0, "0", [], [0], [0, 0], [0, 0, 0, 0], [0, 0, 0, []]):
            self.bad(result(marker_info=bad, empty_markers=1))
            self.bad(result(info=[bad]))
        for i, limit in enumerate((32, 3, 31)):
            for value in (False, True, 0.0, "1", None, [], -1, limit+1):
                item = [0, 0, 0]
                item[i] = value
                self.bad(result(info=[item]))
        self.bad(result(info=[[0, 0, 0]], empty_markers=True))
        raw = wire(packet(result(info=[[32, 3, 31]]*38)))
        self.assertTrue(parse(raw[:-1].ljust(4094)+b"\n")["ok"])
        for buf in (raw[:-1].ljust(4095)+b"\n", raw*2, raw.replace(b'"marker_info":', b'"marker_info":[],"marker_info":')):
            with self.assertRaises(ValueError):
                parse(buf)

    def test_same_thermal_clock_and_stop_rules(self):
        for status in ("timeout", "thermal", "snapshot", "reader_exception"):
            self.good(status=status)
            self.bad(result(), status=status, ok=False)
            self.bad(status=status, ok=True)
        self.good(status="snapshot", t=0, cpu_mc=0)
        self.good(status="thermal", t=55, cpu_mc=150000)
        self.bad(status="thermal", t=45, cpu_mc=80000)
        self.bad(result(), platform="macos")
        self.bad(result(), cpu_mc=80000)
        self.bad(result(), t=60)
        self.bad(result(setup_us=6000000-106462))
        self.bad(result(first_image_us=89646))
        self.bad(result(verify_us=0))
        self.bad(result(strict_timing=True))
        self.bad(result("duration", duration_match=29, duration_invalid=1, strict_timing=0,
                        last_duration=None))


if __name__ == "__main__":
    unittest.main()
