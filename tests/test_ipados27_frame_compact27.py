# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the compact probe and exercise its actual row codec under sanitizers."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

V3 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_deferred27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, clip, line, sample = (
    V3[k] for k in "APPLE BUILD ENV LAB TOOL WIRE clip line sample".split())
PARSE, MEMORY = WIRE["parse_frame_stream"], WIRE["parse_frame_memory"]
STEPS = V3["STEPS"].copy()
i = STEPS.index("pack")+1
STEPS[i:i] = ["packed", "frame2"]
OPTIONS = dict(progress=True, deferred=True, compact=True)


def prefix(last="done", kb=3421, us=1000):
    records = []
    for step in STEPS:
        item = dict(v=4, step=step, us=us, kb=kb)
        if step == "main":
            item.update(p="ipados")
        if step == "sample":
            item.update(t=45, cpu_mc=74200, gpu_mc=63100)
        records.append(line(item))
        if step == last:
            break
    return b"".join(records)


class Compact(unittest.TestCase):
    def test_stream_and_memory(self):
        terminal = line(dict(sample(), version=4))
        data = prefix(kb=4294967295, us=37999999)+terminal
        self.assertLessEqual(len(data), 4096)
        self.assertEqual(MEMORY(data), dict.fromkeys(STEPS, 4294967295))
        self.assertTrue(PARSE(data)["ok"])
        self.assertEqual(MEMORY(V3["prefix"]()), {})
        self.assertEqual(MEMORY(b'{"v":2,"step":"main","us":0,"p":"ipados"}\n'), {})
        for i, last in enumerate(STEPS):
            raw = prefix(last, kb=0)
            self.assertEqual(MEMORY(raw), dict.fromkeys(STEPS[:i+1], 0))
            report = PARSE(raw)
            self.assertEqual((report["ok"], report["status"], report["stage"]), (False, "interrupted", last))
            self.assertNotIn("clips", report)
            if last != "done":
                with self.assertRaises(ValueError):
                    PARSE(raw+terminal)
        for bad in (prefix(kb=-1), prefix(kb=True), prefix(kb=None), prefix(kb=2**32),
                    prefix().replace(b',"kb":3421', b'', 1), prefix().replace(b"packed", b"pack"),
                    prefix().replace(b"frame2", b"h264-0"), prefix()+terminal.replace(b"921600", b"0"),
                    prefix()+line(dict(sample(), version=3))):
            for parse in (PARSE, MEMORY):
                with self.assertRaises(ValueError):
                    parse(bad)

    def test_failed_first_or_second_image(self):
        for last, status, stage in (("pack", "pack", "pack"), ("packed", "decode", "send"),
                                    ("frame2", "decode", "crc")):
            first = clip(0, 1, stage)
            first["draws"][0].update(checked=0, readback_crc32=0)
            if stage == "pack":
                first["draws"][0]["source_crc32"] = 0
            if stage == "send":
                first["error"] = -12
            data = dict(sample(), version=4, ok=False, status=status, stage="idle",
                        clips=[first, clip(1, 0, "skipped")])
            self.assertEqual(PARSE(prefix(last)+line(data)), data)
            for wrong in {"pack", "packed", "frame2"} - {last}:
                with self.assertRaises(ValueError):
                    PARSE(prefix(wrong)+line(data))

    def test_options(self):
        for kwargs in (dict(compact=True), dict(progress=True, compact=True), dict(compact=True, deferred=True)):
            with self.assertRaises(ValueError):
                BUILD["build"]("unused", **kwargs)

    @unittest.skipUnless(APPLE and shutil.which("ffmpeg"), "Mac compiler and offline FFmpeg required")
    def test_row_codec(self):
        src = (TOOL/"TbFrame27.c").read_text()
        start = src.index("enum { Row =")
        codec = src[start:src.index("#else\nstruct Packed { uLongf", start)]
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#define TB_FRAME_FULL_RES 0
enum { Width=640, Height=360, RGBA=Width*Height*4 };
typedef struct { uint8_t pixels[RGBA]; } AVFrame;
static AVFrame frame;
static uint8_t out[RGBA];
struct Draw { unsigned source; };
static void convert_row(const AVFrame *f, unsigned y, uint8_t *p) {
    memcpy(p, f->pixels + y*Width*4, Width*4);
}
''' + codec + r'''
int main(void) {
    rows = malloc(2*Row);
    assert(rows);
    struct Packed p;
    struct Draw d;
    const size_t sizes[] = {40,52,52,3184,3076,1702};
    const unsigned reference[] = {0xd0da1579,0x56b20949,0x94f55c34,0xc25927cf,0xabe79623,0x9d318bc6};
    for (int i=0; i<6; ++i) {
        assert(fread(frame.pixels, 1, RGBA, stdin) == RGBA);
        assert(pack_rows(&frame,&p,&d) && d.source == crc32(0,frame.pixels,RGBA));
        assert(p.size == sizes[i] && crc32(0,p.bytes,p.size) == reference[i]);
        assert(unpack_rows(&p,out) && !memcmp(out,frame.pixels,RGBA));
        --p.size; assert(!unpack_rows(&p,out));
        p.size+=2; assert(!unpack_rows(&p,out));
    }
    memset(frame.pixels,0xcc,RGBA);
    assert(pack_rows(&frame,&p,&d) && p.size==8 && unpack_rows(&p,out) && !memcmp(out,frame.pixels,RGBA));
    put16(p.bytes,0); assert(!unpack_rows(&p,out));
    put16(p.bytes,Height+1); assert(!unpack_rows(&p,out));
    put16(p.bytes,Height);
    put16(p.bytes+2,0); assert(!unpack_rows(&p,out));
    put16(p.bytes+2,Width+1); assert(!unpack_rows(&p,out));
    p.size=sizeof p.bytes+1; assert(!unpack_rows(&p,out));
    for (size_t i=0; i<RGBA; i+=4) frame.pixels[i]=(uint8_t)(i/4);
    assert(!pack_rows(&frame,&p,&d) && p.size<=sizeof p.bytes);
    free(rows);
}
'''
        ref = runpy.run_path(str(TOOL/"reference.py"))
        images = []

        def collect(planes):
            images.append(ref["rgba"](planes))
            return images[-1]

        with patch.dict(ref["generate"].__globals__, rgba=collect):
            self.assertEqual(ref["generate"](), WIRE["EXPECTED"])
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp)/"rle"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "c", "-",
                            "-fsanitize=address,undefined", "-Wall", "-Wextra", "-Werror", "-lz", "-o", exe],
                           input=code.encode(), env=ENV, check=True)
            subprocess.run([exe], input=b"".join(images), check=True, timeout=10, env=ENV)

    @unittest.skipUnless(APPLE and (LAB/"decoder-macosx-neon/receipt.json").exists(), "No Mac cache")
    def test_host(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp)/"mac", host=True, **OPTIONS)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            memory = {}
            report = WIRE["_parse_stream"](raw, host=True, memory=memory)
            self.assertTrue(report["ok"])
            self.assertEqual(report["clips"], sample()["clips"])
            self.assertEqual(list(memory), STEPS)
            self.assertTrue(all(0 <= n < 2**32 for n in memory.values()))
            self.assertEqual(list(memory.values()), [json.loads(l)["kb"] for l in raw.splitlines()[:-1]])
            with self.assertRaises(ValueError):
                MEMORY(raw)

    @unittest.skipUnless(APPLE and (LAB/"decoder-iphoneos-neon/receipt.json").exists(), "No device cache")
    def test_compile_device_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, **OPTIONS)
            symbols = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_task_info", "_mach_task_self_", "_malloc_zone_pressure_relief",
                             "_crc32", "_accept", "_send", "_sysctlbyname"} <= symbols)
            self.assertFalse(symbols.intersection({"_compress2", "_uncompress2", "_open", "_fopen", "_connect",
                                                   "_task_for_pid", "_recv", "_execve"}))
            self.assertFalse(any(s.startswith(("_IOSurface", "_CVPixel", "_VTDecompression")) for s in symbols))


if __name__ == "__main__":
    unittest.main()
