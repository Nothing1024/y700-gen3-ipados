#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host unit tests for TB321FU SM8650P dynamic 144/165 Hz DFPS timing logic."""
from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

DEVICE = Path(__file__).resolve().parents[1]
PACKAGE = DEVICE / "package"

HARNESS_CPP = r"""
#include <assert.h>
#include <stdio.h>
#include "Tb321fuDpuRefresh.h"

using namespace tb_dpu_refresh;

static BootSnapshot makeBoot(bool sdeStyle, bool activeV, bool progFetch, uint32_t mdpKhz) {
    BootSnapshot s{};
    s.ctlActive = 0x6u;
    s.mdpKhz = mdpKhz;
    for (unsigned i = 0; i < 2u; ++i) {
        auto &l = s.link[i];
        l.dsiTotal = kBootDsiTotal; // 0x0b21026f
        l.dsiDbMode = 0u;
        l.intfCfg = progFetch ? 0x80800000u : 0x00800000u;
        l.hsync = kBootHsync;       // 0x02700014
        l.period = kBootPeriod;     // 0x001b22e0
        l.vpw = kBootVpw;           // 0x000009c0
        l.vStart = sdeStyle ? (260u * 624u + 74u) : (260u * 624u);
        l.vEnd = sdeStyle ? (2820u * 624u - 1u - 283u) : (2820u * 624u - 1u);
        l.displayHctl = 0x0154004au;
        if (activeV) {
            l.activeVStart = l.vStart;
            l.activeVEnd = l.vEnd;
            l.activeHctl = l.displayHctl;
        }
        l.progFetch = progFetch ? (2825u * 624u) : 0u; // 25 lines before VSYNC
        l.intfStatus = 1u;
    }
    return s;
}

int main() {
    // 1. OPP & FP16 bandwidth selection (165 Hz linear RGBA16F active-line rate = 6.02 GB/s).
    {
        auto v120 = oppForMode(120u, true, 0u);
        assert(v120.oppIdx == 2u && v120.minMdpKhz == 320000u &&
               v120.mmKbps == 11000000u && v120.ddrKbps == 5500000u);

        auto v120Bgra = oppForMode(120u, false, 0u);
        assert(v120Bgra.oppIdx == 2u && v120Bgra.mmKbps == 6000000u && v120Bgra.ddrKbps == 2500000u);

        auto v144 = oppForMode(144u, true, 0u);
        assert(v144.oppIdx == 3u && v144.minMdpKhz == 345000u &&
               v144.mmKbps == 14500000u && v144.ddrKbps == 7500000u);

        auto v165 = oppForMode(165u, true, 0u);
        assert(v165.oppIdx == 4u && v165.minMdpKhz == 500000u &&
               v165.mmKbps == 27000000u && v165.ddrKbps == 9000000u);

        // Override can raise 144 Hz OPP to 4 (NOM 514 MHz), never lower below required floor.
        assert(oppForMode(144u, true, 4u).oppIdx == 4u);
        assert(oppForMode(165u, true, 2u).oppIdx == 4u);
        assert(oppForMode(165u, true, 9u).oppIdx == 4u);
    }

    // 2. 165 Hz target from UEFI-style boot regs (exact observed cfg=0x80800000, NOM 514 MHz).
    {
        BootSnapshot b = makeBoot(/*sdeStyle=*/false, /*activeV=*/false, /*progFetch=*/true, 514000u);
        TargetRegs t{};
        assert(computeTarget(b, 165u, t) == 0);
        assert(t.hz == 165u && t.htotal == 454u && t.hfp == 113u);
        for (unsigned i = 0; i < 2u; ++i) {
            assert(t.link[i].dsiTotal == 0x0b2101c5u);
            assert(t.link[i].hsync == 0x01c60014u);
            assert(t.link[i].period == 0x0013be4cu); // 454 * 2850 = 1293900
            assert(t.link[i].vpw == 0x00000718u);    // 454 * 4 = 1816
            assert(t.link[i].vStart == 260u * 454u);
            assert(t.link[i].vEnd == 2820u * 454u - 1u);
            assert(t.link[i].writeActiveV);
            assert(t.link[i].activeVStart == 0x0001cd18u);
            assert(t.link[i].activeVEnd == 0x00138917u);
            assert(t.link[i].activeHctl == 0x0154004au);
            assert(t.link[i].writeProgFetch);
            assert(t.link[i].progFetch == 2825u * 454u);
            assert(t.link[i].progFetch > t.link[i].vEnd);
            assert(t.link[i].progFetch < t.link[i].period);
        }
    }

    // 3. 165 Hz target from SDE-style boot regs with ACTIVE_V enabled.
    {
        BootSnapshot b = makeBoot(/*sdeStyle=*/true, /*activeV=*/true, /*progFetch=*/true, 514000u);
        b.link[0].progFetch = 2821u * 624u + 340u;
        b.link[1].progFetch = 2820u * 624u + 500u; // col > 454 -> clamped to 453
        TargetRegs t{};
        assert(computeTarget(b, 165u, t) == 0);
        assert(t.link[0].vStart == 260u * 454u + 74u);
        assert(t.link[0].vEnd == 2820u * 454u - 1u - 113u);
        assert(t.link[0].writeActiveV);
        assert(t.link[0].activeVStart == t.link[0].vStart);
        assert(t.link[0].activeVEnd == t.link[0].vEnd);
        assert(t.link[0].progFetch == 2821u * 454u + 340u);
        assert(t.link[1].progFetch == 2820u * 454u + 453u);
        assert(t.link[1].progFetch > t.link[1].vEnd);
    }

    // 4. 144 Hz target registers.
    {
        BootSnapshot b = makeBoot(/*sdeStyle=*/false, /*activeV=*/false, /*progFetch=*/true, 402000u);
        TargetRegs t{};
        assert(computeTarget(b, 144u, t) == 0);
        assert(t.htotal == 520u && t.hfp == 179u);
        assert(t.link[0].dsiTotal == 0x0b210207u);
        assert(t.link[0].hsync == 0x02080014u);
        assert(t.link[0].period == 0x00169d10u); // 520 * 2850 = 1482000
        assert(t.link[0].vpw == 0x00000820u);    // 520 * 4 = 2080
    }

    // 5. Fail-closed rejections: insufficient MDP clock, bad boot reg, unknown vEnd col, disabled link.
    {
        BootSnapshot b = makeBoot(false, false, true, 325000u); // 325 MHz too low for 165 Hz!
        TargetRegs t{};
        assert(computeTarget(b, 165u, t) == -3);
        assert(computeTarget(b, 144u, t) == -3);

        b.mdpKhz = 402000u;
        assert(computeTarget(b, 165u, t) == -3); // 402 MHz still rejected for 165 Hz (needs 514 MHz NOM)
        b.mdpKhz = 514000u;
        assert(computeTarget(b, 120u, t) == -1); // 120 Hz is not a dynamic target

        BootSnapshot badCtl = b;
        badCtl.ctlActive = 0x2u; // only single link active
        assert(computeTarget(badCtl, 165u, t) == -2);

        BootSnapshot badDsi = b;
        badDsi.link[1].dsiTotal = 0x0b21026eu;
        assert(computeTarget(badDsi, 165u, t) == -5);

        BootSnapshot badHsync = b;
        badHsync.link[0].hsync = 0x02700010u;
        assert(computeTarget(badHsync, 165u, t) == -6);

        BootSnapshot badVend = b;
        badVend.link[0].vEnd = 2819u * 624u + 500u; // unrecognized column inside HFP
        assert(computeTarget(badVend, 165u, t) == -11);

        BootSnapshot badPf = b;
        badPf.link[0].progFetch = kBootPeriod + 10u;
        assert(computeTarget(badPf, 165u, t) == -16);
    }

    // 6. Hardware confirmation rules: both links in-band, flush cleared, zero underruns.
    {
        assert(confirmRates(164990u, 165010u, 165u, 0u, 0u, 0u));
        assert(confirmRates(144050u, 143950u, 144u, 0x00000001u, 0u, 0u)); // non-INTF flush bits allowed
        assert(!confirmRates(164990u, 165010u, 165u, kCtlFlushIntfBit, 0u, 0u)); // INTF flush still pending
        assert(!confirmRates(164990u, 165010u, 165u, 0u, 1u, 0u)); // link 0 underrun
        assert(!confirmRates(164990u, 165010u, 165u, 0u, 0u, 1u)); // link 1 underrun
        assert(!confirmRates(120040u, 120040u, 165u, 0u, 0u, 0u)); // stayed at 120 Hz
        assert(!confirmRates(165000u, 120040u, 165u, 0u, 0u, 0u)); // mismatched links
        assert(!confirmRates(165000u, 165000u, 120u, 0u, 0u, 0u)); // invalid target
    }

    // 7. CSOT NT36523N TCON B2/B3 atomic 72-byte DRAM Command DMA buffer
    //    (matching stock msm_drm.ko dsi_message_tx + dsi_ctrl_hw_cmn_kickoff_command len=0x48)
    //    plus 2-burst (<=48B + 24B <= 60B HW FIFO ceiling) fallback when SMMU CB3 is active,
    //    and SM8650 high-fill-rate linear SSPP_VIG_0/1 QoS + CDP setup.
    {
        // 7a. Scratch DMA qualification against SMMU CB3 SCTLR/FSR & Display_Reserved bounds.
        assert(kDfpsCmdDmaScratchPhys == 0xd60a0000u);
        assert(canUseCmdDmaScratch(0xe0u, 0x400u, 0xd5100000ull, 6400ull * 2560ull)); // boot bypass M=0
        assert(canUseCmdDmaScratch(0x21u, 0x400u, 0xd5100000ull, 6400ull * 2560ull)); // verified CB3 stage-1 (0xd60a0000 mapped)
        assert(!canUseCmdDmaScratch(0x21u, 0x402u, 0xd5100000ull, 6400ull * 2560ull)); // CB3 FSR fault bit set -> reject
        assert(!canUseCmdDmaScratch(0xe1u, 0x000u, 0xd5100000ull, 6400ull * 2560ull)); // unrecognized M=1 SCTLR -> reject
        assert(!canUseCmdDmaScratch(0x61u, 0x000u, 0xd5100000ull, 6400ull * 2560ull)); // CFIE=1 SCTLR != 0x21 -> reject
        assert(!canUseCmdDmaScratch(0x21u, 0x000u, 0xd0000000ull, 6400ull * 2560ull)); // unexpected GOP base -> reject
        assert(!canUseCmdDmaScratch(0x21u, 0x000u, 0xd5100000ull, 0ull));
        assert(!canUseCmdDmaScratch(0x21u, 0x000u, 0xd5100000ull, 6400ull * 2560ull + 4096ull)); // GOP overlaps 0xd60a0000 -> reject

        // 7b. Single-burst 104-byte (26-dword = 13-packet) DRAM Command DMA payload
        //     matching stock `qcom,mdss-dsi-dispparam-pen-{165hz,144hz}-power-on-command`
        //     (`cmd_set 0x25` / `0x26`, 12x LAST=0 + 1x LAST=1, including `fb 01` MTP auto-reload
        //     disable and post-unlock `ff 10` Page 0x10 re-select).
        static_assert(kDfpsDmaPacketCount == 13u && kDfpsDmaWordCount == 26u &&
                      kDfpsDmaWordCount * 4u == 0x68u, "104B stock power-on DFPS DMA");
        uint32_t dmaWords[kDfpsDmaWordCount] = {};
        assert(!buildNt36523FpsSwitchDmaWords(90u, dmaWords));
        assert(!buildNt36523FpsSwitchDmaWords(165u, nullptr));
        assert(buildNt36523FpsSwitchDmaWords(165u, dmaWords));
        for (unsigned p = 0; p < 12u; ++p) {
            assert(dmaWords[p * 2u] == 0x40390002u); // MIPI_DSI_MSG_BATCH_COMMAND -> LAST=0
        }
        assert(dmaWords[24] == 0xc0390002u);         // final packet -> LAST=1
        assert(dmaWords[1]  == 0xffff10ffu); // ff 10
        assert(dmaWords[3]  == 0xffff01fbu); // fb 01 (MTP auto-reload disable)
        assert(dmaWords[5]  == 0xffffaaf0u); // f0 aa
        assert(dmaWords[7]  == 0xffff55f1u); // f1 55
        assert(dmaWords[9]  == 0xffff99f2u); // f2 99
        assert(dmaWords[11] == 0xffff10ffu); // ff 10 (post-unlock Page 0x10 select)
        assert(dmaWords[13] == 0xffff80b2u); // b2 80
        assert(dmaWords[15] == 0xffff20b3u); // b3 20 (165 Hz)
        assert(dmaWords[17] == 0xffff10ffu); // ff 10
        assert(dmaWords[19] == 0xffff01fbu); // fb 01 (MTP auto-reload disable)
        assert(dmaWords[21] == 0xffff55f0u); // f0 55
        assert(dmaWords[23] == 0xffffaaf1u); // f1 aa
        assert(dmaWords[25] == 0xffff66f2u); // f2 66

        assert(buildNt36523FpsSwitchDmaWords(144u, dmaWords));
        assert(dmaWords[13] == 0xffff80b2u && dmaWords[15] == 0xffff12b3u);
        assert(buildNt36523FpsSwitchDmaWords(120u, dmaWords));
        assert(dmaWords[13] == 0xffff91b2u && dmaWords[15] == 0xffff01b3u);

        // 7c. 3-burst coalesced UEFI TPG-FIFO sequence ({40B, 24B, 40B}, all even dwords <= 60B):
        //     Burst 0 (5 pkts = 40B): {ff 10, fb 01, f0 aa, f1 55, f2 99}
        //     Burst 1 (3 pkts = 24B): {ff 10, b2, b3}
        //     Burst 2 (5 pkts = 40B): {ff 10, fb 01, f0 55, f1 aa, f2 66}
        static_assert(kDfpsSwitchBurstCount == 3u, "3 atomic <=40B UEFI TPG-FIFO bursts");
        DfpsFifoBurst bursts[kDfpsSwitchBurstCount] = {};
        assert(!buildNt36523FpsSwitchBursts(90u, bursts));
        assert(!buildNt36523FpsSwitchBursts(165u, nullptr));

        assert(buildNt36523FpsSwitchBursts(165u, bursts));
        assert(bursts[0].wordCount == 10u && bursts[1].wordCount == 6u && bursts[2].wordCount == 10u);
        for (unsigned b = 0; b < kDfpsSwitchBurstCount; ++b) {
            assert((bursts[b].wordCount & 1u) == 0u); // 64-bit TPG FIFO aligned
            assert(bursts[b].wordCount * 4u <= kDfpsMaxHwFifoBytes); // NEVER > 60 bytes!
            for (unsigned p = 0; p + 2u < bursts[b].wordCount; p += 2u) {
                assert(bursts[b].words[p] == 0x40390002u); // LONG=1, LAST=0
            }
            assert(bursts[b].words[bursts[b].wordCount - 2u] == 0xc0390002u); // LONG=1, LAST=1
        }
        assert(bursts[0].words[1] == 0xffff10ffu && bursts[0].words[3] == 0xffff01fbu &&
               bursts[0].words[5] == 0xffffaaf0u && bursts[0].words[7] == 0xffff55f1u &&
               bursts[0].words[9] == 0xffff99f2u);
        assert(bursts[1].words[1] == 0xffff10ffu && bursts[1].words[3] == 0xffff80b2u &&
               bursts[1].words[5] == 0xffff20b3u);
        assert(bursts[2].words[1] == 0xffff10ffu && bursts[2].words[3] == 0xffff01fbu &&
               bursts[2].words[5] == 0xffff55f0u && bursts[2].words[7] == 0xffffaaf1u &&
               bursts[2].words[9] == 0xffff66f2u);

        assert(buildNt36523FpsSwitchBursts(144u, bursts));
        assert(bursts[1].words[3] == 0xffff80b2u && bursts[1].words[5] == 0xffff12b3u);

        assert(buildNt36523FpsSwitchBursts(120u, bursts));
        assert(bursts[1].words[3] == 0xffff91b2u && bursts[1].words[5] == 0xffff01b3u);

        // 7c-bis. DSI command engine register normalization (overriding UEFI +0x044 = 0x00013c2c
        //         INSERT_DCS_COMMAND=1 and avoiding unconfigured MDP SPLIT_DISPLAY_EN broadcast stall).
        assert(kDsiCmdMdpCtrl == 0x06100006u);
        assert(kDsiCmdMdpDcsCtrl == 0x00003c2cu);
        assert((kDsiCmdMdpDcsCtrl & (1u << 16)) == 0u);
        assert(kDsiCmdInterleave == 0x00000900u);
        assert(kDsiCmdMdpCtrl2 == 0x00000006u);
        assert(kDsiTrigCtrlSwIndependent == 0x00000004u);
        assert(encodeIndependentHsEmbeddedDmaCtrl(0xd4000000u) == 0x10000000u);
        assert(encodeIndependentHsEmbeddedDmaCtrl(0x94012345u) == 0x10012345u);

        // 7d. SM8650 SSPP_VIG_0/1 linear high-FPS fetch, QoS & CDP contract (clearing UEFI UBWC_META_EN bit 1).
        const SsppLinearQos qos165 = linearQosForHz(165u);
        assert(qos165.fetchCfg  == 0x00000087u);
        assert(qos165.dangerLut == 0x0000ffffu);
        assert(qos165.safeLut   == 0x0000fff0u);
        assert(qos165.qosCtrl   == 0x00000001u);
        assert(qos165.creqLut0  == 0x66666666u);
        assert(qos165.creqLut1  == 0x00112233u);
        assert(qos165.cdpCntl   == 0x00000009u);
        assert((qos165.cdpCntl & 0x6u) == 0u); // UBWC_META_EN and TILE_AMORTIZE_EN must be 0 for linear RGBA16F

        const SsppLinearQos qos144 = linearQosForHz(144u);
        assert(qos144.fetchCfg == 0x00000087u);
        assert(qos144.safeLut  == 0x0000fff0u && qos144.creqLut0 == 0x66666666u);

        const SsppLinearQos qos120 = linearQosForHz(120u);
        assert(qos120.fetchCfg == 0x00000087u);
        assert(qos120.safeLut  == 0x0000ff00u && qos120.creqLut0 == 0x44556666u);
        assert(qos120.cdpCntl  == 0x00000009u);
        assert(kSsppSysCacheEnBit == (1u << 15));
        assert(kSsppUidleDisableBit == (1u << 31));

        // 7e. ARMv8 VMSA64 64 KiB (16x 4 KiB) stage-1 L3 Contiguous TLB coalescing rule.
        uint64_t pages[32] = {};
        for (unsigned i = 0; i < 32u; ++i) pages[i] = 0x8d0000000ull + uint64_t(i) * 4096ull;
        assert(is64kContiguousGroup(pages, 32u, 0u));
        assert(is64kContiguousGroup(pages, 32u, 16u));
        assert(!is64kContiguousGroup(pages, 32u, 1u));  // non-16-aligned L3 index
        assert(!is64kContiguousGroup(pages, 31u, 16u)); // fewer than 16 valid pages left
        pages[9] += 4096ull;
        assert(!is64kContiguousGroup(pages, 32u, 0u));  // non-contiguous physical page inside group
        assert(is64kContiguousGroup(pages, 32u, 16u));  // second group still contiguous
        for (unsigned i = 0; i < 16u; ++i) pages[i] = 0x8d0001000ull + uint64_t(i) * 4096ull;
        assert(!is64kContiguousGroup(pages, 32u, 0u));  // not 64 KiB PA-aligned

        // 7f. Non-cacheable DRAM scratch readback verifier, dual-DSI IRQ-masked trigger line guard,
        //     and DSI_STATUS (+0x008) command-engine wire-serialization idle check.
        volatile uint32_t dramMirror[kDfpsDmaWordCount] = {};
        assert(buildNt36523FpsSwitchDmaWords(165u, dmaWords));
        for (unsigned w = 0; w < kDfpsDmaWordCount; ++w) dramMirror[w] = dmaWords[w];
        assert(verifyDmaScratchWords(dmaWords, dramMirror));
        assert(!verifyDmaScratchWords(nullptr, dramMirror));
        assert(!verifyDmaScratchWords(dmaWords, nullptr));
        assert(!verifyDmaScratchWords(dmaWords, dramMirror, 0u));
        dramMirror[9] = 0x00000000u; // simulate stale zero cache line shadowing DRAM at 0xd60a0000
        assert(!verifyDmaScratchWords(dmaWords, dramMirror));
        dramMirror[9] = dmaWords[9];
        assert(verifyDmaScratchWords(dmaWords, dramMirror));

        // Dual-DSI broadcast trigger (+0x090) must stay outside [2821 - 48, 2854] and off line 0 VSYNC edge.
        assert(!isSafeCmdDmaTriggerLine(0u));
        assert(isSafeCmdDmaTriggerLine(2u));
        assert(isSafeCmdDmaTriggerLine(260u));
        assert(isSafeCmdDmaTriggerLine(2772u));
        assert(!isSafeCmdDmaTriggerLine(2773u)); // 2821 - 48 -> unsafe pre-schedule window
        assert(!isSafeCmdDmaTriggerLine(2821u)); // exact schedule line 0xb05 -> unsafe
        assert(!isSafeCmdDmaTriggerLine(2849u)); // VFP -> unsafe
        assert(!isSafeCmdDmaTriggerLine(2850u)); // VTOTAL wrap -> unsafe

        // DSI_STATUS (+0x008): bits [2:0] (CMD_MODE_ENGINE_BUSY | CMD_MODE_DMA_BUSY | CMD_MODE_MDP_BUSY)
        // must all clear on both DSI_0 and DSI_1 while VIDEO_MODE_ENGINE_BUSY (0x8) stays set.
        assert(isDsiCmdEngineIdle(0x00000008u, 0x00000008u));
        assert(isDsiCmdEngineIdle(0x00000000u, 0x00000008u));
        assert(!isDsiCmdEngineIdle(0x00000009u, 0x00000008u)); // CMD_MODE_ENGINE_BUSY still serializing
        assert(!isDsiCmdEngineIdle(0x00000008u, 0x0000000au)); // slave CMD_MODE_DMA_BUSY active
        assert(!isDsiCmdEngineIdle(0x0000000cu, 0x00000008u)); // CMD_MODE_MDP_BUSY active
        assert(!isDsiCmdEngineIdle(0xffffffffu, 0x00000008u)); // unpowered / bus fault read
        assert(!isDsiCmdEngineIdle(0x00000008u, 0xffffffffu));

        // 7g. Dual-DSI C-PHY v5.2 lane timing synchronization (0x0ae95000 / 0x0ae97000 +0x0b4..+0x0e8),
        //     DSI_CLKOUT_TIMING_CTRL (+0x120 = 0x008047c3), and MDP_TOP PPB_FIFO_SIZE (+0x350 = 0x01900190).
        //     Fixes UEFI slave DSI1_PHY bloat (+0x0c4=0x30, +0x0c8=0x3f -> +84 pclks) & T_CLK_POST=0x67
        //     overflowing 165 Hz HFP=113 pclks BLLP, plus UEFI 2x PPB RAM overcommit (0x03200320).
        static_assert(kDsiPhyCphyTimingBaseOff == 0x0b4u && kDsiPhyCphyTimingCount == 14u,
                      "DSIPHY_CMN_TIMING_CTRL_0..13 layout");
        assert(kNt36523CphyTimingRegs[0]  == 0x00u); // +0x0b4
        assert(kNt36523CphyTimingRegs[1]  == 0x01u); // +0x0b8
        assert(kNt36523CphyTimingRegs[2]  == 0x01u); // +0x0bc
        assert(kNt36523CphyTimingRegs[3]  == 0x02u); // +0x0c0
        assert(kNt36523CphyTimingRegs[4]  == 0x23u); // +0x0c4 HS_EXIT (stock dtbo_36.dts phy-timings[4])
        assert(kNt36523CphyTimingRegs[5]  == 0x22u); // +0x0c8 HS_ZERO (stock dtbo_36.dts phy-timings[5])
        assert(kNt36523CphyTimingRegs[6]  == 0x08u); // +0x0cc
        assert(kNt36523CphyTimingRegs[7]  == 0x19u); // +0x0d0 HS_TRAIL
        assert(kNt36523CphyTimingRegs[8]  == 0x08u); // +0x0d4
        assert(kNt36523CphyTimingRegs[9]  == 0x02u); // +0x0d8
        assert(kNt36523CphyTimingRegs[10] == 0x04u); // +0x0dc
        assert(kNt36523CphyTimingRegs[11] == 0x00u); // +0x0e0
        assert(kNt36523CphyTimingRegs[12] == 0x03u); // +0x0e4
        assert(kNt36523CphyTimingRegs[13] == 0x2eu); // +0x0e8

        uint8_t uefiPhy0[kDsiPhyCphyTimingCount] = {
            0x00u, 0x01u, 0x01u, 0x02u, 0x23u, 0x22u, 0x08u,
            0x19u, 0x08u, 0x02u, 0x04u, 0x00u, 0x03u, 0x2eu
        };
        assert(verifyDsiPhyCphyTimings(uefiPhy0));
        uint8_t uefiPhy1[kDsiPhyCphyTimingCount] = {
            0x00u, 0x01u, 0x01u, 0x02u, 0x30u, 0x3fu, 0x08u,
            0x19u, 0x08u, 0x02u, 0x04u, 0x00u, 0x03u, 0x2eu
        };
        assert(!verifyDsiPhyCphyTimings(uefiPhy1)); // UEFI slave DSI1_PHY 0x30/0x3f must be flagged!
        assert(!verifyDsiPhyCphyTimings(nullptr));

        assert(kDsi165ClkoutTimingCtrl == 0x008047c3u);
        assert(kDualLmPpbFifoSize == 0x01900190u);
        assert(kStockSm8650DualLmPpbFifoSize == 0x03200320u);
        assert(encodeDualLmPpbFifoSize(1600u) == 0x01900190u);
        assert(encodeDualLmPpbFifoSize(3200u) == 0x03200320u);
        assert(encodeDualLmPpbFifoSize(0u) == 0u);
        assert(kMdpTopPhys == 0x0ae01000u && kMdpTopPpb0Off == 0x350u);
        assert(kSdeUidlePhys == 0x0ae80000u);
    }

    // 8. SM8650 DISP_CC Lucid OLE PLL dynamic L/ALPHA latch & debug-mux hardware clock verification.
    {
        static_assert(kLucidOlePllOutctrlBit    == (1u << 0),  "PLL OUTCTRL bit 0");
        static_assert(kLucidOlePllResetNBit     == (1u << 2),  "PLL RESET_N bit 2");
        static_assert(kLucidOlePllAckLatchBit   == (1u << 13), "LUCID_5LPE_ALPHA_PLL_ACK_LATCH bit 13");
        static_assert(kLucidOlePllLatchInputBit == (1u << 14), "LUCID_5LPE_PLL_LATCH_INPUT bit 14");
        static_assert(kLucidOlePllLockDetBit    == (1u << 31), "PLL LOCK_DET bit 31");
        static_assert(kLucidOlePllLValMask      == 0x0000ffffu, "L_VAL[15:0]");
        static_assert(kLucidOlePllCalMask       == 0xffff0000u, "CAL_L[31:16]");
        static_assert(kLucidOlePllDefaultCalL   == 0x44440000u, "default CAL_L");
        static_assert(kGccDebugMuxDispCcSel     == 0x06fu,      "GCC_DEBUG_MUX disp_cc selector");
        static_assert(kDispCcDebugMuxOff        == 0x11000u,    "DISP_CC_DEBUG_MUX offset");
        static_assert(kDispCcDebugPostDivOff    == 0x0d000u,    "DISP_CC_DEBUG_DIV offset");
        static_assert(kDispCcDebugCbcrOff       == 0x0d004u,    "DISP_CC_DEBUG_CBCR offset");
        static_assert(kDispCcDebugPostDiv4Val   == 0x3u,        "post_div_val = 4 (reg 3)");
        static_assert(kDispCcDebugMuxMdpClkSel  == 0x011u,      "disp_cc_mdss_mdp_clk mux 0x11");

        // When PLL_RESET_N == 1 (UEFI calibrated PLL0 parked in STANDBY), dynamic LATCH_INPUT strobe is mandatory!
        assert(lucidOlePllNeedsDynamicLatch(kLucidOlePllResetNBit));
        assert(lucidOlePllNeedsDynamicLatch(0x80000005u));
        assert(!lucidOlePllNeedsDynamicLatch(0x00000000u)); // cold reset (RESET_N=0) latches on RESET_N 0->1
        assert(!lucidOlePllNeedsDynamicLatch(0x80000001u)); // RESET_N=0
        assert(!lucidOlePllNeedsDynamicLatch(0xffffffffu)); // unpowered / bus fault read

        // 514 MHz NOM * 3 = 1,542,000 kHz VCO @ 19.2 MHz XO -> L = 80 (0x50), rem = 6000 -> ALPHA = 0x5000.
        assert(encodeLucidOlePllLVal(0x3f410032u, 1542000u) == 0x3f410050u); // preserves UEFI calibrated CAL_L!
        assert(encodeLucidOlePllLVal(0x00000032u, 1542000u) == 0x44440050u); // falls back to default 0x44440000
        assert(encodeLucidOlePllLVal(0xffffffffu, 1542000u) == 0x44440050u); // bus fault origL -> default CAL_L
        assert(encodeLucidOlePllLVal(0x3f410032u, 1542000u, 0u) == 0x3f410000u); // xoKhz == 0 guard
        assert(encodeLucidOlePllAlphaVal(1542000u) == 0x5000u);

        // 325 MHz SVS * 3 = 975,000 kHz VCO @ 19.2 MHz XO -> L = 50 (0x32), rem = 15000 -> ALPHA = 0xc800.
        assert(encodeLucidOlePllLVal(0x3f410050u, 975000u) == 0x3f410032u);
        assert(encodeLucidOlePllAlphaVal(975000u) == 0xc800u);

        // 402 MHz SVS_L1 * 3 = 1,206,000 kHz VCO @ 19.2 MHz XO -> L = 62 (0x3e), rem = 15600 -> ALPHA = 0xd000.
        assert(encodeLucidOlePllLVal(0x3f410050u, 1206000u) == 0x3f41003eu);
        assert(encodeLucidOlePllAlphaVal(1206000u) == 0xd000u);
        assert(encodeLucidOlePllAlphaVal(1542000u, 0u) == 0u);

        // Hardware FRQ_MEASURE_CTL clock verification: probe23zj caught stuck 325.28 MHz vs 514 MHz target!
        assert(isMeasuredMdpClockValid(514416u, 514000u));  // probe23zl verified 514.42 MHz NOM
        assert(isMeasuredMdpClockValid(506000u, 514000u));  // exact lower tolerance edge (-8 MHz)
        assert(isMeasuredMdpClockValid(522000u, 514000u));  // exact upper tolerance edge (+8 MHz)
        assert(!isMeasuredMdpClockValid(325280u, 514000u)); // stuck UEFI SVS 325.28 MHz MUST be rejected!
        assert(!isMeasuredMdpClockValid(402000u, 514000u)); // SVS_L1 402 MHz MUST be rejected for 165 Hz!
        assert(!isMeasuredMdpClockValid(505999u, 514000u)); // below tolerance
        assert(!isMeasuredMdpClockValid(522001u, 514000u)); // above tolerance
        assert(!isMeasuredMdpClockValid(0u, 514000u));      // unmeasured / zero
        assert(!isMeasuredMdpClockValid(5000u, 8000u, 8000u)); // targetKhz <= tolKhz guard
    }

    // 9. SM8650 DISP_CC C-PHY wide-bus byte0/1_div_clk_src contract (DIV-BY-1 = 0, byte_intf_clk = byte_clk).
    {
        static_assert(kDispCcByte0IntfCbcrOff   == 0x802cu, "byte0_intf_cbcr");
        static_assert(kDispCcByte1IntfCbcrOff   == 0x8034u, "byte1_intf_cbcr");
        static_assert(kDispCcByte0DivClkSrcOff  == 0x8120u, "byte0_div_clk_src");
        static_assert(kDispCcByte1DivClkSrcOff  == 0x813cu, "byte1_div_clk_src");
        static_assert(kDispCcByteDivMask        == 0x0000000fu, "byte_div[3:0]");
        static_assert(kDispCcByteDivCphyWideBus == 0x00000000u, "C-PHY wide-bus DIV-1");

        assert(encodeDispCcCphyByteDiv(0x00000001u) == 0x00000000u); // D-PHY DIV-2 -> C-PHY DIV-1
        assert(encodeDispCcCphyByteDiv(0xabcd00f1u) == 0xabcd00f0u); // upper bits preserved
        assert(encodeDispCcCphyByteDiv(0xffffffffu) == 0x00000000u); // bus fault -> safe DIV-1

        assert(verifyDispCcCphyByteDiv(0x00000000u, 0x00000000u));
        assert(verifyDispCcCphyByteDiv(0x00000100u, 0x00000200u)); // upper non-divider bits ignored
        assert(!verifyDispCcCphyByteDiv(0x00000001u, 0x00000000u)); // byte0 stuck at D-PHY DIV-2 -> reject
        assert(!verifyDispCcCphyByteDiv(0x00000000u, 0x00000001u)); // byte1 stuck at D-PHY DIV-2 -> reject
        assert(!verifyDispCcCphyByteDiv(0xffffffffu, 0x00000000u));
        assert(!verifyDispCcCphyByteDiv(0x00000000u, 0xffffffffu));
    }

    // 10. SM8650 VBIF_RT (0x0aeb0000) real-time OT read limits, AXI burst/OoO/memtype/shareable,
    //     and RT QoS remap <4,4,5,5,5,5,5,6> for xin 0 (VIG_0) & xin 4 (VIG_1).
    {
        static_assert(kVbifRtPhys                   == 0x0aeb0000u, "VBIF_RT base");
        static_assert(kVbifInRdLimConf0Off          == 0x0b0u, "IN_RD_LIM_CONF0");
        static_assert(kVbifInRdLimConf1Off          == 0x0b4u, "IN_RD_LIM_CONF1");
        static_assert(kVbifOutRdLimConf0Off         == 0x0d0u, "OUT_RD_LIM_CONF0");
        static_assert(kVbifOutAxiAmaxburstOff       == 0x0d8u, "OUT_AXI_AMAXBURST");
        static_assert(kVbifArbCtlOff                == 0x0f0u, "VBIF_ARB_CTL");
        static_assert(kVbifOutAxiAoooEnOff          == 0x124u, "OUT_AXI_AOOO_EN");
        static_assert(kVbifOutAxiAmemtype0Off       == 0x160u, "OUT_AXI_AMEMTYPE_CONF0");
        static_assert(kVbifOutAxiAmemtype1Off       == 0x164u, "OUT_AXI_AMEMTYPE_CONF1");
        static_assert(kVbifOutAxiAsharedOff         == 0x178u, "OUT_AXI_ASHARED");
        static_assert(kVbifOutAxiAinnersharedOff    == 0x17cu, "OUT_AXI_AINNERSHARED");
        static_assert(kVbifVigOtRdLimit             == 0x28u,  "40 OT per VIG pipe");
        static_assert(kVbifOutAxiPortOtRdLimit      == 0x48u,  "72 OT per outbound AXI port");
        static_assert(kVbifOutAxiAmaxburst256B      == 0x00000707u, "256B 8-beat burst");
        static_assert(kVbifArbCtlRoundRobin         == 0x30u,  "AXI0|AXI1 round-robin");
        static_assert(kVbifOutAxiAoooEnMask         == 0x03u,  "AXI0|AXI1 OoO read");
        static_assert(kVbifAxiAmemtypeCacheable     == 0x33333333u, "normal non-cacheable bufferable AXI");
        static_assert(kVbifDisableShareable0        == 0x0000ffffu, "SDE_VBIF_DISABLE_SHAREABLE0");
        static_assert(kVbifDisableShareable1        == 0xffffffffu, "SDE_VBIF_DISABLE_SHAREABLE1");

        // UEFI boot OT read limit 0x02020202 -> raised to 0x28 on low byte (xin 0 / xin 4), preserving upper bytes.
        assert(encodeVbifOtRdLimitLowByte(0x02020202u) == 0x02020228u);
        assert(encodeVbifOtRdLimitLowByte(0x20202802u) == 0x20202828u);
        assert(encodeVbifOtRdLimitLowByte(0x20202830u) == 0x20202830u); // never lowers an already >= 0x28 limit!

        // Outbound AXI0/AXI1 total OT read limit: POR 0x00001010 -> raised to 0x00004848, preserving [31:16] & higher ports.
        assert(encodeVbifOutOtRdLimit(0x12341010u) == 0x12344848u);
        assert(encodeVbifOutOtRdLimit(0x00005010u) == 0x00005048u);
        assert(encodeVbifOutOtRdLimit(0x00004860u) == 0x00004860u);

        // QOS_RP_REMAP register layout (`sde_hw_set_qos_remap`):
        // levels 0..7 at +0x550 + lvl*8 (+4 for xin >= 8); levels 8..15 at +0x590 + (lvl-8)*8 (+4 for xin >= 8).
        assert(vbifQosRemapOffset(0u, 0u)  == 0x550u);
        assert(vbifQosRemapOffset(0u, 4u)  == 0x550u);
        assert(vbifQosRemapOffset(0u, 8u)  == 0x554u);
        assert(vbifQosRemapOffset(7u, 4u)  == 0x588u);
        assert(vbifQosRemapOffset(8u, 0u)  == 0x590u);
        assert(vbifQosRemapOffset(15u, 4u) == 0x5c8u);
        assert(vbifQosRemapOffset(15u, 12u) == 0x5ccu);

        const uint8_t expectedRt[8] = {4u, 4u, 5u, 5u, 5u, 5u, 5u, 6u};
        for (unsigned lvl = 0u; lvl < 8u; ++lvl) {
            assert(kVbifRtQosRemapLevels[lvl] == expectedRt[lvl]);
            // UEFI NRT 0x33333333 -> xin 0 [2:0] and xin 4 [18:16] remapped to RT {4,4,5,5,5,5,5,6}, other xins intact.
            const uint32_t remapped = encodeVbifVig01RtQosRemap(0x33333333u, lvl);
            assert((remapped & 0x7u) == expectedRt[lvl]);
            assert(((remapped >> 16) & 0x7u) == expectedRt[lvl]);
            assert((remapped & ~kVbifVig01QosRemapMask) == (0x33333333u & ~kVbifVig01QosRemapMask));
        }
        assert(encodeVbifVig01RtQosRemap(0x33333333u, 8u) == 0x33333333u); // out-of-range guard
    }

    // 11. RPMh DRV2 / MDSS disp_rsc VCD commit batching, MNOC 32B channel scaling, DDR floor,
    //     ACV DISP perf_mode (0x8 at >=144 Hz, released at <=120 Hz), CB3 coherent walks,
    //     MDP frame timer scaling, and INTF 6-byte DSC wide-bus / raw underrun contract.
    {
        static_assert(kDispCcRsccNonGdscAhbCbcrOff == 0xc004u, "RSCC non-GDSC AHB CBCR");
        static_assert(kDispCcRsccVsyncCbcrOff      == 0xc008u, "RSCC VSYNC CBCR");
        static_assert(kDispCcRsccAhbCbcrOff        == 0xc00cu, "RSCC AHB CBCR");
        static_assert(kDispRscPhys                 == 0x0af20000u, "MDSS disp_rsc base");
        static_assert(kDispRscTcsOff               == 0x1c00u, "disp_rsc TCS offset");
        static_assert(kDispRscWakeAmcTcs           == 1u, "disp_bcm_voter WAKE/AMC TCS 1");
        static_assert(kSdeRsccWrapperPhys          == 0x0af30000u, "sde_rscc wrapper");

        static_assert(kRpmhMnocChannelBusWidth == 32u, "2x32B MNOC HF channels");
        static_assert(kRpmhBcmCommitBit        == 0x40000000u, "BCM COMMIT bit 30");
        static_assert(kRpmhBcmValidBit         == 0x20000000u, "BCM VALID bit 29");
        static_assert(kRpmhAcvDispBit          == 0x8u,        "ACV BIT(3) DISP perf_mode");
        static_assert(kRpmhSh1KeepaliveWord    == 0x20000001u, "SH1 VCD-1 keepalive without commit");

        // VCD commit batching: commit only on last entry in batch or when next entry switches VCD.
        assert(!rpmhBcmShouldCommitInVcd(4u, 0x5002cu, 4u)); // MM0 followed by MM1 in VCD 4 -> commit=false
        assert(rpmhBcmShouldCommitInVcd(4u, 0u, 0u));        // last command in batch -> commit=true
        assert(rpmhBcmShouldCommitInVcd(1u, 0x50068u, 12u)); // SH0 (VCD 1) followed by ACV (VCD 12) -> commit=true

        // MNOC per-channel AB scaling: full IB floor at >= 14.5 GB/s (144/165 Hz), half IB at 120 Hz.
        assert(mnocAbKbpsForChannel(27000000u, 13500000u) == 13500000u);
        assert(mnocAbKbpsForChannel(14500000u, 7250000u)  == 7250000u);
        assert(mnocAbKbpsForChannel(11000000u, 5500000u)  == 2750000u);

        // DDR floor AB scaling & power-optimal ACV DISP perf_mode word:
        assert(ddrAbKbpsForFloor(165u, true,  9000000u) == 9000000u);
        assert(ddrAbKbpsForFloor(144u, true,  7500000u) == 7500000u);
        assert(ddrAbKbpsForFloor(165u, false, 4500000u) == 2250000u); // BGRA uses AB = IB/2
        assert(ddrAbKbpsForFloor(120u, true,  5500000u) == 2750000u); // 120 Hz uses AB = IB/2
        assert(encodeDpuAcvPerfModeWord(165u, true)  == 0x60000008u); // COMMIT | VALID | DISP(0x8)
        assert(encodeDpuAcvPerfModeWord(144u, true)  == 0x60000008u);
        assert(encodeDpuAcvPerfModeWord(165u, false) == 0x20000008u);
        assert(encodeDpuAcvPerfModeWord(120u, true)  == 0x40000000u); // 120 Hz releases ACV for idle power!
        assert(encodeDpuAcvPerfModeWord(120u, false) == 0x00000000u);

        // APPS_SMMU CB3 coherent stage-1 table-walk TCR (0x00803520) & ACTLR CPRE|CMTLB (0x3).
        static_assert(kSmmuCb3TcrCoherentWalk == 0x00803520u,
                      "T0SZ=32 | IRGN0=WBWA | ORGN0=WBWA | SH0=ISH | EPD1=1");
        static_assert(kSmmuCb3ActlrOff == 0x004u && kSmmuCb3ActlrPrefetchMtlb == 0x3u,
                      "MMU-500 CB3_ACTLR CPRE | CMTLB");

        // MDP 0x0ae61000 frame-period threshold & stock PROG_FETCH scaling:
        assert(kMdpUidle0Phys == 0x0ae61000u && kMdpFrameTimerHwRev == 0x61000000u);
        assert(encodeMdpFrameTimerThreshold(454u) == 0x0013b736u); // 454*2850 - (4*454 - 2) = 1,292,086
        assert(encodeMdpFrameTimerThreshold(520u) == 0x001694f2u); // 520*2850 - (4*520 - 2) = 1,479,922
        assert(encodeMdpFrameTimerThreshold(624u) == 0x001b1922u); // 624*2850 - (4*624 - 2) = 1,775,906
        assert(encodeMdpFrameTimerThreshold(0u)   == 0u);
        assert(shouldScaleMdpFrameTimer(kMdpFrameTimerHwRev, 0x001b1922u));
        assert(!shouldScaleMdpFrameTimer(kMdpFrameTimerHwRev, 0u));
        assert(!shouldScaleMdpFrameTimer(0xffffffffu, 0x001b1922u));
        assert(!shouldScaleMdpFrameTimer(kMdpFrameTimerHwRev, 0xffffffffu));

        assert(stockProgFetchForHtotal(454u) == 2849u * 454u + 1u);
        assert(stockProgFetchForHtotal(520u) == 2849u * 520u + 1u);
        assert(stockProgFetchForHtotal(0u)   == 0u);

        // DPU 10.0 INTF +0x060/+0x064 matched 10-bpc 6-byte DSC wide-bus & +0x1c4 raw underrun mask:
        static_assert(kIntfConfig2DscWideBus  == 0x00001011u, "DCE_DATA_COMPRESS | DATA_HCTL_EN | WIDE_BUS_EN");
        static_assert(kUefiIntfConfig2Dsc10Bpc == 0x00001111u, "UEFI 10-bpc BIT(8) | 6B DSC wide-bus");
        static_assert(kIntfUnderrunStatusMask == 0x00000501u, "DPU10(10) | RAW(8) | MASKED(0) underrun");
        static_assert(kIntfDscWideBusDataHctl == 0x00cf004au, "start=74, end=207 (134 cycles * 6B = 804 >= 800B)");
        assert(preserveIntfConfig2DscWideBus(0x00001111u) == 0x00001111u); // preserves UEFI 10-bpc BIT(8)!
        assert(preserveIntfConfig2DscWideBus(0x00000100u) == 0x00001111u); // upgrades 3B mode to 6B wide-bus keeping BIT(8)
        assert(preserveIntfConfig2DscWideBus(0x00001011u) == 0x00001011u); // stock 8-bpc preserved if BIT(8)==0
        assert(preserveIntfConfig2DscWideBus(0xffffffffu) == 0x00001111u); // bus fault fallback -> matched UEFI 10-bpc
        assert(encodeIntfDscWideBusDataHctl(20u, 54u, 800u) == 0x00cf004au);
        assert(encodeIntfDscWideBusDataHctl(20u, 54u, 0u)   == 0x004a004au);
    }

    printf("PASS: Tb321fuDpuRefresh host unit tests\n");
    return 0;
}
"""


