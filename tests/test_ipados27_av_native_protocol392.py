# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v26 raw Reader and independent transfer. Synthetic protocol receipts only."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_plain_protocol379.py")))
line, parse = OLD["line"], OLD["parse"]


def packet(main="ok", raw="ok", transfer="ok", *, kind="image"):
    p = OLD["packet"](main)
    row, = p["results"]
    c = row["native389"] = row.pop("plain377")
    del c["image"], c["images"]
    s = dict(kind=kind, one=True, ready=True, format=0x32767579, description=True,
             has_surface=False if kind in ("image", "both") else None, timing=raw != "timing",
             checked=1843200, crc=0xb2dddb95, matched=raw != "payload")
    if kind in ("both", "neither"):
        s.update(checked=0, crc=None, matched=False)
    output = raw != "count"
    c.update(status=raw, outputs=int(output), sample=s if output else None, markers=4,
             ready_markers=2, pts0_markers=1)
    final = transfer in ("pixels", "ok")
    c["transfer"] = dict(status=transfer, error=0 if final else -1,
                         src_surface=None if transfer == "source" else True,
                         dst_surface=None if transfer in ("source","fill","destination") else False,
                         checked=1382400 if final else 0, crc=0x7231fb6d if final else None,
                         matched=transfer == "ok")
    status = ("reader" if main == "count" else "native389" if raw != "ok" or transfer != "ok"
              else "decoded_pts" if main == "decoded_pts" else "ok")
    p.update(status=status, ok=status == "ok", version=26)
    return p


