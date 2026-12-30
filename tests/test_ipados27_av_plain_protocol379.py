# SPDX-License-Identifier: BSD-2-Clause-Patent
"""HEVC followed by one uncompressed Reader control. Synthetic evidence only."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_reader329.py")))
line, parse = OLD["line"], OLD["P"]["parse_av"]


def packet(main="ok", control="ok"):
    p = OLD["packet"](main)
    row, = p["results"]
    plain = OLD["packet"](control)["results"][0]["reader"]
    plain["file_bytes"] = 1843941
    if plain["image"]:
        plain["image"].update(crc=0x7231fb6d, byte_match=True)
    row.update(plain377=plain, plain_us=300)
    p["version"] = 25
    p["status"] = ("reader" if main == "count" else "plain377" if control == "count" else
                   "decoded_pts" if "decoded_pts" in (main, control) else "ok")
    p["ok"] = p["status"] == "ok"
    return p


class PlainProtocol379(unittest.TestCase):
    def accept(self, p):
        self.assertEqual(parse(line(p)), p)

    def reject(self, p):
        with self.assertRaises(ValueError):
            parse(line(p))

    def test_precedence_and_missing_hevc_counters(self):
        for main in ("ok", "decoded_pts", "count"):
            for plain in ("ok", "decoded_pts", "count"):
                p = packet(main, plain)
                self.accept(p)
                for status in ("ok", "reader", "plain377", "counters", "decoded_pts"):
                    if status != p["status"]:
                        self.reject(dict(p, status=status, ok=status == "ok"))
                row, = p["results"]
                row["format305"][0] = row["sync271"][0] = None
                if "count" not in (main, plain):
                    self.reject(p)
                    p.update(status="counters", ok=False)
                self.accept(p)
                row["handoff"][1][1][0] = True
                self.reject(p)

    def test_bytes_crc_color_and_description_do_not_substitute_for_timing(self):
        p = packet("ok", "decoded_pts")
        r = p["results"][0]["plain377"]
        f = r["image"]
        for k in ("matrix", "primaries", "transfer"):
            f[k] = "missing"
            self.reject(p)
            r["status"] = "color"
            self.accept(dict(p, status="plain377"))
            f[k], r["status"] = "709", "decoded_pts"
        p.update(status="plain377")
        f.update(pts="other", matrix="other", description_matches=False)
        r["status"] = "description"
        self.accept(p)
        f.update(description_matches=True)
        r["status"] = "color"
        self.accept(p)
        f.update(matrix="709")
        r["status"] = "timing"
        self.accept(p)
        f.update(byte_match=False)
        self.reject(p)
        # Same CRC but unequal bytes still fails. Equal bytes with wrong CRC is impossible.
        f.update(pixel_status="pixels", matched=False)
        r["status"] = "pixels"
        self.accept(p)
        f.update(crc=0x877301ad)
        self.accept(p)
        f.update(byte_match=True)
        self.reject(p)
        for v in (0, 1, "yes", None):
            f.update(byte_match=v)
            self.reject(p)
        del f["byte_match"]
        self.reject(p)
        r["image"] = dict(pixel_status="type", matched=False,
                          **{k: "absent" for k in ("pts", "output_pts", "dts", "duration", "output_duration")})
        self.accept(p)
        r["image"]["byte_match"] = False
        self.reject(p)

    def test_validate_both_even_after_setup_failure(self):
        for key in ("reader", "plain377"):
            p = packet()
            row, = p["results"]
            r = row[key]
            r.update(status="sha256", tracks=False, terminal=None, error=0, file_bytes=0,
                     images=0, image=None, markers=0, ready_markers=0, pts0_markers=0)
            p.update(ok=False, status=key)
            if key == "reader":
                self.reject(p)
                row.update(handoff=[[None, None], [None, None]], sync271=[None, None], format305=[None, None])
            self.accept(p)
            r["terminal"] = 2
            self.reject(p)
        for k, v in (("file_bytes",2735), ("tracks",1), ("terminal",True), ("markers",9),
                     ("images",0), ("status","count"), ("error",-1), ("handoff",None)):
            p = packet("count")
            p["results"][0]["plain377"][k] = v
            self.reject(p)
        for k, v in (("matched",1), ("checked",1843941), ("format",0), ("dts","other"),
                     ("crc",0x877301ad), ("byte_match",1), ("pts",None)):
            p = packet("count")
            p["results"][0]["plain377"]["image"][k] = v
            self.reject(p)

    def test_single_budget_full_pair_or_no_row(self):
        p = packet()
        row, = p["results"]
        for key in ("reader_us", "plain_us"):
            for value in (True, 1.5, -1, 6000000):
                self.reject(dict(p, results=[dict(row, **{key:value})]))
        row.update(reader_us=1, plain_us=5999998)
        self.accept(p)
        row["reader_us"] = 2
        self.reject(p)
        row.update(reader_us=0, plain_us=0)
        self.accept(p)
        for k in row:
            bad = deepcopy(p)
            del bad["results"][0][k]
            self.reject(bad)
        for halt in ("snapshot", "timeout", "thermal", "reader_exception"):
            stopped = dict(p, status=halt, ok=False)
            self.reject(stopped)
            self.accept(dict(stopped, results=[]))
        for version in (23, 24, 26, True, 25.0):
            self.reject(dict(p, version=version))
        self.reject(dict(OLD["packet"](), version=25))
        self.reject(dict(p, results=[row,row]))
        self.reject(dict(p, results=[]))
        self.reject(dict(p, platform="macos"))
        bad = line(p).replace(b'"plain_us":', b'"plain_us":0,"plain_us":')
        for data in (bad, line(p).rjust(4096), line(p)[:-1], line(p)*2):
            with self.assertRaises(ValueError):
                parse(data)

    def test_original_reader_still_uses_original_rules(self):
        for p in (OLD["packet"](), packet()):
            r = p["results"][0]["reader"]
            r["image"]["matrix"] = "missing"
            self.accept(p)
            r["image"]["byte_match"] = True
            self.reject(p)
            del r["image"]["byte_match"]
            r["image"]["crc"] = 0x7231fb6d
            self.reject(p)


if __name__ == "__main__":
    unittest.main()
