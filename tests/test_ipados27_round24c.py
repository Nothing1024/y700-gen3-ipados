#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Round 24c regression tests: VFS union/bindfs vnode ref balance, 39-ch WifiScan.h, and UI pacing."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import unittest

REPO = Path(__file__).resolve().parents[1]
PKG_DIR = REPO / "package"
SCRIPTS_DIR = REPO / "scripts"
PATCHES_DIR = REPO / "patches/xnu-12377"
WORKSPACE = REPO.parent
LEGACY_WIFI_SCAN_H = WORKSPACE / "refs/UniXNU-sheng/package/WifiScan.h"

WIFISCAN_HARNESS_C = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "WifiScan.h"

static void put_u32(uint8_t *p, uint32_t v) {
    memcpy(p, &v, 4);
}

static void fill_req_channels(uint8_t *req, uint32_t count_at, uint32_t list_at,
                              const uint32_t *channels, const uint32_t *flags, uint32_t n) {
    put_u32(req + count_at, n);
    for (uint32_t i = 0; i < n; ++i) {
        uint8_t *e = req + list_at + i * SHENG_WIFI_SCAN_CHANNEL_ENTRY;
        put_u32(e + 0, 1u);
        put_u32(e + 4, channels[i]);
        put_u32(e + 8, flags[i]);
    }
}

