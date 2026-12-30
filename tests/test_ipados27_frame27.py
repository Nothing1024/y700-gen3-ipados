# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the isolated software-decode and offscreen-render path. No device I/O."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
BUILD = runpy.run_path(str(TOOL / "build.py"))
WIRE = runpy.run_path(str(TOOL / "protocol.py"))
PICKS, EXPECTED, PREFIX = (WIRE[k] for k in ("PICKS", "EXPECTED", "PREFIX"))
PARSE = WIRE["parse_frame"]
LAB = BUILD["DECODER"]["LAB"]
APPLE = bool(shutil.which("xcrun") and shutil.which("codesign"))
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}


def line(data):
    return (json.dumps(data, separators=(",", ":")) + "\n").encode()


def clip(index, frames=30, stage="ok"):
    draws = []
    for j, n in enumerate(PICKS):
        checksum = EXPECTED[index][j] if frames > n else 0
        draws.append(dict(frame=n, source_crc32=checksum, readback_crc32=checksum,
                          checked=921600 if frames > n else 0, mismatches=0))
    return dict(codec=264+index, stage=stage, frames=frames, crc32=PREFIX[index][frames], error=0, draws=draws)


def sample():
    return dict(platform="ipados", version=1, t=45, cpu_mc=74200, gpu_mc=63100, ok=True,
                status="ok", stage="ok", elapsed_us=121000, clips=[clip(0), clip(1)])


