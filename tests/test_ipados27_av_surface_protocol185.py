# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v16 IOSurface request and independent receipt. Synthetic protocol data only."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

V15 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_main720_protocol145.py")))
line, parse_av = V15["line"], V15["parse_av"]


def report(status="ok", **vt_fields):
    obj = dict(V15["report"](status), version=16)
    if obj["results"] and obj["results"][0]["vt"] is not None:
        vt = obj["results"][0]["vt"]
        vt["surface_requested"] = True
        if vt.get("pixel_status") not in (None, "type"):
            vt["has_surface"] = True
        vt.update(vt_fields)
    return obj


class Surface185(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_request_boundary_and_strict_bools(self):
        for stage in ("input", "session", "callback", "ok"):
            obj = report("ok" if stage == "ok" else "vt")
            row = obj["results"][0]
            if stage in ("input", "session"):
                row["vt"] = dict(status=stage, hardware="unknown", error=0)
                if stage == "session":
                    row["vt"].update(error=-12906, surface_requested=True)
            vt = row["vt"]
            self.good(obj)
            for field in ("surface_requested", "has_surface"):
                saved = deepcopy(vt)
                required = field in saved
                vt.pop(field, None)
                (self.bad if required else self.good)(obj)
                for value in (False, True, None, 0, 1, 1.0, "true", [], {}):
                    vt[field] = value
                    allowed = required and type(value) is bool and (field == "has_surface" or value)
                    (self.good if allowed else self.bad)(obj)
                vt.clear()
                vt.update(saved)

    def test_non_image_stages_and_no_promotion_from_pool(self):
        for extra in ({}, dict(shared_status=0), dict(shared_status=-1),
                      dict(shared_status=0, shared=True), dict(shared_status=0, shared=False)):
            obj = report("vt", **extra)
            obj["results"][0]["reader"]["eligibility"]["hevc"] = False
            self.good(obj)
            self.bad(dict(obj, status="ok", ok=True))
            for value in (True, False):
                obj["results"][0]["vt"]["has_surface"] = value
                self.bad(obj)
        for updates in (dict(callback=-1, error=-1), dict(pts=False, timing=False),
                        dict(hardware="software"), dict(callback_flags=4), dict(images=1),
                        dict(callbacks=2), dict(late=1), dict(submit_flags=4)):
            self.bad(report("vt", shared_status=0, shared=True, **updates))
        self.bad(report("vt", shared=True))
        self.bad(report("vt", shared_status=-1, shared=False))
        self.bad(report(shared_status=0, shared=True))
        for stage, updates in (("submit", dict(submit=-1, error=-1, callback=0)),
                               ("no_image", dict(error=0, callback=0)),
                               ("duplicate", dict(callbacks=2, error=0, callback=0, images=1)),
                               ("callback", dict(images=1))):
            obj = report("vt", **updates)
            vt = obj["results"][0]["vt"]
            vt["status"] = stage
            self.good(obj)
            vt["has_surface"] = False
            self.bad(obj)
            del vt["has_surface"], vt["surface_requested"]
            self.bad(obj)

    def test_all_pixel_stages_require_observation_except_type(self):
        for stage in ("type", "format", "dimensions", "planes", "stride", "length", "lock", "unlock", "pixels"):
            obj = dict(report(), status="vt", ok=False)
            vt = obj["results"][0]["vt"]
            vt.update(status="pixels", pixel_status=stage, matched=False)
            if stage != "pixels":
                del vt["checked"], vt["crc"]
            else:
                vt["crc"] ^= 1
            if stage == "format":
                vt["format"] = 0
            if stage == "type":
                for key in ("format", "matrix", "primaries", "transfer"):
                    del vt[key]
            del vt["has_surface"]
            (self.good if stage == "type" else self.bad)(obj)
            for value in (True, False):
                vt["has_surface"] = value
                (self.bad if stage == "type" else self.good)(obj)
                self.bad(dict(obj, status="ok", ok=True))
        for value in (True, False):
            for status in ("ok", "counters"):
                obj = report(status, has_surface=value)
                self.good(obj)
                self.bad(dict(obj, ok=not obj["ok"]))
            for stage in ("timing", "format", "wrap", "identity", "late"):
                obj = dict(report(has_surface=value), status="vt", ok=False)
                vt = obj["results"][0]["vt"]
                vt["status"] = stage
                if stage == "timing":
                    vt.update(timing=False, pts=False)
                if stage == "late":
                    vt["late"] = 1
                self.good(obj)
                del vt["has_surface"]
                self.bad(obj)

    def test_legacy_fields_and_non_vt_rows_are_closed(self):
        old = V15
        for version in range(15, 10, -1):
            for field in ("surface_requested", "has_surface"):
                obj = old["report"]()
                self.good(obj)
                obj["results"][0]["vt"][field] = True
                self.bad(obj)
            if version > 11:
                old = old[f"V{version - 1}"]
        for status in ("ok", "vt", "counters"):
            self.bad(dict(V15["report"](status), version=16))
            self.bad(dict(report(status), version=15))
        for status in ("reader", "snapshot", "thermal", "timeout", "reader_exception"):
            obj = report(status)
            self.good(obj)
            self.bad(dict(obj, surface_requested=True))
            self.bad(dict(obj, has_surface=False))
        for target in ("row", "reader", "eligibility"):
            obj = report("reader")
            row = obj["results"][0]
            dest = dict(row=row, reader=row["reader"], eligibility=row["reader"]["eligibility"])[target]
            dest["surface_requested"] = True
            self.bad(obj)

    def test_identity_time_handoff_eligibility_and_wire_limits(self):
        for block, key, bad in (("reader", "file_bytes", 92580), ("reader", "packet_bytes", 12095),
                                ("vt", "checked", 3110400), ("vt", "crc", 0x848353e4)):
            obj = report(has_surface=False)
            obj["results"][0][block][key] = bad
            self.bad(obj)
        for key, value in (("handoff", []), ("reader_us", 0), ("vt_us", 6000000)):
            obj = report()
            obj["results"][0][key] = value
            self.bad(obj)
        obj = report()
        del obj["results"][0]["reader"]["eligibility"]
        self.bad(obj)
        self.bad(dict(report(), cpu_mc=80000))
        raw = line(report())
        self.assertEqual(parse_av(raw.rjust(4095)), report())
        for invalid in (raw.rjust(4096), raw.replace(b'"has_surface":', b'"has_surface":false,"has_surface":'),
                        raw[:-1], raw + raw):
            with self.assertRaises(ValueError):
                parse_av(invalid)


if __name__ == "__main__":
    unittest.main()
