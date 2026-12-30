# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the 38 existing session doubles against both timed workers and the AV protocol."""
import json
import runpy
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
POOL = runpy.run_path(str(TESTS / "test_ipados27_delivery_pool120.py"))
FIX = runpy.run_path(str(TESTS / "test_ipados27_av_main720_native145.py"))
PROTOCOL = runpy.run_path(str(FIX["AV"] / "protocol.py"))

ATTRIBUTE = r'''
#if defined(TB_AV_SURFACE185)
    VERIFY(CFDictionaryGetCount(attrs)==2);
    CFDictionaryRef empty=CFDictionaryGetValue(attrs, CFSTR("iosurface"));
    VERIFY(empty && CFGetTypeID(empty)==CFDictionaryGetTypeID() && !CFDictionaryGetCount(empty));
#else
    VERIFY(CFDictionaryGetCount(attrs)==1);
#endif
'''

PIXELS = r'''
    *facts = @{@"matched":@YES, @"status":@"ok", @"format":@875704438,
               @"matrix":@"709", @"primaries":@"709", @"transfer":@"709",
               @"checked":@1382400, @"crc":@0x877301ad};
'''

SURFACE = r'''
#if defined(TB_AV_SURFACE185)
#define kCVPixelBufferIOSurfacePropertiesKey CFSTR("iosurface")
static CFTypeID type185(CFTypeRef value) {
    if (value!=PICTURE) return CFGetTypeID(value);
    VERIFY(trial==Good && checked==1);
    return 185;
}
static const void *surface185(CVPixelBufferRef p) {
    VERIFY(trial==Good && p==PICTURE && checked==1 && !wrapped && !inspected++);
    return FAKE_BACKING ? PICTURE : NULL;
}
#define CFGetTypeID(p) type185(p)
#define CVPixelBufferGetTypeID() ((CFTypeID)185)
#define CVPixelBufferGetIOSurface(p) surface185(p)
#endif
'''

OBSERVE = r'''
#if defined(TB_AV_SURFACE185)
    VERIFY(inspected==(trial==Good));
    VERIFY(!!facts[@"surface_requested"]==!!created);
    VERIFY(!created || [facts[@"surface_requested"] isEqual:@YES]);
    VERIFY(!!facts[@"has_surface"]==(trial==Good));
    if (trial==Good) VERIFY([facts[@"has_surface"] isEqual:@((BOOL)FAKE_BACKING)]);
#else
    VERIFY(!inspected && !facts[@"surface_requested"] && !facts[@"has_surface"]);
#endif
    inspected=0;
'''


def harness():
    # Adapt only the session doubles. Use the unmodified production HD97VT.m import.
    text = POOL["HARNESS"]
    for start, stop, body in [
        ("    NSString *line=D97VTLine(facts);", "    if (saved) {", OBSERVE),
        ("    // Compare every old field", "    NSData *data=", ""),
    ]:
        a, b = text.index(start), text.index(stop, text.index(start))
        text = text[:a] + body + text[b:]
    for before, after in [
        ("static unsigned outstanding,", "static unsigned inspected, outstanding,"),
        ("    VERIFY(CFDictionaryGetCount(attrs)==1);", ATTRIBUTE),
        ('    *facts = @{@"matched":@YES, @"status":@"ok"};', PIXELS),
        ("(s) 12095", "(s) 660"),
        ("{1920,1080}", "{1280,720}"),
        ('#import "HD97VT.m"', SURFACE + '\n#import "HD97VT.m"'),
        ("#if defined(CHECK27_DELIVERY_SHARED120)", "#if defined(TB_AV_SHARED126)"),
        ("dataWithJSONObject:old ", "dataWithJSONObject:facts "),
    ]:
        if text.count(before) != 1:
            raise ValueError(before)
        text = text.replace(before, after)
    return text


def replay(tmp, backing):
    exe = Path(tmp) / "session"
    flags = [] if backing is None else ["-DTB_AV_SURFACE185=1", f"-DFAKE_BACKING={int(backing)}"]
    cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
           "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-O1", *FIX["DEFS"], *flags,
           "-I", POOL["APP"], "-x", "objective-c", "-", "-framework", "Foundation",
           "-framework", "CoreFoundation", "-o", exe]
    subprocess.run(cmd, input=harness(), text=True, cwd=tmp, check=True, timeout=45)
    raw = subprocess.check_output([exe], cwd=tmp, timeout=10)
    return [json.loads(line) for line in raw.splitlines()]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires the macOS SDK")
class SurfaceSession(unittest.TestCase):
    def test_request_pool_and_image_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = None
            for backing in (None, False, True):
                with self.subTest(backing=backing):
                    rows = replay(tmp, backing)
                    self.assertEqual(len(rows), 38)
                    for row in rows:
                        # read_idr discards these local stops before writing a VT row.
                        if row["status"] in {"cancelled", "thermal", "deadline", "exception"}:
                            continue
                        ok = PROTOCOL["_idr_vt"](row, shared=True, surface185=backing is not None,
                                                reference=PROTOCOL["IDR_MAIN720"])
                        self.assertIs(ok, row["status"] == "ok")
                    self.assertEqual(sum(r["status"] == "ok" for r in rows), 1)
                    for r in rows:
                        if r.get("shared") is True:
                            self.assertEqual((r["callback"], r["images"]), (-12911, 0))
                            self.assertNotIn("has_surface", r)
                    self.assertTrue(any(r.get("shared") is True for r in rows))
                    if backing is None:
                        original = json.dumps(rows, sort_keys=True)
                        continue
                    self.assertIs(rows[0]["has_surface"], backing)
                    self.assertEqual(sum("surface_requested" in x for x in rows), 37)
                    for x in rows:
                        x.pop("surface_requested", None)
                        x.pop("has_surface", None)
                    self.assertEqual(json.dumps(rows, sort_keys=True), original)


if __name__ == "__main__":
    unittest.main()
