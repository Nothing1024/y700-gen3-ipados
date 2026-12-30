# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic AV v10 delivery observations. No actual frames, device or system reads."""
from pathlib import Path
import runpy
import unittest


V9 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_hd90.py")))
P, wire, parse = (V9[k] for k in ("P", "wire", "parse"))


def result(stage="ok", n=30, info=(), **changes):
    row = V9["result"](stage, n, info)
    row["delivery"] = [None] * 3
    row.update(changes)
    return row


def packet(row=None, **changes):
    return V9["packet"](row, **{"version": 10, **changes})


def counters(start=0):
    return list(range(start, start+21))


class Delivery(unittest.TestCase):
    def good(self, row=None, **changes):
        data = packet(row, **changes)
        self.assertEqual(parse(wire(data)), data)

    def bad(self, row=None, **changes):
        with self.assertRaises(ValueError):
            parse(wire(packet(row, **changes)))

    def test_v10_only_and_reference_unchanged(self):
        self.assertEqual(P["HD_REFERENCE"][10], P["HD_REFERENCE"][9])
        self.good(result())
        self.good(V9["result"](), version=9)
        self.good(V9["OLD"]["result"](), version=8)
        self.bad(V9["result"]())
        self.bad(result(), version=9)
        self.bad(V9["OLD"]["result"](delivery=[None]*3), version=8)
        self.bad(result(), delivery=[None]*3)
        for key in ("marker_info", "delivery", "empty_markers", "crc"):
            item = result()
            del item[key]
            self.bad(item)
        self.bad(result(slot=0))
        self.bad(result(codec=264))
        self.bad(result(luma_verified=False))
        self.bad(result(strict_timing=True))
        self.bad(result(pts_match=29))
        self.bad(result(all=0))
        self.bad(result(info=[[31, 4, 0]]))
        self.bad(result(info=[[0, 1, 0]], empty_markers=0))
        self.bad(result(info=[[0, 1, 0]]*39))
        self.bad(result(), platform="macos")
        self.bad(result(), t=60)
        self.bad(result(), cpu_mc=80000)
        self.bad(result(setup_us=6000000-106462))

    def test_presence_is_independent_and_not_a_verdict(self):
        # Mixed counters can regress, contain zeros, span unrelated sessions
        # or disagree with each other. Retain the exact values and nulls.
        points = [[0xffffffff]*21, [0]*21, counters()]
        for mask in range(8):
            delivery = [p if mask & (1 << i) else None for i, p in enumerate(points)]
            for stage in ("ok", "decoded_pts", "thumbnail"):
                with self.subTest(mask=mask, stage=stage):
                    self.good(result(stage, delivery=delivery))
            self.good(result("count", 0, [[i, 1, 16] for i in range(30)], delivery=delivery))
            self.good(result("read", 1, completed=False, error=-11800, delivery=delivery))
            self.good(result("exception", 1, completed=False, delivery=delivery))
        self.bad(result("decoded_pts", delivery=points), ok=True)
        self.bad(result("count", 0, [[i, 1, 16] for i in range(30)], delivery=points),
                 status="ok", ok=True)
        self.good(result("crc", crc=list(P["HD_CRC"]), all=P["HD_ALL"], crc_match=0,
                         delivery=points))
        self.bad(result("crc", delivery=points))

    def test_unsigned_words_and_exact_shape(self):
        # A valid zero-image failure permits all three observations after
        # a single accepted empty marker. No image data is needed.
        row = result("count", 0, [[31, 0, 0]])
        for value in (None, 0, False, {}, "0", [], [None], [None]*2, [None]*4):
            self.bad(dict(row, delivery=value))
        for i in range(3):
            for point in (0, True, 1.0, {}, "0", [], [0]*20, [0]*22, [0]*24):
                observations = [None]*3
                observations[i] = point
                self.bad(dict(row, delivery=observations))
            for j in range(21):
                for bad in (True, False, -1, 2**32, 1.0, "1", [], {}, None):
                    observations = [None]*3
                    observations[i] = counters()
                    observations[i][j] = bad
                    with self.subTest(point=i, word=j, value=bad):
                        self.bad(dict(row, delivery=observations))

    def test_before_work_and_before_first_sample(self):
        before = [counters(), None, None]
        first = [None, counters(), None]
        end = [None, None, counters()]
        early = dict(completed=False, setup_us=0, start_us=0, copy_us=0, reader_to_eof_us=0)
        for stage in ("manifest", "local_file", "sha256", "asset", "reference_policy",
                      "load_tracks", "track_count", "format", "init", "output", "start", "exception"):
            before_tracks = stage not in ("init", "output", "start")
            verified = 0 if stage in ("manifest", "local_file", "sha256", "exception") else 92580
            row = result(stage, 0, mp4_verified_bytes=verified, single_video_no_audio=not before_tracks, **early)
            self.good(row)
            self.good(dict(row, delivery=before))
            self.bad(dict(row, delivery=first))
            self.bad(dict(row, delivery=end))
        # An early thumbnail allocation failure occurs before run() is entered.
        row = result("thumbnail", 0, single_video_no_audio=False, mp4_verified_bytes=0, **early)
        self.good(row)
        for forbidden in (before, first, end):
            self.bad(dict(row, delivery=forbidden))

    def test_inspection_read_and_cleanup(self):
        for stage in ("sample", "marker", "nv12", "exception"):
            for n, markers in ((0, []), (0, [[32, 3, 31]]), (1, [])):
                row = result(stage, n, markers, completed=False, reader_to_eof_us=0)
                self.good(row)
                with_first = dict(row, delivery=[None, counters(), None])
                if n or markers:
                    self.good(with_first)
                else:
                    self.bad(with_first)
                if stage != "exception":
                    self.bad(dict(row, delivery=[None, None, counters()]))
        for stage in ("read", "count", "exception"):
            row = result(stage, 0, completed=stage == "count")
            self.good(dict(row, delivery=[None, None, counters()]))
            self.bad(dict(row, delivery=[None, counters(), counters()]))
        # Successful EOF or a subsequent cleanup exception can preserve the end read.
        self.good(result("exception", delivery=[None, None, counters()]))
        self.good(result("exception", completed=False, error=-11800,
                         delivery=[None, counters(), counters()]))

    def test_line_bound_and_cancellation(self):
        info = [[32, 3, 31]]*38
        row = result(info=info, delivery=[[0xffffffff]*21 for _ in range(3)])
        payload = wire(packet(row))
        self.assertLess(len(payload), 4096)
        self.assertTrue(parse(payload[:-1].ljust(4094)+b"\n")["ok"])
        for raw in (payload[:-1].ljust(4095)+b"\n", payload*2, payload[:-1],
                    payload.replace(b'"delivery":', b'"delivery":[],"delivery":')):
            with self.assertRaises(ValueError):
                parse(raw)
        for status in ("snapshot", "thermal", "reader_exception", "timeout"):
            self.good(status=status)
            self.bad(row, status=status, ok=False)
            self.bad(status=status, delivery=[None]*3)
            self.bad(status=status, ok=True)


if __name__ == "__main__":
    unittest.main()
