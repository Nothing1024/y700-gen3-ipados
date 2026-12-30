# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic single-IDR VideoToolbox receipts. No codecs, system APIs or devices."""
from pathlib import Path
import runpy
import unittest

V12 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_handoff_protocol109.py")))
line, parse_av = V12["line"], V12["parse_av"]


def report(status="ok", **vt_fields):
    obj = V12["report"](status)
    obj["version"] = 13
    if vt_fields:
        obj["results"][0]["vt"].update(vt_fields)
    return obj


class Shared126(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_optional_query_keeps_callback_failure(self):
        for extra in ({}, {"shared_status": 0}, {"shared_status": -(2**31)},
                      {"shared_status": 2**31-1}, {"shared_status": -12911},
                      {"shared_status": 0, "shared": False}, {"shared_status": 0, "shared": True}):
            obj = report("vt", **extra)
            self.good(obj)
            v = parse_av(line(obj))["results"][0]["vt"]
            self.assertEqual({k: v[k] for k in ("shared_status", "shared") if k in v}, extra)
            self.assertEqual((v["status"], v["error"], v["callback"], v["images"]),
                             ("callback", -12911, -12911, 0))
            self.bad(dict(obj, status="ok", ok=True))
            self.bad(dict(obj, status="counters"))
            self.bad(dict(obj, ok=True))
            self.bad(dict(obj, status="shared"))

    def test_wrong_type_absent_or_unsuccessful_status(self):
        for x in (None, False, True, "", "0", 0.0, [], {}, -(2**31)-1, 2**31):
            self.bad(report("vt", shared_status=x))
        for x in (None, 0, 1, "true", 1.0, [], {}):
            self.bad(report("vt", shared_status=0, shared=x))
        for flag in (True, False):
            self.bad(report("vt", shared=flag))
            for error in (-1, 1, -(2**31), 2**31-1):
                self.bad(report("vt", shared_status=error, shared=flag))
        self.bad(report("vt", shared_status=0, shared=True, another=0))

    def test_only_the_exact_hardware_callback_can_report(self):
        # Each receipt is independently legal without the extra observation.
        cases = [dict(hardware="software"), dict(hardware="unknown"),
                 dict(hardware="unknown", hardware_status=-1),
                 dict(callback=-12912, error=-12912), dict(callbacks=2), dict(images=1),
                 dict(submit_flags=1), dict(callback_flags=4), dict(late=1),
                 dict(pts=False, timing=False), dict(duration=False, timing=False),
                 dict(pts=False, duration=False, timing=False),
                 dict(status="submit", submit=-12911)]
        v11 = V12["V11"]
        receipts = [dict(report("vt")["results"][0]["vt"], **extra) for extra in cases]
        receipts += [v11["no_calls"](), dict(v11["receipt"](), images=0, status="no_image"),
                     dict(status="session", hardware="unknown", error=-12911),
                     dict(status="input", hardware="unknown", error=0)]
        for vt in receipts:
            with self.subTest(vt=vt):
                obj = report("vt")
                row = obj["results"][0]
                row["vt"] = vt
                self.good(obj)
                for extra in (dict(shared_status=-1), dict(shared_status=0, shared=True)):
                    row["vt"] = dict(vt, **extra)
                    self.bad(obj)
        for stage in ("ok", "counters"):
            self.good(report(stage))
            self.bad(report(stage, shared_status=0, shared=False))
        for change in (dict(error=0), dict(callbacks=True), dict(images=False),
                       dict(callback=-12911.0), dict(hardware_status=False), dict(pts=1),
                       dict(duration=1), dict(timing=1), dict(timing=False), dict(late=0.0),
                       dict(submit=False), dict(submit_flags=False), dict(callback_flags=False)):
            self.bad(report("vt", shared_status=0, **change))

    def test_handoff_stays_mandatory_and_independent(self):
        for mask in range(16):
            obj = report("vt", shared_status=0, shared=True)
            evidence = obj["results"][0]["handoff"]
            for i in range(4):
                if mask & (1 << i):
                    evidence[i//2][i%2] = None
            self.good(obj)
            self.bad(dict(obj, status="counters"))
        obj = report("vt", shared_status=0, shared=False)
        row = obj["results"][0]
        row["handoff"][0][0][0] = 2  # counter regression cannot erase the VT failure
        self.good(obj)
        for bad in (None, [], [[None, None]], [[None, None], [[0]*21, [0]*8]],
                    [[None, None], [[0]*22, [0]*7+[True]]]):
            row["handoff"] = bad
            self.bad(obj)
        del row["handoff"]
        self.bad(obj)
        obj = report("reader")
        self.good(obj)
        obj["results"][0]["vt"] = {"shared_status": 0}
        self.bad(obj)

    def test_version_binding_and_accounting(self):
        for status in ("ok", "counters", "reader", "vt", "thermal", "snapshot", "timeout", "reader_exception"):
            old = V12["report"](status)
            self.good(old)
            obj = report(status)
            self.assertEqual(obj, dict(old, version=13))
            self.good(obj)
            self.bad(dict(obj, shared_status=0))
            if obj["results"]:
                for path in (obj["results"][0], obj["results"][0]["reader"]):
                    path["shared_status"] = 0
                    self.bad(obj)
                    del path["shared_status"]
        for legacy in (V12, V12["V11"]):
            for extra in (dict(shared_status=0), dict(shared_status=0, shared=True), dict(shared=False)):
                obj = legacy["report"]("vt")
                obj["results"][0]["vt"].update(extra)
                self.bad(obj)
        for version in (True, 13.0, 10, 11, 12, 14):
            self.bad(dict(report("vt", shared_status=0, shared=True), version=version))
        obj = report("vt", shared_status=0)
        obj["results"][0].update(reader_us=1, vt_us=5999998)
        self.good(obj)
        self.bad(dict(obj, cpu_mc=80000))
        self.bad(dict(obj, t=60))
        self.bad(dict(obj, platform="macos"))
        obj["results"][0]["vt_us"] += 1
        self.bad(obj)

    def test_packet_bound_and_duplicate_fields(self):
        obj = report("vt", shared_status=0, shared=True)
        data = line(obj)
        self.assertEqual(parse_av(data.rjust(4095)), obj)
        for wire in (data.rjust(4096), data[:-1], data+data, data[:-1]+b"\r\n",
                     data.replace(b'"shared_status":', b'"shared_status":0,"shared_status":'),
                     data.replace(b'"shared":', b'"shared":true,"shared":')):
            with self.assertRaises(ValueError):
                parse_av(wire)


if __name__ == "__main__":
    unittest.main()
