# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v12 IDR receipts. Never invoke a reader, decoder or device."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest


V11 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_idr_protocol101.py")))
line, parse_av = V11["line"], V11["parse_av"]
handoff109_valid = runpy.run_path(str(V11["TOOL"]))["handoff109_valid"]
MATCH = (7, 8, 9, 10, 16, 5)


def point(value=0):
    d = [value]*22
    return [d, [value]*8]


def pair():
    before, after = point(), point()
    for i in (0, 1, 2, 7, 9, 12, 15):
        after[0][i] = 1
    after[1][:6] = [after[0][i] for i in MATCH]
    return [before, after]


def report(status="ok"):
    """Return an independent v12 record. A counters result models a missing final array."""
    obj = V11["report"]("ok" if status == "counters" else status)
    obj.update(version=12, status=status, ok=status == "ok")
    if obj["results"]:
        handoff = [[None, None], [None, None]] if status == "reader" else pair()
        if status == "counters":
            handoff[1][1] = None
        obj["results"][0]["handoff"] = handoff
    return obj


def with_pair(status, evidence):
    obj = report(status)
    obj["results"][0]["handoff"] = evidence
    return obj


class Handoff109(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def classify(self, evidence, valid):
        self.assertIs(handoff109_valid(evidence), valid)
        self.good(with_pair("ok" if valid else "counters", evidence))
        self.bad(with_pair("counters" if valid else "ok", evidence))
        # Preserve the callback error even if the counters cannot be compared.
        self.good(with_pair("vt", evidence))
        self.bad(dict(with_pair("vt", evidence), status="counters"))

    def test_all_combinations_of_missing_samples(self):
        for mask in range(16):
            evidence = pair()
            for i in range(4):
                if mask & (1 << i):
                    evidence[i//2][i%2] = None
            self.classify(evidence, mask == 0)
            # No samples can have been taken if reading the IDR failed.
            (self.good if mask == 15 else self.bad)(with_pair("reader", evidence))
        obj = report("reader")
        obj["results"][0]["vt_us"] = 1
        self.bad(obj)

    def test_exact_six_mirrors_and_unsigned_cumulative_values(self):
        limit = 2**32-1
        self.classify([point(), point()], True)
        self.classify([point(limit), point(limit)], True)
        self.classify([point(), point(limit)], True)
        # Six distinct values catch swapped indexes and unadjusted original positions.
        before = [list(range(22)), [7, 8, 9, 10, 16, 5, 51, 57]]
        after = [[x+100 for x in vector] for vector in before]
        evidence = [before, after]
        self.classify(evidence, True)
        for i in range(2):
            for j in range(6):
                bad = deepcopy(evidence)
                bad[i][1][j] += 1
                self.classify(bad, False)
        # Isolate monotonicity, including the two unmirrored raster fields.
        for group, length in enumerate((22, 8)):
            for j in range(length):
                decreasing = [point(), point()]
                decreasing[0][group][j] = 1
                if group == 0 and j in MATCH:
                    decreasing[0][1][MATCH.index(j)] = 1
                if group == 1 and j < 6:
                    decreasing[0][0][MATCH[j]] = 1
                self.classify(decreasing, False)

    def test_malformed_samples_are_not_missing(self):
        def malformed(item):
            with self.assertRaises(ValueError):
                handoff109_valid(item)
            for status in ("ok", "reader", "vt", "counters"):
                self.bad(with_pair(status, item))

        for item in (None, False, [], {}, [point()], pair()+[point()], [None, None],
                     [[None], point()], [point(), [None]*3], [point(), {}]):
            malformed(item)
        for i in range(4):
            width = (22, 8)[i%2]
            for value in (False, 1, "", {}, [], [0]*(width-1), [0]*(width+1), [0]*24,
                          *([0]*(width-1)+[bad] for bad in (None, True, False, 1.0, "0", -1, 2**32, []))):
                # A missing first vector must not hide a later malformed vector.
                evidence = [[None, None], [None, None]]
                evidence[i//2][i%2] = value
                malformed(evidence)
        with self.assertRaises(ValueError):
            handoff109_valid(tuple(pair()))

    def test_v11_precedence_and_limits(self):
        for status in ("reader", "vt", "ok", "thermal", "snapshot", "reader_exception", "timeout"):
            legacy = V11["report"](status)
            self.good(legacy)
            current = report(status)
            self.good(current)
            self.bad(dict(current, ok=not current["ok"]))
            self.bad(dict(current, platform="macos"))
            self.bad(dict(current, handoff=pair()))
            if current["results"]:
                self.bad(dict(legacy, version=12))
                self.bad(dict(current, version=11))
                self.bad(dict(current, version=10))
            else:
                self.bad(dict(current, results=report()["results"]))
        self.good(dict(report("snapshot"), t=0, cpu_mc=0))
        self.good(dict(report("thermal"), t=55, cpu_mc=150000))
        self.bad(dict(report("counters"), results=[]))
        self.bad(dict(report("counters"), ok=True))
        self.bad(dict(report("counters"), cpu_mc=80000))
        for status in ("vt", "counters", "ok"):
            obj = report(status)
            obj["results"][0].update(reader_us=1, vt_us=5999999)
            self.bad(obj)
        for key, value in (("crc", 0), ("images", 0), ("timing", False), ("error", -12911)):
            obj = report("counters")
            obj["results"][0]["vt"][key] = value
            self.bad(obj)
        packet = line(report())
        self.assertEqual(parse_av(packet.rjust(4095)), report())
        for raw in (packet.rjust(4096), packet[:-1], packet+packet,
                    packet.replace(b'"handoff":', b'"handoff":null,"handoff":')):
            with self.assertRaises(ValueError):
                parse_av(raw)


if __name__ == "__main__":
    unittest.main()
