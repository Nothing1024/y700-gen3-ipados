# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Single-interval decoded Reader. Synthetic receipts only, no media or signing."""
from copy import deepcopy
import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

AV = Path(__file__).resolve().parents[1] / "tools/tb321fu-av27"
P = runpy.run_path(str(AV / "protocol.py"))
BUILD = runpy.run_path(str(AV / "build.py"))
OPTS = dict(local=True, hd=True, hd_hevc=True, reader329=True)
OLD = ("sequence delivery idr handoff shared eligibility main720 surface185 wait215 async215 "
       "port227 record227 sync271 format305").split()


def packet(stage="ok"):
    image = dict(pixel_status="ok", matched=True, checked=1382400, crc=0x877301ad, format=0x34323076,
                 matrix="709", primaries="709", transfer="709", has_surface=True,
                 description_matches=True, pts="match", output_pts="match", dts="match",
                 duration="match", output_duration="match")
    reader = dict(status=stage,error=0,file_bytes=2735,tracks=True,markers=1,ready_markers=1,
                  pts0_markers=1,images=1,terminal=2,image=image)
    row = dict(reader=reader,reader_us=100,handoff=[[[0]*22,[0]*8] for _ in range(2)],
               sync271=[[0]*12 for _ in range(2)],format305=[[0]*6 for _ in range(2)])
    if stage=="decoded_pts":
        image.update(dts="absent", duration="absent", output_duration="absent")
    if stage=="count":
        reader.update(images=0,image=None)
    return dict(version=23,platform="ipados",t=45,cpu_mc=67000,ok=stage=="ok",
                status=stage if stage in ("ok","decoded_pts") else "reader",results=[row])


def line(data):
    return (json.dumps(data,separators=(",",":"))+"\n").encode()


