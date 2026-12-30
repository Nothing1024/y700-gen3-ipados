# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline checks. The optional integration tests use only an already built local FFmpeg cache."""
import copy
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27"
BUILD = runpy.run_path(str(TOOL / "build.py"))
WIRE = runpy.run_path(str(TOOL / "protocol.py"))
PARSE = WIRE["parse_swdecode"]
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
APPLE = bool(shutil.which("xcrun") and shutil.which("codesign"))
LAB = BUILD["LAB"]


def line(data):
    return (json.dumps(data) + "\n").encode()


def sample():
    return dict(platform="ipados", engine="ffmpeg-9.0.2-software", version=1, t=45,
                cpu_mc=75000, ok=True, status="ok", clips=[
                    dict(codec=264+i, stage="ok", error=0, frames=30, checked=41472000,
                         crc32=crc, elapsed_us=31000) for i, crc in enumerate(WIRE["CRC"])])


def skipped(codec):
    return dict(codec=codec, stage="skipped", error=0, frames=0, checked=0, crc32=0, elapsed_us=0)


class SoftwareDecode(unittest.TestCase):
    def test_neon_is_opt_in(self):
        self.assertIn("--disable-asm", BUILD["FLAGS"])
        self.assertNotIn("--enable-neon", BUILD["FLAGS"])
        options = BUILD["NEON_FLAGS"]
        self.assertIn("--enable-neon", options)
        self.assertNotIn("--disable-asm", options)
        for feature in ("arm-crc", "dotprod", "i8mm", "pmull", "eor3", "sve", "sve2", "sme",
                        "sme-i16i64", "sme2", "inline-asm", "gpl", "network", "hwaccels"):
            self.assertIn("--disable-" + feature, options)
        for op in ("udot.4s v3, v4, v1", "sdot v6.16b", "usdot v16", "smmla v8", "sha256su0 q1",
                   "mov x18, x0", "ldaddal w1, w2, [x3]", "ldapr x0, [x1]", "ld1b z0.b, p0/z",
                   "smstart", "crc32x w0, w1, x2", ".long 0x4e8194c3"):
            self.assertIsNotNone(BUILD["FORBIDDEN"].search("100004000:\t" + op), op)
        for op in ("retab", "pacibsp", "shadd.8h v18, v1, v2", "ldaxr w1, [x3]"):
            self.assertIsNone(BUILD["FORBIDDEN"].search("100004000:\t" + op), op)

    def test_neon_protocol_keeps_checks(self):
        control = sample()
        report = dict(control, version=2, engine="ffmpeg-9.0.2-neon")
        self.assertEqual(PARSE(line(report)), report)
        for bad in (dict(control, version=2), dict(report, version=1), dict(report, version=3),
                    dict(report, cpu_mc=80000), dict(report, t=60), dict(report, status="thermal")):
            with self.assertRaises(ValueError):
                PARSE(line(bad))
        report["clips"][1]["crc32"] ^= 1
        with self.assertRaises(ValueError):
            PARSE(line(report))
    def test_fixture_and_library_configuration(self):
        text = BUILD["header"]()
        self.assertIn("2143915236u", text)
        self.assertIn("3469756933u", text)
        self.assertEqual(2, text.count("static const uint8_t data"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "configure.log").write_text("License: LGPL version 2.1 or later\n")
            off = ("GPL NONFREE VERSION3 SHARED NETWORK AUTODETECT AVFORMAT AVFILTER AVDEVICE "
                   "SWRESAMPLE SWSCALE VIDEOTOOLBOX AUDIOTOOLBOX").split()
            cfg = "#define CONFIG_STATIC 1\n" + "".join(f"#define CONFIG_{x} 0\n" for x in off)
            components = "#define CONFIG_H264_DECODER 1\n#define CONFIG_HEVC_DECODER 1\n"
            (root / "config.h").write_text(cfg)
            (root / "config_components.h").write_text(components)
            BUILD["verify_config"](root)
            for feature in off:
                (root / "config.h").write_text(cfg.replace(f"{feature} 0", f"{feature} 1"))
                with self.assertRaises(ValueError):
                    BUILD["verify_config"](root)
            (root / "config.h").write_text(cfg)
            for feature in ("FILE_PROTOCOL", "AAC_DECODER", "H264_VIDEOTOOLBOX_HWACCEL"):
                (root / "config_components.h").write_text(components + f"#define CONFIG_{feature} 1\n")
                with self.assertRaises(ValueError):
                    BUILD["verify_config"](root)

    def test_full_and_partial_results(self):
        data = sample()
        self.assertEqual(PARSE(line(data)), data)
        for status in ("thermal", "timeout", "snapshot"):
            partial = sample()
            partial.update(status=status, ok=False)
            partial["clips"][1].update(stage=status, frames=5, checked=5*1382400, crc32=123)
            self.assertEqual(PARSE(line(partial)), partial)
        for status, t, cpu in (("snapshot", 0, 0), ("thermal", 55, 92000), ("thermal", 55, 0)):
            report = dict(data, ok=False, status=status, t=t, cpu_mc=cpu, clips=[skipped(264), skipped(265)])
            self.assertEqual(PARSE(line(report)), report)
        data.update(ok=False, status="decode")
        data["clips"][0] = dict(skipped(264), stage="open", error=-22, elapsed_us=3)
        self.assertFalse(PARSE(line(data))["ok"])

    def test_reject_mislabelled_incomplete_or_unsafe_results(self):
        data = sample()
        for key, value in [("platform", "macos"), ("version", True), ("ok", 1), ("t", 40),
                           ("t", 60), ("cpu_mc", 80000), ("cpu_mc", 0), ("engine", "videotoolbox"),
                           ("clips", []), ("extra", "ignored")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(line(dict(data, **{key: value})))
        for key, value in [("stage", "skipped"), ("stage", "crc"), ("crc32", 1), ("error", -1),
                           ("frames", 29), ("checked", 0), ("codec", 265), ("elapsed_us", 1500001)]:
            bad = copy.deepcopy(data)
            bad["clips"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(line(bad))
        valid = line(data)
        for bad in (valid * 2, valid[:-1], b" " * 1536 + valid, b'{"ok":true,' + valid[1:]):
            with self.assertRaises(ValueError):
                PARSE(bad)

    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_temperature_and_deadline(self):
        src = (TOOL / "TbSwDecode27.c").read_text()
        qualify = src[src.index("static bool snapshot("):src.index("static bool publish(")]
        check = src[src.index("static const char *check("):src.index("static bool verify(")]
        self.assertIn("i % 5 == 0) stop = check(initial, end)", src)
        self.assertIn("status = check(&initial, end)", src)
        test = r'''
#include "Thermal27.h"
#include <assert.h>
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define usleep advance_clock
#define sysctlbyname synthetic_snapshot
struct Gate { unsigned t, cpu; };
static unsigned t, ms, cpu, gpu, limit, battery, crit, corrupt, advancing, stalled;
static uint64_t now_ms(void) { return ms; }
static void usleep(unsigned usec) { ms += usec/1000; if (advancing) t += 5; }
static int sysctlbyname(const char *name, void *out, size_t *length, void *input, size_t n) {
    assert(!strcmp(name,"kern.tb321fu.snapshot27") && !input && !n && *length == 768);
    uint32_t (*w)[64] = out;
    memset(out, 0, *length);
    const char *tags[] = {"TBG2SUM4","TBG2AUX5","TBG2RAD1"};
    w[0][5]=t/5; w[0][34]=7; w[0][35]=cpu; w[0][36]=gpu; w[0][37]=battery;
    w[1][48]=2; w[1][49]=stalled?1:t; w[1][51]=crit; w[1][52]=limit;
    for (unsigned i=0; i<3; ++i) {
        memcpy(w[i],tags[i],8); w[i][2]=t; w[i][3]=t*1000;
        if(i) w[i][62]=w[0][63];
        w[i][63]=crc32(0,(const Bytef *)w[i],252);
    }
    if (corrupt) ++w[2][63];
    return 0;
}
''' + qualify + check + r'''
int main(void) {
    struct Gate g={0};
    t=40; cpu=79999; gpu=79999; battery=42999; limit=100; advancing=1;
    assert(!qualify(&g) && g.t==45 && g.cpu==79999 && !check(&g,1000));
    assert(!strcmp(check(&g,ms),"timeout"));
    unsigned *values[]={&cpu,&gpu,&battery,&limit,&crit};
    unsigned hot[]={80000,80000,43000,99,1};
    for (unsigned i=0;i<5;++i) {
        unsigned reset=*values[i]; *values[i]=hot[i];
        assert(!strcmp(check(&g,1000),"thermal")); *values[i]=reset;
    }
    corrupt=1; assert(!strcmp(check(&g,1000),"snapshot")); corrupt=0;
    cpu=92000; t=40; assert(!strcmp(qualify(&g),"thermal") && g.t==55);
    cpu=75000; t=40; stalled=1; assert(!strcmp(qualify(&g),"snapshot"));
    stalled=0; t=45; advancing=0; assert(!strcmp(qualify(&g),"snapshot"));
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "control"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "c", "-",
                            "-I", TOOL.parent / "tb321fu-gpu27", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-lz", "-o", exe],
                           input=test.encode(), check=True, env=ENV)
            subprocess.run([exe], check=True, timeout=8, env=ENV)

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx/receipt.json").exists(), "No local library")
    def test_mac_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = BUILD["build_executable"](Path(tmp) / "control", host=True)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=7)
            self.assertTrue(WIRE["_validate"](raw, host=True)["ok"])
            with self.assertRaises(ValueError):
                PARSE(raw)
            self.assertEqual(subprocess.run([exe, "--timed-probe"], env=ENV).returncode, 2)

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx/receipt.json").exists(), "No local library")
    def test_mismatch_breaks_only_affected_clip(self):
        fixture = BUILD["header"]()
        first_crc = str(0x426E797D) + "u"
        self.assertIn(first_crc, fixture)
        bad = fixture.replace(first_crc, "0u", 1)
        build = BUILD["build_executable"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(build.__globals__, header=lambda: bad):
            exe = build(Path(tmp) / "control", host=True)
            p = subprocess.run([exe, "--host-test"], capture_output=True, timeout=7, env=ENV)
            self.assertEqual(p.returncode, 1)
            data = WIRE["_validate"](p.stdout, host=True)
            self.assertEqual(data["status"], "decode")
            self.assertEqual([clip["stage"] for clip in data["clips"]], ["crc", "ok"])
            self.assertEqual([clip["frames"] for clip in data["clips"]], [0, 30])

    @unittest.skipUnless(APPLE and (LAB / "decoder-iphoneos/receipt.json").exists(), "No local library")
    def test_cross_build_without_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = BUILD["build"](Path(tmp))
            self.assertEqual(exe.name, "tb321fu-swdecode27")
            self.assertIn("arm64e", BUILD["run"](["file", exe]))
            imports = set(BUILD["run"](["nm", "-u", exe]).split())
            self.assertFalse(imports.intersection({"_connect", "_recv", "_open", "_fopen", "_execve"}))
            self.assertTrue({"_bind", "_send"} <= imports)

    @unittest.skipUnless(APPLE and all((LAB / name / "receipt.json").exists() for name in
                         ("decoder-macosx", "decoder-macosx-neon", "decoder-iphoneos-neon")), "No NEON caches")
    def test_neon_both_targets_and_host_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            mac = Path(tmp) / "mac"
            controls = []
            for neon in (False, True):
                BUILD["build_executable"](mac, host=True, neon=neon)
                raw = subprocess.check_output([mac, "--host-test"], env=ENV, timeout=7)
                report = WIRE["_validate"](raw, host=True)
                self.assertEqual(report["version"], 2 if neon else 1)
                self.assertTrue(report["ok"])
                controls.append([{k: v for k, v in clip.items() if k != "elapsed_us"}
                                 for clip in report["clips"]])
            self.assertEqual(controls[0], controls[1])
            exe = BUILD["build"](Path(tmp), neon=True)
            self.assertEqual(BUILD["run"](["xcrun", "lipo", "-archs", exe]), "arm64e")
            imports = set(BUILD["run"](["nm", "-u", exe]).split())
            self.assertFalse(imports.intersection({"_connect", "_recv", "_open", "_fopen", "_execve"}))


if __name__ == "__main__":
    unittest.main()
