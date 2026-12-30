# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Loopback-only CV report validation and real macOS buffer round trip."""
import errno
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-cv27"
CV = runpy.run_path(str(HERE / "protocol.py"))
parse = CV["parse_cv"]


def report():
    rows = []
    for w, h, align, pad in CV["LAYOUTS"]:
        n = w * h * 3 // 2
        rows.append(dict(width=w, height=h, alignment=align, padding=pad, bottom=pad,
                         surface=[w, h], stride=[(w + 127) // 128 * 128] * 2, attrs=True, values=True,
                         source=["ok", 0, n, 0], direct=["ok", 0, n, 0], port=["ok", 0, n, 0]))
    return dict(platform="ipados", version=1, cases=rows, status="ok", ok=True)


def line(r):
    return json.dumps(r, separators=(",", ":")).encode("ascii") + b"\n"


def v2():
    r = report()
    controls = {key: ["ok", 0, not key.startswith(("plain", "bytes"))] for key in CV["CONTROLS"]}
    controls.update(page_size=16384, memory_ok=True, available_bytes=0)
    r.update(version=2, controls=controls)
    return r


def v3():
    r = v2()
    r.update(version=3, iosurface=dict(
        type_ok=True, maximum=[16384, 16384, 32768], alignment=[128, 128, 16384], aligned_row=256,
        size16=["ok", 2, 16384, 0, 0, 0, 0], size4=["ok", 0, 4096, 0, 0, 0, 0],
        unformatted=["ok", 0, 16384, 256, 64, 64, 0],
        auto_bgra=["ok", 0, 16384, 256, 64, 64, 1111970369],
        aligned_bgra=["ok", 0, 16384, 256, 64, 64, 1111970369]))
    return r


class LocalCV(unittest.TestCase):
    def test_shape_and_verdict(self):
        r = report()
        data = line(r)
        self.assertEqual(parse(data), r)
        for bad in (None, b"", data[:-1], data + data, b"\xff" + data, b" " * 2048 + data,
                    data.replace(b'"ok":', b'"ok":true,"ok":'), data.replace(b'ipados', b'macos'),
                    line(dict(r, version=True)), line(dict(r, ok=1)), line(dict(r, extra=0)),
                    line(dict(r, cases=r["cases"][::-1])), line(dict(r, cases=r["cases"][:3]))):
            with self.assertRaises(ValueError):
                parse(bad)
        for key, v in (("attrs", 1), ("values", False), ("bottom", 16), ("surface", [320, False]),
                       ("stride", [320, 320]), ("stride", [128, 128]), ("alignment", 256),
                       ("direct", ["ok", 0, 0, 0]), ("port", ["ok", 0, 92160, 1]),
                       ("source", [[], 0, 0, 0]), ("direct", ["ok", False, 92160, 0]),
                       ("source", ["skipped", 0, 0, 0]), ("port", ["import", 0, 0, 0])):
            r = report()
            r["cases"][0][key] = v
            with self.subTest(field=key, value=v), self.assertRaises(ValueError):
                parse(line(r))

    def test_recognized_failures(self):
        for field, stage, code, n, bad in (("source", "create", -6661, 0, 0),
                                          ("direct", "rewrap", -6662, 0, 0),
                                          ("port", "import", 0, 0, 0),
                                          ("port", "pixels", 0, 1382400, 2)):
            r = report()
            row = r["cases"][1]
            row[field] = [stage, code, n, bad]
            r.update(status=field, ok=False)
            if field == "source":
                with self.assertRaises(ValueError):
                    parse(line(r))
                row.update(direct=["skipped", 0, 0, 0], port=["skipped", 0, 0, 0],
                           attrs=False, values=False, surface=[0, 0], stride=[0, 0], bottom=0)
            self.assertEqual(parse(line(r)), r)
            r["cases"][3]["port"][2] = False
            with self.assertRaises(ValueError):
                parse(line(r))
        r = report()
        r.update(status="dictionary", ok=False)
        r["cases"][3]["values"] = False
        self.assertEqual(parse(line(r)), r)

    def test_control_verdict(self):
        r = v2()
        self.assertEqual(parse(line(r)), r)
        with self.assertRaises(ValueError):
            parse(line(dict(r, version=1)))
        with self.assertRaises(ValueError):
            parse(line(dict(report(), version=2)))
        with self.assertRaises(ValueError):
            parse(b" " * 4096 + line(r))
        for key, value in (("memory_ok", False), ("page_size", 1234), ("available_bytes", True),
                           ("available_bytes", 2**64), ("plain_420v", ["ok", -6662, False]),
                           ("surface_420v", ["ok", 0, False]), ("port_bgra", ["skipped", 0, False]),
                           ("raw_bgra", ["surface", 0, True]), ("bytes_bgra", ["memory", 12, False]),
                           ("port_420v", ["rewrap", -6662, False]), ("other", "invalid")):
            bad = v2()
            bad["controls"][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                parse(line(bad))
        c = r["controls"]
        c.update(raw_420v=["surface", 0, False], port_420v=["skipped", 0, False],
                 surface_bgra=["create", -6662, False], raw_bgra=["rewrap", -6662, False],
                 port_bgra=["import", 0, False], memory_ok=False, bytes_bgra=["memory", 12, False])
        r.update(ok=False, status="controls")
        self.assertEqual(parse(line(r)), r)
        r["cases"][0].update(source=["create", -6662, 0, 0], direct=["skipped", 0, 0, 0],
                             port=["skipped", 0, 0, 0], surface=[0, 0], stride=[0, 0], attrs=False, values=False)
        r.update(status="source")
        self.assertEqual(parse(line(r)), r)
        c["port_420v"] = ["ok", 0, True]
        with self.assertRaises(ValueError):
            parse(line(r))

    def test_surface_controls(self):
        r = v3()
        # A successful first creation can leave errno set, as observed on Mac.
        self.assertEqual(parse(line(r)), r)
        with self.assertRaises(ValueError):
            parse(line(dict(r, version=2)))
        with self.assertRaises(ValueError):
            parse(line(dict(v2(), version=3)))
        for key, value in (("type_ok", 1), ("maximum", [0, 0, 2**64]), ("alignment", [128, True, 0]),
                           ("aligned_row", 512), ("size16", ["ok", 0, 4096, 0, 0, 0, 0]),
                           ("size4", ["ok", False, 4096, 0, 0, 0, 0]),
                           ("auto_bgra", ["ok", 0, 16384, 256, 64, 64, 0]),
                           ("aligned_bgra", ["limit", 0, 0, 0, 0, 0, 0]),
                           ("unformatted", ["create", 0, 0, 0, 0, 0, 0])):
            bad = v3()
            bad["iosurface"][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                parse(line(bad))
        r.update(status="iosurface", ok=False)
        r["iosurface"].update(maximum=[0, 0, 0], type_ok=False, aligned_row=4096,
                              size16=["create", 0, 0, 0, 0, 0, 0],
                              size4=["layout", 0, 2048, 0, 0, 0, 0],
                              aligned_bgra=["limit", 0, 0, 0, 0, 0, 0])
        self.assertEqual(parse(line(r)), r)
        r["iosurface"]["size16"][2] = 1
        with self.assertRaises(ValueError):
            parse(line(r))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_minimal_creation_precedes_cv_and_does_not_retry(self):
        harness = r"""
        #include <CoreVideo/CoreVideo.h>
        #include <IOSurface/IOSurfaceRef.h>
        #include <assert.h>
        #include <errno.h>
        static unsigned creates, cv_calls;
        static IOSurfaceRef no_surface(CFDictionaryRef attrs) {
            if (!creates++) {
                assert(!cv_calls && !errno && CFDictionaryGetCount(attrs) == 1);
                CFNumberRef n = CFDictionaryGetValue(attrs, kIOSurfaceAllocSize);
                int size = 0;
                assert(n && CFNumberGetValue(n, kCFNumberIntType, &size) && size == 16384);
            }
            errno = EINVAL;
            return NULL;
        }
        static CVReturn no_buffer(CFAllocatorRef a, size_t w, size_t h, OSType f,
                                  CFDictionaryRef attrs, CVPixelBufferRef *out) {
            assert(creates && !a && w && h && f && out && !*out);
            (void)attrs;
            ++cv_calls;
            return kCVReturnAllocationFailed;
        }
        #define IOSurfaceCreate no_surface
        #define CVPixelBufferCreate no_buffer
        #define main tool_main
        #include "TbCv27.c"
        #undef main
        int main(int argc, char **argv) {
            int result = tool_main(argc, argv);
            assert(result == 1 && creates == 7 && cv_calls == 8);
            return 0;
        }
        """
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "check.c"
            exe = Path(tmp) / "check"
            source.write_text(harness)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-I", HERE, source, "-framework", "CoreFoundation", "-framework", "CoreVideo",
                            "-framework", "IOSurface", "-o", exe], check=True,
                           env={k: v for k, v in os.environ.items() if k != "SDKROOT"})
            data = subprocess.check_output([exe, "--host-test"], timeout=10)
        checked = parse(data.replace(b'"macos"', b'"ipados"'))
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["status"], "source")
        for key in CV["ALLOCATIONS"]:
            self.assertEqual(checked["iosurface"][key], ["create", errno.EINVAL, 0, 0, 0, 0, 0])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
    def test_host_round_trip(self):
        tools = runpy.run_path(str(HERE / "build.py"))
        with tempfile.TemporaryDirectory() as tmp:
            exe = tools["build_executable"](Path(tmp) / "mac", host=True)
            invalid = subprocess.run([exe, "--timed-probe"], capture_output=True, timeout=3)
            self.assertEqual((invalid.returncode, invalid.stdout), (2, b""))
            data = subprocess.check_output([exe, "--host-test"], timeout=10)
            with self.assertRaises(ValueError):
                parse(data)
            checked = parse(data.replace(b'"macos"', b'"ipados"'))
            self.assertTrue(checked["ok"])
            self.assertEqual(checked["version"], 3)
            self.assertTrue(checked["controls"]["memory_ok"])
            self.assertTrue(checked["iosurface"]["type_ok"])
            for key in CV["ALLOCATIONS"]:
                self.assertEqual(checked["iosurface"][key][0], "ok")
            for key in CV["CONTROLS"]:
                self.assertEqual(checked["controls"][key][:2], ["ok", 0])
            self.assertEqual(sum(row["port"][2] for row in checked["cases"]), 2949120)


if __name__ == "__main__":
    unittest.main()
