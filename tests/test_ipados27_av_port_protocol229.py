# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v19 and v20 change only the version of the strict v18 asynchronous VT report."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

WAIT = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_wait_protocol217.py")))
parse, line, vt = WAIT["parse_av"], WAIT["line"], WAIT["vt"]
ASYNC = (18, 19, 20)


def report(stage="ok", **fields):
    return WAIT["report"](18, stage, **fields)


def failure(stage, **fields):
    return WAIT["failure"](18, stage, **fields)


class PortProtocol229(unittest.TestCase):
    def good(self, original):
        for version in ASYNC:
            with self.subTest(version=version, expected=original["status"]):
                raw = line(dict(original, version=version))
                self.assertEqual(line(parse(raw)), raw)

    def bad(self, original):
        for version in ASYNC:
            with self.subTest(version=version), self.assertRaises(ValueError):
                parse(line(dict(original, version=version)))

    def test_version_only_and_previous_mode_isolation(self):
        for status in ("ok", "vt", "counters", "reader", "thermal", "snapshot", "timeout", "reader_exception"):
            obj = report(status)
            self.good(obj)
            self.bad(dict(obj, port=True))
        for stage in ("input", "session"):
            obj = report("vt")
            value = dict(status=stage, hardware="unknown", error=0)
            if stage == "session":
                value.update(error=-12906, surface_requested=True)
            obj["results"][0]["vt"] = value
            self.good(obj)
            value["async_requested"] = True
            self.bad(obj)
        for version in (17, 18):
            old = WAIT["report"](version)
            self.assertEqual(parse(line(old)), old)
        # A sync report cannot be relabelled as any asynchronous version.
        self.bad(WAIT["report"](17))
        self.bad(WAIT["V16"]["report"]())
        for version in (*range(11, 18), 21, 19.0, 20.0, True, "19", None):
            with self.subTest(version=version), self.assertRaises(ValueError):
                parse(line(dict(report(), version=version)))
        for place in ("row", "vt"):
            obj = report()
            dest = vt(obj) if place == "vt" else obj["results"][0]
            dest["record"] = True
            self.bad(obj)

    def test_flags_return_snapshot_and_late_teardown(self):
        for before in (0, 1):
            for sent, received in ((0, 0), (1, 0), (0, 1), (5, 1), (1, 4)):
                fields = dict(submit_flags=sent, callback_flags=received, callbacks_at_return=before)
                self.good(report(**fields))
                self.bad(failure("async", **fields))
                self.bad(report(late=1, **fields))
                self.good(dict(report(status="late", late=1, **fields), ok=False, status="vt"))
            for flag, expected in ((2, "dropped"), (8, "dropped"), (16, "interrupted"),
                                   (32, "flags"), (0x80000000, "flags")):
                for sent, received in ((flag | 1, 0), (1, flag), (0, flag | 1)):
                    fields = dict(callbacks_at_return=before, submit_flags=sent, callback_flags=received)
                    self.good(failure(expected, images=1, **fields))
                    self.bad(report(**fields))
                    self.bad(failure("async", **fields))
        self.good(failure("duplicate", callbacks=2, callbacks_at_return=1, images=2))
        self.good(failure("no_image", callbacks_at_return=0))
        self.good(failure("no_callback", callbacks=0, callbacks_at_return=0))
        self.good(failure("late", callbacks=0, callbacks_at_return=0, late=1))
        self.bad(failure("late", callbacks_at_return=0))
        self.bad(failure("no_callback", callbacks=0, callbacks_at_return=0, callback_flags=1))

    def test_error_order_and_no_shared_pool_inference(self):
        obj = failure("submit", submit=-21, callback=-12911, error=-21)
        self.good(obj)
        vt(obj)["wait"] = 0
        self.bad(obj)
        for code in (-2**31, -1, 2**31-1):
            self.good(failure("wait", wait=code, error=code, submit_flags=1, callback_flags=2))
            self.bad(failure("wait", wait=code, error=0))
            precedence = dict(callback=-12911, wait=code, callbacks_at_return=0)
            self.good(failure("callback", error=-12911, **precedence))
            self.bad(failure("callback", error=code, **precedence))
            self.bad(failure("wait", error=-12911, **precedence))
        shared = report("vt", shared=True, shared_status=0, callbacks_at_return=0)
        self.good(shared)
        self.bad(dict(shared, status="ok", ok=True))
        for key, value in (("wait", -12), ("shared", 1), ("submit_flags", 1),
                           ("callback_flags", 1), ("late", 1), ("images", 1), ("hardware", "software")):
            obj = deepcopy(shared)
            vt(obj)[key] = value
            self.bad(obj)

    def test_strict_types_fields_and_pixels(self):
        for key in ("async_requested", "callbacks_at_return", "wait", "surface_requested", "has_surface",
                    "pixel_status", "checked", "crc", "matched", "callback", "timing", "hardware_status"):
            obj = report()
            del vt(obj)[key]
            self.bad(obj)
        for key in ("callbacks_at_return", "callbacks", "images", "late", "submit_flags", "callback_flags"):
            for value in (True, False, 0.0, "1", -1, 2**32):
                self.bad(report(**{key: value}))
        for key in ("wait", "callback", "submit", "error"):
            for value in (False, True, 0.0, None, -2**31-1, 2**31):
                self.bad(report(**{key: value}))
        for key, value in (("async_requested", 1), ("async_requested", False), ("has_surface", 0),
                           ("callbacks_at_return", 2), ("checked", 3110400), ("crc", 0x848353e4)):
            self.bad(report(**{key: value}))
        self.good(report(has_surface=False))
        self.good(failure("pixels", images=1, matched=False, pixel_status="type"))

    def test_handoff_time_and_transport(self):
        obj = report()
        row = obj["results"][0]
        row["vt_us"] = 5999999 - row["reader_us"]
        self.good(obj)
        row["vt_us"] += 1
        self.bad(obj)
        for key, value in (("file_bytes", 92580), ("packet_bytes", 12095), ("eligibility", None)):
            obj = report()
            obj["results"][0]["reader"][key] = value
            self.bad(obj)
        obj = report()
        obj["results"][0]["handoff"][1][1][0] = True
        self.bad(obj)
        self.bad(dict(report("counters"), ok=True, status="ok"))
        self.bad(dict(report(), cpu_mc=80000))
        self.bad(dict(report(), t=65))
        self.bad(dict(report(), platform="macos"))
        for version in ASYNC:
            obj = dict(report(), version=version)
            raw = line(obj)
            self.assertEqual(parse(raw.rjust(4095)), obj)
            for data in (raw.rjust(4096), raw[:-1], raw + raw, raw.replace(b'"wait":', b'"wait":0,"wait":')):
                with self.subTest(version=version), self.assertRaises(ValueError):
                    parse(data)


if __name__ == "__main__":
    unittest.main()
