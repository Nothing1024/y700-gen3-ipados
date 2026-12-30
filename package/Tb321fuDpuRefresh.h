// SPDX-License-Identifier: BSD-2-Clause-Patent
// Pure SM8650P DPU 10.0 + CSOT NT36523N dynamic HFP-only refresh-rate timing
// and FP16 bandwidth policy for TB321FU (Lenovo Legion Y700 Gen 3).
//
// Zero IOKit/XNU dependencies so every calculation and fail-closed guard can be
// host unit-tested with clang++.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

namespace tb_dpu_refresh {

// Stock UEFI 120 Hz dual-DSI C-PHY DSC 3:1 timing on CSOT NT36523N (1600x2560).
// DSI pclk = 213.48 MHz (constant across 30/60/90/120/144/165 Hz).
constexpr uint32_t kBootHtotal   = 624u;   // 0x270 = HSW(20) + HBP(54) + HActComp(267) + HFP(283)
constexpr uint32_t kBootHsw      = 20u;    // 0x14
constexpr uint32_t kBootHbp      = 54u;
constexpr uint32_t kBootHactComp = 267u;
constexpr uint32_t kBootHfp      = 283u;
constexpr uint32_t kBootHactEnd  = kBootHsw + kBootHbp + kBootHactComp - 1u; // 340

constexpr uint32_t kBootVtotal   = 2850u;  // 0xb22 = VSW(4) + VBP(256) + VAct(2560) + VFP(30)
constexpr uint32_t kBootVsw      = 4u;
constexpr uint32_t kBootVbp      = 256u;
constexpr uint32_t kBootVact     = 2560u;
constexpr uint32_t kBootVfp      = 30u;

constexpr uint32_t kBootDsiTotal = ((kBootVtotal - 1u) << 16) | (kBootHtotal - 1u); // 0x0b21026f
constexpr uint32_t kBootHsync    = (kBootHtotal << 16) | kBootHsw;                  // 0x02700014
constexpr uint32_t kBootPeriod   = kBootHtotal * kBootVtotal;                       // 0x001b22e0
constexpr uint32_t kBootVpw      = kBootHtotal * kBootVsw;                          // 0x000009c0

constexpr uint32_t kIntfCfgProgFetchBit = (1u << 31);
constexpr uint32_t kCtlFlushIntfBit     = (1u << 31);
constexpr uint32_t kCtlIntfDualMask     = 0x6u; // INTF_1 (bit 1) | INTF_2 (bit 2)

struct ModeVote {
    unsigned oppIdx;     // index into Tb321fuDpuPower kOpps[0..4]
    uint32_t minMdpKhz;  // minimum verified MDP clock before timing shrink
    uint32_t mmKbps;     // MNOC MM0/MM1 peak kB/s (AB = mmKbps/2, IB = mmKbps)
    uint32_t ddrKbps;    // DDR MC0/SH0 floor peak kB/s (AB = ddrKbps/2, IB = ddrKbps)
};

struct BootLinkSnapshot {
    uint32_t dsiTotal;     // DSI +0x02c VIDEO_MODE_TOTAL
    uint32_t dsiDbMode;    // DSI +0x1e8 TIMING_DB_MODE
    uint32_t intfCfg;      // INTF +0x004 TIMING_ENGINE_EN / CONFIG
    uint32_t hsync;        // INTF +0x008 HSYNC_CTL
    uint32_t period;       // INTF +0x00c VSYNC_PERIOD_F0
    uint32_t vpw;          // INTF +0x014 VSYNC_PULSE_WIDTH_F0
    uint32_t vStart;       // INTF +0x01c DISPLAY_V_START_F0
    uint32_t vEnd;         // INTF +0x024 DISPLAY_V_END_F0
    uint32_t activeVStart; // INTF +0x02c ACTIVE_V_START_F0
    uint32_t activeVEnd;   // INTF +0x034 ACTIVE_V_END_F0
    uint32_t displayHctl;  // INTF +0x03c DISPLAY_HCTL
    uint32_t activeHctl;   // INTF +0x040 ACTIVE_HCTL
    uint32_t progFetch;    // INTF +0x170 PROG_FETCH_START
    uint32_t intfStatus;   // INTF +0x26c TIMING_STATUS (bit 0 = active)
};

struct BootSnapshot {
    uint32_t ctlActive;    // CTL_0 +0x0f4 CTL_INTF_ACTIVE
    uint32_t mdpKhz;       // verified DISPCC_MDSS_MDP_CLK_SRC in kHz
    BootLinkSnapshot link[2];
};

struct TargetLinkRegs {
    uint32_t dsiTotal;
    uint32_t hsync;
    uint32_t period;
    uint32_t vpw;
    uint32_t vStart;
    uint32_t vEnd;
    uint32_t activeVStart;
    uint32_t activeVEnd;
    uint32_t activeHctl;
    uint32_t progFetch;
    bool writeActiveV;
    bool writeProgFetch;
};

struct TargetRegs {
    unsigned hz;
    uint32_t htotal;
    uint32_t hfp;
    TargetLinkRegs link[2];
};

static inline bool isDynamicTargetHz(unsigned hz) {
    return hz == 144u || hz == 165u;
}

static inline uint32_t htotalForHz(unsigned hz) {
    if (hz == 165u) return 454u; // 0x1c6, HFP=113, 213.48M / (454*2850) = 164.99 Hz
    if (hz == 144u) return 520u; // 0x208, HFP=179, 213.48M / (520*2850) = 144.05 Hz
    if (hz == 120u) return kBootHtotal;
    return 0u;
}

static inline ModeVote oppForMode(unsigned hz, bool fp16, unsigned overrideOpp) {
    ModeVote v{};
    if (hz == 165u) {
        // 165 Hz active line window is 2.1267 us:
        // - Dual-LM pipe clock: 800 px / 2.1267 us * 1.15 SDE fudge = 432.6 MHz -> 514 MHz NOM (OPP 4).
        // - Linear 64-bit RGBA16F instantaneous active-line fetch rate = 12800 B / 2.1267 us = 6.02 GB/s.
        //   Vote MNOC MM0/MM1 peak = 27.0 GB/s (matching SM8650 pineapple-sde-common.dtsi
        //   qcom,sde-max-bw-high-kbps = 27000000 and core_perf/threshold_high so MNOC HF runs at NOM
        //   >= 422 MHz across 64B dual-channel width) and DDR per-channel floor = 9.0 GB/s/ch
        //   (36.0 GB/s AB+IB across 4 LPDDR5X channels) so GPU/CPU idle drops never starve
        //   linear RGBA16F scanout.
        v.oppIdx = 4u;
        v.minMdpKhz = 500000u;
        v.mmKbps = fp16 ? 27000000u : 8500000u;
        v.ddrKbps = fp16 ? 9000000u : 4500000u;
    } else if (hz == 144u) {
        // 144 Hz linear RGBA16F active-line fetch rate = 5.25 GB/s -> MNOC AB = 7.25 GB/s.
        v.oppIdx = 3u;           // 402 MHz SVS_L1 (328.3 MHz raw * 1.05 = 344.7 MHz)
        v.minMdpKhz = 345000u;
        v.mmKbps = fp16 ? 14500000u : 7500000u;
        v.ddrKbps = fp16 ? 7500000u : 3750000u;
    } else {
        // 120 Hz linear RGBA16F active-line fetch rate = 4.38 GB/s -> MNOC AB = 5.50 GB/s.
        v.oppIdx = 2u;           // 325 MHz SVS (273.6 MHz raw * 1.05 = 287.3 MHz)
        v.minMdpKhz = 320000u;
        v.mmKbps = fp16 ? 11000000u : 6000000u;
        v.ddrKbps = fp16 ? 5500000u : 2500000u;
    }
    if (overrideOpp >= v.oppIdx && overrideOpp <= 4u) {
        v.oppIdx = overrideOpp;
    }
    return v;
}

static inline bool scaleVStart(uint32_t bootVal, uint32_t htotalNew, uint32_t &outVal) {
    if (bootVal >= kBootPeriod) return false;
    const uint32_t line = bootVal / kBootHtotal;
    const uint32_t col = bootVal % kBootHtotal;
    // Active video starts at col 0 or col (HSW+HBP=74); both must remain within active area.
    if (col > kBootHactEnd + 1u || col >= htotalNew) return false;
    outVal = line * htotalNew + col;
    return true;
}

static inline bool scaleVEnd(uint32_t bootVal, uint32_t htotalNew, uint32_t &outVal) {
    if (bootVal == 0u || bootVal >= kBootPeriod) return false;
    const uint32_t line = bootVal / kBootHtotal;
    const uint32_t col = bootVal % kBootHtotal;
    if (col == kBootHtotal - 1u) {
        // UEFI end-of-scanline convention: (lastLine + 1) * htotal - 1.
        outVal = (line + 1u) * htotalNew - 1u;
        return true;
    }
    if (col <= kBootHactEnd + 1u && col < htotalNew) {
        // SDE end-of-active-pixels convention: line * htotal + (HSW + HBP + HActComp - 1).
        outVal = line * htotalNew + col;
        return true;
    }
    return false;
}

static inline bool scaleProgFetch(uint32_t bootVal, uint32_t htotalNew, uint32_t vEndNew,
                                  uint32_t periodNew, uint32_t &outVal) {
    if (bootVal == 0u || bootVal >= kBootPeriod) return false;
    const uint32_t line = bootVal / kBootHtotal;
    const uint32_t col = bootVal % kBootHtotal;
    if (line >= kBootVtotal) return false;
    const uint32_t colNew = (col == kBootHtotal - 1u)
        ? (htotalNew - 1u)
        : (col < htotalNew ? col : (htotalNew - 1u));
    uint32_t scaled = line * htotalNew + colNew;
    if (scaled <= vEndNew) scaled = vEndNew + 1u;
    if (scaled <= vEndNew || scaled >= periodNew) return false;
    outVal = scaled;
    return true;
}

// Fail-closed qualification of the live UEFI 120 Hz hardware state before any write.
static inline int qualifyBoot(const BootSnapshot &s, unsigned targetHz, bool fp16 = true,
                              unsigned overrideOpp = 0u) {
    if (!isDynamicTargetHz(targetHz)) return -1;
    if ((s.ctlActive & kCtlIntfDualMask) != kCtlIntfDualMask) return -2;
    const ModeVote vote = oppForMode(targetHz, fp16, overrideOpp);
    if (s.mdpKhz < vote.minMdpKhz) return -3;
    for (unsigned i = 0; i < 2u; ++i) {
        const BootLinkSnapshot &l = s.link[i];
        if (l.intfStatus == UINT32_MAX || !(l.intfStatus & 1u)) return -4;
        if (l.dsiTotal != kBootDsiTotal) return -5;
        if (l.hsync != kBootHsync) return -6;
        if (l.period != kBootPeriod) return -7;
        if (l.vpw != kBootVpw) return -8;
    }
    return 0;
}

// Compute complete INTF_1/2 + DSI_0/1 register set for targetHz (144 or 165) from
// the verified 120 Hz boot snapshot.
static inline int computeTarget(const BootSnapshot &s, unsigned targetHz, TargetRegs &out,
                                bool fp16 = true, unsigned overrideOpp = 0u) {
    const int q = qualifyBoot(s, targetHz, fp16, overrideOpp);
    if (q != 0) return q;
    const uint32_t htotalNew = htotalForHz(targetHz);
    if (!htotalNew || htotalNew <= kBootHactEnd + 1u) return -9;
    const uint32_t hfpNew = htotalNew - (kBootHsw + kBootHbp + kBootHactComp);
    const uint32_t dsiTotalNew = ((kBootVtotal - 1u) << 16) | (htotalNew - 1u);
    const uint32_t hsyncNew = (htotalNew << 16) | kBootHsw;
    const uint32_t periodNew = htotalNew * kBootVtotal;
    const uint32_t vpwNew = htotalNew * kBootVsw;

    out = {};
    out.hz = targetHz;
    out.htotal = htotalNew;
    out.hfp = hfpNew;

    for (unsigned i = 0; i < 2u; ++i) {
        const BootLinkSnapshot &b = s.link[i];
        TargetLinkRegs &t = out.link[i];
        t.dsiTotal = dsiTotalNew;
        t.hsync = hsyncNew;
        t.period = periodNew;
        t.vpw = vpwNew;

        if (!scaleVStart(b.vStart, htotalNew, t.vStart)) return -10;
        if (!scaleVEnd(b.vEnd, htotalNew, t.vEnd)) return -11;
        if (t.vStart >= t.vEnd || t.vEnd >= periodNew) return -12;

        if (b.activeVStart != 0u || b.activeVEnd != 0u) {
            if (!scaleVStart(b.activeVStart, htotalNew, t.activeVStart)) return -13;
            if (!scaleVEnd(b.activeVEnd, htotalNew, t.activeVEnd)) return -14;
            if (t.activeVStart >= t.activeVEnd || t.activeVEnd >= periodNew) return -15;
        } else {
            // UEFI StockDisplayDxe writes 0 to ACTIVE_V_START/END (+0x02c/+0x034) and ACTIVE_HCTL (+0x040)
            // when panel borders are 0, whereas stock Android sde_hw_intf_setup_timing_engine (`all_165.txt`)
            // programs ACTIVE_V_START/END = DISPLAY_V_START/END and ACTIVE_HCTL = DISPLAY_HCTL.
            t.activeVStart = t.vStart;
            t.activeVEnd = t.vEnd;
        }
        t.writeActiveV = true;
        t.activeHctl = (b.activeHctl != 0u) ? b.activeHctl : b.displayHctl;

        if ((b.intfCfg & kIntfCfgProgFetchBit) != 0u && b.progFetch != 0u) {
            if (!scaleProgFetch(b.progFetch, htotalNew, t.vEnd, periodNew, t.progFetch)) {
                return -16;
            }
            t.writeProgFetch = true;
        }
    }
    return 0;
}

// Verify post-switch hardware frame rates, CTL flush completion, and zero underruns.
static inline bool confirmRates(uint32_t mhz0, uint32_t mhz1, unsigned targetHz,
                                uint32_t ctlFlush, uint32_t underrunDelta0,
                                uint32_t underrunDelta1) {
    if (!isDynamicTargetHz(targetHz)) return false;
    if ((ctlFlush & kCtlFlushIntfBit) != 0u) return false;
    if (underrunDelta0 != 0u || underrunDelta1 != 0u) return false;
    const uint32_t lo = targetHz * 930u;
    const uint32_t hi = targetHz * 1070u;
    return mhz0 >= lo && mhz0 <= hi && mhz1 >= lo && mhz1 <= hi;
}

constexpr uint64_t kDfpsSplashBasePhys     = 0xd5100000ull;
constexpr uint32_t kDfpsCmdDmaScratchPhys  = 0xd60a0000u; // 4001st 4 KiB page of Display_Reserved (mapped RO in CB3 boot L3[8])
constexpr uint32_t kSmmuCb3FaultMask       = 0xc00001feu;
constexpr unsigned kDfpsDmaPacketCount     = 13u; // qcom,mdss-dsi-dispparam-pen-{165hz,144hz}-power-on-command (cmd_set 0x25/0x26)
constexpr unsigned kDfpsDmaWordCount       = kDfpsDmaPacketCount * 2u; // 26 dwords = 104 bytes (0x68)
constexpr uint32_t kDfpsMaxHwFifoBytes     = 60u; // msm_drm.ko dsi_message_validate_tx_mode ceiling (64B HW FIFO)
constexpr unsigned kDfpsSwitchBurstCount   = 3u;  // 3 coalesced UEFI TPG-FIFO bursts ({40B, 24B, 40B}, all even dwords <= 60B)
constexpr unsigned kDfpsMaxBurstWords      = 12u; // max FIFO burst is 5 packets * 2 dwords = 10 dwords (40 bytes)
constexpr uint32_t kDfpsSwitchScheduleLine = kBootVsw + kBootVbp + kBootVact + 1u; // 2821 (0xb05)
constexpr uint32_t kDfpsTriggerGuardLines  = 48u; // ~100-140 us pre-schedule IRQ-masked guard (msm_drm.ko dsi_ctrl_cmd_tx_trigger)
constexpr uint32_t kDsiStatusCmdBusyMask   = 0x7u; // CMD_MODE_ENGINE_BUSY(0) | CMD_MODE_DMA_BUSY(1) | CMD_MODE_MDP_BUSY(2)

// Stock SM8650 DSI Command Engine register setup (`reg_165.txt` + `StockDisplayDxe.asm`):
// - UEFI leaves DSI +0x040 = 0x00030009, +0x044 = 0x00013c2c (BIT(16) INSERT_DCS_COMMAND = 1!),
//   +0x058 = 0, +0x1b8 = 0x00110000, and MDP SPLIT_DISPLAY_EN (0x0ae012f4) = 0.
// - Normalize command engine registers to stock `reg_165.txt` and drive both DSI_0 and DSI_1 in
//   UEFI-proven independent HS Embedded mode (+0x03c = 0x10000000, BROADCAST_EN=0, +0x084 = 0x4)
//   scheduled together at VFP line 2821 (0xb05), avoiding any stall on unconfigured MDP SPLIT_DISPLAY_EN.
constexpr uint32_t kDsiCmdMdpCtrl             = 0x06100006u; // DSI +0x040 CMD_MODE_MDP_CTRL
constexpr uint32_t kDsiCmdMdpDcsCtrl          = 0x00003c2cu; // DSI +0x044 CMD_MODE_MDP_DCS_CMD_CTRL (INSERT_DCS_COMMAND=0)
constexpr uint32_t kDsiCmdInterleave          = 0x00000900u; // DSI +0x058 CMD_MODE_INTERLEAVE_CTRL
constexpr uint32_t kDsiCmdMdpCtrl2            = 0x00000006u; // DSI +0x1b8 CMD_MODE_MDP_CTRL2
constexpr uint32_t kDsiTrigCtrlSwIndependent  = 0x00000004u; // DSI +0x084 TRIG_CTRL (DMA_TRG=SW, BROADCAST_SYNC=0)

static inline uint32_t encodeIndependentHsEmbeddedDmaCtrl(uint32_t origDmaCtrl) {
    return (origDmaCtrl & 0x0affffffu) | 0x10000000u; // EMBEDDED_MODE=1, HS_MODE=0, BROADCAST_EN=0, MASTER=0
}

struct DfpsFifoBurst {
    unsigned wordCount;
    uint32_t words[kDfpsMaxBurstWords];
};

struct SsppLinearQos {
    uint32_t fetchCfg;  // SSPP +0x048 FETCH_CONFIG (0x00000087 full 8-beat burst + 16 OT)
    uint32_t dangerLut; // SSPP +0x060 DANGER_LUT
    uint32_t safeLut;   // SSPP +0x064 SAFE_LUT
    uint32_t qosCtrl;   // SSPP +0x06c QOS_CTRL (BIT(0) = DANGER_SAFE_EN)
    uint32_t creqLut0;  // SSPP +0x074 CREQ_LUT_0
    uint32_t creqLut1;  // SSPP +0x078 CREQ_LUT_1
    uint32_t cdpCntl;   // SSPP +0x134 CDP_CNTL (0x9 = CDP_EN | PRELOAD_AHEAD_64, UBWC_META_EN=0)
};

// Verify that SMMU CB3 is either in UEFI boot bypass (M=0) or running our verified
// fault-free stage-1 table (SCTLR == 0x21, FSR fault bits == 0, which identity-maps
// 0xd60a0000 read-only), and UEFI GOP does not overlap 0xd60a0000.
static inline bool canUseCmdDmaScratch(uint32_t cb3Sctlr, uint32_t cb3Fsr,
                                       uint64_t gopPhys, uint64_t gopBytes) {
    const bool cb3Bypass = ((cb3Sctlr & 1u) == 0u);
    const bool cb3Mapped = (cb3Sctlr == 0x21u) && ((cb3Fsr & kSmmuCb3FaultMask) == 0u);
    if (!cb3Bypass && !cb3Mapped) return false;
    if (gopPhys != kDfpsSplashBasePhys || gopBytes == 0ull) return false;
    return gopBytes <= (uint64_t(kDfpsCmdDmaScratchPhys) - gopPhys);
}

// Check whether 16 adjacent 4 KiB stage-1 L3 entries starting at 16-page-aligned index `baseIdx`
// form an ARMv8 VMSA64 64 KiB Contiguous TLB coalescing group (bit 52).
static inline bool is64kContiguousGroup(const uint64_t *pages, unsigned count, unsigned baseIdx) {
    if (!pages || (baseIdx & 15u) != 0u || baseIdx + 16u > count) return false;
    if ((pages[baseIdx] & 0xffffull) != 0ull) return false;
    for (unsigned k = 1u; k < 16u; ++k) {
        if (pages[baseIdx + k] != pages[baseIdx] + uint64_t(k) * 4096ull) return false;
    }
    return true;
}

static inline bool nt36523FpsBytes(unsigned hz, uint8_t &b2, uint8_t &b3) {
    if (hz == 165u)      { b2 = 0x80u; b3 = 0x20u; return true; }
    if (hz == 144u)      { b2 = 0x80u; b3 = 0x12u; return true; }
    if (hz == 120u)      { b2 = 0x91u; b3 = 0x01u; return true; }
    return false;
}

// Build the exact 104-byte (26-dword = 13-packet) single-burst Qualcomm DSI Command DMA payload
// produced by stock msm_drm.ko `dsi_panel_post_enable` -> `qcom,mdss-dsi-dispparam-pen-{165hz,144hz}-power-on-command`
// (`cmd_set 0x25` / `0x26`, `live.dts` L31919-31921). Includes `fb 01` (Novatek NT36523N MTP OTP
// auto-reload disable on Page 0x10) and post-unlock `ff 10` (explicit CMD1 Page 0x10 re-select
// before writing B2/B3), which are mandatory on the first transition out of UEFI 120 Hz boot.
static inline bool buildNt36523FpsSwitchDmaWords(unsigned hz,
                                                 uint32_t outWords[kDfpsDmaWordCount]) {
    if (!outWords) return false;
    uint8_t b2 = 0u, b3 = 0u;
    if (!nt36523FpsBytes(hz, b2, b3)) return false;

    const uint8_t pkts[kDfpsDmaPacketCount][2] = {
        {0xffu, 0x10u},
        {0xfbu, 0x01u},
        {0xf0u, 0xaau},
        {0xf1u, 0x55u},
        {0xf2u, 0x99u},
        {0xffu, 0x10u},
        {0xb2u, b2},
        {0xb3u, b3},
        {0xffu, 0x10u},
        {0xfbu, 0x01u},
        {0xf0u, 0x55u},
        {0xf1u, 0xaau},
        {0xf2u, 0x66u},
    };
    for (unsigned p = 0; p < kDfpsDmaPacketCount; ++p) {
        const bool isLast = (p + 1u == kDfpsDmaPacketCount);
        outWords[p * 2u] = isLast ? 0xc0390002u : 0x40390002u;
        outWords[p * 2u + 1u] = uint32_t(pkts[p][0]) | (uint32_t(pkts[p][1]) << 8) | 0xffff0000u;
    }
    return true;
}

// Verify via Non-Cacheable DRAM readback that all 18 Command DMA descriptor words
// reached physical DRAM at 0xd60a0000 after PoC cache clean+invalidate (msm_gem_sync equivalent).
static inline bool verifyDmaScratchWords(const uint32_t *expected,
                                         const volatile uint32_t *actual,
                                         unsigned wordCount = kDfpsDmaWordCount) {
    if (!expected || !actual || wordCount == 0u) return false;
    for (unsigned i = 0u; i < wordCount; ++i) {
        if (actual[i] != expected[i]) return false;
    }
    return true;
}

// Guard dual-DSI broadcast trigger (+0x090 = 1 on slave DSI_1 then master DSI_0) away from VSYNC
// line 0 and away from [scheduleLine - guardLines, VTOTAL + 4] so the two controllers never
// straddle VFP line 2821 (0xb05), matching stock msm_drm.ko `dsi_ctrl_cmd_tx_trigger`.
static inline bool isSafeCmdDmaTriggerLine(uint32_t lineCount,
                                           uint32_t scheduleLine = kDfpsSwitchScheduleLine,
                                           uint32_t guardLines = kDfpsTriggerGuardLines) {
    if (lineCount == 0u || scheduleLine <= guardLines) return false;
    const uint32_t unsafeStart = scheduleLine - guardLines;
    if (lineCount >= unsafeStart) return false;
    return lineCount < kBootVtotal;
}

// Check DSI_STATUS (+0x008) on both DSI_0 and DSI_1 to confirm the command engine packetizer
// and C-PHY wire serializer have gone completely idle (bits [2:0] == 0) before clearing CMD_MODE_EN.
static inline bool isDsiCmdEngineIdle(uint32_t dsiStatus0, uint32_t dsiStatus1) {
    if (dsiStatus0 == UINT32_MAX || dsiStatus1 == UINT32_MAX) return false;
    return ((dsiStatus0 | dsiStatus1) & kDsiStatusCmdBusyMask) == 0u;
}

// Build 3 coalesced <=40-byte Qualcomm DSI embedded TPG-FIFO bursts (matching UEFI StockDisplayDxe
// MMIO TPG_DMA_FIFO_MODE +0x17c, all 64-bit even-dword aligned and <= 60B HW FIFO ceiling):
// - Burst 0 (40 bytes = 10 dwords): {ff 10, fb 01, f0 aa, f1 55, f2 99}
// - Burst 1 (24 bytes =  6 dwords): {ff 10, b2, b3}
// - Burst 2 (40 bytes = 10 dwords): {ff 10, fb 01, f0 55, f1 aa, f2 66}
static inline bool buildNt36523FpsSwitchBursts(unsigned hz,
                                               DfpsFifoBurst outBursts[kDfpsSwitchBurstCount]) {
    if (!outBursts) return false;
    uint32_t dmaWords[kDfpsDmaWordCount] = {};
    if (!buildNt36523FpsSwitchDmaWords(hz, dmaWords)) return false;

    for (unsigned b = 0; b < kDfpsSwitchBurstCount; ++b) {
        outBursts[b] = {};
    }

    // Burst 0: packets 0..4 (10 dwords = 40 bytes <= 60B).
    outBursts[0].wordCount = 10u;
    for (unsigned w = 0; w < 10u; ++w) {
        outBursts[0].words[w] = dmaWords[w];
    }
    outBursts[0].words[8] = 0xc0390002u; // LAST=1 on f2 99 packet

    // Burst 1: packets 5..7 (6 dwords = 24 bytes <= 60B).
    outBursts[1].wordCount = 6u;
    for (unsigned w = 0; w < 6u; ++w) {
        outBursts[1].words[w] = dmaWords[10u + w];
    }
    outBursts[1].words[4] = 0xc0390002u; // LAST=1 on b3 packet

    // Burst 2: packets 8..12 (10 dwords = 40 bytes <= 60B).
    outBursts[2].wordCount = 10u;
    for (unsigned w = 0; w < 10u; ++w) {
        outBursts[2].words[w] = dmaWords[16u + w];
    }
    outBursts[2].words[8] = 0xc0390002u; // LAST=1 on f2 66 packet
    return true;
}

// SM8650 (pineapple-sde-common.dtsi + sde_plane.c) linear real-time SSPP_VIG QoS & CDP contract.
// Clears UEFI DisplayDxe's BIT(1) UBWC_META_EN (0xb -> 0x9) for linear RGBA16F scanout and
// elevates SAFE_LUT (0xfff0) + CREQ_LUT_0 (0x66666666) at 144/165 Hz high fill rates.
static inline SsppLinearQos linearQosForHz(unsigned hz) {
    SsppLinearQos q{};
    q.fetchCfg  = 0x00000087u; // SDE_FETCH_CONFIG_RESET_VALUE (full 8-beat burst, 16 OT)
    q.dangerLut = 0x0000ffffu;
    q.safeLut   = (hz >= 144u) ? 0x0000fff0u : 0x0000ff00u;
    q.qosCtrl   = 0x00000001u; // SSPP_QOS_CTRL_DANGER_SAFE_EN
    q.creqLut0  = (hz >= 144u) ? 0x66666666u : 0x44556666u;
    q.creqLut1  = 0x00112233u;
    q.cdpCntl   = 0x00000009u; // CDP_EN | PRELOAD_AHEAD_64 (UBWC_META_EN=0, TILE_AMORTIZE_EN=0)
    return q;
}

constexpr uint32_t kSsppSysCacheEnBit        = (1u << 15);
constexpr uint32_t kSsppUidleDisableBit      = (1u << 31);

// SM8650 DSI PHY v5.2 (0x0ae95000 / 0x0ae97000) C-PHY lane timing contract for CSOT NT36523N 165 Hz:
// Stock dtbo_36.dts `qcom,mdss-dsi-panel-phy-timings = [00 00 00 00 23 22 08 19 08 02 04 00 00 00]`
// committed by `dsi_phy_hw_v5_0_commit_phy_timing` across DSIPHY_CMN_TIMING_CTRL_0..13 (+0x0b4..+0x0e8).
// UEFI configures master DSI0_PHY with +0x0c4=0x23, +0x0c8=0x22, but leaves slave DSI1_PHY at
// +0x0c4=0x30, +0x0c8=0x3f (+42 byte-clocks = +84 pclks per scanline) and DSI_CLKOUT_TIMING_CTRL
// (+0x120) at 0x008067c3 (T_CLK_POST=0x67 vs stock 0x47), overflowing 165 Hz HFP=113 pclks BLLP.
constexpr uint32_t kDsiPhy0Phys              = 0x0ae95000u;
constexpr uint32_t kDsiPhy1Phys              = 0x0ae97000u;
constexpr uint32_t kDsiPhyCphyTimingBaseOff  = 0x0b4u;
constexpr unsigned kDsiPhyCphyTimingCount    = 14u;
constexpr uint8_t  kNt36523CphyTimingRegs[kDsiPhyCphyTimingCount] = {
    0x00u, 0x01u, 0x01u, 0x02u, 0x23u, 0x22u, 0x08u,
    0x19u, 0x08u, 0x02u, 0x04u, 0x00u, 0x03u, 0x2eu
};

static inline bool verifyDsiPhyCphyTimings(const uint8_t *actual) {
    if (!actual) return false;
    for (unsigned i = 0u; i < kDsiPhyCphyTimingCount; ++i) {
        if (actual[i] != kNt36523CphyTimingRegs[i]) return false;
    }
    return true;
}

constexpr uint32_t kDsi165ClkoutTimingCtrl   = 0x008047c3u; // DSI +0x120 (T_CLK_POST=0x47, T_CLK_PRE=0x43)

// SM8650 DISP_CC (0x0af00000) Lucid OLE PLL (`disp_cc_pll0` / `disp_cc_pll1`, `clk-alpha-pll.c`
// `alpha_pll_lucid_evo_set_rate`) dynamic L/ALPHA latch & `disp_cc_debug_mux` (`debugcc-pineapple.c`)
// hardware clock measurement contract:
// - When a Lucid OLE PLL already has `PLL_RESET_N` (`BIT(2)`) == 1 (such as UEFI's calibrated `PLL0`
//   placed in `STANDBY`), writing `PLL_L_VAL` (+0x10) and `PLL_ALPHA_VAL` (+0x14) updates only the
//   MMIO shadow registers; the PLL core keeps locking to its old VCO (`975 MHz / 3 = 325.28 MHz`)
//   unless `LUCID_5LPE_PLL_LATCH_INPUT` (`BIT(14)`) is strobed in `PLL_MODE` (+0x00) until
//   `LUCID_5LPE_ALPHA_PLL_ACK_LATCH` (`BIT(13)`) asserts, then cleared back to 0.
// - Preserve calibrated `CAL_L_VAL` / `RINGOSC_CAL_L_VAL` in `PLL_L_VAL[31:16]` across dynamic rate updates,
//   and verify actual silicon `disp_cc_mdss_mdp_clk` (`mux 0x11` -> `DISP_CC +0x11000/+0xd000/+0xd004`
//   -> `GCC_DEBUG_MUX` `0x6f`) via `FRQ_MEASURE_CTL` (`0x00162000`) rather than unlatched shadow reads.
constexpr uint32_t kLucidOlePllOutctrlBit    = (1u << 0);
constexpr uint32_t kLucidOlePllResetNBit     = (1u << 2);
constexpr uint32_t kLucidOlePllAckLatchBit   = (1u << 13); // LUCID_5LPE_ALPHA_PLL_ACK_LATCH
constexpr uint32_t kLucidOlePllLatchInputBit = (1u << 14); // LUCID_5LPE_PLL_LATCH_INPUT
constexpr uint32_t kLucidOlePllLockDetBit    = (1u << 31);
constexpr uint32_t kLucidOlePllLValMask      = 0x0000ffffu; // LUCID_EVO_PLL_L_VAL_MASK
constexpr uint32_t kLucidOlePllCalMask       = 0xffff0000u;
constexpr uint32_t kLucidOlePllDefaultCalL   = (0x44u << 16) | (0x44u << 24);
constexpr uint32_t kGccDebugMuxDispCcSel     = 0x06fu;
constexpr uint32_t kDispCcDebugMuxOff        = 0x11000u;
constexpr uint32_t kDispCcDebugPostDivOff    = 0x0d000u;
constexpr uint32_t kDispCcDebugCbcrOff       = 0x0d004u;
constexpr uint32_t kDispCcDebugPostDiv4Val   = 0x3u;  // post_div_val = 4 (reg = div - 1 = 3)
constexpr uint32_t kDispCcDebugMuxMdpClkSel  = 0x011u; // disp_cc_mdss_mdp_clk

static constexpr bool lucidOlePllNeedsDynamicLatch(uint32_t pllModeReg) {
    return (pllModeReg != UINT32_MAX) && ((pllModeReg & kLucidOlePllResetNBit) != 0u);
}

static constexpr uint32_t encodeLucidOlePllLVal(uint32_t origLReg, uint32_t vcoKhz,
                                                uint32_t xoKhz = 19200u) {
    const uint32_t lVal = (xoKhz != 0u) ? ((vcoKhz / xoKhz) & kLucidOlePllLValMask) : 0u;
    const uint32_t origCal = (origLReg != UINT32_MAX) ? (origLReg & kLucidOlePllCalMask) : 0u;
    const uint32_t calBits = (origCal != 0u) ? origCal : kLucidOlePllDefaultCalL;
    return calBits | lVal;
}

static constexpr uint32_t encodeLucidOlePllAlphaVal(uint32_t vcoKhz, uint32_t xoKhz = 19200u) {
    if (xoKhz == 0u) return 0u;
    const uint32_t rem = vcoKhz % xoKhz;
    return static_cast<uint32_t>(((uint64_t(rem) << 16) / xoKhz) & 0xffffu);
}

static constexpr bool isMeasuredMdpClockValid(uint32_t measuredKhz, uint32_t targetKhz,
                                              uint32_t tolKhz = 8000u) {
    if (measuredKhz == 0u || targetKhz <= tolKhz) return false;
    return measuredKhz >= (targetKhz - tolKhz) && measuredKhz <= (targetKhz + tolKhz);
}

// SM8650 DISP_CC (0x0af00000) DSI C-PHY wide-bus byte_intf_clk divider contract
// (`dispcc-sm8550.c` + `dsi_phy.c` `msm_dsi_cphy_timing_calc_v4` + `stock_165_complete_truth.txt` L36-50):
// - D-PHY 64-bit wide-bus sets `byte_intf_clk_div_2 = true` (`byte_intf_clk = byte_clk / 2`, div reg = 1).
// - 3-trio C-PHY 48-bit (6-byte) wide-bus sets `byte_intf_clk_div_2 = false`, requiring
//   `disp_cc_mdss_byte0_div_clk_src` (+0x8120) and `disp_cc_mdss_byte1_div_clk_src` (+0x813c) to run at
//   DIV-BY-1 (bits [3:0] = 0 -> `div = val + 1 = 1`, `byte0/1_intf_clk = byte0/1_clk = 106.704 MHz = PCLK / 2`).
// - UEFI StockDisplayDxe leaves +0x8120/+0x813c at D-PHY default DIV-BY-2 (bits [3:0] = 1, 53.352 MHz = PCLK / 4),
//   requiring 133.33 * 4 = 533.33 PCLKs/line to drain 800 compressed DSC bytes (barely < 624 PCLKs at 120 Hz,
//   but overflowing DSC/INTF/DSI FIFOs at 144 Hz htotal=520 around line ~2130 and at 165 Hz htotal=454 at line 181.8).
constexpr uint32_t kDispCcByte0IntfCbcrOff   = 0x802cu;
constexpr uint32_t kDispCcByte1IntfCbcrOff   = 0x8034u;
constexpr uint32_t kDispCcByte0DivClkSrcOff  = 0x8120u;
constexpr uint32_t kDispCcByte1DivClkSrcOff  = 0x813cu;
constexpr uint32_t kDispCcByteDivMask        = 0x0000000fu;
constexpr uint32_t kDispCcByteDivCphyWideBus = 0x00000000u; // val=0 -> div = val + 1 = 1 (byte_intf_clk = byte_clk)

static constexpr uint32_t encodeDispCcCphyByteDiv(uint32_t origReg) {
    if (origReg == UINT32_MAX) return kDispCcByteDivCphyWideBus;
    return (origReg & ~kDispCcByteDivMask) | kDispCcByteDivCphyWideBus;
}

static constexpr bool verifyDispCcCphyByteDiv(uint32_t byte0DivReg, uint32_t byte1DivReg) {
    if (byte0DivReg == UINT32_MAX || byte1DivReg == UINT32_MAX) return false;
    return ((byte0DivReg & kDispCcByteDivMask) == kDispCcByteDivCphyWideBus) &&
           ((byte1DivReg & kDispCcByteDivMask) == kDispCcByteDivCphyWideBus);
}

// SM8650 MDP_TOP +0x350 PingPong Buffer (PPB_0 / PPB_1) shared 3200-pixel (0xc80) RAM split:
// `sde_hw_top_set_ppb_fifo_size` programs (1600 >> 2) = 0x190 for both PP_0 [15:0] and PP_1 [31:16]
// (`0x01900190`), replacing UEFI's 2x overcommitted `0x03200320`.
static constexpr uint32_t encodeDualLmPpbFifoSize(uint32_t perPipePixels) {
    const uint32_t entries = (perPipePixels >> 2) & 0xffffu;
    return entries | (entries << 16);
}
constexpr uint32_t kDualLmPpbFifoSize        = encodeDualLmPpbFifoSize(1600u); // 0x01900190
constexpr uint32_t kStockSm8650DualLmPpbFifoSize = encodeDualLmPpbFifoSize(3200u); // 0x03200320 (true_165.txt L408)
constexpr uint32_t kMdpTopPhys               = 0x0ae01000u;
constexpr uint32_t kMdpTopPpb0Off            = 0x350u;
constexpr uint32_t kSdeUidlePhys             = 0x0ae80000u;
constexpr uint32_t kSmmuCb3ActlrOff          = 0x004u;
constexpr uint32_t kSmmuCb3ActlrPrefetchMtlb = 0x3u; // MMU-500 CPRE (next-page prefetcher) | CMTLB (macro-TLB)

// SM8650 MDSS Display RSC (`disp_rsc` @ 0x0af20000, `qcom,tcs-offset = 0x1c00`, `disp_bcm_voter`
// WAKE/AMC TCS = 1) + `sde_rscc` wrapper (0x0af30000) & DISP_CC RSCC branch CBCRs (`dispcc-sm8550.c`):
constexpr uint32_t kDispCcRsccNonGdscAhbCbcrOff = 0xc004u;
constexpr uint32_t kDispCcRsccVsyncCbcrOff      = 0xc008u;
constexpr uint32_t kDispCcRsccAhbCbcrOff        = 0xc00cu;
constexpr uint32_t kDispRscPhys                 = 0x0af20000u;
constexpr uint32_t kDispRscTcsOff               = 0x1c00u;
constexpr unsigned kDispRscWakeAmcTcs           = 1u;
constexpr uint32_t kSdeRsccWrapperPhys          = 0x0af30000u;

// SM8650 VBIF_RT (0x0aeb0000, size 0x1074) real-time read OT limit, AXI memtype, and QoS remap
// contract (`live.dts` qcom,sde-vbif-qos-rt-remap = <4 4 5 5 5 5 5 6 4 4 5 5 5 5 5 6>,
// `sde_hw_set_limit_conf`, `sde_hw_set_mem_type_v1`, `sde_hw_set_qos_remap` in `msm_drm.ko`):
// - VIG_0 = xin 0 (IN_RD_LIM_CONF0 +0x0b0 bits [7:0] = 0x28 [40 OT]),
// - VIG_1 = xin 4 (IN_RD_LIM_CONF1 +0x0b4 bits [7:0] = 0x28 [40 OT]),
// - OUT_AXI_AMEMTYPE_CONF0/1 (+0x160, +0x164) = 0x33333333,
// - QOS_RP_REMAP levels 0..7 (+0x550 + level*8) and levels 8..15 (+0x590 + level*8):
//   3-bit fields at (xin & 7) * 4 -> xin 0 at [2:0], xin 4 at [18:16] (mask 0x00070007).
constexpr uint32_t kVbifRtPhys               = 0x0aeb0000u;
constexpr uint32_t kVbifInRdLimConf0Off      = 0x0b0u; // xin 0..3 (xin 0 = VIG_0 [7:0])
constexpr uint32_t kVbifInRdLimConf1Off      = 0x0b4u; // xin 4..7 (xin 4 = VIG_1 [7:0])
constexpr uint32_t kVbifOutRdLimConf0Off     = 0x0d0u; // AXI port 0 [7:0] & AXI port 1 [15:8] total outbound OT read limit
constexpr uint32_t kVbifOutAxiAmaxburstOff   = 0x0d8u; // VBIF_OUT_AXI_AMAXBURST (true_165.txt = 0x00000707, 256B 8-beat)
constexpr uint32_t kVbifArbCtlOff            = 0x0f0u; // VBIF_ARB_CTL (0x30 = round-robin AXI0 | AXI1)
constexpr uint32_t kVbifOutAxiAoooEnOff      = 0x124u; // VBIF_OUT_AXI_AOOO_EN (0x3 = AXI0 | AXI1 out-of-order reads)
constexpr uint32_t kVbifVigOtRdLimit         = 0x28u;  // 40 outstanding read requests per VIG pipe
constexpr uint32_t kVbifOutAxiPortOtRdLimit  = 0x48u;  // 72 outbound read requests per AXI port (0x00004848, vs POR 0x00001010)
constexpr uint32_t kVbifOutAxiAmaxburst256B  = 0x00000707u;
constexpr uint32_t kVbifArbCtlRoundRobin     = 0x30u;
constexpr uint32_t kVbifOutAxiAoooEnMask     = 0x03u;
constexpr uint32_t kVbifOutAxiAmemtype0Off   = 0x160u;
constexpr uint32_t kVbifOutAxiAmemtype1Off   = 0x164u;
constexpr uint32_t kVbifOutAxiAsharedOff     = 0x178u; // SDE_VBIF_DISABLE_SHAREABLE (true_165.txt = 0x0000ffff)
constexpr uint32_t kVbifOutAxiAinnersharedOff = 0x17cu; // SDE_VBIF_DISABLE_SHAREABLE (true_165.txt = 0xffffffff)
constexpr uint32_t kVbifAxiAmemtypeCacheable = 0x33333333u;
constexpr uint32_t kVbifDisableShareable0    = 0x0000ffffu;
constexpr uint32_t kVbifDisableShareable1    = 0xffffffffu;
constexpr uint32_t kVbifQosRemapLoBaseOff    = 0x550u; // levels 0..7, stride 8 (+4 for xin >= 8)
constexpr uint32_t kVbifQosRemapHiBaseOff    = 0x590u; // levels 8..15, stride 8 (+4 for xin >= 8)
constexpr unsigned kVbifQosRemapHalfLevels   = 8u;
constexpr uint32_t kVbifVig01QosRemapMask    = 0x00070007u; // xin 0 [2:0] | xin 4 [18:16]
constexpr uint8_t  kVbifRtQosRemapLevels[kVbifQosRemapHalfLevels] = {
    4u, 4u, 5u, 5u, 5u, 5u, 5u, 6u
};

static constexpr uint32_t encodeVbifOtRdLimitLowByte(uint32_t origReg,
                                                     uint32_t minLimit = kVbifVigOtRdLimit) {
    const uint32_t cur = origReg & 0xffu;
    const uint32_t target = (cur >= minLimit) ? cur : (minLimit & 0xffu);
    return (origReg & ~0xffu) | target;
}

static constexpr uint32_t encodeVbifOutOtRdLimit(uint32_t origReg,
                                                 uint32_t minPortLimit = kVbifOutAxiPortOtRdLimit) {
    const uint32_t lim = minPortLimit & 0xffu;
    const uint32_t p0 = (origReg & 0xffu) >= lim ? (origReg & 0xffu) : lim;
    const uint32_t p1 = ((origReg >> 8) & 0xffu) >= lim ? ((origReg >> 8) & 0xffu) : lim;
    return (origReg & ~0xffffu) | p0 | (p1 << 8);
}

static constexpr uint32_t vbifQosRemapOffset(unsigned level, unsigned xinId) {
    const uint32_t base = (level >= kVbifQosRemapHalfLevels) ? kVbifQosRemapHiBaseOff
                                                             : kVbifQosRemapLoBaseOff;
    const uint32_t halfLvl = uint32_t(level % kVbifQosRemapHalfLevels);
    const uint32_t hiXinOff = ((xinId >> 1) & 4u); // +4 for xin 8..15, 0 for xin 0..7
    return base + hiXinOff + (halfLvl << 3);
}

static constexpr uint32_t encodeVbifVig01RtQosRemap(uint32_t origReg, unsigned halfLevel) {
    if (halfLevel >= kVbifQosRemapHalfLevels) return origReg;
    const uint32_t rp = uint32_t(kVbifRtQosRemapLevels[halfLevel]) & 0x7u;
    return (origReg & ~kVbifVig01QosRemapMask) | rp | (rp << 16);
}

// SM8650 RPMh DRV2 BCM & APPS_SMMU CB3 stage-1 coherent table-walk constants:
// - MNOC HF MM0/MM1 (`0x50028`/`0x5002c`, `unit=2350000`, `width=64`, `vcd=4`) span 2x32B channels
//   (`busWidth=32`, so per-channel `effMm / 2` scales by `64 / 32 = 2x` to exact aggregate `effMm`,
//   keeping 165 Hz `27.0 GB/s` at `y = 11490` NOM `422 MHz` without 2x `54 GB/s` TURBO over-vote).
// - Display `ACV` (`0x50068`, `vcd=12`) asserts `QCOM_ICC_TAG_PERF_MODE` `BIT(3) = 0x8` (`DISP`)
//   only at high refresh (`>= 144 Hz`) and releases (`0x40000000`) at `<= 120 Hz` for optimal idle power.
// - `CB3_TCR` (`+0x030`) enables WB-WA Inner-Shareable page-table walks (`0x00803520`) so post-line-155
//   512-entry TBU TLB misses hit coherent LLCC/cache instead of stalling on uncached DRAM walks.
constexpr uint32_t kRpmhMnocChannelBusWidth  = 32u;
constexpr uint32_t kRpmhBcmCommitBit         = (1u << 30);
constexpr uint32_t kRpmhBcmValidBit          = (1u << 29);
constexpr uint32_t kRpmhAcvDispBit           = 0x8u; // SM8650 ACV BIT(3) = DISP perf_mode
constexpr uint32_t kRpmhSh1KeepaliveWord     = kRpmhBcmValidBit | 1u; // VCD-1 SH1 keepalive (commit=false before SH0)

static constexpr bool rpmhBcmShouldCommitInVcd(uint8_t curVcd, uint32_t nextAddr, uint8_t nextVcd) {
    return (nextAddr == 0u) || (curVcd != nextVcd);
}

static constexpr uint32_t mnocAbKbpsForChannel(uint32_t effAggregateMmKbps, uint32_t ibChannelKbps) {
    return (effAggregateMmKbps >= 14500000u) ? ibChannelKbps : (ibChannelKbps / 2u);
}

static constexpr uint32_t ddrAbKbpsForFloor(unsigned hz, bool fp16, uint32_t ddrKbps) {
    return (fp16 && hz >= 144u) ? ddrKbps : (ddrKbps / 2u);
}

static constexpr uint32_t encodeDpuAcvPerfModeWord(unsigned hz, bool commit = true) {
    const uint32_t c = commit ? kRpmhBcmCommitBit : 0u;
    return (hz >= 144u) ? (c | kRpmhBcmValidBit | kRpmhAcvDispBit) : c;
}

constexpr uint32_t kSmmuCb3TcrCoherentWalk   =
    32u | (1u << 8) | (1u << 10) | (3u << 12) | (1u << 23); // 0x00803520

// SM8650 SDE frame-period threshold block at 0x0ae61000 (MDSS_BASE + 0x61000 = MDP_BASE + 0x60000,
// hw_rev +0x004 = 0x61000000, threshold +0x008 = period - (kBootVsw * htotal - 2) = 0x0013b736 at 165 Hz):
// When active (+0x008 != 0), scale +0x008 with htotal so a 120 Hz boot threshold (> 0x0013be4c)
// never exceeds the 165 Hz / 144 Hz frame period.
constexpr uint32_t kMdpUidle0Phys            = 0x0ae61000u;
constexpr uint32_t kMdpFrameTimerHwRev       = 0x61000000u;

static constexpr uint32_t encodeMdpFrameTimerThreshold(uint32_t htotal) {
    if (htotal == 0u) return 0u;
    const uint32_t period = htotal * kBootVtotal;
    const uint32_t guard  = kBootVsw * htotal - 2u;
    return (period > guard) ? (period - guard) : 0u;
}

static constexpr bool shouldScaleMdpFrameTimer(uint32_t hwRev, uint32_t curThreshold) {
    return hwRev != UINT32_MAX && curThreshold != 0u && curThreshold != UINT32_MAX;
}

static constexpr uint32_t stockProgFetchForHtotal(uint32_t htotal) {
    return (htotal == 0u) ? 0u : ((kBootVtotal - 1u) * htotal + 1u);
}

// SM8650 INTF +0x060 (INTF_CONFIG2) & +0x064 (INTF_DATA_HCTL) 6-byte DSC wide-bus contract
// (`sde_hw_intf_setup_timing_engine` in `msm_drm.ko` + `sde_120_165.txt` L58/L305):
// - UEFI StockDisplayDxe configures a matched 10-bpc LM/PP -> DSC (+0x100 = 0x12bc1202, +0xf04 = 0x0801)
//   -> INTF (+0x060 = 0x00001111, +0x064 = 0x00cf004a) pipeline. Preserve BIT(8) and UEFI's 10-bpc DSC
//   registers across DFPS timing switches while ensuring DCE_DATA_COMPRESS(12) | DATA_HCTL_EN(4) | WIDE_BUS_EN(0)
//   and `+0x064` = `ceil(800 / 6) = 134` cycles (`74..207` -> `0x00cf004a`).
// - Also check raw `INTF +0x1c4` `BIT(8)` (`0x100`, unmasked raw underrun status when `INTR_EN = 0`)
//   in addition to masked `BIT(0)` (`0x1`), clearing via `INTF +0x1c8 = 0x101`.
constexpr uint32_t kIntfConfig2DscWideBus    = 0x00001011u; // DCE_DATA_COMPRESS(12) | DATA_HCTL_EN(4) | WIDE_BUS_EN(0)
constexpr uint32_t kUefiIntfConfig2Dsc10Bpc  = 0x00001111u; // UEFI POR BIT(8) | kIntfConfig2DscWideBus
constexpr uint32_t kIntfUnderrunStatusMask   = 0x00000501u; // DPU10_UNDERRUN(10) | RAW_UNDERRUN(8) | MASKED_UNDERRUN(0)
constexpr uint32_t kDscCompressedBytesPerPipeLine = 800u;   // 800 px * 8 bpp / 8 = 800 B/line per DSC 3:1 pipe

static constexpr uint32_t preserveIntfConfig2DscWideBus(uint32_t bootCfg2) {
    if (bootCfg2 == UINT32_MAX) return kUefiIntfConfig2Dsc10Bpc;
    return bootCfg2 | kIntfConfig2DscWideBus;
}

static constexpr uint32_t encodeIntfDscWideBusDataHctl(uint32_t hsw = kBootHsw,
                                                       uint32_t hbp = kBootHbp,
                                                       uint32_t compressedBytesPerLine = kDscCompressedBytesPerPipeLine) {
    const uint32_t start = hsw + hbp;
    const uint32_t cycles = (compressedBytesPerLine + 5u) / 6u; // 6 B/pclk when DCE_DATA_COMPRESS=1 & WIDE_BUS_EN=1
    const uint32_t end = (cycles > 0u) ? (start + cycles - 1u) : start;
    return ((end & 0xffffu) << 16) | (start & 0xffffu);
}
constexpr uint32_t kIntfDscWideBusDataHctl   = encodeIntfDscWideBusDataHctl(); // 0x00cf004a

} // namespace tb_dpu_refresh