int main(void) {
    // Must match Ath12kWifi nw_abi.h NW_WIFI_SCAN_FREQUENCIES_MAX == 32!
    _Static_assert(SHENG_WIFI_SCAN_FREQUENCIES == NW_WIFI_SCAN_FREQUENCIES_MAX,
                   "WifiScan.h frequency ceiling must equal NW_WIFI_SCAN_FREQUENCIES_MAX (32)");
    _Static_assert(NW_WIFI_SCAN_FREQUENCIES_MAX == 32u, "Ath12kWifi ABI ceiling is 32 frequencies");

    // All 39 supported TB321FU 2.4 GHz (ch 1..13) + 5 GHz UNII-1/2A/2C/3 (ch 36..165) channels:
    const uint32_t ch39[39] = {
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13,
        36, 40, 44, 48, 52, 56, 60, 64,
        100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144,
        149, 153, 157, 161, 165
    };
    uint32_t fl39[39];
    for (unsigned i = 0; i < 39u; ++i) {
        fl39[i] = (i < 13u) ? SHENG_WIFI_CHANNEL_2GHZ : SHENG_WIFI_CHANNEL_5GHZ;
    }

    uint8_t req[4096];
    uint32_t mhz[SHENG_WIFI_SCAN_FREQUENCIES];

    // 1. Narrow scan (<= 32 channels, e.g. 20 channels or exact 32 channels) returns exact MHz list!
    memset(req, 0, sizeof(req));
    memset(mhz, 0, sizeof(mhz));
    fill_req_channels(req, SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
                      SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, ch39, fl39, 20u);
    assert(sheng_wifi_scan_frequencies(req, sizeof(req),
                                       SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
                                       SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, mhz) == 20u);
    assert(mhz[0] == 2412u && mhz[13] == 5180u);

    memset(req, 0, sizeof(req));
    memset(mhz, 0, sizeof(mhz));
    fill_req_channels(req, SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
                      SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, ch39, fl39, 32u);
    assert(sheng_wifi_scan_frequencies(req, sizeof(req),
                                       SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
                                       SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, mhz) == 32u);
    assert(mhz[0] == 2412u && mhz[31] == 5700u);

    // 2. Full Settings.app 39-channel scan (33..39 > 32) MUST return 0 (full-band 2.4+5 GHz scan
    //    via nw_wifi_scan(ssid, ssidLength), covering UNII-3 ch 149..165 without -EINVAL/-ENETDOWN)!
    for (uint32_t cnt = 33u; cnt <= 39u; ++cnt) {
        memset(req, 0, sizeof(req));
        memset(mhz, 0, sizeof(mhz));
        fill_req_channels(req, SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
                          SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, ch39, fl39, cnt);
        const uint32_t got = sheng_wifi_scan_frequencies(
            req, sizeof(req),
            SHENG_WIFI_SCAN_MULTIPLE_CHANNEL_COUNT,
            SHENG_WIFI_SCAN_MULTIPLE_CHANNELS, mhz);
        assert(got == 0u);
    }

    // Also verify single-SSID scan request layout (0x44 / 0x48) with 39 channels -> 0!
    memset(req, 0, sizeof(req));
    fill_req_channels(req, SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT,
                      SHENG_WIFI_SCAN_ONE_CHANNELS, ch39, fl39, 39u);
    assert(sheng_wifi_scan_frequencies(req, sizeof(req),
                                       SHENG_WIFI_SCAN_ONE_CHANNEL_COUNT,
                                       SHENG_WIFI_SCAN_ONE_CHANNELS, mhz) == 0u);

    printf("WIFISCAN_24C_OK\n");
    return 0;
}
"""


class Ipados27Round24cTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. VFS Union / bindfs directory fd & USEDVP vnode ref balance patch
    # ------------------------------------------------------------------
    def _verify_vfs_union_bindfs_patch(self, series_txt: str, patch_txt: str) -> None:
        series_lines = [
            ln.strip() for ln in series_txt.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        self.assertIn("ipados/tb321fu-ipados27-union-bindfs-vnode-ref.patch", series_lines)

        # 1a. getattrlistbulk (bsd/vfs/vfs_attrlist.c): vn_offset_lock + fp_get_data(fp) == dvp
        #     recheck before reading & before union layer switch + paired VNOP_OPEN / VNOP_CLOSE
        #     + O_EVTONLY-aware vnode_rele_internal rollback on VNOP_OPEN error.
        self.assertIn("diff --git a/bsd/vfs/vfs_attrlist.c b/bsd/vfs/vfs_attrlist.c", patch_txt)
        self.assertIn("+get_from_fd:", patch_txt)
        self.assertIn("+\tvn_offset_lock(fp->fp_glob);", patch_txt)
        self.assertIn("+\t    ((vnode_t)fp_get_data(fp)) != dvp)", patch_txt)
        self.assertIn("+\t\tgoto get_from_fd;", patch_txt)
        self.assertIn("+\t    ((vnode_t)fp_get_data(fp)) == dvp &&", patch_txt)
        self.assertIn("+\t\t\t\t\tunion_error = VNOP_OPEN(uvp, fp->fp_glob->fg_flag, ctx);", patch_txt)
        self.assertIn("+\t\t\t\t\t\tvnode_rele_internal(uvp, fp->fp_glob->fg_flag & O_EVTONLY, 0, 0);", patch_txt)
        self.assertIn("+\t\t\t\tVNOP_CLOSE(dvp, fp->fp_glob->fg_flag, ctx);", patch_txt)
        self.assertIn("+\tvn_offset_unlock(fp->fp_glob);", patch_txt)

        # 1b. getdirentries_common (bsd/vfs/vfs_syscalls.c): O_EVTONLY kusecount preservation
        self.assertIn("diff --git a/bsd/vfs/vfs_syscalls.c b/bsd/vfs/vfs_syscalls.c", patch_txt)
        self.assertIn("+\t\t\tconst int evtonly = fp->fp_glob->fg_flag & O_EVTONLY;", patch_txt)
        self.assertIn("+\t\t\tint union_ref = error ? 0 : vnode_ref_ext(uvp, evtonly, 0);", patch_txt)
        self.assertGreaterEqual(patch_txt.count("vnode_rele_internal(uvp, evtonly, 0, 0)"), 2)
        self.assertIn("vnode_rele_internal(vp, evtonly, 0, 0);", patch_txt)

        # 1c. lookup_traverse_union (bsd/vfs/vfs_lookup.c) & bindfs_vget (bsd/miscfs/bindfs/bind_vfsops.c):
        #     USEDVP requires caller-held iocount (vnode_getwithref / vnode_put) on ni_dvp / start_dvp!
        self.assertIn("diff --git a/bsd/vfs/vfs_lookup.c b/bsd/vfs/vfs_lookup.c", patch_txt)
        self.assertIn("+\tif (covered == NULLVP || vnode_getwithref(covered) != 0)", patch_txt)
        self.assertIn("+\tvnode_put(covered);", patch_txt)

        self.assertIn("diff --git a/bsd/miscfs/bindfs/bind_vfsops.c b/bsd/miscfs/bindfs/bind_vfsops.c", patch_txt)
        self.assertIn("+\t\t\terror = vnode_getwithref(bindm->bindm_rootvp);", patch_txt)
        self.assertIn("+\t\t\t\tvnode_put(bindm->bindm_rootvp);", patch_txt)

    def test_vfs_union_bindfs_vnode_ref_patch_and_mutations(self) -> None:
        series_txt = (PATCHES_DIR / "ipados-series").read_text(encoding="utf-8")
        patch_txt = (PATCHES_DIR / "ipados/tb321fu-ipados27-union-bindfs-vnode-ref.patch").read_text(encoding="utf-8")
        self._verify_vfs_union_bindfs_patch(series_txt, patch_txt)

        for desc, bad_series, bad_patch in [
            (
                "patch omitted from ipados-series",
                series_txt.replace("ipados/tb321fu-ipados27-union-bindfs-vnode-ref.patch", "# disabled", 1),
                patch_txt,
            ),
            (
                "getattrlistbulk missing fp_get_data(fp) == dvp concurrent-fd recheck",
                series_txt,
                patch_txt.replace("+\t    ((vnode_t)fp_get_data(fp)) == dvp &&", "", 1),
            ),
            (
                "getattrlistbulk missing VNOP_CLOSE(dvp) pairing",
                series_txt,
                patch_txt.replace("+\t\t\t\tVNOP_CLOSE(dvp, fp->fp_glob->fg_flag, ctx);", "", 1),
            ),
            (
                "getdirentries_common drops O_EVTONLY vnode_ref_ext",
                series_txt,
                patch_txt.replace("vnode_ref_ext(uvp, evtonly, 0)", "vnode_ref(uvp)", 1),
            ),
            (
                "bindfs_vget missing USEDVP vnode_getwithref(bindm_rootvp) iocount",
                series_txt,
                patch_txt.replace("+\t\t\terror = vnode_getwithref(bindm->bindm_rootvp);", "", 1),
            ),
        ]:
            with self.subTest(vfs_regression=desc):
                with self.assertRaises(AssertionError, msg=f"VFS regression not caught: {desc}"):
                    self._verify_vfs_union_bindfs_patch(bad_series, bad_patch)

    # ------------------------------------------------------------------
    # 2. Wi-Fi 39-Channel Settings.app Scan (staged WifiScan.h ASan+UBSan)
    # ------------------------------------------------------------------
    def _compile_and_run_wifiscan(self, staged_wifiscan_txt: str) -> subprocess.CompletedProcess[str]:
        cc = shutil.which("clang") or "/usr/bin/clang"
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory(prefix="tb321fu-wifiscan24c-") as td:
            work = Path(td)
            (work / "nw_abi.h").write_text("#pragma once\n#define NW_WIFI_SCAN_FREQUENCIES_MAX 32u\n", encoding="utf-8")
            (work / "WifiScan.h").write_text(staged_wifiscan_txt, encoding="utf-8")
            harness = work / "harness.c"
            exe = work / "harness"
            harness.write_text(WIFISCAN_HARNESS_C, encoding="utf-8")
            subprocess.run(
                [
                    cc, "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    "-I", str(work), str(harness), "-o", str(exe),
                ],
                check=True, env=env, capture_output=True, text=True,
            )
            return subprocess.run([str(exe)], check=True, env=env, capture_output=True, text=True)

    def test_wifiscan_39_channel_settings_scan_asan_ubsan_and_red_mutation(self) -> None:
        builder_txt = (SCRIPTS_DIR / "build-tb321fu-ipados27.py").read_text(encoding="utf-8")
        self.assertIn('#define SHENG_WIFI_SCAN_FREQUENCIES 64u', builder_txt)
        self.assertIn(
            '#include "nw_abi.h"\\n#define SHENG_WIFI_SCAN_FREQUENCIES NW_WIFI_SCAN_FREQUENCIES_MAX',
            builder_txt,
        )
        if not LEGACY_WIFI_SCAN_H.is_file():
            self.skipTest(f"{LEGACY_WIFI_SCAN_H} not present in this checkout")

        raw_scan_h = LEGACY_WIFI_SCAN_H.read_text(encoding="utf-8")
        self.assertIn("#define SHENG_WIFI_SCAN_FREQUENCIES 64u", raw_scan_h)
        staged_scan_h = raw_scan_h.replace(
            "#define SHENG_WIFI_SCAN_FREQUENCIES 64u",
            '#include "nw_abi.h"\n#define SHENG_WIFI_SCAN_FREQUENCIES NW_WIFI_SCAN_FREQUENCIES_MAX',
            1,
        )
        res = self._compile_and_run_wifiscan(staged_scan_h)
        self.assertIn("WIFISCAN_24C_OK", res.stdout)

        # Simulated RED regression: leaving SHENG_WIFI_SCAN_FREQUENCIES at 64u (Round 24b bug
        # where 39 channels > 32 returned 39 instead of 0 and failed with -EINVAL / ENETDOWN!)
        unpatched_with_abi = '#include "nw_abi.h"\n' + raw_scan_h
        with self.assertRaises(subprocess.CalledProcessError):
            self._compile_and_run_wifiscan(unpatched_with_abi)

    # ------------------------------------------------------------------
    # 3. UI Frame-Pacing & Smoothness (vsync=120 default, 165 override intact,
    #    non-blocking GPU DCVS gPendingDcvsVote, rapid-swap frame boost,
    #    QSH27 raw-sample interval gate, reusable touchReportBuf)
    # ------------------------------------------------------------------
    def _verify_ui_smoothness_24c_contract(
        self,
        board_toml_txt: str,
        adreno_py_txt: str,
        cpufreq_txt: str,
        fp16_inc_txt: str,
        qsh27_txt: str,
        hid_txt: str,
    ) -> None:
        cfg = tomllib.loads(board_toml_txt)
        kargs = cfg["os_overrides"]["ipados-27.0.1-24A446"]["payload"]["kernel_args"]
        # 1:1 ProMotion 120/60/40 Hz & 120 Hz NT36523N touch alignment without macOS ca-free-wakeup=1
        self.assertIn("vsync=120", kargs)
        self.assertNotIn("vsync=165", kargs)
        self.assertNotIn("ca-free-wakeup=1", kargs)

        # Adreno 750v2 non-blocking DCVS upscale via gPendingDcvsVote in retireCompletedLocked(),
        # gThermalDrain ONLY when mustClamp (level > effCap), upCooldownMs = 40u, and tb321fu_gpu_note_ui_frame()
        self.assertIn("void tb321fu_gpu_note_ui_frame(void);", adreno_py_txt)
        self.assertIn('extern "C" void tb321fu_gpu_note_ui_frame(void)', adreno_py_txt)
        self.assertIn("static volatile uint32_t gPendingDcvsVote = 0;", adreno_py_txt)
        self.assertIn("static volatile uint32_t gAppliedDcvsLvl = 0;", adreno_py_txt)
        self.assertIn("upCooldownMs = 40u;", adreno_py_txt)
        self.assertNotIn("upCooldownMs = 200u;", adreno_py_txt)
        self.assertIn("} else if (!mustClamp) {", adreno_py_txt)
        self.assertIn(
            "__atomic_store_n(&Nt01Hwsched::gPendingDcvsVote, (target << 8) | bwOf(target), __ATOMIC_RELEASE);",
            adreno_py_txt,
        )
        self.assertIn("if (!ranVote && mustClamp) {", adreno_py_txt)
        self.assertIn("const uint32_t pendVote = __atomic_exchange_n(&gPendingDcvsVote, 0u, __ATOMIC_ACQ_REL);", adreno_py_txt)
        self.assertIn("__atomic_store_n(&gAppliedDcvsLvl, pTarget, __ATOMIC_RELEASE);", adreno_py_txt)

        # Rapid-swap (<= 25 ms) inertial-scroll frame boost across CPU & GPU
        self.assertIn('extern "C" void tb321fu_cpufreq_frame_boost(void)', cpufreq_txt)
        self.assertIn("nanoseconds_to_absolutetime(140ULL * 1000000ULL, &gFrameBoostDurAbs);", cpufreq_txt)
        self.assertIn("nanoseconds_to_absolutetime(25000000ULL, &rapidFrameWindowAbs);", fp16_inc_txt)
        self.assertIn("if (&tb321fu_cpufreq_frame_boost) tb321fu_cpufreq_frame_boost();", fp16_inc_txt)
        self.assertIn("if (&tb321fu_gpu_note_ui_frame) tb321fu_gpu_note_ui_frame();", fp16_inc_txt)

        # QSH27 raw Accel/Gyro/Mag gated by shouldEmitRawSample() while Orientation (kKindOrient) always emits
        self.assertIn("bool shouldEmitRawSample()", qsh27_txt)
        self.assertIn("if (fw == 0u || iv == 0u || iv > 5000000u) return false;", qsh27_txt)
        self.assertIn("if (!dev || !dev->shouldEmitRawSample()) return;", qsh27_txt)
        orient_fn = qsh27_txt.split('extern "C" void tb321fu_hid27_set_orientation(', 1)[1].split("}", 1)[0]
        self.assertNotIn("shouldEmitRawSample", orient_fn)

        # Preallocated reusable 62B touchReportBuf in NativeHidInput
        self.assertIn("IOBufferMemoryDescriptor *touchReportBuf=nullptr;", hid_txt)
        self.assertIn(
            "touchReportBuf=IOBufferMemoryDescriptor::withCapacity(1+TOUCH_FINGERS*6+1,kIODirectionNone);",
            hid_txt,
        )
        self.assertIn("result=self->submitReport(self->touchReportBuf);", hid_txt)
        self.assertIn("OSSafeReleaseNULL(touchReportBuf);", hid_txt)

    def test_ui_frame_pacing_dcvs_sensor_gate_and_touch_buffer_contracts(self) -> None:
        board_toml_txt = (REPO / "board.toml").read_text(encoding="utf-8")
        adreno_py_txt = (SCRIPTS_DIR / "build-tb321fu-adreno750.py").read_text(encoding="utf-8")
        cpufreq_txt = (PKG_DIR / "Tb321fuCpuFreq.cpp").read_text(encoding="utf-8")
        fp16_inc_txt = (PKG_DIR / "Tb321fuFp16Display.inc").read_text(encoding="utf-8")
        qsh27_txt = (PKG_DIR / "Tb321fuSensorsHid27.inc").read_text(encoding="utf-8")
        hid_txt = (PKG_DIR / "NativeHidInput.cpp").read_text(encoding="utf-8")

        self._verify_ui_smoothness_24c_contract(
            board_toml_txt, adreno_py_txt, cpufreq_txt, fp16_inc_txt, qsh27_txt, hid_txt
        )

        # Verify vsync=165 explicit override support in Tb321fuDpuRefresh.h remains 100% intact
        dpu_ref_txt = (PKG_DIR / "Tb321fuDpuRefresh.h").read_text(encoding="utf-8")
        self.assertIn("return hz == 144u || hz == 165u;", dpu_ref_txt)

        # Simulated RED regressions
        ipad_sec = '[os_overrides."ipados-27.0.1-24A446".payload]'
        self.assertIn(ipad_sec, board_toml_txt)
        toml_prefix, toml_ipad = board_toml_txt.split(ipad_sec, 1)
        self.assertIn('"ca-triple-buffer=1"', toml_ipad)
        self.assertIn('"vsync=120"', toml_ipad)
        for desc, mut_args in [
            (
                "reintroduced ca-free-wakeup=1 on iPadOS 27",
                (
                    toml_prefix + ipad_sec + toml_ipad.replace('"ca-triple-buffer=1"', '"ca-triple-buffer=1", "ca-free-wakeup=1"', 1),
                    adreno_py_txt, cpufreq_txt, fp16_inc_txt, qsh27_txt, hid_txt,
                ),
            ),
            (
                "reverted iPadOS 27 default vsync=120 back to vsync=165",
                (
                    toml_prefix + ipad_sec + toml_ipad.replace('"vsync=120"', '"vsync=165"', 1),
                    adreno_py_txt, cpufreq_txt, fp16_inc_txt, qsh27_txt, hid_txt,
                ),
            ),
            (
                "gThermalDrain asserted on normal non-clamp GPU DCVS upscale (!ranVote without mustClamp)",
                (
                    board_toml_txt,
                    adreno_py_txt.replace("if (!ranVote && mustClamp) {", "if (!ranVote) {", 1),
                    cpufreq_txt, fp16_inc_txt, qsh27_txt, hid_txt,
                ),
            ),
            (
                "reverted GPU DCVS upCooldownMs from 40ms back to 200ms",
                (
                    board_toml_txt,
                    adreno_py_txt.replace("upCooldownMs = 40u;", "upCooldownMs = 200u;", 1),
                    cpufreq_txt, fp16_inc_txt, qsh27_txt, hid_txt,
                ),
            ),
            (
                "dropped rapid-swap inertial-scroll GPU frame boost in Tb321fuFp16Display.inc",
                (
                    board_toml_txt, adreno_py_txt, cpufreq_txt,
                    fp16_inc_txt.replace("if (&tb321fu_gpu_note_ui_frame) tb321fu_gpu_note_ui_frame();", "", 1),
                    qsh27_txt, hid_txt,
                ),
            ),
            (
                "unconditional 134 Hz QSH27 raw IMU flood without shouldEmitRawSample() gate",
                (
                    board_toml_txt, adreno_py_txt, cpufreq_txt, fp16_inc_txt,
                    qsh27_txt.replace("if (!dev || !dev->shouldEmitRawSample()) return;", "if (!dev) return;", 1),
                    hid_txt,
                ),
            ),
            (
                "dropped reusable touchReportBuf in NativeHidInput::touchSend",
                (
                    board_toml_txt, adreno_py_txt, cpufreq_txt, fp16_inc_txt, qsh27_txt,
                    hid_txt.replace("result=self->submitReport(self->touchReportBuf);", "", 1),
                ),
            ),
        ]:
            with self.subTest(ui_regression=desc):
                with self.assertRaises(AssertionError, msg=f"UI smoothness regression not caught: {desc}"):
                    self._verify_ui_smoothness_24c_contract(*mut_args)


if __name__ == "__main__":
    unittest.main()
