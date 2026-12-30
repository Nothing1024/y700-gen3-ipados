# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic HD97 receipts only. No file, codec, window or device interaction."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

TOOL = Path(__file__).resolve().parents[1]/"tools/tb321fu-av27/protocol.py"
parse_av = runpy.run_path(str(TOOL))["parse_av"]


def line(obj):
    return json.dumps(obj, separators=(",", ":")).encode("ascii") + b"\n"


def reader():
    return dict(status="ok", error=0, file_bytes=92580, tracks=True, markers=1,
                samples=1, timing=True, packet_bytes=12095)


def receipt():
    return dict(status="ok", error=0, hardware="hardware", hardware_status=0, submit=0,
                submit_flags=0, callbacks=1, images=1, callback_flags=0, callback=0,
                pts=True, duration=True, timing=True, late=0)


def pixels():
    return dict(pixel_status="ok", matched=True, format=875704438, checked=3110400,
                crc=0x848353e4, matrix="709", primaries="709", transfer="709")


def report(status="ok"):
    obj = dict(platform="ipados", version=11, ok=status=="ok", status=status,
               t=45, cpu_mc=61500, results=[])
    if status in ("ok", "reader", "vt"):
        row = dict(reader=reader(), reader_us=11856, vt=receipt(), vt_us=76002)
        if status == "reader":
            row["reader"].update(status="packet", packet_bytes=0)
            row.update(vt=None, vt_us=0)
        elif status == "vt":
            row["vt"].update(status="callback", callback=-12911, error=-12911, images=0)
        else:
            row["vt"].update(pixels())
        obj["results"].append(row)
    return obj


def from_vt(v):
    obj = report("ok" if v["status"] == "ok" else "vt")
    obj["results"][0]["vt"] = v
    return obj


def no_calls():
    v = receipt()
    for key in ("callback", "pts", "duration", "timing"):
        del v[key]
    v.update(status="no_callback", callbacks=0, images=0)
    return v