class Reader329(unittest.TestCase):
    def accept(self,obj):
        self.assertEqual(P["parse_av"](line(obj)),obj)

    def reject(self,obj):
        with self.assertRaises(ValueError):
            P["parse_av"](line(obj))

    def test_pixels_completion_and_time_are_distinct(self):
        for stage in ("ok","count","decoded_pts"):
            obj=packet(stage)
            self.accept(obj)
            self.reject(dict(obj,ok=not obj["ok"]))
            self.reject(dict(obj,version=22))
            for k,x in (("images",2),("file_bytes",660),("terminal",3),("tracks",1),
                        ("markers",9),("ready_markers",2),("pts0_markers",2),("error",-1),
                        ("packet_bytes",660),("status","callback")):
                bad=deepcopy(obj)
                bad["results"][0]["reader"][k]=x
                self.reject(bad)
        for key in ("dts","duration","output_duration","output_pts","pts"):
            for value in ("absent","other"):
                obj=packet()
                r=obj["results"][0]["reader"]
                r["image"][key]=value
                self.reject(obj)
                r["status"]="decoded_pts" if value=="absent" and key not in ("pts","output_pts") else "timing"
                obj.update(status="decoded_pts" if r["status"]=="decoded_pts" else "reader",ok=False)
                self.accept(obj)
        for key,value in (("crc",1),("checked",1385344),("matched",False),("has_surface",1),
                          ("format",0x34323066),("pixel_status","pixels"),("description_matches",1),
                          ("matrix","unsupported"),("dts",False),("hardware",True)):
            obj=packet()
            obj["results"][0]["reader"]["image"][key]=value
            self.reject(obj)
        obj=packet("pixels")
        obj["results"][0]["reader"]["image"].update(pixel_status="pixels",matched=False,crc=1)
        self.accept(obj)
        self.reject(dict(obj,status="ok",ok=True))

    def test_no_image_not_success_even_if_counters_rise(self):
        obj=packet("count")
        row=obj["results"][0]
        for point in row["handoff"][1]:
            point[7 if len(point)==22 else 0]=1
        row["sync271"][1]=[1,0,0,7,0,0,7,0,0,1,0,0]
        row["format305"][1]=[7,0,0,1,0,0]
        self.assertIs(P["format305_valid"](row["format305"],row["sync271"],row["handoff"]),True)
        self.accept(obj)
        self.reject(dict(obj,status="ok",ok=True))
        for status in ("counters","vt","decoded_pts"):
            self.reject(dict(obj,status=status))
        row["reader"].update(status="read",terminal=3,error=-11800)
        self.accept(obj)
        row["reader"].update(status="start",markers=0,ready_markers=0,pts0_markers=0)
        self.accept(obj)
        row["reader"].update(status="reader",terminal=None)
        self.reject(obj)
        row.update(handoff=[[None,None],[None,None]],sync271=[None,None],format305=[None,None])
        self.accept(obj)
        row["reader"].update(status="sha256",tracks=False,error=0,file_bytes=0)
        self.accept(obj)

    def test_partial_or_incoherent_reads_and_forged_versions(self):
        for stage in ("ok","decoded_pts","count"):
            for mask in range(1,64):
                obj=packet(stage)
                r=obj["results"][0]
                for i in range(6):
                    if mask & 1<<i:
                        if i<2:
                            r["sync271"][i]=r["format305"][i]=None
                        else:
                            r["handoff"][(i-2)//2][(i-2)%2]=None
                if stage!="count":
                    self.reject(obj)
                    obj.update(ok=False,status="counters")
                self.accept(obj)
            for key,value in (("vt",None),("vt_us",0),("reader_us",6000000),("reader_us",True),
                              ("sync271",[[0]*12,None]),("format305",[[0]*6,[0]*5])):
                obj=packet(stage)
                obj["results"][0][key]=value
                self.reject(obj)
        for stage in ("thermal","snapshot","reader_exception","timeout"):
            obj=dict(packet(),status=stage,ok=False)
            self.reject(obj)
            self.accept(dict(obj,results=[]))
        obj=packet()
        row=obj["results"][0]
        row["format305"][0][0]=1
        self.reject(obj)
        self.accept(dict(obj,status="counters",ok=False))
        for key,x in (("platform","macos"),("t",60),("cpu_mc",80000),("version",True)):
            self.reject(dict(packet(),**{key:x}))
        good=line(packet())
        for raw in (good.rjust(4096),good[:-1],good+good,good.replace(b'"reader":',b'"reader":null,"reader":')):
            with self.assertRaises(ValueError):
                P["parse_av"](raw)

    def test_early_stop_duplicate_and_observations_do_not_invent_a_verdict(self):
        for stage,n,end in (("marker",1,1),("extra",2,1),("read",1,3),("sample",1,2),
                            ("description",1,2),("pixels",1,2)):
            obj=packet(stage)
            r=obj["results"][0]["reader"]
            r.update(terminal=end,images=n)
            if stage=="marker":
                r["markers"]=8
            if stage=="description":
                r["image"]["description_matches"]=False
            if stage=="pixels":
                times={k:"match" for k in ("pts","output_pts","dts","duration","output_duration")}
                r["image"]=dict(times,pixel_status="type",matched=False)
            self.accept(obj)
            self.reject(dict(obj,ok=True,status="ok"))
            for incompatible in (dict(status="ok"),dict(status="count"),dict(terminal=True)):
                bad=deepcopy(obj)
                bad["results"][0]["reader"].update(incompatible)
                self.reject(bad)
        for visible in (True,False):
            obj=packet()
            obj["results"][0]["reader"]["image"]["has_surface"]=visible
            self.accept(obj)
        obj=packet("sample")
        obj["results"][0]["reader"].update(terminal=1,image=None)
        self.accept(obj)
        obj["results"][0]["reader"]["status"]="extra"
        self.reject(obj)

    def test_build_is_explicit_and_does_not_compile_direct_vt(self):
        build=BUILD["build"]
        with patch.dict(build.__globals__,build_executable=lambda p,**kw:kw):
            self.assertNotIn("reader329",build(".",local=True,hd=True,hd_hevc=True))
            self.assertIs(build(".",**OPTS)["reader329"],True)
        calls=[]
        def stub(cmd,**kwargs):
            calls.append(cmd)
            self.assertNotIn("SDKROOT",kwargs["env"])
            Path(cmd[cmd.index("-o")+1]).write_bytes(b"stub")
        with tempfile.TemporaryDirectory() as d,patch.object(subprocess,"run",stub):
            out=Path(d)/"bin"
            for key in OLD:
                with self.assertRaises(ValueError):
                    build(d,**(OPTS|{key:True}))
            for key in ("local","hd","hd_hevc"):
                with self.assertRaises(ValueError):
                    build(d,**(OPTS|{key:False}))
            for bogus in (1,0,None,[],{},"yes"):
                with self.assertRaises(ValueError):
                    build(d,**dict(OPTS,reader329=bogus))
            flags=["--local","--hd","--hd-hevc","--reader329"]
            for bad in (flags+["--reader329"],flags[:-1]+["--read"],flags[1:],flags+["--l"],flags+["--idr"],flags+["--format305"]):
                with patch.object(sys,"argv",["build.py","--host","--output",str(out),*bad]), \
                        contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                    runpy.run_path(str(AV/"build.py"),run_name="__main__")
            self.assertEqual(calls,[])
            with patch.object(sys,"argv",["build.py","--host","--output",str(out),*flags]):
                runpy.run_path(str(AV/"build.py"),run_name="__main__")
            args,=calls
            self.assertEqual([a for a in args if isinstance(a,str) and a.startswith("-DTB_AV_")],
                             ["-DTB_AV_LOCAL=1","-DTB_AV_HD89=1","-DTB_AV_HEVC90=1","-DTB_AV_READER329=1"])
            self.assertEqual([Path(s).name for s in args if str(s).endswith(".m")],
                             ["TbAvHD89.m","HD97Reader.m","HD97Pixel.m"])
            self.assertNotIn("VideoToolbox",args)
