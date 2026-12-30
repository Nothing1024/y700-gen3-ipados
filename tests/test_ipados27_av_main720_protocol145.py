# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v15 HEVC Main receipts. No media, devices or system queries."""
from itertools import product
from pathlib import Path
import runpy
import unittest

V14 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_eligibility_protocol136.py")))
line, parse_av = V14["line"], V14["parse_av"]


def report(status="ok", **vt_fields):
    obj = V14["report"](status)
    obj["version"] = 15
    if obj["results"]:
        row = obj["results"][0]
        row["reader"].update(file_bytes=2735, packet_bytes=0 if status == "reader" else 660)
        if status in ("ok", "counters"):
            row["vt"].update(checked=1382400, crc=0x877301ad)
        if vt_fields:
            row["vt"].update(vt_fields)
    return obj


class Main720Protocol145(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_only_one_complete_reference_may_pass_per_version(self):
        fields = (("reader", "file_bytes"), ("reader", "packet_bytes"), ("vt", "checked"), ("vt", "crc"))
        for version, hd in ((14, True), (15, False)):
            for choices in product((True, False), repeat=4):
                obj = dict(report(), version=version)
                row = obj["results"][0]
                for (section, key), use_hd in zip(fields, choices):
                    if use_hd:
                        row[section][key] = V14["report"]()["results"][0][section][key]
                (self.good if choices == (hd,)*4 else self.bad)(obj)
        for section, key in fields:
            n = report()["results"][0][section][key]
            for wrong in (True, None, float(n), str(n), n-1, n+1):
                obj = report()
                obj["results"][0][section][key] = wrong
                self.bad(obj)
        for status in ("reader", "vt", "counters"):
            self.good(report(status))
            self.good(V14["report"](status))
            self.bad(dict(report(status), version=14))
            self.bad(dict(V14["report"](status), version=15))

    def test_mismatch_retains_actual_crc_and_requires_the_whole_picture(self):
        for crc in (0, 0x848353e4, 0x877301ac, 2**32-1):
            obj = dict(report(status="ok"), ok=False, status="vt")
            vt = obj["results"][0]["vt"]
            vt.update(status="pixels", pixel_status="pixels", matched=False, crc=crc)
            self.good(obj)
            self.bad(dict(obj, status="ok", ok=True))
            for bad in (-1, 2**32, 0x877301ad):
                vt["crc"] = bad
                self.bad(obj)
            vt.update(crc=crc, checked=3110400)
            self.bad(obj)
        self.bad(report(pts=False))
        self.bad(report(duration=False))
        self.bad(report(timing=False))
        obj = dict(report(pts=False, timing=False), ok=False, status="vt")
        obj["results"][0]["vt"]["status"] = "timing"
        self.good(obj)

    def test_partial_reader_does_not_imply_a_packet(self):
        for stage in ("manifest", "local_file", "sha256", "asset", "tracks", "format",
                      "reader", "start", "read", "marker", "sample", "grouped", "timing",
                      "sync", "parameters", "packet"):
            obj = report("reader")
            row = obj["results"][0]
            r = row["reader"]
            verified = stage not in ("manifest", "local_file", "sha256")
            tracks = verified and stage not in ("asset", "tracks", "format")
            timed = stage in ("sync", "parameters", "packet")
            r.update(status=stage, file_bytes=2735 if verified else 0, tracks=tracks,
                     timing=timed, samples=2 if stage == "grouped" else int(timed or stage == "timing"),
                     markers=0, eligibility=r["eligibility"] if tracks else None)
            self.good(obj)
            r["file_bytes"] = 0 if verified else 2735
            self.bad(obj)
            r.update(file_bytes=2735 if verified else 0, packet_bytes=660)
            self.bad(obj)
            r["packet_bytes"] = 0
            row["vt_us"] = 1
            self.bad(obj)

    def test_eligibility_and_shared_observations_do_not_change_delivery(self):
        for extra in ({}, dict(shared_status=-1), dict(shared_status=0),
                      dict(shared_status=0, shared=True), dict(shared_status=0, shared=False)):
            obj = report("vt", **extra)
            row = obj["results"][0]
            row["reader"]["eligibility"]["hevc"] = False
            self.good(obj)
            row["handoff"] = [[None, None], [None, None]]
            self.good(obj)
            self.bad(dict(obj, status="ok", ok=True))
            self.bad(dict(obj, status="counters"))
        self.bad(report("vt", shared=True))
        self.bad(report("vt", shared_status=-1, shared=False))
        self.bad(report("vt", shared_status=0, late=1))
        self.bad(report(shared_status=0))
        obj = report()
        row = obj["results"][0]
        row["reader"]["eligibility"].update(hevc=False, asset=None, decodable=None, track=False)
        self.good(obj)
        row["handoff"] = [[None, None], [None, None]]
        self.bad(obj)
        self.good(dict(obj, ok=False, status="counters"))
        del row["reader"]["eligibility"]
        self.bad(dict(obj, ok=False, status="counters"))

    def test_nested_time_stops_and_wire_limits(self):
        for t in (45, 50, 55):
            obj = dict(report(), t=t, cpu_mc=79999)
            row = obj["results"][0]
            row.update(reader_us=111, vt_us=5999888)
            row["reader"]["eligibility"]["us"] = 111
            self.good(obj)
            self.bad(dict(obj, cpu_mc=80000))
            row["reader"]["eligibility"]["us"] = 112
            self.bad(obj)
            row["reader"]["eligibility"]["us"] = 0
            row["vt_us"] += 1
            self.bad(obj)
        for status in ("snapshot", "thermal", "reader_exception", "timeout"):
            obj = report(status)
            self.good(obj)
            self.bad(dict(obj, results=report("reader")["results"]))
        self.good(dict(report("snapshot"), t=0, cpu_mc=0))
        self.good(dict(report("thermal"), t=55, cpu_mc=150000))
        for fields in (dict(version=15.0), dict(version=16), dict(platform="macos"),
                       dict(t=60), dict(eligibility=None)):
            self.bad(dict(report(), **fields))
        obj = report()
        data = line(obj)
        self.assertEqual(parse_av(data.rjust(4095)), obj)
        for raw in (data.rjust(4096), data[:-1], data+data,
                    data.replace(b'"crc":', b'"crc":0,"crc":')):
            with self.assertRaises(ValueError):
                parse_av(raw)


if __name__ == "__main__":
    unittest.main()