class FrameChecks(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "Optional local FFmpeg required")
    def test_independent_reference(self):
        prefixes = []
        rgb = runpy.run_path(str(TOOL / "reference.py"))["generate"](prefixes)
        self.assertEqual(rgb, EXPECTED)
        self.assertEqual(tuple(prefixes), PREFIX)
        self.assertEqual(len({crc for series in rgb for crc in series}), 6)

    def test_wire_rejects_missing_or_stale_images(self):
        valid = sample()
        self.assertEqual(PARSE(line(valid)), valid)
        for key, value in (("t", 0), ("t", 60), ("cpu_mc", 80000), ("gpu_mc", 0),
                           ("gpu_mc", 80000), ("elapsed_us", 6000000), ("version", True),
                           ("platform", "macos"), ("ok", 1), ("stage", "commit"), ("extra", 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(line(dict(valid, **{key: value})))
        for key, value in (("source_crc32", 0), ("readback_crc32", EXPECTED[1][0]),
                           ("checked", 921599), ("mismatches", 1), ("frame", 14)):
            bad = sample()
            bad["clips"][1]["draws"][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(line(bad))
        for key, value in (("codec", 265), ("error", -1), ("frames", 29),
                           ("crc32", 0), ("draws", []), ("stage", "layout")):
            bad = sample()
            bad["clips"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                PARSE(line(bad))
        row = line(valid)
        for bad in (row + row, row[:-1], b" " * 4096 + row, b'{"ok":true,' + row[1:]):
            with self.assertRaises(ValueError):
                PARSE(bad)

    def test_stop_on_first_fault(self):
        report = dict(sample(), status="metal", stage="driver", ok=False,
                      clips=[clip(0, 16, "metal"), clip(1, 0, "skipped")])
        report["clips"][0]["draws"][1].update(checked=0, readback_crc32=0)
        self.assertEqual(PARSE(line(report)), report)
        report["clips"][1] = clip(1)
        with self.assertRaises(ValueError):
            PARSE(line(report))
        report = dict(sample(), status="readback", ok=False, clips=[clip(0), clip(1, 1, "readback")])
        with self.assertRaises(ValueError):
            PARSE(line(report))
        report["clips"][1]["draws"][0].update(mismatches=2, readback_crc32=0)
        self.assertEqual(PARSE(line(report)), report)
        report["clips"][1]["crc32"] ^= 1
        with self.assertRaises(ValueError):
            PARSE(line(report))

    def test_initial_or_mid_run_temperature(self):
        for t, cpu, gpu, status in ((55, 92000, 77000, "thermal"), (0, 0, 0, "snapshot")):
            data = dict(sample(), t=t, cpu_mc=cpu, gpu_mc=gpu, elapsed_us=0, status=status,
                        ok=False, stage="idle", clips=[clip(k, 0, "skipped") for k in range(2)])
            self.assertEqual(PARSE(line(data)), data)
        data = dict(sample(), status="thermal", stage="gate", ok=False,
                    clips=[clip(0), clip(1, 16, "thermal")])
        data["clips"][1]["draws"][1].update(checked=0, readback_crc32=0)
        self.assertEqual(PARSE(line(data)), data)

    @unittest.skipUnless(APPLE, "Mac compiler required")
    def test_gate_under_sanitizers(self):
        src = (TOOL / "TbFrame27.c").read_text()
        prepare = src[src.index("static uint64_t hardEnd;"):src.index("static bool publish(")]
        # Extract the complete gate only, independent of the following drawing mode.
        gate = src.index("bool tb_frame_allowed(")
        check = src[gate:src.index("\n}\n", gate)+3]
        code = r'''
#include "Thermal27.h"
#include <assert.h>
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define sysctlbyname replay
#define usleep step_time
#define alarm arm_limit
struct Gate { unsigned t, cpu; int gpu; };
static struct Gate initial;
static uint64_t workEnd, now;
static const char *stopped;
static unsigned t, cpu, gpu, battery, limit, crit, corrupt, stale, lastAlarm;
static uint64_t now_us(void) { return now; }
static void usleep(unsigned micro) { now += micro; t += 5; }
static void alarm(unsigned sec) { lastAlarm = sec; }
static int sysctlbyname(const char *name, void *out, size_t *length, void *input, size_t n) {
    assert(!strcmp(name, "kern.tb321fu.snapshot27") && !input && !n && *length == 768);
    uint32_t (*w)[64] = out;
    memset(out, 0, *length);
    const char *tags[] = {"TBG2SUM4","TBG2AUX5","TBG2RAD1"};
    w[0][5]=t/5; w[0][34]=7; w[0][35]=cpu; w[0][36]=gpu; w[0][37]=battery;
    w[1][48]=2; w[1][49]=stale?1:t; w[1][51]=crit; w[1][52]=limit;
    for(unsigned i=0;i<3;++i) {
        memcpy(w[i],tags[i],8); w[i][2]=t; w[i][3]=t*1000;
        if(i) w[i][62]=w[0][63];
        w[i][63]=crc32(0,(const Bytef *)w[i],252);
    }
    if(corrupt) ++w[1][63];
    return 0;
}
''' + prepare + check + r'''
int main(void) {
    t=40; cpu=79999; gpu=79999; battery=42999; limit=100;
    assert(!qualify() && initial.t==45 && lastAlarm==19);
    workEnd=now+6000000;
    assert(tb_frame_allowed());
    unsigned *values[]={&cpu,&gpu,&battery,&limit,&crit};
    unsigned hot[]={80000,80000,43000,99,1};
    for (unsigned i=0;i<5;++i) {
        unsigned prev=*values[i]; *values[i]=hot[i];
        assert(!tb_frame_allowed() && !strcmp(stopped,"thermal"));
        *values[i]=prev;
        assert(!tb_frame_allowed());
        stopped=NULL;
    }
    corrupt=1; assert(!tb_frame_allowed() && !strcmp(stopped,"snapshot"));
    stopped=NULL; corrupt=0; now=workEnd;
    assert(!tb_frame_allowed() && !strcmp(stopped,"timeout"));
    previous=(struct TbSample){0}; cpu=90000; t=40;
    assert(!strcmp(qualify(),"thermal") && initial.t==55 && lastAlarm==9);
    previous=(struct TbSample){0}; cpu=70000; t=40; stale=1;
    assert(!strcmp(qualify(),"snapshot"));
}
'''
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "gate"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "c", "-", "-I",
                            TOOL.parent / "tb321fu-gpu27", "-fsanitize=address,undefined",
                            "-Wall", "-Wextra", "-Werror", "-lz", "-o", exe],
                           input=code.encode(), env=ENV, check=True)
            subprocess.run([exe], check=True, env=ENV, timeout=5)

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx-neon/receipt.json").exists(), "No host cache")
    def test_mac_render(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp) / "control", host=True)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            report = WIRE["_validate"](raw, host=True)
            self.assertTrue(report["ok"])
            self.assertEqual(report["clips"], sample()["clips"])
            self.assertEqual(sum(d["checked"] for c in report["clips"] for d in c["draws"]), 5529600)
            with self.assertRaises(ValueError):
                PARSE(raw)
            self.assertEqual(subprocess.run([exe, "--timed-probe"], env=ENV).returncode, 2)

    @unittest.skipUnless(APPLE and (LAB / "decoder-iphoneos-neon/receipt.json").exists(), "No iOS cache")
    def test_arm64e_build_without_running(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](Path(temp))
            self.assertEqual(exe.name, "tb321fu-frame27")
            imports = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_bind", "_send", "_sysctlbyname"} <= imports)
            self.assertFalse(imports.intersection({"_recv", "_connect", "_open", "_fopen", "_execve"}))
            self.assertFalse(any(k.startswith(("_IOSurface", "_VTDecompression", "_CVPixel")) for k in imports))


if __name__ == "__main__":
    unittest.main()
