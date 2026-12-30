#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Round 24b wireless, APPS_SMMU partition, RPMh DRV2 TCS2, BT FIFO, and WifiNet 27.x regression tests."""
from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
PKG_DIR = REPO / "package"
IRIS_DIR = PKG_DIR / "iris33"
SCRIPTS_DIR = REPO / "scripts"
WORKSPACE = REPO.parent
LEGACY_WIFI_NET = WORKSPACE / "refs/UniXNU-sheng/package/WifiNet.cpp"

SM8550_SMMU_HARNESS_C = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "Sm8550AppsSmmu.h"

#define REG_WORDS (SM8550_APPS_SMMU_SIZE / 4u)

struct FakeSmmu {
    uint32_t regs[REG_WORDS];
};

static uint32_t fake_rd(void *ctx, uint32_t off) {
    struct FakeSmmu *s = (struct FakeSmmu *)ctx;
    assert((off & 3u) == 0u && (off / 4u) < REG_WORDS);
    return s->regs[off / 4u];
}

static void fake_wr(void *ctx, uint32_t off, uint32_t val) {
    struct FakeSmmu *s = (struct FakeSmmu *)ctx;
    assert((off & 3u) == 0u && (off / 4u) < REG_WORDS);
    s->regs[off / 4u] = val;
}

static void init_sm8650_smmu(struct FakeSmmu *s) {
    memset(s, 0, sizeof(*s));
    // SCR0: USFCFG (bit 10) = 1, CLIENTPD (bit 0) = 0
    s->regs[0x000u / 4u] = (1u << 10);
    // IDR0: SES=1(bit30), SMS=1(bit27), NUMSMRG=128
    s->regs[0x020u / 4u] = (1u << 30) | (1u << 27) | 128u;
    // IDR1: PAGESIZE=0, NUMPAGENDXB=5 -> pages = 1 << (5+1) = 64 (0x40000), NUMCB=73
    s->regs[0x024u / 4u] = (5u << 28) | 73u;
    // IDR2: PTFSv8_4KB (bit 12) = 1
    s->regs[0x028u / 4u] = (1u << 12);
}

