# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v10. Optional two CPU color sweeps before the unchanged paired Metal paths."""
from pathlib import Path
import json
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

V9 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_notify26.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, PARSE, MEMORY, line = (
    V9[k] for k in "APPLE BUILD ENV LAB TOOL WIRE PARSE MEMORY line".split())
OPTIONS = dict(V9["OPTIONS"], color_pair=True)


def prefix(last="done"):
    return V9["prefix"](last).replace(b'"v":9', b'"v":10')


def report():
    # Include a case in which the control is quicker. Performance never decides validity.
    return dict(V9["report"](), version=10, color_us=[[800, 900, 810, 930, 4100],
                                                       [880, 300, 850, 240, 3400]])


class ColorTiming(unittest.TestCase):
    def test_versions_interruption_and_order(self):
        with self.assertRaises(ValueError):
            BUILD["build"]("unused", color_pair=True)
        self.assertEqual(PARSE(V9["prefix"]()+line(V9["report"]()))["version"], 9)
        data = prefix()+line(report())
        self.assertEqual(PARSE(data), report())
        self.assertEqual(list(MEMORY(data)), V9["STEPS"])
        for stage in V9["STEPS"]:
            obj = PARSE(prefix(stage))
            self.assertEqual((obj["ok"],obj["stage"],obj["version"]), (False,stage,10))
            self.assertNotIn("color_us", obj)
        self.assertTrue(PARSE(data.rjust(4096))["ok"])
        with self.assertRaises(ValueError):
            PARSE(data.rjust(4097))
        for n in range(31):
            groups = []
            for i in range(2):
                first = (n + 1 - i)//2
                groups.append([first,first,n-first,n-first,2*n])
            sample = dict(color_us=groups, clips=[dict(packed=n,decode_us=200)]*2)
            WIRE["_color_times"](sample)
            for i in range(2):
                for j in range(5):
                    original = groups[i][j]
                    groups[i][j] = 0 if original else 1
                    with self.assertRaises(ValueError):
                        WIRE["_color_times"](sample)
                    groups[i][j] = original

    def test_missing_bad_and_double_counted(self):
        for bad in (None, [], {}, [[1]*5], [[1]*5]*3, [[0]*5]*2,
                    [[50,30,50,40,value] for value in (169,300)],
                    [[100,200,50,30,50001]]*2, [[100,200,50,30]]*2,
                    *([[100,200,t,30,49000]]*2 for t in (-1,0,14,True,20.0,"1",None))):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                PARSE(prefix()+line(dict(report(), color_us=bad)))
        missing=report()
        del missing["color_us"]
        for data in (prefix()+line(missing), prefix()+line(V9["report"]()),
                     V9["prefix"]()+line(dict(report(), version=9)),
                     prefix()+line(report()).replace(b'"color_us":', b'"color_us":null,"color_us":')):
            with self.assertRaises(ValueError):
                PARSE(data)

    def test_upper_bound(self):
        # Saturate widths even for mutually exclusive failures, 8-digit durations, 32-bit CRCs.
        high=report()
        for row in high["clips"]+high["baseline"]:
            for key in row:
                if key in ("crc32","source_crc32","readback_crc32"):
                    row[key]=4294967295
                if key in ("decode_us","draw_us","max_draw_us","prep_us","submit_us","wait_us",
                           "verify_us","sleep_us","notify_us","sleep_calls","sleep_over_5ms","max_sleep_us"):
                    row[key]=37999999
                if key in ("notify_calls","notify_timeouts"):
                    row[key]=1920
                if key in ("notify_immediate","notify_fallback"):
                    row[key]=30
                if key in ("max_notify_us","max_metal_us"):
                    row[key]=999999
            row.update(stage="prepared", error=-2147483648, packed_bytes=90968, mismatches=921600,
                       failed_frame=29, slow_frames=30, slow_metal_frames=30)
        high.update(ok=False, status="snapshot", stage="exception", elapsed_us=37999999,
                    cpu_mc=150000, gpu_mc=-40000, color_us=[[37999999]*5]*2)
        pre=prefix().replace(b"74200",b"150000").replace(b"63100",b"-40000")
        self.assertLessEqual(len(pre+line(high)),4096)


