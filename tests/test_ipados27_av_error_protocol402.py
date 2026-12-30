# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Two independent bounded NSError chains. Synthetic receipts only."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_native_protocol392.py")))
line, parse = OLD["line"], OLD["parse"]
ROUTES = ("reader","native389")


def packet(main="ok", raw="ok", transfer="ok"):
    p = OLD["packet"]("count" if main in ("start", "read") else main,
                      "count" if raw in ("start", "read") else raw, transfer)
    p["version"] = 27
    row, = p["results"]
    for key, status in zip(ROUTES, (main, raw)):
        r = row[key]
        r["errors"] = []
        if status in ("start", "read"):
            r.update(status=status, terminal=3, error=-11800, errors=[["av", -11800], ["osstatus", -1]])
            if status == "start":
                r.update(markers=0, ready_markers=0, pts0_markers=0)
    return p


class ErrorProtocol402(unittest.TestCase):
    def accept(self, p):
        self.assertEqual(parse(line(p)), p)

    def reject(self, p):
        with self.assertRaises(ValueError):
            parse(line(p))

    def test_exact_chains_independent_of_result_priority(self):
        for main in ("ok", "count", "decoded_pts", "start", "read"):
            for raw in ("ok", "count", "start", "read"):
                p = packet(main, raw)
                self.accept(p)
                self.reject(dict(p,ok=not p["ok"]))
                for key in ROUTES:
                    bad = deepcopy(p)
                    del bad["results"][0][key]["errors"]
                    self.reject(bad)
                # v26 remains bound to the old exact shapes.
                self.reject(dict(p,version=26))
                old = dict(deepcopy(p),version=26)
                for key in ROUTES:
                    del old["results"][0][key]["errors"]
                self.accept(old)
                self.reject(dict(old,version=27))

    def test_zero_code_object_empty_chain_and_signed_bounds(self):
        for stage in ("start","read"):
            p = packet(stage,stage)
            row, = p["results"]
            for key in ROUTES:
                r = row[key]
                r.update(error=0,errors=[])
                self.accept(p)
                r["errors"] = [["other",0]]
                self.accept(p)
                for n in (-2**63,2**63-1):
                    r.update(error=n, errors=[["av",n],["osstatus",0],["posix",2**63-1],["cocoa",-2**63]])
                    self.accept(p)
                    r["errors"][0][1] += 1 if n < 0 else -1
                    self.reject(p)
                    r["errors"][0][1] = n
                r["errors"] = []
                self.reject(p)
                r.update(error=0)

    def test_reject_text_unknown_categories_booleans_and_bad_pairs(self):
        invalid = (None, 0, False, "nil", {}, [], [None], [[-11800]], ["av",-11800],
                   [["av",-11800,"text"]], [["av",-11800]]*5, [["av",-11800],[]])
        for key in ROUTES:
            p = packet("read","read")
            r = p["results"][0][key]
            for v in invalid:
                r["errors"] = v
                self.reject(p)
            for domain in ("AV","av ","AVFoundationErrorDomain","<tag>","/path","",None,0,{},[]):
                r["errors"] = [["av",-11800],[domain,1]]
                self.reject(p)
            for code in (-2**63-1,2**63,False,True,"1",1.0,None,[],{}):
                r.update(error=0, errors=[["other",code]])
                self.reject(p)
                r["errors"] = [["other",0],["cocoa",code]]
                self.reject(p)
            r.update(error=False,errors=[])
            self.reject(p)

    def test_only_start_and_read_may_export_codes(self):
        for key in ROUTES:
            for main, raw in (("ok","ok"),("count","count"),("decoded_pts","timing")):
                p = packet(main,raw)
                p["results"][0][key]["errors"] = [["av",0]]
                self.reject(p)
            p = packet("count","count")
            row, = p["results"]
            r = row[key]
            r.update(status="tracks",tracks=False,error=-11,terminal=None,markers=0,ready_markers=0,pts0_markers=0)
            if key == "reader":
                row.update(handoff=[[None,None],[None,None]],sync271=[None,None],format305=[None,None])
            self.accept(p)
            r["errors"] = [["av",-11]]
            self.reject(p)
        p = packet("count","read")
        row, = p["results"]
        row["native389"]["transfer"]["errors"] = []
        self.reject(p)
        p = packet()
        p["results"][0]["native389"]["sample"]["errors"] = []
        self.reject(p)

    def test_stops_budget_counter_precedence_and_line_limits(self):
        p = packet("count","read")
        row, = p["results"]
        row.update(reader_us=1,plain_us=5999998)
        self.accept(p)
        row["plain_us"] += 1
        self.reject(p)
        p = packet("decoded_pts")
        row, = p["results"]
        row["sync271"][1] = row["format305"][1] = None
        self.reject(p)
        p.update(status="counters")
        self.accept(p)
        for stage in ("thermal","snapshot","reader_exception","timeout"):
            stopped = dict(p,status=stage)
            self.reject(stopped)
            self.accept(dict(stopped,results=[]))
        for version in (28,True,27.0,"27"):
            self.reject(dict(p,version=version))
        raw = line(packet("read","start"))
        for bad in (raw+raw, raw[:-1], raw.rjust(4096), raw.replace(b'"errors":',b'"errors":[],"errors":')):
            with self.assertRaises(ValueError):
                parse(bad)


if __name__ == "__main__":
    unittest.main()
