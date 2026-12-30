# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the optional app decoder build and a local Apple Silicon DSP dispatch."""
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
B = runpy.run_path(str(APP / "preview_build.py"))
ARCHIVE = B["LAB"] / (B["RELEASE"] + ".tar.xz")
DSP = r"""
// Isolated test only. The checked FFmpeg 9.0.2 source provides the dispatch headers.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "libavutil/cpu.h"
#include "libavcodec/h264dsp.h"
#include "libavcodec/hevc/dsp.h"

extern void ff_h264_idct_add_neon(uint8_t *, int16_t *, int);
extern void ff_hevc_add_residual_16x16_8_neon(uint8_t *, const int16_t *, ptrdiff_t);
int main(void) {
    H264DSPContext h264={0};
    HEVCDSPContext hevc={0};
    int flags=av_get_cpu_flags();
    assert(flags==(AV_CPU_FLAG_ARMV8|AV_CPU_FLAG_NEON));
    ff_h264dsp_init(&h264,8,1);
    ff_hevc_dsp_init(&hevc,8);
    assert(h264.idct_add==ff_h264_idct_add_neon);
    assert(hevc.add_residual[2]==ff_hevc_add_residual_16x16_8_neon);
    _Alignas(16) uint8_t pixels[16*16];
    _Alignas(16) int16_t coeff[16*16]={64};
    memset(pixels,73,sizeof pixels);
    h264.idct_add(pixels,coeff,16);
    for (int i=0;i<256;++i) {
        assert(pixels[i]==73+(i/16<4 && i%16<4));
        assert(coeff[i]==0);
        coeff[i]=(int16_t)(i%41-20);
    }
    memset(pixels,73,sizeof pixels);
    hevc.add_residual[2](pixels,coeff,16);
    for (int i=0;i<256;++i) assert(pixels[i]==73+i%41-20);
    printf("flags=0x%x, H264 8bit idct_add NEON 4x4 and HEVC 8bit add_residual NEON 16x16 dispatched and results checked\n",flags);
    return 0;
}
"""


class PreviewNeon(unittest.TestCase):
    def test_private_header_only(self):
        header = ("#define AS_ARCH_LEVEL armv8.6-a+fp\n"
                  "#define HAVE_SYSCTL 1\n#define HAVE_SYSCTLBYNAME 1\n#define HAVE_SYSCONF 1\n"
                  "#define CONFIG_RUNTIME_CPUDETECT 0\n#define HAVE_GETAUXVAL 0\n#define HAVE_ELF_AUX_INFO 0\n")
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "config.h"
            config.write_text(header + "#define HAVE_NEON 1\n")
            B["arm64_config"](config.parent)
            expected = header.replace(" 1\n", " 0\n").replace("armv8.6-a+fp", "armv8-a")
            self.assertEqual(config.read_text(), expected + "#define HAVE_NEON 1\n")
            for bad in (header.split("\n", 1)[1], header + "#define HAVE_SYSCONF 0\n",
                        header.replace("armv8.6-a+fp", "armv9-a"), header.replace("HAVE_SYSCTL ", "MISSING "),
                        header.replace("CPUDETECT 0", "CPUDETECT 1"), header.replace("GETAUXVAL 0", "GETAUXVAL 1")):
                config.write_text(bad)
                with self.assertRaises(ValueError):
                    B["arm64_config"](config.parent)
                self.assertEqual(config.read_text(), bad)

    def test_link_gate(self):
        linked = b"_ff_h264_idct_add_neon:\n_ff_hevc_add_residual_16x16_8_neon:\n"
        audit = B["audit_arm64"]
        def check(host=False, arch="arm64", load=" platform 2\n minos 27.0", imports="", body=linked):
            values = {"lipo": arch, "otool": load, "nm": imports}
            with mock.patch.dict(audit.__globals__, {"run": lambda args: values[args[1]]}), \
                 mock.patch.object(subprocess, "check_output", return_value=body):
                audit(Path("synthetic"), host=host)

        check()
        check(host=True, load=" platform 1\n minos 27.2")
        for kwargs in (dict(arch="arm64e"), dict(load=" platform 7\n minos 27.0"),
                       dict(load=" platform 2\n minos 26.0"), dict(host=True),
                       dict(load=" platform 2\n minos 27.0\n cmd LC_CODE_SIGNATURE"), dict(body=b"")):
            with self.subTest(values=kwargs), self.assertRaises(ValueError):
                check(**kwargs)
        for name in ("_sysctlbyname", "_sysctl", "_sysconf", "_socket", "_connect"):
            with self.subTest(symbol=name), self.assertRaises(ValueError):
                check(imports=name)
        for op in (b"sdot", b"retab", b"cas", b"ldaddal", b"crc32b", b"mov x18, x1", b"mov z0, z1", b".long"):
            with self.subTest(instruction=op), self.assertRaises(ValueError):
                check(body=linked + b"  1000:\t" + op + b"\n")

    @unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64" and
                         shutil.which("xcrun") and ARCHIVE.exists(), "requires the pinned local archive and arm64 Mac")
    def test_mac_dispatch(self):
        with tempfile.TemporaryDirectory() as temp:
            tmp = Path(temp)
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            work = B["device_libraries"](tmp / "decoder", host=True, neon=True)
            source = tmp / "dsp.c"
            source.write_text(DSP)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-O2", "-Wall", "-Wextra", "-Werror",
                            *B["DECODER"]["target_flags"](True, True), "-I", work, "-I", work / B["RELEASE"],
                            source, *(work / lib for lib in B["ARCHIVES"]), "-lz", "-o", tmp / "dsp"],
                           check=True, env=env, timeout=60)
            subprocess.run([tmp / "dsp"], check=True, env=env, timeout=5)


if __name__ == "__main__":
    unittest.main()