class ColorBuild(unittest.TestCase):
    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No iOS cache")
    def test_unsigned_arm64e(self):
        d=BUILD["DECODER"]
        work=LAB/"decoder-iphoneos-neon"
        d["verify_config"](work,neon=True)
        self.assertEqual(json.loads((work/"receipt.json").read_bytes()),d["receipt"](work,neon=True))
        with tempfile.TemporaryDirectory() as folder:
            temp=Path(folder)
            (temp/"Fixtures.h").write_text(d["header"]())
            (temp/"FrameRefs.h").write_text(BUILD["frame_references"]())
            BUILD["SHADER"](temp,"iphoneos",ENV)
            exe=temp/"v10"
            flags=[f"-DTB_FRAME_{n}=1" for n in
                   ("PROGRESS","DEFERRED","COMPACT","ALL","PROFILE","PAIR","POLL","NOTIFY","COLOR_PAIR")]
            p=subprocess.run(["xcrun","--sdk","iphoneos","clang",*d["target_flags"](False,True),*flags,
                              "-O2","-Wall","-Wextra","-Werror","-fno-autolink","-fobjc-arc",
                              "-Wl,-dead_strip","-Wl,-dead_strip_dylibs","-Wl,-no_adhoc_codesign",
                              "-I",temp,"-I",work,"-I",work/d["RELEASE"],TOOL/"TbFrame27.c",
                              TOOL/"TbFrameMetal27.m",*(work/x for x in d["ARCHIVES"]),"-lz","-o",exe],
                             env=ENV,check=True,timeout=45)
            self.assertEqual(p.returncode,0)
            d["audit_neon"](exe,False)
            self.assertNotIn(b"LC_CODE_SIGNATURE",subprocess.check_output(["xcrun","otool","-l",exe],env=ENV))
            imports=set(subprocess.check_output(["xcrun","nm","-u",exe],env=ENV).split())
            self.assertTrue({b"_crc32",b"_clock_gettime_nsec_np",b"_dispatch_semaphore_wait"} <= imports)
            self.assertFalse(imports & {b"_open",b"_recv",b"_connect",b"_execve",b"_task_for_pid"})

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_host_and_both_crc_failures(self):
        with tempfile.TemporaryDirectory() as folder:
            temp=Path(folder)
            builder=BUILD["build_executable"]
            exe=builder(temp/"real",host=True,**OPTIONS)
            data=subprocess.check_output([exe,"--host-test"],env=ENV,timeout=10)
            obj=WIRE["_parse_stream"](data,host=True)
            self.assertTrue(obj["ok"])
            self.assertEqual(obj["version"],10)
            for group in ("clips","baseline"):
                self.assertEqual(sum(r["checked"] for r in obj[group]),110592000//2)
                self.assertEqual([r["readback_crc32"] for r in obj[group]],[0xeaec0d4d,0xbbee3db5])
            # Faults only in a temporary Mac copy. Keep normal decode, RLE and all gates.
            src=(TOOL/"TbFrame27.c").read_text()
            for old,new in (
                ("const unsigned first = (index ^ pick) & 1;", """int fault=atoi(getenv("COLOR_FAULT"));
    const unsigned first = (index ^ pick) & 1;"""),
                ("if (!begin || end <= begin)", """if (fault==3 && index==0 && pick==2) end=begin;
            if (!begin || end <= begin)"""),
                ("crc = crc32(crc, rows, WorkRows*Row);", """if ((fault==1 && !neon && index==0 && pick==0 && y==0) ||
                (fault==2 && neon && index==1 && pick==29 && y==Height-WorkRows))
                rows[WorkRows*Row-1]^=1;
            crc = crc32(crc, rows, WorkRows*Row);"""),
                ("if (time[neon] < 1000)", """if (fault==4 && index==1 && pick==1 && !pass) workEnd=0;
        if (fault==5 && index==0 && pick==1 && pass) workEnd=0;
        if (time[neon] < 1000)""")):
                self.assertEqual(src.count(old),1)
                src=src.replace(old,new)
            (temp/"TbFrame27.c").write_text(src)
            for name in ("TbFrameMetal27.h","TbFrameMetal27.m","protocol.py"):
                shutil.copyfile(TOOL/name,temp/name)
            with patch.dict(builder.__globals__,HERE=temp):
                bad=builder(temp/"fault",host=True,**OPTIONS)
            for case,i,n,why in ((1,0,0,"convert"),(2,1,29,"convert"),(3,0,2,"timeout"),
                                 (4,1,1,"timeout"),(5,0,1,"timeout")):
                run=subprocess.run([bad,"--host-test"],env=dict(ENV,COLOR_FAULT=str(case)),
                                   timeout=10,capture_output=True)
                self.assertEqual(run.returncode,1)
                result=WIRE["_parse_stream"](run.stdout,host=True)
                row=result["clips"][i]
                self.assertEqual((result["status"],row["packed"],row["failed_frame"]),(why,n,n))
                self.assertTrue(all(not c["drawn"] for c in result["clips"]+result["baseline"]))


if __name__ == "__main__":
    unittest.main()