class Ipados27DpuRefreshTests(unittest.TestCase):
    def _compile_and_run_harness(
        self,
        header_override_dir: Path | None = None,
        harness_src: str = HARNESS_CPP,
    ) -> subprocess.CompletedProcess[str]:
        inc_dir = header_override_dir if header_override_dir is not None else PACKAGE
        with tempfile.TemporaryDirectory(prefix="tb321fu-dpuref-test-") as td:
            work = Path(td)
            src = work / "harness.cpp"
            exe = work / "harness"
            src.write_text(harness_src, encoding="utf-8")
            subprocess.run(
                [
                    "xcrun", "clang++",
                    "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I", str(inc_dir),
                    str(src), "-o", str(exe),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            return subprocess.run([str(exe)], check=True, capture_output=True, text=True)

    def test_dpu_refresh_timing_and_guards(self) -> None:
        res = self._compile_and_run_harness()
        self.assertIn("PASS: Tb321fuDpuRefresh host unit tests", res.stdout)

    def test_simulated_regressions_are_caught_red(self) -> None:
        orig_header = (PACKAGE / "Tb321fuDpuRefresh.h").read_text(encoding="utf-8")
        # Strip runtime-capable `static_assert` into runtime check helper or test runtime functions:
        # We mutate runtime inline helpers in an isolated temp copy of `Tb321fuDpuRefresh.h`
        # (never touching `package/`) and verify each simulated regression fails (RED).
        regressions = [
            (
                "Lucid OLE PLL skips dynamic latch when RESET_N == 1",
                "return (pllModeReg != UINT32_MAX) && ((pllModeReg & kLucidOlePllResetNBit) != 0u);",
                "return false;",
            ),
            (
                "Lucid OLE PLL drops calibrated CAL_L[31:16] bits",
                "const uint32_t calBits = (origCal != 0u) ? origCal : kLucidOlePllDefaultCalL;",
                "const uint32_t calBits = kLucidOlePllDefaultCalL;",
            ),
            (
                "MDP measured clock verifier accepts stuck 325.28 MHz UEFI SVS clock for 514 MHz NOM",
                "return measuredKhz >= (targetKhz - tolKhz) && measuredKhz <= (targetKhz + tolKhz);",
                "return measuredKhz != 0u;",
            ),
            (
                "DISP_CC C-PHY byte divider verifier accepts D-PHY DIV-2 (1)",
                "return ((byte0DivReg & kDispCcByteDivMask) == kDispCcByteDivCphyWideBus) &&\n"
                "           ((byte1DivReg & kDispCcByteDivMask) == kDispCcByteDivCphyWideBus);",
                "return true;",
            ),
            (
                "VBIF_RT VIG OT read limit left at UEFI 0x02 instead of 0x28",
                "const uint32_t target = (cur >= minLimit) ? cur : (minLimit & 0xffu);",
                "const uint32_t target = cur;",
            ),
            (
                "VBIF_RT outbound AXI OT read limit left at POR 0x1010 instead of 0x4848",
                "return (origReg & ~0xffffu) | p0 | (p1 << 8);",
                "return origReg;",
            ),
            (
                "VBIF_RT QoS remap leaves NRT priority 3 instead of RT <4,4,5,5,5,5,5,6>",
                "return (origReg & ~kVbifVig01QosRemapMask) | rp | (rp << 16);",
                "return origReg;",
            ),
            (
                "SSPP_VIG linear fetchCfg omits 0x87 full 8-beat burst + 16 OT",
                "q.fetchCfg  = 0x00000087u;",
                "q.fetchCfg  = 0x00000000u;",
            ),
            (
                "RPMh ACV DISP perf_mode fails to assert 0x8 at 165 Hz or leaks at 120 Hz",
                "return (hz >= 144u) ? (c | kRpmhBcmValidBit | kRpmhAcvDispBit) : c;",
                "return c;",
            ),
            (
                "INTF_CONFIG2 clobbers UEFI 10-bpc BIT(8) into mismatched 8-bpc 0x1011",
                "return bootCfg2 | kIntfConfig2DscWideBus;",
                "return kIntfConfig2DscWideBus;",
            ),
        ]
        for desc, target, broken in regressions:
            with self.subTest(regression=desc):
                self.assertIn(target, orig_header)
                mutated = orig_header.replace(target, broken, 1)
                with tempfile.TemporaryDirectory(prefix="tb321fu-dpuref-red-") as td:
                    inc = Path(td)
                    (inc / "Tb321fuDpuRefresh.h").write_text(mutated, encoding="utf-8")
                    with self.assertRaises(
                        subprocess.CalledProcessError,
                        msg=f"Simulated regression unexpectedly passed: {desc}",
                    ):
                        self._compile_and_run_harness(header_override_dir=inc)

    def _verify_source_storage_cb3_contract(self, storage_py: str) -> None:
        self.assertIn("kTbBootMappedPages = kTbFramePages + 1U", storage_py)
        self.assertIn("0xd60a0000", storage_py)
        self.assertIn("1ULL << 52", storage_py)
        # Round 23 CB3 coherent WB-WA Inner-Shareable page-table walk TCR (0x00803520)
        # verified on both write32(cb, 0x30, kCb3Tcr) and readback c[1] != kCb3Tcr,
        # plus CB3_ACTLR (+0x04) |= 3U (CPRE | CMTLB) with undo restoration.
        expected_tcr = "constexpr uint32_t kCb3Tcr = 32U | (1U << 8) | (1U << 10) | (3U << 12) | (1U << 23);"
        self.assertIn(expected_tcr, storage_py)
        self.assertIn("write32 (cb, 0x30, kCb3Tcr);", storage_py)
        self.assertIn("c[1] != kCb3Tcr", storage_py)
        self.assertNotIn("write32 (cb, 0x30, 32U | (1U << 23));", storage_py.split("new_dpu = ", 1)[1])
        self.assertIn("write32 (cb, 0x04, old[5] | 3U);", storage_py)
        self.assertIn("write32 (cb, 0x04, old[5]);", storage_py)

    def test_source_storage_cb3_maps_cmd_dma_scratch_64k_contiguous_and_coherent_walks(self) -> None:
        storage_py = (DEVICE / "scripts/build-tb321fu-source-storage.py").read_text(encoding="utf-8")
        self._verify_source_storage_cb3_contract(storage_py)

        # Simulated regressions (RED): dropping WB-WA ISH walk bits, forgetting readback check update,
        # or dropping CB3_ACTLR CPRE|CMTLB must fail the contract test.
        new_dpu_part = storage_py.split("new_dpu = ", 1)[1]
        self.assertIn("kCb3Tcr", new_dpu_part)
        for bad_desc, target, broken in [
            (
                "reverted CB3_TCR to non-cacheable DRAM walk 0x00800020",
                "constexpr uint32_t kCb3Tcr = 32U | (1U << 8) | (1U << 10) | (3U << 12) | (1U << 23);",
                "constexpr uint32_t kCb3Tcr = 32U | (1U << 23);",
            ),
            (
                "stale readback check c[1] != (32U | (1U << 23)) triggers undo(0xdead0003U)",
                "c[1] != kCb3Tcr",
                "c[1] != (32U | (1U << 23))",
            ),
            (
                "missing CB3_ACTLR CPRE|CMTLB enable",
                "write32 (cb, 0x04, old[5] | 3U);",
                "",
            ),
        ]:
            with self.subTest(cb3_regression=bad_desc):
                prefix, suffix = storage_py.split("new_dpu = ", 1)
                self.assertIn(target, suffix)
                mutated_py = prefix + "new_dpu = " + suffix.replace(target, broken, 1)
                with self.assertRaises(AssertionError, msg=f"CB3 regression not caught: {bad_desc}"):
                    self._verify_source_storage_cb3_contract(mutated_py)


if __name__ == "__main__":
    unittest.main()
