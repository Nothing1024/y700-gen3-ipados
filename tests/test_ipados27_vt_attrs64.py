# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bounded public metadata only. Reuse the 62 synthetic, decoder-free observer."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_vt_layout62.py")))
HERE, POOL, BUILD = (OLD[k] for k in ("HERE", "POOL", "BUILD"))
parse, line = POOL["parse_attrs"], OLD["line"]


def rejected():
    row = OLD["example"]()
    row["layout"].update(stop="attributes", attrs=None, a=None, b=None, c=None)
    row.update(version=2, evidence=dict(reason="format_list", count=7, size=[1280, 720],
               align=[128, 4096], extended=[-1, -1, -1, 16], format=[2, 2, 3], surface=1))
    return row


class PublicAttrs(unittest.TestCase):
    def test_modes_and_versions(self):
        with patch.dict(BUILD["build"].__globals__, build_executable=lambda p, **kw: calls.append(kw)):
            calls = []
            BUILD["build"](Path("."), layout=True)
            BUILD["build"](Path("."), layout=True, attrs=True)
            self.assertNotIn("attrs", calls[0])
            self.assertTrue(calls[1]["attrs"] is True and calls[1]["layout"] is True)
        for enabled, layout in ((True, False), (True, 1), (0, True), (1, True), (None, True)):
            with self.assertRaises(ValueError):
                BUILD["build_executable"](None, attrs=enabled, layout=layout)
        row = rejected()
        old = dict(row, version=1)
        del old["evidence"]
        p, = parse(line(row))
        self.assertEqual(p, POOL["parse_layout"](line(row), attrs=True)[0])
        self.assertEqual({k: v for k, v in p.items() if k not in ("version", "evidence")},
                         {k: v for k, v in OLD["PARSE"](line(old))[0].items() if k != "version"})
        self.assertFalse(p["ok"] or p["decode_ok"] or p["frames"])
        with self.assertRaises(ValueError):
            OLD["PARSE"](line(row))
        with self.assertRaises(ValueError):
            POOL["parse_layout"](line(row), attrs=1)
        for r in (old, dict(old, version=2), dict(row, evidence=None), dict(row, version=1),
                  dict(row, version=2.0), dict(row, layout=OLD["example"]()["layout"])):
            with self.assertRaises(ValueError):
                parse(line(r))
        for packet in (line(row)*2, line(row)[:-1], b" "*4096+line(row),
                       line(row).replace(b'"surface":1', b'"surface":0,"surface":1')):
            with self.assertRaises(ValueError):
                parse(packet)
        row.update(stage=0, status=0, steps=[[0, 0, 1, 0, 4, 1, 7, 875704438, 1]], layout=None)
        with self.assertRaises(ValueError):
            parse(line(row))
        self.assertTrue(parse(line(dict(row, evidence=None)))[0]["ok"])

    def test_closed_domains_and_cross_checks(self):
        damaged = [
            dict(extra=False), dict(reason="row"), dict(reason=True), dict(count=7.0),
            dict(count=6), dict(count=66), dict(count=-1, reason="source"), dict(count=65, reason="count"),
            dict(align=[True, 4]), dict(align=[-4, 1]), dict(extended=[-2, -3, 16385, 1]),
            dict(extended=[]), dict(size=[1280]), dict(size=[1280, 720.0]),
            dict(surface=None), dict(surface=False), dict(surface=4), dict(format=[2, 2, False]),
            dict(format=[2, 2, 7]), dict(format=[2, 2, 0]), dict(format=[2, 17, 1]),
            dict(format=[2, 18, 0]), dict(format=[2, 3, 32]), dict(format=[2, 2, -1]),
            dict(format=[1, 1, 1], reason="surface"), dict(format=[1, 1, 16], reason="format"),
            dict(format=[3, 0, 16], reason="format"), dict(format=[1, 1, 3], reason="format"),
        ]
        for changes in damaged:
            r = rejected()
            r["evidence"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse(line(r))
        r = rejected()
        r["layout"]["a"] = [None, -6662, 0, 0, 0, 0]
        with self.assertRaises(ValueError):
            parse(line(r))

    @unittest.skipUnless(sys.platform == "darwin", "requires a macOS SDK")
    def test_live_observer_code_with_fake_pools(self):
        app = (HERE / "TbVideo27.c").read_text()
        negotiation = (HERE / "Negotiation27.h").read_text()
        layout = (HERE / "Layout62.h").read_text()

        def part(src, a, b):
            return src[src.index(a):src.index(b, src.index(a))]

        mock = OLD["MOCK"] + r'''
#define TB_VIDEO_ATTRS 1
#undef CVPixelBufferPoolGetPixelBufferAttributes
#define CVPixelBufferPoolGetPixelBufferAttributes(p) (scenario==19 ? NULL : \
    (scenario==20 ? (CFDictionaryRef)kCFBooleanTrue : (CFDictionaryRef)(p)))
static bool hot;
static CFTypeRef format_item(CFArrayRef list,CFIndex i) {
    assert(CFArrayGetCount(list)<=16);
    if (scenario==43) now+=500000000;
    if (scenario==44) hot=true;
    if (scenario==45) now+=10000000000ull;
    return CFArrayGetValueAtIndex(list,i);
}
#define CFArrayGetValueAtIndex format_item
#define recheck(g) (hot ? "thermal" : recheck(g))
'''
        unit = (mock + part(app, "struct Report {", "static int format_black(")
                + part(negotiation, "struct NegotiatedStep {", "static bool negotiation_time(")
                + part(negotiation, "static bool negotiation_stop(struct Negotiation *n, struct Gate *gate, uint64_t start) {",
                       "static void negotiate_session(")
                + part(negotiation, "static int negotiation_step_json(", "#if TB_VIDEO_LAYOUT")
                + part(layout, "struct Layout62 {", "static bool negotiate_clips(")
                + OLD["DRIVER"].rstrip()[:-1] + EXTENDED)
        for name in ("VTDecompressionSessionCreate", "VTDecompressionSessionDecodeFrame", "socket(",
                     "CVPixelBufferLockBaseAddress", "CVPixelBufferGetBaseAddress", "IOSurfaceGetID",
                     "CFDictionaryGetKeysAndValues", "CFDictionaryApplyFunction", "CFCopyDescription"):
            self.assertNotIn(name, unit)
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "attrs"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "c", "-", "-Wall", "-Wextra",
                            "-Werror", "-Os", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-framework", "CoreFoundation", "-framework", "CoreVideo", "-framework", "VideoToolbox",
                            "-o", exe], input=unit.encode(), env=env, timeout=35, check=True)
            raw = subprocess.check_output([exe], env=env, timeout=5).splitlines(keepends=True)
        reasons = {8: "format", 16: "surface", 18: "row"}
        more = ("source source count count format_list format_list format_list width height format format "
                "row plane bottom left top right surface width format format format_list row width").split()
        reasons.update(enumerate(more, start=19))
        self.assertEqual(len(raw), 19 + len(more) + 3)
        for i, packet in enumerate(raw):
            with self.subTest(i=i):
                self.assertLess(len(packet), 700)
                for marker in (b"opaque", b"135792468", b"IOSurface", b"PixelFormat", b"0x"):
                    self.assertNotIn(marker, packet)
                row, = parse(packet)
                self.assertFalse(row["ok"])
                d = row["evidence"]
                if i not in reasons:
                    self.assertIsNone(d)
                    if i >= 43:
                        self.assertEqual(row["layout"]["stop"], ("budget", "thermal", "deadline")[i-43])
                        self.assertIsNone(row["layout"]["a"])
                    continue
                self.assertEqual(d["reason"], reasons[i])
                self.assertEqual(row["layout"]["stop"], "attributes")
                for key in ("attrs", "a", "b", "c"):
                    self.assertIsNone(row["layout"][key])
                expected = {16: ("surface", 2), 19: ("count", -1), 21: ("count", 2),
                            22: ("count", 65), 23: ("format", [2, 0, 0]), 24: ("format", [2, 5, 31]),
                            25: ("format", [2, 17, 0]), 26: ("size", [-1, 720]),
                            27: ("size", [1280, -2]), 28: ("format", [3, 0, 0]),
                            29: ("format", [0, 0, 0]), 36: ("surface", 3), 37: ("size", [-3, 720]),
                            38: ("format", [1, 1, 8]), 39: ("format", [2, 1, 16]),
                            40: ("format", [2, 16, 1]), 41: ("align", [8192, 3]), 42: ("size", [-2, 720])}
                if i in expected:
                    name, value = expected[i]
                    self.assertEqual(d[name], value)


