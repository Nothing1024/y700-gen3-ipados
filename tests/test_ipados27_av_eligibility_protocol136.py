# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic HEVC eligibility observations. No media access or system queries."""
from itertools import product
from pathlib import Path
import runpy
import unittest

V13 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_shared_protocol126.py")))
line, parse_av = V13["line"], V13["parse_av"]


def report(status="ok", **vt_fields):
    obj = V13["report"](status, **vt_fields)
    obj["version"] = 14
    if obj["results"]:
        reader = obj["results"][0]["reader"]
        reader["eligibility"] = (dict(hevc=True, asset=True, track=True, decodable=True, us=41)
                                 if reader["tracks"] else None)
    return obj


class Eligibility136(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_observations_do_not_decide_delivery(self):
        # A false observation and an unloaded property are distinct. Neither
        # prevents the existing attempt or changes the result of that attempt.
        for status in ("ok", "vt", "reader", "counters"):
            for values in product((True, False), *[(True, False, None)]*3):
                obj = report(status)
                r = obj["results"][0]["reader"]
                r["eligibility"] = dict(zip(("hevc", "asset", "track", "decodable"), values), us=0)
                self.good(obj)
                self.bad(dict(obj, ok=not obj["ok"]))
                self.bad(dict(obj, status="eligibility", ok=False))
                del r["eligibility"]
                self.assertEqual(dict(obj, version=13), V13["report"](status))

    def test_every_reader_exit_requires_the_corresponding_shape(self):
        for stage in ("manifest", "local_file", "sha256", "asset", "tracks", "format",
                      "reader", "start", "read", "marker", "sample", "grouped", "timing",
                      "sync", "parameters", "packet"):
            with self.subTest(stage=stage):
                obj = report("reader")
                r = obj["results"][0]["reader"]
                sample = r["eligibility"]
                file_ok = stage not in ("manifest", "local_file", "sha256")
                tracks = file_ok and stage not in ("asset", "tracks", "format")
                timing = stage in ("sync", "parameters", "packet")
                r.update(status=stage, file_bytes=92580 if file_ok else 0, tracks=tracks,
                         samples=2 if stage == "grouped" else int(timing or stage == "timing"),
                         timing=timing, markers=0, eligibility=sample if tracks else None)
                self.good(obj)
                r["eligibility"] = None if tracks else sample
                self.bad(obj)
                del r["eligibility"]
                self.bad(obj)
                r.update(tracks=not tracks, eligibility=None if tracks else sample)
                self.bad(obj)

    def test_exact_fields_and_strict_types(self):
        obj = report()
        reader = obj["results"][0]["reader"]
        values = reader["eligibility"]
        for bad in (None, False, 0, [], {}, "yes", dict(values, extra=False)):
            reader["eligibility"] = bad
            self.bad(obj)
        for key in values:
            reader["eligibility"] = {k: v for k, v in values.items() if k != key}
            self.bad(obj)
            invalid = (None, True, False, -1, 0.0, "0", [], {}) if key == "us" else (
                0, 1, 1.0, "false", "", [], {})
            for bad in invalid:
                reader["eligibility"] = {**values, key: bad}
                self.bad(obj)
        reader["eligibility"] = dict(values, hevc=None)
        self.bad(obj)
        for path in ((), ("results", 0), ("results", 0, "vt")):
            obj = report()
            value = obj
            for key in path:
                value = value[key]
            value["eligibility"] = values
            self.bad(obj)
            del obj["results"][0]["reader"]["eligibility"]
            self.bad(obj)

    def test_nested_clock_keeps_the_original_six_seconds(self):
        for reader_us in (0, 1, 150000, 150001, 5999999):
            obj = report()
            row = obj["results"][0]
            row.update(reader_us=reader_us, vt_us=5999999-reader_us)
            values = row["reader"]["eligibility"]
            for us in (0, reader_us):
                values["us"] = us
                self.good(obj)
            values["us"] += 1
            self.bad(obj)
            values["us"] = 0
            row["vt_us"] += 1
            self.bad(obj)
        obj = report("reader")
        row = obj["results"][0]
        row["reader"]["eligibility"]["us"] = row["reader_us"]+1
        self.bad(obj)

    def test_old_shared_and_handoff_rules_still_apply(self):
        for extra in ({}, dict(shared_status=-1), dict(shared_status=0),
                      dict(shared_status=0, shared=True), dict(shared_status=0, shared=False)):
            obj = report("vt", **extra)
            self.good(obj)
            row = obj["results"][0]
            row["handoff"] = [[None, None], [None, None]]
            self.good(obj)
            self.bad(dict(obj, status="counters"))
            del row["handoff"]
            self.bad(obj)
        self.bad(report("ok", shared_status=0, shared=True))
        self.bad(report("vt", shared=True))
        self.bad(report("vt", shared_status=1, shared=False))
        self.bad(report("vt", shared_status=0, late=1))
        self.bad(report("vt", shared_status=0, hardware="software"))
        obj = report("ok")
        obj["results"][0]["handoff"][1][0][2] = True
        self.bad(obj)
        obj = report()
        obj["results"][0]["vt"]["crc"] ^= 1
        self.bad(obj)

    def test_legacy_envelopes_stops_and_line_limit(self):
        for status in ("ok", "reader", "vt", "counters"):
            old = V13["report"](status)
            self.good(old)
            self.bad(dict(old, version=14))
            self.bad(dict(report(status), version=13))
        for old in (V13["V12"]["V11"], V13["V12"]):
            obj = old["report"]("vt")
            self.good(obj)
            obj["results"][0]["reader"]["eligibility"] = None
            self.bad(obj)
        for status in ("snapshot", "thermal", "timeout", "reader_exception"):
            obj = report(status)
            self.good(obj)
            self.bad(dict(obj, eligibility=None))
            self.bad(dict(obj, results=report("reader")["results"]))
        self.good(dict(report("snapshot"), t=0, cpu_mc=0))
        self.good(dict(report("thermal"), t=55, cpu_mc=150000))
        for override in (dict(platform="macos"), dict(version=14.0), dict(version=15),
                         dict(t=40), dict(cpu_mc=80000)):
            self.bad(dict(report(), **override))
        obj = report("vt", shared_status=0, shared=False)
        data = line(obj)
        self.assertEqual(parse_av(data.rjust(4095)), obj)
        for wire in (data.rjust(4096), data[:-1], data+data, data[:-1]+b"\r\n",
                     data.replace(b'"eligibility":', b'"eligibility":null,"eligibility":'),
                     data.replace(b'"us":', b'"us":41,"us":')):
            with self.assertRaises(ValueError):
                parse_av(wire)


if __name__ == "__main__":
    unittest.main()
