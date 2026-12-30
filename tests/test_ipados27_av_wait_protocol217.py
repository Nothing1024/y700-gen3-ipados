# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Strict HEVC handler receipts for v17 (wait) and v18 (wait plus async)."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import runpy
import unittest

V16 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_surface_protocol185.py")))
line, parse_av = V16["line"], V16["parse_av"]
VERSIONS = (17, 18)
ADDED = ("callbacks_at_return", "async_requested", "wait")


def vt(obj):
    return obj["results"][0]["vt"]


def report(version, result="ok", **fields):
    """The v16 success fixture has complete 720p pixel and handoff evidence."""
    obj = dict(V16["report"](result), version=version)
    if obj["results"] and vt(obj) is not None:
        value = vt(obj)
        value.update(callbacks_at_return=value["callbacks"], async_requested=version == 18, wait=0)
        value.update(fields)
    return obj


def failure(version, stage, **fields):
    """Start before any pixel check. Derive neither expected stage nor error from the parser."""
    obj = report(version, "vt", status=stage, callback=0, error=0)
    value = vt(obj)
    value.update(fields)
    if value["submit"]:
        del value["wait"]
    if not value["callbacks"]:
        for k in ("callback", "pts", "duration", "timing"):
            del value[k]
    return obj


class WaitProtocol217(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_v16_callback_error_stays_failed_and_shared_query_remains_optional(self):
        # Trial 114's redacted VT result, independent of the success factory.
        original = dict(hardware="hardware", pts=True, late=0, status="callback", error=-12911,
                        callback_flags=0, shared=True, timing=True, callbacks=1, surface_requested=True,
                        callback=-12911, images=0, duration=True, hardware_status=0,
                        shared_status=0, submit=0, submit_flags=0)
        for version in (16, 17, 18):
            obj = dict(V16["report"]("vt"), version=version)
            obj["results"][0]["vt"] = deepcopy(original)
            if version >= 17:
                vt(obj).update(callbacks_at_return=1, async_requested=version == 18, wait=0)
            self.good(obj)
            self.bad(dict(obj, ok=True, status="ok"))
            for k, value in (("has_surface", False), ("has_surface", True), ("images", 1),
                             ("hardware", "software"), ("late", 1), ("callbacks", 2),
                             ("submit_flags", 1), ("callback_flags", 1), ("callback_flags", 4)):
                changed = deepcopy(obj)
                vt(changed)[k] = value
                self.bad(changed)
            if version >= 17:
                vt(obj)["callbacks_at_return"] = 0
                self.good(obj)  # the callback error has priority over the return-time count
                vt(obj)["wait"] = -123
                self.bad(obj)
            del vt(obj)["shared"], vt(obj)["shared_status"]
            self.good(obj)

    def test_fields_only_after_submit_and_only_on_new_versions(self):
        for version in VERSIONS:
            for stage in ("reader", "snapshot", "thermal", "reader_exception", "timeout"):
                obj = report(version, stage)
                self.good(obj)
                for k in ADDED:
                    self.bad(dict(obj, **{k: 0}))
            for stage in ("input", "session"):
                obj = report(version, "vt")
                value = dict(status=stage, hardware="unknown", error=0)
                if stage == "session":
                    value.update(error=-12906, surface_requested=True)
                obj["results"][0]["vt"] = value
                self.good(obj)
                for k in ADDED:
                    value[k] = False if k == "async_requested" else 0
                    self.bad(obj)
                    del value[k]
            obj = report(version)
            self.bad(dict(obj, version=35-version))
            for k in ADDED:
                changed = deepcopy(obj)
                del vt(changed)[k]
                self.bad(changed)
                changed["results"][0][k] = vt(obj)[k]
                self.bad(changed)
                self.bad(dict(obj, version=16))
        old = V16
        for version in range(16, 10, -1):
            obj = old["report"]()
            self.good(obj)
            for k in ADDED:
                vt(obj)[k] = False if k == "async_requested" else 0
                self.bad(obj)
                del vt(obj)[k]
            if version > 11:
                old = old[f"V{version - 1}"]

    def test_strict_counter_boolean_and_signed_status_types(self):
        for version in VERSIONS:
            invalid = (None, 0.0, 1.0, "0", [], {})
            for n in (*invalid, False, True, -1, 2, 2**32):
                self.bad(report(version, callbacks_at_return=n))
            for n in (*invalid, 0, 1, version != 18):
                self.bad(report(version, async_requested=n))
            for n in (*invalid, False, True, -2**31-1, 2**31):
                self.bad(report(version, wait=n))
            for n in (-2**31, 2**31-1):
                self.good(failure(version, "wait", wait=n, error=n))
            many = failure(version, "duplicate", callbacks=2**32-1, callbacks_at_return=2**32-1)
            self.good(many)
            vt(many)["callbacks_at_return"] += 1
            self.bad(many)

    def test_submit_callback_wait_precedence_and_first_nonzero_error(self):
        for version, submit, callback, wait in product(VERSIONS, (0, -101), (0, -102), (0, -103)):
            if not (submit or callback or wait):
                continue
            stage = "submit" if submit else "callback" if callback else "wait"
            first = submit or callback or wait
            obj = failure(version, stage, submit=submit, callback=callback, wait=wait, error=first,
                          images=1, callbacks_at_return=0, submit_flags=1, callback_flags=2, late=1)
            self.good(obj)
            if submit:
                vt(obj)["wait"] = wait
                self.bad(obj)
                del vt(obj)["wait"]
            for value in (0, -101, -102, -103):
                if value != first:
                    vt(obj)["error"] = value
                    self.bad(obj)
            vt(obj)["error"] = first
            for wrong in ("submit", "callback", "wait", "late", "dropped", "async", "no_image"):
                if wrong != stage:
                    vt(obj)["status"] = wrong
                    self.bad(obj)

    def test_no_callback_is_not_late_by_return_count(self):
        for version in VERSIONS:
            for stage, error in (("no_callback", 0), ("submit", -44), ("wait", -55)):
                obj = failure(version, stage, callbacks=0, callbacks_at_return=0, error=error,
                              submit=-44 if stage == "submit" else 0, wait=-55 if stage == "wait" else 0)
                self.good(obj)
                vt(obj)["status"] = "late"
                self.bad(obj)
                vt(obj)["status"] = stage
                vt(obj)["callbacks_at_return"] = 1
                self.bad(obj)
            self.good(failure(version, "no_image"))
            self.good(failure(version, "duplicate", callbacks=2, callbacks_at_return=1, images=2))
            self.good(failure(version, "late", callbacks=0, callbacks_at_return=0, late=1))

    def test_wait_only_rejects_first_callback_after_return_before_flags_or_pixels(self):
        for flags in (0, 1, 2, 4, 8, 16, 32):
            obj = failure(17, "late", callbacks_at_return=0, callback_flags=flags, images=1)
            self.good(obj)
            for wrong in ("async", "dropped", "interrupted", "flags", "no_image"):
                vt(obj)["status"] = wrong
                self.bad(obj)
        self.good(failure(17, "late", callbacks_at_return=0, callbacks=2))
        self.bad(report(17, callbacks_at_return=0))
        cooked = dict(report(17, callbacks_at_return=0, status="late", late=1), ok=False, status="vt")
        self.bad(cooked)
        self.good(report(18, callbacks_at_return=0))
        self.good(report(18, callbacks_at_return=0, callback_flags=1))
        self.good(failure(18, "no_image", callbacks_at_return=0, callback_flags=1))
        for version in VERSIONS:
            self.good(dict(report(version, status="late", late=1), ok=False, status="vt"))
            self.bad(dict(report(version, status="late"), ok=False, status="vt"))

    def test_only_v18_masks_async_for_verdict_never_in_evidence(self):
        # raw flags, v17 verdict, v18 verdict
        table = ((0, "ok", "ok"), (4, "ok", "ok"), (1, "async", "ok"), (5, "async", "ok"),
                 (2, "dropped", "dropped"), (8, "dropped", "dropped"), (3, "async", "dropped"),
                 (9, "async", "dropped"), (18, "dropped", "dropped"), (16, "interrupted", "interrupted"),
                 (17, "async", "interrupted"), (32, "flags", "flags"), (33, "async", "flags"))
        for version in VERSIONS:
            for raw, sync, async_ in table:
                expected = sync if version == 17 else async_
                for submit, callback in ((raw, 0), (0, raw), (raw, raw), (raw & 1, raw & ~1)):
                    obj = report(version) if expected == "ok" else failure(version, expected, images=1)
                    vt(obj).update(submit_flags=submit, callback_flags=callback)
                    self.good(obj)
                    wrong = failure(version, "async") if expected == "ok" else report(version)
                    vt(wrong).update(submit_flags=submit, callback_flags=callback)
                    self.bad(wrong)
        self.good(failure(18, "callback", callback=-12911, error=-12911, callback_flags=1))
        self.good(failure(18, "wait", wait=-7, error=-7, callback_flags=1))

    def test_pixel_surface_and_handoff_requirements_do_not_change(self):
        for version in VERSIONS:
            for has in (True, False):
                self.good(report(version, has_surface=has))
                self.good(report(version, "counters", has_surface=has))
                for stage in ("timing", "format", "wrap", "identity", "pixels"):
                    obj = dict(report(version, status=stage, has_surface=has), status="vt", ok=False)
                    value = vt(obj)
                    if stage == "timing":
                        value.update(timing=False, duration=False)
                    if stage in ("format", "wrap"):
                        value["error"] = -88
                    if stage == "pixels":
                        value.update(pixel_status="pixels", matched=False, crc=value["crc"] ^ 1)
                    self.good(obj)
                    self.bad(dict(obj, status="ok", ok=True))
            for key in ("surface_requested", "has_surface", "checked", "format", "crc", "matched", "pixel_status"):
                obj = report(version)
                del vt(obj)[key]
                self.bad(obj)
            for key, bad in (("checked", 3110400), ("crc", 0x848353e4), ("has_surface", 1),
                             ("surface_requested", False), ("shared_status", 0)):
                self.bad(report(version, **{key: bad}))
            obj = failure(version, "pixels", images=1, pixel_status="type", matched=False)
            self.good(obj)
            vt(obj)["has_surface"] = False
            self.bad(obj)

    def test_reference_cutoff_wire_and_original_evidence(self):
        for version in VERSIONS:
            for k, value in (("packet_bytes", 12095), ("file_bytes", 92580), ("eligibility", None)):
                obj = report(version)
                obj["results"][0]["reader"][k] = value
                self.bad(obj)
            obj = report(version)
            row = obj["results"][0]
            row["vt_us"] = 5999999 - row["reader_us"]
            self.good(obj)
            row["vt_us"] += 1
            self.bad(obj)
            self.bad(dict(report(version), cpu_mc=80000))
            self.bad(dict(report(version), version=21))
            self.bad(dict(report(version), platform="macos"))
            raw = line(report(version))
            self.assertEqual(parse_av(raw.rjust(4095)), report(version))
            for data in (raw.rjust(4096), raw[:-1], raw+raw, raw.replace(b'"wait":', b'"wait":0,"wait":')):
                with self.assertRaises(ValueError):
                    parse_av(data)


if __name__ == "__main__":
    unittest.main()