EXTENDED = r'''
    for (scenario=19;scenario<=45;++scenario) {
        hot=false;
        source=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
        const CFStringRef fmt=kCVPixelBufferPixelFormatTypeKey;
        put(kCVPixelBufferWidthKey,1280,false);
        put(kCVPixelBufferHeightKey,720,false);
        put(fmt,875704438,false);
        if (scenario!=21) put(CFSTR("opaque"),135792468,false);
        switch (scenario) {
        case 19: case 20: break;
        case 21: CFDictionaryRemoveValue(source,fmt); break;
        case 22:
            for (int i=0;i<65;++i) {
                CFNumberRef key=CFNumberCreate(NULL,kCFNumberIntType,&i);
                CFDictionarySetValue(source,key,kCFBooleanTrue);
                CFRelease(key);
            }
            break;
        case 23: case 24: case 25: case 39: case 40: case 43: case 44: case 45: {
            CFMutableArrayRef list=CFArrayCreateMutable(NULL,0,&kCFTypeArrayCallBacks);
            if (scenario==24) {
                const int32_t types[]={875704438,875704422,1111970369,135792468};
                for(unsigned i=0;i<4;++i) {
                    CFNumberRef v=CFNumberCreate(NULL,kCFNumberSInt32Type,&types[i]);
                    CFArrayAppendValue(list,v);
                    CFRelease(v);
                }
            }
            if (scenario==24 || scenario==39) CFArrayAppendValue(list,CFSTR("opaque"));
            if (scenario>=43) {
                CFArrayAppendValue(list,CFDictionaryGetValue(source,fmt));
                CFArrayAppendValue(list,CFDictionaryGetValue(source,fmt));
            }
            if (scenario==25 || scenario==40)
                for(unsigned i=0;i<(scenario==25 ? 17u : 16u);++i)
                    CFArrayAppendValue(list,CFDictionaryGetValue(source,fmt));
            CFDictionarySetValue(source,fmt,list);
            CFRelease(list);
            break;
        }
        case 26: CFDictionaryRemoveValue(source,kCVPixelBufferWidthKey); break;
        case 27: CFDictionarySetValue(source,kCVPixelBufferHeightKey,kCFBooleanTrue); break;
        case 28: CFDictionarySetValue(source,fmt,CFSTR("opaque")); break;
        case 29: CFDictionaryRemoveValue(source,fmt); break;
        case 30: put(kCVPixelBufferBytesPerRowAlignmentKey,0,false); break;
        case 31: put(kCVPixelBufferPlaneAlignmentKey,65536,false); break;
        case 32: put(kCVPixelBufferExtendedPixelsBottomKey,33,false); break;
        case 33: put(kCVPixelBufferExtendedPixelsLeftKey,1,false); break;
        case 34: put(kCVPixelBufferExtendedPixelsTopKey,-1,false); break;
        case 35: put(kCVPixelBufferExtendedPixelsRightKey,1,false); break;
        case 36: CFDictionarySetValue(source,kCVPixelBufferIOSurfacePropertiesKey,CFSTR("opaque")); break;
        case 37: put(kCVPixelBufferWidthKey,135792468,false); break;
        case 38: put(fmt,135792468,false); break;
        case 41: put(kCVPixelBufferBytesPerRowAlignmentKey,8192,false);
                 put(kCVPixelBufferPlaneAlignmentKey,3,false); break;
        case 42: {
            double width=1280;
            CFNumberRef v=CFNumberCreate(NULL,kCFNumberDoubleType,&width);
            CFDictionarySetValue(source,kCVPixelBufferWidthKey,v);
            CFRelease(v);
            break;
        }
        }
        calls=creates=properties=0;
        now=30000000;
        struct Negotiation n={.submitted=1,.queriedHardware=true,
              .verifier.common={.codec=264,.hw=2,.stage=9,.status=-12911},
              .steps={{.callbacks=1,.status=-12911,.timing=7}}};
        struct Gate gate={.tick=45};
        layout_after(&n,NULL,&gate,0);
        assert(!calls && !creates && properties==2 && !n.layoutOverflow && !!*n.evidence==(scenario<43));
        struct Report report={0};
        assert(!layout_report(&report,&n,&gate,tb_video_us(0)));
        assert(report.lines==1 && report.size && report.size<4096);
        fwrite(report.data,1,report.size,stdout);
        CFRelease(source);
    }
}
'''


if __name__ == "__main__":
    unittest.main()