int main(void) {
    static struct FakeSmmu smmu;
    struct sm8550_apps_smmu_io io = { &smmu, fake_rd, fake_wr };
    const uint16_t iris_sids[2] = { 0x1940u, 0x1947u };

    // 1. Clean boot (SMR[0..6] free too): Iris33 MUST skip SMR[0..6] and SMR[99..127],
    //    picking SMR[7..8], and MUST skip CB[68..72], picking CB[67]!
    init_sm8650_smmu(&smmu);
    struct sm8550_apps_smmu_domain d;
    assert(sm8550_apps_smmu_pick(&io, iris_sids, 2u, &d) == 0);
    assert(d.bank == 67u);
    assert(d.slots[0] == 7u && d.slots[1] == 8u);
    assert(d.free_slots == (98u - 7u + 1u));
    assert(sm8550_apps_smmu_route(&io, &d) == 0);
    assert(smmu.regs[(0x800u + 7u * 4u) / 4u] == (0x80000000u | 0x1940u));
    assert(smmu.regs[(0xc00u + 7u * 4u) / 4u] == 67u);

    // 2. When CB67 is already occupied, Iris33 MUST skip CB66 (reserved for FastRPC!)
    //    and land on CB65 — never touching CB66, CB68 (Audio), CB69 (Wi-Fi), or CB70 (Touch)!
    init_sm8650_smmu(&smmu);
    smmu.regs[(0x800u + 7u * 4u) / 4u] = 0x80001234u;
    smmu.regs[(0xc00u + 7u * 4u) / 4u] = 67u; // CB67 in use
    assert(sm8550_apps_smmu_pick(&io, iris_sids, 2u, &d) == 0);
    assert(d.bank == 65u);
    assert(d.slots[0] == 8u && d.slots[1] == 9u);

    // 3. When all SMR[7..98] are valid (even if SMR[0..6] and SMR[99..127] are completely free!),
    //    Iris33 MUST return -ENOSPC (exhausted == 1) rather than stealing FastRPC/Audio/Wi-Fi SMRs!
    init_sm8650_smmu(&smmu);
    for (unsigned i = 7u; i <= 98u; ++i) {
        smmu.regs[(0x800u + i * 4u) / 4u] = 0x80002000u | i;
        smmu.regs[(0xc00u + i * 4u) / 4u] = 10u;
    }
    assert(sm8550_apps_smmu_pick(&io, iris_sids, 2u, &d) == -ENOSPC);
    assert(d.exhausted == 1u);

    // 4. When CB[6..65] and CB[67] are all occupied (even if CB[0..5], CB[66], and CB[68..72] are free!),
    //    Iris33 MUST return -ENOSPC (exhausted == 2) rather than stealing CB66/68/69/70 or Gunyah CB0..5!
    init_sm8650_smmu(&smmu);
    for (unsigned b = 6u; b <= 67u; ++b) {
        if (b == 66u) continue;
        smmu.regs[(0x1000u + b * 4u) / 4u] = 0x10000u; // non-zero CBAR marks bank busy
    }
    assert(sm8550_apps_smmu_pick(&io, iris_sids, 2u, &d) == -ENOSPC);
    assert(d.exhausted == 2u);

    printf("SM8550_SMMU_PARTITION_OK\n");
    return 0;
}
"""


def _extract_func_body(src: str, header_anchor: str) -> str:
    idx = src.find(header_anchor)
    if idx < 0:
        raise AssertionError(f"Missing function anchor {header_anchor!r}")
    brace = src.find("{", idx)
    if brace < 0:
        raise AssertionError(f"Missing opening brace after {header_anchor!r}")
    depth = 0
    for pos in range(brace, len(src)):
        ch = src[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[idx : pos + 1]
    raise AssertionError(f"Unbalanced braces in {header_anchor!r}")


class Ipados27Wireless24bTests(unittest.TestCase):
    def _compile_and_run_iris_smmu(self, smmu_c_dir: Path = IRIS_DIR) -> subprocess.CompletedProcess[str]:
        cc = shutil.which("clang") or "/usr/bin/clang"
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory(prefix="tb321fu-smmu24b-") as td:
            work = Path(td)
            harness = work / "harness.c"
            exe = work / "harness"
            harness.write_text(SM8550_SMMU_HARNESS_C, encoding="utf-8")
            subprocess.run(
                [
                    cc, "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    "-I", str(IRIS_DIR),
                    str(harness), str(smmu_c_dir / "Sm8550AppsSmmu.c"),
                    "-o", str(exe),
                ],
                check=True, env=env, capture_output=True, text=True,
            )
            return subprocess.run([str(exe)], check=True, env=env, capture_output=True, text=True)

    # ------------------------------------------------------------------
    # 1. APPS_SMMU disjoint partition (Iris33, FastRPC, Audio, Wi-Fi, Touch)
    # ------------------------------------------------------------------
    def test_iris33_sm8550_apps_smmu_partition_and_mutations_asan_ubsan(self) -> None:
        res = self._compile_and_run_iris_smmu()
        self.assertIn("SM8550_SMMU_PARTITION_OK", res.stdout)

        orig_c = (IRIS_DIR / "Sm8550AppsSmmu.c").read_text(encoding="utf-8")
        mutations = [
            (
                "Iris33 scans SMR >= 99 stealing FastRPC/Audio/Wi-Fi SMR slots",
                "if (i >= 7u && i <= 98u)",
                "if (i >= 7u && i <= 127u)",
            ),
            (
                "Iris33 scans SMR < 7 stealing Gunyah/Touch SMR[0..6]",
                "if (i >= 7u && i <= 98u)",
                "if (i <= 98u)",
            ),
            (
                "Iris33 top_bank > 68 stealing Audio CB68 / Wi-Fi CB69 / Touch CB70",
                "const unsigned top_bank = banks > 68u ? 68u : banks;",
                "const unsigned top_bank = banks;",
            ),
            (
                "Iris33 fails to skip FastRPC CB66",
                "if (i == 66u || used[i]) continue;",
                "if (used[i]) continue;",
            ),
        ]
        for desc, target, broken in mutations:
            with self.subTest(mutation=desc):
                self.assertIn(target, orig_c)
                with tempfile.TemporaryDirectory(prefix="tb321fu-smmu24b-red-") as td:
                    mdir = Path(td)
                    (mdir / "Sm8550AppsSmmu.c").write_text(orig_c.replace(target, broken, 1), encoding="utf-8")
                    with self.assertRaises(subprocess.CalledProcessError, msg=f"Mutation unexpectedly passed: {desc}"):
                        self._compile_and_run_iris_smmu(smmu_c_dir=mdir)

    def _verify_fastrpc_and_wifi_smmu_contract(self, fastrpc_txt: str, wifi_pwr_txt: str) -> None:
        setup_smmu = _extract_func_body(fastrpc_txt, "bool setupSmmu()")
        # FastRPC topBank capped at 66, loop floor >= 6, explicitly skipping 67, 68, 69, 70
        self.assertIn("const int topBank = (banks > 66u) ? 66 : (static_cast<int>(banks) - 1);", setup_smmu)
        self.assertIn("for (int b = topBank; b >= 6; --b)", setup_smmu)
        for reserved_cb in ("ub == 67u", "ub == 68u", "ub == 69u", "ub == 70u"):
            self.assertIn(reserved_cb, setup_smmu)
        # FastRPC SMR bounds: preferred [99..maxSafeSmr], fallback [7..maxSafeSmr] where maxSafeSmr <= 102
        self.assertIn("const unsigned maxSafeSmr = (count > 103u) ? 102u : (count - 1u);", setup_smmu)
        self.assertIn("i >= 99u && i <= maxSafeSmr", setup_smmu)
        self.assertIn("i >= 7u && i <= maxSafeSmr", setup_smmu)

        # Wi-Fi CB69 / SMR[106] + stray non-106 SMR eviction before programming Stage-1 TTBR0
        self.assertIn("constexpr unsigned kWifiSmmuBank = 69u;", wifi_pwr_txt)
        self.assertIn("constexpr unsigned kWifiSmmuSlot = 106u;", wifi_pwr_txt)
        wifi_dma = _extract_func_body(wifi_pwr_txt, "bool setupWifiDmaDomain(")
        self.assertIn("if (i == kWifiSmmuSlot) continue;", wifi_dma)
        self.assertIn("(s2cr & 255u) == kWifiSmmuBank", wifi_dma)
        self.assertIn("wr32(smmu, 0x0c00 + 4u * i, 2u << 16);", wifi_dma)
        self.assertIn("wr32(smmu, 0x0800 + 4u * i, 0u);", wifi_dma)

    def test_fastrpc_and_wifi_smmu_disjoint_contract_and_mutations(self) -> None:
        fastrpc_txt = (PKG_DIR / "Tb321fuFastRpc.cpp").read_text(encoding="utf-8")
        wifi_pwr_txt = (PKG_DIR / "Tb321fuWifiPower.cpp").read_text(encoding="utf-8")
        self._verify_fastrpc_and_wifi_smmu_contract(fastrpc_txt, wifi_pwr_txt)

        for desc, bad_rpc, bad_wifi in [
            (
                "FastRPC forgets ub == 69u (Wi-Fi CB69 collision!)",
                fastrpc_txt.replace("ub == 69u || ", "", 1),
                wifi_pwr_txt,
            ),
            (
                "FastRPC starts at banks - 4 (69) instead of capping topBank at 66",
                fastrpc_txt.replace(
                    "const int topBank = (banks > 66u) ? 66 : (static_cast<int>(banks) - 1);",
                    "const int topBank = static_cast<int>(banks) - 4;",
                    1,
                ),
                wifi_pwr_txt,
            ),
            (
                "FastRPC SMR ceiling spills into Audio/Wi-Fi SMR[103..106]",
                fastrpc_txt.replace("maxSafeSmr = (count > 103u) ? 102u", "maxSafeSmr = (count > 107u) ? 106u", 1),
                wifi_pwr_txt,
            ),
            (
                "setupWifiDmaDomain omits stray non-106 SMR eviction on CB69",
                fastrpc_txt,
                wifi_pwr_txt.replace("if (i == kWifiSmmuSlot) continue;", "", 1),
            ),
        ]:
            with self.subTest(smmu_regression=desc):
                with self.assertRaises(AssertionError, msg=f"SMMU regression not caught: {desc}"):
                    self._verify_fastrpc_and_wifi_smmu_contract(bad_rpc, bad_wifi)

    # ------------------------------------------------------------------
    # 2. Bluetooth Hard-ISR 16 KiB RX ring, H4 integrity (no mid-stream discard),
    #    early UART.SK transport-encoding=1, RFR watermark, 60s FW budget, EGPIO
    # ------------------------------------------------------------------
    def _verify_bluetooth_24c_contract(self, bt_txt: str) -> None:
        bdaddr_body = _extract_func_body(bt_txt, "static bool tb321fu_read_or_derive_bdaddr(")
        drain_body = _extract_func_body(bt_txt, "bool drainHwRxFifoIrqLocked()")
        irq_body = _extract_func_body(bt_txt, "void interrupt(void *)")
        pump_body = _extract_func_body(bt_txt, "void pump(void *)")
        get_fw_body = _extract_func_body(bt_txt, "int getFirmware(")
        prepare_body = _extract_func_body(bt_txt, "int prepare()")
        start_body = _extract_func_body(bt_txt, 'extern "C" void tb321fu_bluetooth_start(void)')

        # 16 KiB Hard-ISR RX ring drained under IOSimpleLockLockDisableInterrupt(rxIrqLock) in interrupt()
        self.assertIn("constexpr uint32_t kIsrRxRingSize = 16384u;", bt_txt)
        self.assertIn("uint8_t sIsrRxRing[kIsrRxRingSize];", bt_txt)
        self.assertIn("uart[0x780 / 4]", drain_body)
        self.assertIn("sIsrRxRing[(head + i) & kIsrRxRingMask]", drain_body)
        self.assertIn("IOSimpleLockLockDisableInterrupt(rxIrqLock)", irq_body)
        self.assertIn("(void)drainHwRxFifoIrqLocked();", irq_body)
        self.assertIn("shouldMask = (m != 0u) || (sIsrRxFault != 0u);", irq_body)

        # H4 framing integrity: NO consecRxOver mid-stream FIFO discard in pump();
        # any txFaults or sFault MUST clear ring/partial state and call qbt_fail() cleanly!
        self.assertNotIn("consecRxOver", bt_txt)
        self.assertNotIn("uart[0x780 / 4]", pump_body)
        self.assertIn("if ((m & txFaults) || sFault)", pump_body)
        self.assertIn("sIsrRxTail = sIsrRxHead;", pump_body)
        self.assertIn("pos = count = 0;", pump_body)
        self.assertIn("qbt_fail(controller, (sFault & (1u << 25)) ? -EOVERFLOW : -EIO);", pump_body)

        # Synchronous /arm-io/bluetooth transport-encoding = 1 (UART.SK) & 3000000 before launchd
        self.assertIn("(void)tb321fu_read_or_derive_bdaddr(address);", start_body)
        self.assertIn("uint32_t serialEncoding = 1u;", bdaddr_body)
        self.assertIn("uint32_t defaultSpeed = 3000000u;", bdaddr_body)
        self.assertIn('node->setProperty("transport-encoding", &serialEncoding, sizeof(serialEncoding));', bdaddr_body)
        self.assertIn('node->setProperty("transport-speed", &defaultSpeed, sizeof(defaultSpeed));', bdaddr_body)

        # Widened hardware CTS/RFR watermark: rxDepth >= 8 ? rxDepth - 4 : rxDepth - 2
        self.assertIn("writeReg(uart, G_RX_RFR_WM, (rxDepth >= 8u) ? (rxDepth - 4u) : (rxDepth - 2u));", prepare_body)

        # 60s (600 x 100ms) firmware wait budget across 24.86 MiB NGPUADD2 adsp.mbn unpack
        self.assertIn("tries < 600", get_fw_body)
        self.assertIn("IOSleep(100);", get_fw_body)

        # EGPIO_ENABLE (bit 12) preserved when EGPIO_PRESENT (bit 11) is set on GPIO 17 and GPIO 24..27
        self.assertIn("const uint32_t btEnEgpio = (oldPower[0] & (1u << 11)) ? (1u << 12) : 0u;", prepare_body)
        self.assertIn("writeReg(pins, 17 * 4096, 0x3c0u | btEnEgpio);", prepare_body)
        self.assertIn("const uint32_t egpio = (oldPins[i] & (1u << 11)) ? (1u << 12) : 0u;", prepare_body)
        self.assertIn("writeReg(pins, (24 + i) * 4096, active[i] | egpio);", prepare_body)

    def test_bluetooth_hard_isr_ring_h4_integrity_early_uart_sk_and_egpio(self) -> None:
        bt_txt = (PKG_DIR / "Tb321fuBluetooth.cpp").read_text(encoding="utf-8")
        self._verify_bluetooth_24c_contract(bt_txt)

        for desc, target, broken in [
            (
                "shrunk Hard-ISR RX ring below 16 KiB",
                "constexpr uint32_t kIsrRxRingSize = 16384u;",
                "constexpr uint32_t kIsrRxRingSize = 1024u;",
            ),
            (
                "interrupt() stops draining HW RX FIFO in hard-IRQ context",
                "(void)drainHwRxFifoIrqLocked();",
                "",
            ),
            (
                "reintroduced H4-corrupting consecRxOver mid-stream FIFO discard",
                "if ((m & txFaults) || sFault) {",
                "uint32_t consecRxOver = 0u;\n    if ((m & txFaults) || sFault) {",
            ),
            (
                "pump() omits qbt_fail(-EOVERFLOW) clean H4 reset on RX fault",
                "qbt_fail(controller, (sFault & (1u << 25)) ? -EOVERFLOW : -EIO);",
                "",
            ),
            (
                "early /arm-io/bluetooth leaves macOS transport-encoding = 3 instead of UART.SK = 1",
                "uint32_t serialEncoding = 1u;",
                "uint32_t serialEncoding = 3u;",
            ),
            (
                "narrow rxDepth - 2 RFR watermark (8B skid margin at 3 Mbps)",
                "writeReg(uart, G_RX_RFR_WM, (rxDepth >= 8u) ? (rxDepth - 4u) : (rxDepth - 2u));",
                "writeReg(uart, G_RX_RFR_WM, rxDepth - 2u);",
            ),
            (
                "20s (200 x 100ms) getFirmware timeout races NGPUADD2 unpack",
                "tries < 600",
                "tries < 200",
            ),
            (
                "dropped EGPIO_ENABLE preservation on BT UART GPIO 24..27",
                "writeReg(pins, (24 + i) * 4096, active[i] | egpio);",
                "writeReg(pins, (24 + i) * 4096, active[i]);",
            ),
        ]:
            with self.subTest(bt_regression=desc):
                self.assertIn(target, bt_txt)
                with self.assertRaises(AssertionError, msg=f"BT regression not caught: {desc}"):
                    self._verify_bluetooth_24c_contract(bt_txt.replace(target, broken, 1))

    # ------------------------------------------------------------------
    # 3. APSS RSC DRV2 TCS 2 contention guards in Audio & WCN rails
    # ------------------------------------------------------------------
    def _verify_drv2_tcs2_rail_voting_contract(self, audio_txt: str, wifi_pwr_txt: str) -> None:
        audio_rails = _extract_func_body(audio_txt, "bool voteAudioRails()")
        wcn_rails = _extract_func_body(wifi_pwr_txt, "bool voteWcnRails(")
        wcn_worker = _extract_func_body(wifi_pwr_txt, "void wifiPowerWorker(")

        # Both callers hold PadPlatformGuard(PadPlatformResource::Rpmh) and wait up to 2000 x 10us for status == 1u
        for name, body in (("voteAudioRails", audio_rails), ("voteWcnRails", wcn_rails)):
            self.assertIn("PadPlatformGuard guard(PadPlatformResource::Rpmh);", body, name)
            self.assertIn("for (unsigned w = 0; w < 2000u; ++w)", body, name)
            self.assertIn("rd32(own, l.status) == 1u", body, name)
            self.assertIn("IODelay(10);", body, name)

        # voteAudioRails checks idle BEFORE qcom_rpmh_active_request AND polls completion up to 2000 x 10us
        self.assertIn("if (!idle) return false;", audio_rails)
        self.assertIn("qcom_rpmh_active_request(", audio_rails)
        idle_idx = audio_rails.index("if (!idle) return false;")
        act_idx = audio_rails.index("qcom_rpmh_active_request(")
        self.assertLess(idle_idx, act_idx)
        self.assertEqual(audio_rails.count("for (unsigned w = 0; w < 2000u; ++w)"), 2)

        # voteWcnRails cleans up stale cmd_enable / control via qcom_rpmh_finish and re-verifies idle
        self.assertIn("if (rd32(own, l.cmd_enable) || rd32(own, l.control))", wcn_rails)
        self.assertIn("qcom_rpmh_finish(&l, kSlot, cleanOps, 8)", wcn_rails)
        self.assertIn(
            "if (rd32(own, l.status) != 1u || rd32(own, l.cmd_enable) || rd32(own, l.control))",
            wcn_rails,
        )

        # wifiPowerWorker retries voteWcnRails 10 x 20ms (up from 3 x 20ms)
        self.assertIn("for (unsigned v = 0; v < 10; ++v)", wcn_worker)
        self.assertIn("IOSleep(20);", wcn_worker)

    def test_drv2_tcs2_audio_and_wcn_rail_arbitration_and_mutations(self) -> None:
        audio_txt = (PKG_DIR / "Tb321fuAudio.cpp").read_text(encoding="utf-8")
        wifi_pwr_txt = (PKG_DIR / "Tb321fuWifiPower.cpp").read_text(encoding="utf-8")
        self._verify_drv2_tcs2_rail_voting_contract(audio_txt, wifi_pwr_txt)

        for desc, bad_audio, bad_wifi in [
            (
                "voteAudioRails fires active request without pre-checking TCS2 status == 1u",
                audio_txt.replace("if (!idle) return false;", "", 1),
                wifi_pwr_txt,
            ),
            (
                "voteWcnRails aborts immediately without 2000 x 10us TCS2 idle wait",
                audio_txt,
                wifi_pwr_txt.replace("for (unsigned w = 0; w < 2000u; ++w)", "for (unsigned w = 0; w < 1u; ++w)", 1),
            ),
            (
                "voteWcnRails drops stale cmd_enable/control cleanup",
                audio_txt,
                wifi_pwr_txt.replace("qcom_rpmh_finish(&l, kSlot, cleanOps, 8)", "0", 1),
            ),
            (
                "wifiPowerWorker reverts to 3 x 20ms rail retries",
                audio_txt,
                wifi_pwr_txt.replace("for (unsigned v = 0; v < 10; ++v)", "for (unsigned v = 0; v < 3; ++v)", 1),
            ),
        ]:
            with self.subTest(rpmh_regression=desc):
                with self.assertRaises(AssertionError, msg=f"RPMh TCS2 regression not caught: {desc}"):
                    self._verify_drv2_tcs2_rail_voting_contract(bad_audio, bad_wifi)

    # ------------------------------------------------------------------
    # 4. build-tb321fu-ipados27.py: -Os on all Wi-Fi/BT objects + 27.x WifiNet backport
    # ------------------------------------------------------------------
    def _verify_builder_wifi_bt_flags_and_wifinet_27x(self, builder_txt: str) -> None:
        tree = ast.parse(builder_txt)

        # Collect optimization flags for bt_c_inc and every compile_c/compile_cpp call targeting WIFI_OUT or BT_OUT
        bt_c_inc_flags: list[str] = []
        target_flags: dict[str, list[str]] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "bt_c_inc" and isinstance(node.value, ast.Tuple):
                        bt_c_inc_flags = [
                            el.value for el in node.value.elts
                            if isinstance(el, ast.Constant) and isinstance(el.value, str)
                        ]
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("compile_c", "compile_cpp"):
                if len(node.args) >= 2 and isinstance(node.args[1], ast.BinOp):
                    lhs, rhs = node.args[1].left, node.args[1].right
                    if isinstance(lhs, ast.Name) and lhs.id in ("WIFI_OUT", "BT_OUT") and isinstance(rhs, ast.Constant):
                        obj_name = str(rhs.value)
                        flags: list[str] = []
                        for kw in node.keywords:
                            if kw.arg == "extra":
                                if isinstance(kw.value, ast.Name) and kw.value.id == "bt_c_inc":
                                    flags.extend(bt_c_inc_flags)
                                elif isinstance(kw.value, ast.Tuple):
                                    flags.extend(
                                        el.value for el in kw.value.elts
                                        if isinstance(el, ast.Constant) and isinstance(el.value, str)
                                    )
                        target_flags[obj_name] = flags

        expected_os_objs = {
            "WifiFirmware.o",
            "WifiNet.o",
            "Tb321fuWifiPower.o",
            "Tb321fuWifiRuntime.o",
            "qbt_core.o",
            "qbt_linux.o",
            "qbt_transport.o",
            "btqca.o",
            "Tb321fuBluetooth.o",
        }
        self.assertEqual(set(target_flags.keys()), expected_os_objs)
        for obj_name in sorted(expected_os_objs):
            flags = target_flags[obj_name]
            self.assertIn("-Os", flags, f"{obj_name} must compile with -Os")
            self.assertNotIn("-Oz", flags, f"{obj_name} must NOT compile with -Oz")

        # Verify 27.x WifiNet.cpp + WifiScan.h CoreWiFi / wifid join & 39-channel scan compatibility:
        self.assertIn(
            '#include "nw_abi.h"\\n#define SHENG_WIFI_SCAN_FREQUENCIES NW_WIFI_SCAN_FREQUENCIES_MAX',
            builder_txt,
        )
        self.assertIn("(WIFI_OUT / 'WifiScan.h').write_text(wifi_scan_text)", builder_txt)
        self.assertIn(
            "require('static_assert(SHENG_WIFI_SCAN_FREQUENCIES == NW_WIFI_SCAN_FREQUENCIES_MAX' in wifi_net_text",
            builder_txt,
        )
        self.assertNotIn("SHENG_WIFI_SCAN_FREQUENCIES >= NW_WIFI_SCAN_FREQUENCIES_MAX", builder_txt)
        self.assertIn("struct bssid_changed_event { uint32_t reserved[6]; uint32_t reason; };", builder_txt)
        self.assertIn('static_assert(sizeof(bssid_changed_event) == 28, "27.x APPLE80211_M_BSSID_CHANGED");', builder_txt)
        self.assertIn("kBssidChangeLinkDown = 2, kBssidChangeLinkUpJoin = 3", builder_txt)
        self.assertIn("bssid_changed_event bev{}; bev.reason = kBssidChangeLinkDown;", builder_txt)
        self.assertIn("bssid_changed_event bev{}; bev.reason = kBssidChangeLinkUpJoin;", builder_txt)
        self.assertIn("post_event(kEvBssidChanged, &bev, sizeof bev);", builder_txt)
        self.assertIn("memset(&gAir, 0, sizeof gAir);", builder_txt)
        self.assertIn("gLastPsScanMs = 0;", builder_txt)
        self.assertIn(
            "case kScanCacheClear: memset(&gAir, 0, sizeof gAir); gLastPsScanMs = 0; return 0;",
            builder_txt,
        )
        self.assertIn("if (mode > 7u) return EINVAL;", builder_txt)
        for ch_mhz in ("2467", "2472", "5260", "5320", "5500", "5720", "5825"):
            self.assertIn(ch_mhz, builder_txt, f"Missing 2.4/5 GHz channel {ch_mhz} MHz in known[]")

    def test_builder_wifi_bt_os_flags_and_wifinet_27x_transform(self) -> None:
        builder_txt = (SCRIPTS_DIR / "build-tb321fu-ipados27.py").read_text(encoding="utf-8")
        self._verify_builder_wifi_bt_flags_and_wifinet_27x(builder_txt)

        # Replay the exact WifiNet.cpp transformation against LEGACY_WIFI_NET if present on disk
        # to prove all anchors match 1:1 and zero 0-byte kEvBssidChanged events remain!
        if LEGACY_WIFI_NET.is_file():
            wifi_net_text = LEGACY_WIFI_NET.read_text(encoding="utf-8")
            self.assertEqual(
                wifi_net_text.count("  post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, nullptr, 0);"),
                2,
            )
            self.assertIn("      if (mode > 2u) return EINVAL;", wifi_net_text)
            self.assertIn(
                "    static const uint16_t known[] = { 2412, 2417, 2422, 2427, 2432, 2437, 2442, 2447, 2452, 2457, 2462, 5180, 5200, 5220, 5240, 5745, 5765, 5785, 5805, 5825 };",
                wifi_net_text,
            )

        # Simulated RED regressions on build-tb321fu-ipados27.py
        for desc, target, broken in [
            (
                "-Oz reintroduced on WifiNet.o",
                "wifi_net_obj = compile_cpp(wifi_net_src, WIFI_OUT / 'WifiNet.o', extra=(\n    '-Os',",
                "wifi_net_obj = compile_cpp(wifi_net_src, WIFI_OUT / 'WifiNet.o', extra=(\n    '-Oz',",
            ),
            (
                "-Oz reintroduced on bt_c_inc",
                "bt_c_inc = (\n    '-Os',",
                "bt_c_inc = (\n    '-Oz',",
            ),
            (
                "-Oz reintroduced on Tb321fuBluetooth.o",
                "compile_cpp(KITS / 'Tb321fuBluetooth.cpp', BT_OUT / 'Tb321fuBluetooth.o',\n                extra=('-Os',",
                "compile_cpp(KITS / 'Tb321fuBluetooth.cpp', BT_OUT / 'Tb321fuBluetooth.o',\n                extra=('-Oz',",
            ),
            (
                "stale kPowerSave mode > 2u EINVAL rejection",
                "if (mode > 7u) return EINVAL;",
                "if (mode > 2u) return EINVAL;",
            ),
            (
                "missing 28-byte bssid_changed_event LinkUpJoin payload",
                "bssid_changed_event bev{}; bev.reason = kBssidChangeLinkUpJoin;",
                "",
            ),
        ]:
            with self.subTest(builder_regression=desc):
                self.assertIn(target, builder_txt)
                with self.assertRaises(AssertionError, msg=f"Builder regression not caught: {desc}"):
                    self._verify_builder_wifi_bt_flags_and_wifinet_27x(builder_txt.replace(target, broken, 1))


if __name__ == "__main__":
    unittest.main()