class IDR101(unittest.TestCase):
    def good(self, obj):
        self.assertEqual(parse_av(line(obj)), obj)

    def bad(self, obj):
        with self.assertRaises(ValueError):
            parse_av(line(obj))

    def test_envelope_and_halts(self):
        for status in ("ok", "reader", "vt", "thermal", "snapshot", "reader_exception", "timeout"):
            obj = report(status)
            self.good(obj)
            self.bad(dict(obj,ok=not obj["ok"]))
            self.bad(dict(obj,platform="macos"))
            self.bad(dict(obj,results=[] if obj["results"] else report()["results"]))
        self.good(dict(report("snapshot"), t=0, cpu_mc=0))
        self.good(dict(report("thermal"), t=55, cpu_mc=150000))
        for values in (dict(t=0,cpu_mc=0), dict(t=50,cpu_mc=80000), dict(t=55,cpu_mc=0),
                       dict(version=10), dict(version=True), dict(platform="macos-arm64"),
                       dict(status="decoded_pts"), dict(sequence=None), dict(results=report()["results"]*2)):
            self.bad(dict(report(),**values))
        data = line(report())
        for bad in (data[:-1], data*2, data+b"\n", data[:-1]+b"\r\n", data.replace(b'"reader":',b'"reader":{},"reader":'),
                    data.replace(b'"late":0', b'"late":0,"late":0'), b" "*(4096-len(data))+data):
            with self.assertRaises(ValueError):
                parse_av(bad)

    def test_time_and_same_envelope(self):
        for a,b,valid in ((0,0,True), (5999999,0,True), (0,5999999,True),
                          (1000000,4999999,True), (5999999,1,False), (1,6000000,False), (-1,1,False)):
            obj = report()
            obj["results"][0].update(reader_us=a,vt_us=b)
            (self.good if valid else self.bad)(obj)
        obj = report("reader")
        obj["results"][0]["vt_us"] = 1
        self.bad(obj)
        for status,vt in (("reader",receipt()),("ok",None),("vt",None)):
            obj = report(status)
            obj["results"][0]["vt"] = vt
            self.bad(obj)

    def test_reject_omissions_false_numeric_and_unknown_keys(self):
        for base in ("ok", "reader", "vt"):
            for path in ((), ("results",0), ("results",0,"reader"), ("results",0,"vt")):
                def at(obj):
                    for key in path:
                        obj = obj[key]
                    return obj
                obj = report(base)
                if not at(obj):
                    continue
                for key,value in at(obj).items():
                    with self.subTest(base=base,path=path,key=key):
                        damaged = deepcopy(obj)
                        del at(damaged)[key]
                        self.bad(damaged)
                        if type(value) in (int, bool):
                            damaged = deepcopy(obj)
                            at(damaged)[key] = int(value) if type(value) is bool else bool(value)
                            self.bad(damaged)
                            at(damaged)[key] = float(value)
                            self.bad(damaged)
                        else:
                            damaged = deepcopy(obj)
                            at(damaged)[key] = []
                            self.bad(damaged)
                at(obj)["unknown"] = 0
                self.bad(obj)

    def test_first_packet_progress(self):
        obj = report("reader")
        row = obj["results"][0]
        for status in ("manifest","local_file","sha256","asset","tracks","format","reader","start","read",
                       "marker","sample","grouped","timing","sync","parameters","packet"):
            with self.subTest(status=status):
                f = status not in ("manifest","local_file","sha256")
                tracks = f and status not in ("asset","tracks","format")
                timed = status in ("sync","parameters","packet")
                n = 2 if status == "grouped" else int(timed or status == "timing")
                r = row["reader"] = dict(reader(), status=status, markers=0, file_bytes=92580 if f else 0,
                                         samples=n, packet_bytes=0, timing=timed, tracks=tracks)
                self.good(obj)
                for key,wrong in (("packet_bytes",12095), ("file_bytes",0 if f else 92580),
                                  ("timing", not timed), ("tracks",not tracks), ("markers",9)):
                    row["reader"] = dict(r, **{key:wrong})
                    self.bad(obj)
                row["reader"] = dict(r,error=-12911)
                (self.good if status in ("tracks","reader","start","read") else self.bad)(obj)
                row["reader"] = dict(r,markers=8)
                (self.good if tracks and status not in ("reader","start") else self.bad)(obj)
        for stage,n,acceptable in (("grouped",1,False), ("grouped",2**63-1,True), ("grouped",2**63,False),
                                   ("sample",0,True), ("sample",1,True), ("sample",2,False),
                                   ("read",1,False), ("marker",1,False), ("timing",0,False)):
            row["reader"] = dict(reader(),status=stage,packet_bytes=0,timing=False,samples=n)
            (self.good if acceptable else self.bad)(obj)
        for key,value in (("file_bytes",116251),("packet_bytes",12094),("samples",0),("samples",2),
                          ("markers",9),("error",1),("timing",False),("tracks",False)):
            obj = report()
            obj["results"][0]["reader"][key] = value
            self.bad(obj)

    def test_pre_submit_and_hardware(self):
        for stage,err in (("input",0),("session",0),("session",-12911)):
            v = dict(status=stage,hardware="unknown",error=err)
            self.good(from_vt(v))
            self.bad(from_vt(dict(v,hardware="software")))
            self.bad(from_vt(dict(v,hardware_status=0)))
        self.bad(from_vt(dict(status="input",hardware="unknown",error=1)))
        for hw,code in (("unknown",0), ("unknown",-12900), ("software",0), ("hardware",0)):
            v = dict(receipt(),**pixels(),hardware=hw,hardware_status=code)
            self.good(from_vt(v))
            self.assertEqual(parse_av(line(from_vt(v)))["results"][0]["vt"]["hardware"], hw)
        for hw,code in (("unknown",-2**31-1),("unknown",2**31),("software",-1),("hardware",1),("yes",0)):
            self.bad(from_vt(dict(receipt(),**pixels(),hardware=hw,hardware_status=code)))

    def test_submit_flags_and_callback_failure_order(self):
        for f,stage in ((1,"async"),(2,"dropped"),(8,"dropped"),(16,"interrupted"),(32,"flags"),
                        (31,"async"),(18,"dropped"),(48,"interrupted"),(1<<31,"flags")):
            for key in ("submit_flags","callback_flags"):
                v = dict(receipt(),status=stage,**{key:f})
                self.good(from_vt(v))
                self.bad(from_vt(dict(v,**pixels())))
                self.bad(from_vt(dict(v,status="no_image")))
                self.bad(from_vt(dict(v,status="late",late=1)))
                v.update(status="callback",callback=-12911,error=-12911,late=2)
                self.good(from_vt(v))
                self.bad(from_vt(dict(v,error=0)))
                v.update(status="submit",submit=-5,error=-5)
                self.good(from_vt(v))
                self.bad(from_vt(dict(v,error=-12911)))
        self.good(from_vt(dict(receipt(),**pixels(),submit_flags=4,callback_flags=4)))
        self.good(from_vt(dict(no_calls(),status="submit",submit=-19,error=-19)))
        self.bad(from_vt(dict(no_calls(),status="submit")))
        for k in ("callbacks","images","callback_flags","submit_flags","late"):
            for value in (-1,2**32):
                self.bad(from_vt(dict(receipt(),**pixels(),**{k:value})))

    def test_no_callback_duplicate_and_late(self):
        self.good(from_vt(no_calls()))
        self.good(from_vt(dict(receipt(),status="no_image",images=0)))
        self.good(from_vt(dict(receipt(),status="duplicate",callbacks=2,images=0)))
        self.good(from_vt(dict(receipt(),status="duplicate",callbacks=2**32-1,images=2**32-1,late=1)))
        for kw in (dict(callback=0),dict(timing=False),dict(callback_flags=1),dict(images=1)):
            self.bad(from_vt(dict(no_calls(),**kw)))
        for v in (no_calls(),receipt(),dict(receipt(),**pixels())):
            self.good(from_vt(dict(v,status="late",late=1)))
            self.bad(from_vt(dict(v,status="late",late=0)))
        for kw in (dict(late=1),dict(images=0),dict(images=2),dict(callbacks=2),dict(error=1),
                   dict(pts=False),dict(duration=False),dict(timing=False)):
            self.bad(from_vt(dict(receipt(),**pixels(),**kw)))
        self.bad(from_vt(dict(receipt(),status="duplicate",callbacks=2,images=3)))

    def test_pixels_and_packing(self):
        v = dict(receipt(),status="pixels",pixel_status="type",matched=False)
        self.good(from_vt(v))
        self.bad(from_vt(dict(v,format=875704438)))
        for stage in ("format","dimensions","planes","stride","length","lock","unlock"):
            v = dict(receipt(),status="pixels",pixel_status=stage,matched=False,
                     matrix="other",transfer="missing",primaries="709",format=0 if stage=="format" else 875704438)
            self.good(from_vt(v))
            self.bad(from_vt(dict(v,checked=3110400,crc=0)))
            self.bad(from_vt(dict(v,format=875704438 if stage=="format" else 0)))
            self.good(from_vt(dict(v,status="timing",pts=False,timing=False)))
        v = dict(receipt(),**pixels())
        for kw in (dict(checked=0),dict(format=0),dict(matrix="601"),dict(transfer="unknown"),
                   dict(primaries=""),dict(crc=0x77217939),dict(crc=0x5398afa8),dict(matched=False)):
            self.bad(from_vt(dict(v,**kw)))
        for stage in ("format","wrap","identity","timing"):
            err = -7 if stage in ("format","wrap") else 0
            u = dict(v,status=stage,error=err,timing=stage!="timing",duration=stage!="timing")
            self.good(from_vt(u))
            self.bad(from_vt(dict(u,crc=1)))
        v.update(status="pixels",pixel_status="pixels",matched=False,crc=0)
        self.good(from_vt(v))
        self.bad(from_vt(dict(v,crc=0x848353e4)))
        self.bad(from_vt(dict(v,status="timing")))
        self.good(from_vt(dict(v,status="timing",duration=False,timing=False)))

    def test_faults_return_no_row(self):
        for stage in ("clock","deadline","thermal","cancelled","invalid_call","thread","worker","exception","missing"):
            obj = report("reader")
            obj["results"][0]["reader"].update(status=stage)
            self.bad(obj)
            self.bad(from_vt(dict(receipt(),status=stage)))
            self.bad(from_vt(dict(receipt(),status="pixels",pixel_status=stage,matched=False)))


if __name__ == "__main__":
    unittest.main()