class NativeProtocol392(unittest.TestCase):
    def accept(self, p):
        self.assertEqual(parse(line(p)), p)

    def reject(self, p):
        with self.assertRaises(ValueError):
            parse(line(p))

    def bad_fields(self, p, path, values):
        for name, value in values:
            obj = deepcopy(p)
            item = obj["results"][0]
            for k in path:
                item = item[k]
            item[name] = value
            with self.subTest(path=path, key=name, value=value):
                self.reject(obj)

    def test_order_matrix_and_no_cross_credit(self):
        for main in ("ok", "decoded_pts", "count"):
            for raw in ("ok", "count", "payload", "timing"):
                for step in ("source", "fill", "destination", "session", "transfer", "pixels", "ok"):
                    p = packet(main, raw, step)
                    self.accept(p)
                    self.reject(dict(p, ok=not p["ok"]))
                    if not p["ok"]:
                        self.reject(dict(p, status="ok", ok=True))
                    row, = p["results"]
                    row["sync271"][1] = row["format305"][1] = None
                    if p["status"] in ("ok", "decoded_pts"):
                        self.reject(p)
                        p.update(status="counters", ok=False)
                    self.accept(p)
                    row["handoff"][0][0][0] = False
                    self.reject(p)

    def test_sample_shape_readiness_and_active_bytes(self):
        path = ("native389", "sample")
        for kind in ("image", "block"):
            p = packet("count", kind=kind)
            self.accept(p)
            self.bad_fields(p, path, (("kind","neither"), ("kind","both"), ("kind",None),
                            ("one",1), ("one",False), ("ready",0), ("ready",False),
                            ("description",False), ("timing",1), ("timing",False),
                            ("format",None), ("format",True), ("format",0x34323076),
                            ("has_surface", None if kind == "image" else False),
                            ("has_surface",0), ("crc",0x7231fb6d), ("checked",True),
                            ("checked",1382400), ("matched",1), ("byte_match",True)))
        for kind in ("image", "block", "both", "neither"):
            p = packet("ok", "payload", kind=kind)
            s = p["results"][0]["native389"]["sample"]
            # Same CRC does not establish byte equality, even for an unambiguous kind.
            self.accept(p)
            s.update(ready=False, one=False, checked=0, crc=None, description=False, format=None)
            self.accept(p)
            self.bad_fields(p, path, (("matched",True), ("crc",0), ("description",True),
                            ("format",0), ("format",2**32), ("checked",False), ("kind",[])))
            s["has_surface"] = None
            self.accept(p)
        p = packet("ok", "payload")
        s = p["results"][0]["native389"]["sample"]
        for crc in (0, 2**32-1):
            s.update(crc=crc)
            self.accept(p)
        self.bad_fields(p, path, (("crc",False), ("crc",-1), ("crc",2**32)))

    def test_transfer_shape_and_timing_do_not_depend_on_reader(self):
        path = ("native389", "transfer")
        for step in ("source", "fill", "destination", "session", "transfer", "pixels", "ok"):
            p = packet("count", "count", step)
            v = p["results"][0]["native389"]["transfer"]
            for k in ("src_surface", "dst_surface"):
                self.bad_fields(p, path, ((k, 0), (k, True if v[k] is None else None)))
            self.bad_fields(p, path, (("status","bad"), ("error",True), ("error",2**31),
                            ("error",-2**31-1), ("checked",1843200), ("matched",1),
                            ("matched",not v["matched"]), ("crc",True), ("extra",None)))
            if step in ("ok","pixels"):
                self.bad_fields(p, path, (("error",1), ("checked",0), ("crc",None)))
            else:
                for code in (-2**31, 0, 2**31-1):
                    v["error"] = code
                    self.accept(p)
                v.update(checked=1382400, crc=0x7231fb6d)
                self.reject(p)
        self.bad_fields(packet(), path, (("crc",0xb2dddb95),))
        p = packet("ok", "ok", "pixels")
        p["results"][0]["native389"]["transfer"].update(checked=0, crc=None)
        self.accept(p)

    def test_setup_early_termination_and_distinct_markers(self):
        for stage in ("local_file","sha256","asset","tracks","format","reader"):
            p = packet("ok","count")
            p["status"] = "native389"
            c = p["results"][0]["native389"]
            c.update(terminal=None, tracks=stage=="reader", status=stage, markers=0,
                     ready_markers=0, pts0_markers=0)
            if stage in ("local_file","sha256"):
                c.update(file_bytes=0)
                self.reject(p)
                c.update(transfer=None)
            self.accept(p)
            if c["file_bytes"]:
                self.bad_fields(p, ("native389",), (("transfer",None),))
            self.bad_fields(p, ("native389",), (("terminal",1), ("markers",1), ("file_bytes",2735)))
        for stage, n, terminal in (("start",0,3), ("read",1,3), ("sample",0,1), ("sample",1,2),
                                   ("marker",1,1), ("extra",2,2)):
            p = packet("count", "ok" if n else "count")
            c = p["results"][0]["native389"]
            c.update(status=stage, outputs=n, terminal=terminal)
            if stage == "start":
                c.update(markers=0, ready_markers=0, pts0_markers=0)
            if stage == "marker":
                c.update(markers=8)
            self.accept(p)
            self.bad_fields(p, ("native389",), (("terminal",True), ("outputs",True),
                            ("sample", None if n else {}), ("outputs",0 if n else 1),
                            ("markers",9), ("pts0_markers",9), ("images",1)))
        p = packet("count", "count")
        self.bad_fields(p, ("native389",), (("status","ok"), ("status","decoded_pts"),
                        ("status","marker"), ("terminal",3), ("tracks",1),
                        ("ready_markers",5), ("error",1), ("error",False)))

    def test_version_exact_shape_and_shared_deadline(self):
        p = packet()
        row, = p["results"]
        for key in ("native389", "plain_us"):
            self.reject(dict(p, results=[{k:v for k,v in row.items() if k != key}]))
        for k in ("native389", "plain377", "vt", "native_us", "plain_us", "reader_us"):
            self.bad_fields(p, (), ((k,False),))
        for old in (23,24,25,27,26.0,True):
            self.reject(dict(p,version=old))
        self.reject(dict(OLD["packet"](), version=26))
        for status in ("snapshot","timeout","thermal","reader_exception"):
            q = dict(p,ok=False,status=status)
            self.reject(q)
            self.accept(dict(q,results=[]))
        row.update(reader_us=5999999, plain_us=0)
        self.accept(p)
        row.update(plain_us=1)
        self.reject(p)
        raw = line(packet())
        for invalid in (raw+raw, raw[:-1], raw.rjust(4096),
                        raw.replace(b'"sample":', b'"sample":null,"sample":')):
            with self.assertRaises(ValueError):
                parse(invalid)


if __name__ == "__main__":
    unittest.main()
