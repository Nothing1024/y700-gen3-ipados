// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU / SM8650P MDSS DPU clock & RPMh SVS power controller.
//
// Safely downclocks DISPCC_MDSS_MDP_CLK_SRC from UEFI's NOM (514 MHz) to SVS
// (325 MHz, OPP index 2 — +13.1% margin above 1600x2560@120Hz dual-LM 287.3 MHz
// fudge-factored pipe rate) via glitch-free Lucid OLE PLL1 parking before voting
// mmcx.lvl & mx.lvl down from NOM (256) to SVS (128). Once active, signals
// tb321fu_dpu_power_holds_mmcx() == true so Iris33 autosuspend can release its
// mmcx.lvl / MM1 NOM vote cleanly without cutting display power.
//
// Kill-switch boot-arg: `dpu-power=0` skips clock/voltage changes completely.
#include <IOKit/IOLib.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/libkern.h>
#include <pexpert/pexpert.h>
#include <stdint.h>
#include <string.h>

#include "PadPlatformLock.h"
#include "PadRpmhVote.h"
#include "QcomRpmh.h"
#include "Tb321fuDpuPower.h"
#if defined(TB321FU_IPADOS27)
#include <IOKit/IOLocks.h>
#include "Tb321fuDpuRefresh.h"
extern "C" {
extern volatile uint64_t native_legacy_gop_physical;
extern volatile uint64_t native_legacy_gop_bytes;
extern volatile uint32_t native_legacy_surfaces[14] __attribute__((weak_import));
extern bool tb321fu_display_is_asleep(void) __attribute__((weak_import));
}
#endif

namespace {

constexpr uint64_t kGccDispPhys  = 0x00127000ull;
constexpr uint64_t kGccDebugPhys = 0x00162000ull; // SM8650 GCC_DEBUG_MUX + FRQ_MEASURE_CTL
constexpr uint64_t kDispCcPhys   = 0x0af00000ull;
constexpr uint64_t kMdpVig0Phys  = 0x0ae05000ull; // MDSS_MDP SSPP_VIG_0
constexpr uint64_t kMdpVig1Phys  = 0x0ae07000ull; // MDSS_MDP SSPP_VIG_1
constexpr uint64_t kMdpCtl0Phys  = 0x0ae16000ull; // MDSS_MDP CTL_0
constexpr uint64_t kMdpIntf1Phys = 0x0ae36000ull; // MDSS_MDP INTF_1 (frame/underrun counters)
constexpr uint64_t kMdpIntf2Phys = 0x0ae37000ull; // MDSS_MDP INTF_2
constexpr uint64_t kDsi0Phys     = 0x0ae94000ull; // MDSS DSI_0
constexpr uint64_t kDsi1Phys     = 0x0ae96000ull; // MDSS DSI_1
constexpr uint64_t kSmmuCb3Phys  = 0x15083000ull; // MDSS apps_smmu CB3 (SID 0x1c00/0x1c02)
constexpr uint32_t kXoKhz        = 19200u;

constexpr uint32_t kGccDispAhb  = 0x04u;
constexpr uint32_t kCcPll0      = 0x0000u;
constexpr uint32_t kCcPll1      = 0x1000u;
constexpr uint32_t kCcMdpCbcr   = 0x800cu;
constexpr uint32_t kCcAhbCbcr   = 0x80a4u;
constexpr uint32_t kCcMdpRcg    = 0x80d8u;
constexpr uint32_t kCcGdsc      = 0x9000u;

struct MdpOpp {
    uint32_t mdpKhz;
    uint32_t vcoKhz;
    uint32_t corner;  // RPMh ARC corner (mmcx.lvl & mx.lvl)
    uint32_t mmKbps;  // MNOC MM0/MM1 peak kB/s
    uint32_t ddrKbps; // DDR MC0/SH0 display floor peak kB/s
};

constexpr unsigned kOppCount = 5u;
constexpr MdpOpp kOpps[kOppCount] = {
    {150000u,  450000u,  56u,  3000000u, 1500000u}, // 0: LOW_SVS_D1 (never used for active 120Hz)
    {200000u,  600000u,  64u,  4000000u, 2000000u}, // 1: LOW_SVS    (never used for active 120Hz)
    {325000u,  975000u, 128u,  6000000u, 2500000u}, // 2: SVS        (target active floor for 1600x2560@120Hz)
    {402000u, 1206000u, 192u,  9000000u, 3000000u}, // 3: SVS_L1
    {514000u, 1542000u, 256u, 12000000u, 4000000u}, // 4: NOM
};
constexpr unsigned kTargetOpp = 2u; // 325 MHz / SVS (128)

struct MmioWin {
    IOMemoryMap *map;
    volatile uint32_t *va;
};

static uint32_t gReady = 0;
static uint32_t gHoldsMmcx = 0;
static uint32_t gBootKhz = 0;
static uint32_t gCurKhz = 0;
static uint32_t gCurOpp = 0;
static uint32_t gActiveDdrKbps = kOpps[kTargetOpp].ddrKbps;
#if defined(TB321FU_IPADOS27)
static uint32_t gActivePanelHz = 0;
static uint32_t gRefreshMhz[2] = {0u, 0u};
static int32_t gRefreshErr = 0;
static IOLock *gStandbyLock = nullptr;
static Opd2404RpmhInfo gMmcx{};
static Opd2404RpmhInfo gMx{};
static uint32_t gAwakeMmKbps = 0u;
// Callers enforce their GPU publication policy before latching a request.
// A failed wake needs a retry without losing the previous successful floor:
// another standby may arrive before either caller runs again.
static uint32_t gDdrFloorRequested = 0u;
static uint32_t gDdrWakeRetry = 0u;
static uint32_t gInStandby = 0u;
static uint32_t gStandbyCount = 0u;
#endif
static uint32_t gMmcxIdx = 0;
static uint32_t gMxIdx = 0;
static uint32_t gDdrFloorOk = 0;
static int32_t gErr = 0;
static Opd2404RpmhInfo gMm0{};
static Opd2404RpmhInfo gMm1{};
static Opd2404RpmhInfo gMc0{};
static Opd2404RpmhInfo gSh1{};
static Opd2404RpmhInfo gSh0{};
static Opd2404RpmhInfo gAcv{};
static MmioWin gIntf1{};

static inline uint32_t rd32(volatile uint32_t *base, uint32_t off) {
    return base[off / 4u];
}
static inline void wr32(volatile uint32_t *base, uint32_t off, uint32_t val) {
    base[off / 4u] = val;
}
static inline void dsb() {
    __asm__ volatile("dsb sy" ::: "memory");
}

static MmioWin mapWinMode(uint64_t phys, size_t size, IOOptionBits cacheMode) {
    MmioWin w{};
    auto *desc = IOMemoryDescriptor::withPhysicalAddress(
        phys, size, static_cast<IODirection>(IOOptionBits(kIODirectionInOut) | IOOptionBits(kIOMemoryMapperNone)));
    if (!desc) return w;
    w.map = desc->createMappingInTask(kernel_task, 0, kIOMapAnywhere | cacheMode);
    desc->release();
    if (w.map) w.va = reinterpret_cast<volatile uint32_t *>(w.map->getVirtualAddress());
    return w;
}

static MmioWin mapWin(uint64_t phys, size_t size) {
    return mapWinMode(phys, size, kIOMapInhibitCache);
}

#if defined(TB321FU_IPADOS27)
static MmioWin mapWinCopyback(uint64_t phys, size_t size) {
    return mapWinMode(phys, size, kIOMapCopybackCache);
}

static void cleanInvalidatePoC(uintptr_t va, size_t bytes) {
    dsb();
    const uintptr_t end = (va + bytes + 31ull) & ~uintptr_t(31ull);
    for (uintptr_t cur = va & ~uintptr_t(31ull); cur < end; cur += 32ull) {
        __asm__ volatile("dc civac, %0" :: "r"(cur) : "memory");
    }
    __asm__ volatile("dsb sy\n\tisb" ::: "memory");
}
#endif

static void unmapWin(MmioWin &w) {
    if (w.map) { w.map->release(); w.map = nullptr; }
    w.va = nullptr;
}

static inline bool cbcrLive(uint32_t v) {
    return v != UINT32_MAX && (!(v & (1u << 31)) || ((v & 1u) && (v & 2u)));
}

static bool gccDispAhbLive(volatile uint32_t *gcc) {
    if (!gcc) return false;
    const uint32_t ahb = rd32(gcc, kGccDispAhb);
    return ahb != UINT32_MAX && (ahb & 1u) && !((ahb & (1u << 31)) && !(ahb & 2u));
}

static bool mdssGdscLive(volatile uint32_t *cc) {
    if (!cc) return false;
    const uint32_t cfg = rd32(cc, kCcGdsc + 0x4u);
    return cfg != UINT32_MAX && (cfg & (3u << 15)) == (1u << 16);
}

static uint32_t readLucidOleKhz(volatile uint32_t *cc, uint32_t base, uint32_t *outEvenDiv = nullptr) {
    const uint32_t mode = rd32(cc, base + 0x00u);
    const uint32_t op = rd32(cc, base + 0x04u);
    const uint32_t lVal = rd32(cc, base + 0x10u) & 0xffu;
    const uint32_t alpha = rd32(cc, base + 0x14u) & 0xffffu;
    const uint32_t user = rd32(cc, base + 0x18u);
    if (outEvenDiv) {
        const uint32_t ed = (user >> 8) & 0xfu;
        *outEvenDiv = ed ? ed : 1u;
    }
    if (!(mode & (1u << 0)) || !(mode & (1u << 2)) || !(op & 1u) || !lVal) return 0u;
    const uint64_t num = uint64_t(kXoKhz) * ((uint64_t(lVal) << 16) + alpha);
    return static_cast<uint32_t>((num + 32768ull) >> 16);
}

static uint32_t readRcgKhz(uint32_t parentKhz, uint32_t cfg) {
    if (!parentKhz) return 0u;
    const uint32_t srcDiv = cfg & 0x1fu;
    if (srcDiv <= 1u) return parentKhz;
    return static_cast<uint32_t>((uint64_t(parentKhz) * 2ull + (srcDiv + 1u) / 2u) / (srcDiv + 1u));
}

static uint32_t readMdpKhz(volatile uint32_t *gcc, volatile uint32_t *cc) {
    if (!gccDispAhbLive(gcc) || !cc) return 0u;
    const uint32_t cfg = rd32(cc, kCcMdpRcg + 0x4u);
    const uint32_t sel = (cfg >> 8) & 0x7u;
    uint32_t parentKhz = 0u, evenDiv = 1u;
    if (sel == 0u) parentKhz = kXoKhz;
    else if (sel == 1u) parentKhz = readLucidOleKhz(cc, kCcPll0);
    else if (sel == 4u) parentKhz = readLucidOleKhz(cc, kCcPll1);
    else if (sel == 6u) {
        const uint32_t vco = readLucidOleKhz(cc, kCcPll1, &evenDiv);
        parentKhz = evenDiv ? (vco / evenDiv) : vco;
    }
    return readRcgKhz(parentKhz, cfg);
}

// Measure real SM8650 GCC clock frequency in kHz via GCC_DEBUG_MUX + FRQ_MEASURE_CTL @ 0x00162000
// (4096 XO/4 ticks @ 4.8 MHz = 853 us; returns 0 if debug mux is unavailable or busy).
__attribute__((noinline))
static uint32_t measureGccDebugMuxKhz(uint32_t selector) {
    MmioWin dbg = mapWin(kGccDebugPhys, 0x1000u);
    if (!dbg.va) return 0u;
    static constexpr uint32_t kRegs[5]  = { 0x24u, 0x00u, 0x04u, 0x08u, 0x48u };
    static constexpr uint32_t kMasks[5] = { 0x3ffu, 0xfu, 1u, 1u, 0x3fffffu };
    uint32_t orig[5] = {};
    for (unsigned i = 0u; i < 5u; ++i) orig[i] = rd32(dbg.va, kRegs[i]);
    if ((orig[4] & 0x300000u) != 0u) {
        unmapWin(dbg);
        return 0u;
    }
    wr32(dbg.va, 0x24u, (orig[0] & ~0x3ffu) | (selector & 0x3ffu));
    wr32(dbg.va, 0x00u, (orig[1] & ~0xfu) | 1u); // GCC debug post-div = 2
    wr32(dbg.va, 0x04u, orig[2] | 1u);
    wr32(dbg.va, 0x08u, orig[3] | 1u);
    dsb();
    IODelay(2);
    uint32_t ctl = rd32(dbg.va, 0x48u) & ~0x300000u;
    wr32(dbg.va, 0x48u, ctl | (1u << 21));
    dsb();
    IODelay(2);
    ctl = (rd32(dbg.va, 0x48u) & ~0x3fffffu) | 0x1000u;
    wr32(dbg.va, 0x48u, ctl);
    dsb();
    wr32(dbg.va, 0x48u, ctl | (1u << 20));
    dsb();
    bool done = false;
    for (unsigned u = 0u; u < 2000u; ++u) {
        if (rd32(dbg.va, 0x4cu) & (1u << 25)) { done = true; break; }
        IODelay(2);
    }
    wr32(dbg.va, 0x48u, rd32(dbg.va, 0x48u) & ~(1u << 20));
    dsb();
    const uint32_t cnt = rd32(dbg.va, 0x4cu) & 0x1ffffffu;
    for (int i = 4; i >= 0; --i) {
        const uint32_t cur = rd32(dbg.va, kRegs[i]);
        wr32(dbg.va, kRegs[i], (cur & ~kMasks[i]) | (orig[i] & kMasks[i]));
    }
    dsb();
    unmapWin(dbg);
    if (!done) return 0u;
    return static_cast<uint32_t>((uint64_t(cnt) * 150ull + 32ull) >> 6);
}

// Measure real SM8650 DISP_CC branch clock frequency in kHz via DISP_CC_DEBUG_MUX (+0x11000,
// post_div +0xd000 = 3 [div 4], cbcr +0xd004 |= 1) -> GCC_DEBUG_MUX 0x6f (`debugcc-pineapple.c`).
__attribute__((noinline))
static uint32_t measureDispCcClockKhz(volatile uint32_t *cc, uint32_t muxSel) {
    if (!cc || !mdssGdscLive(cc)) return 0u;
    const uint32_t svMux  = rd32(cc, 0x11000u);
    const uint32_t svDiv  = rd32(cc, 0x0d000u);
    const uint32_t svCbcr = rd32(cc, 0x0d004u);
    wr32(cc, 0x11000u, (svMux & ~0x1ffu) | (muxSel & 0x1ffu));
    wr32(cc, 0x0d000u, (svDiv & ~0xfu) | 3u); // post_div_val = 4
    wr32(cc, 0x0d004u, svCbcr | 1u);
    dsb();
    IODelay(5);
    const uint32_t m = measureGccDebugMuxKhz(0x6fu);
    wr32(cc, 0x0d004u, svCbcr);
    wr32(cc, 0x0d000u, svDiv);
    wr32(cc, 0x11000u, svMux);
    dsb();
    return m * 4u;
}

static uint32_t readHardwareOrShadowMdpKhz(volatile uint32_t *gcc, volatile uint32_t *cc) {
    if (!gccDispAhbLive(gcc) || !cc) return 0u;
    const uint32_t measKhz = measureDispCcClockKhz(cc, 0x11u); // 0x11 = disp_cc_mdss_mdp_clk
    return (measKhz != 0u) ? measKhz : readMdpKhz(gcc, cc);
}

static void pllSeedColdRegs(volatile uint32_t *cc, uint32_t pll, uint32_t lReg, uint32_t alpha) {
    wr32(cc, pll + 0x10u, lReg);
    wr32(cc, pll + 0x14u, alpha);
    wr32(cc, pll + 0x20u, 0x20485699u); // CONFIG_CTL
    wr32(cc, pll + 0x24u, 0x00182261u); // CONFIG_CTL_U
    wr32(cc, pll + 0x28u, 0x82aa299cu); // CONFIG_CTL_U1
    wr32(cc, pll + 0x2cu, 0x00000000u); // TEST_CTL
    wr32(cc, pll + 0x30u, 0x00000003u); // TEST_CTL_U
    wr32(cc, pll + 0x34u, 0x00009000u); // TEST_CTL_U1
    wr32(cc, pll + 0x38u, 0x00000034u); // TEST_CTL_U2
    wr32(cc, pll + 0x1cu, 0x00000005u); // USER_CTL_U
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) & ~1u); // OUTCTRL = 0
    wr32(cc, pll + 0x04u, 0u);                          // STANDBY
    dsb();
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) | 4u);  // RESET_N = 1 (latches L/ALPHA on 0->1)
    dsb();
}

static bool pllConfigure(volatile uint32_t *cc, uint32_t pll, uint32_t vcoKhz) {
    const uint32_t origMode = rd32(cc, pll + 0x00u);
    const uint32_t origL    = rd32(cc, pll + 0x10u);
    const uint32_t lVal     = vcoKhz / kXoKhz;
    const uint32_t rem      = vcoKhz % kXoKhz;
    const uint32_t alpha    = static_cast<uint32_t>(((uint64_t(rem) << 16) / kXoKhz) & 0xffffu);
    const uint32_t calBits  = ((origL & 0xffff0000u) != 0u && origL != UINT32_MAX)
                                  ? (origL & 0xffff0000u)
                                  : ((0x44u << 16) | (0x44u << 24));
    const uint32_t newLReg  = calBits | (lVal & 0xffffu);

    if (origMode == UINT32_MAX) return false;
    if ((origMode & 4u) == 0u) {
        pllSeedColdRegs(cc, pll, newLReg, alpha);
        return true;
    }

    // SM8650 Lucid OLE dynamic rate update (`alpha_pll_lucid_evo_set_rate` in `clk-alpha-pll.c`):
    // When PLL_RESET_N (bit 2) == 1 in STANDBY, preserve calibrated CAL_L[31:16], write new L/ALPHA,
    // and strobe LUCID_5LPE_PLL_LATCH_INPUT (bit 14) until LUCID_5LPE_ALPHA_PLL_ACK_LATCH (bit 13) asserts.
    wr32(cc, pll + 0x00u, origMode & ~(1u | (1u << 14))); // OUTCTRL = 0, LATCH_INPUT = 0
    wr32(cc, pll + 0x04u, 0u);                            // STANDBY
    dsb();
    wr32(cc, pll + 0x10u, newLReg);
    wr32(cc, pll + 0x14u, alpha);
    dsb();
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) | (1u << 14)); // LATCH_INPUT = 1
    dsb();
    IODelay(2); // wait >= 2 XO reference cycles (~104 ns)
    bool latched = false;
    for (unsigned i = 0u; i < 500u; ++i) {
        if (rd32(cc, pll + 0x00u) & (1u << 13)) { latched = true; break; } // ACK_LATCH
        IODelay(1);
    }
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) & ~(1u << 14)); // LATCH_INPUT = 0
    dsb();
    IODelay(2);
    if (!latched) {
        // Fallback: assert reset (RESET_N = 0 -> 1) while parked in STANDBY so L/ALPHA latch on reset exit.
        wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) & ~(1u | 4u | (1u << 14)));
        dsb();
        IODelay(10);
        pllSeedColdRegs(cc, pll, newLReg, alpha);
    }
    return true;
}

static bool pllEnable(volatile uint32_t *cc, uint32_t pll) {
    const uint32_t mode = rd32(cc, pll + 0x00u);
    if ((rd32(cc, pll + 0x04u) & 1u) && (mode & 1u) && (mode & (1u << 31))) return true;
    wr32(cc, pll + 0x00u, mode | 4u); // RESET_N = 1
    wr32(cc, pll + 0x04u, 1u);        // RUN
    dsb();
    bool locked = false;
    for (unsigned i = 0; i < 2000u; ++i) {
        if (rd32(cc, pll + 0x00u) & (1u << 31)) { locked = true; break; }
        IODelay(2);
    }
    if (!locked) return false;
    wr32(cc, pll + 0x18u, rd32(cc, pll + 0x18u) | 1u); // PLL_OUT_MAIN
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) | 1u); // OUTCTRL = 1
    dsb();
    return true;
}

static void pllDisable(volatile uint32_t *cc, uint32_t pll) {
    wr32(cc, pll + 0x00u, rd32(cc, pll + 0x00u) & ~1u); // OUTCTRL = 0
    dsb();
    IODelay(1);
    wr32(cc, pll + 0x18u, rd32(cc, pll + 0x18u) & ~7u);
    wr32(cc, pll + 0x04u, 0u);                          // STANDBY
    dsb();
}

static bool rcgSet(volatile uint32_t *cc, uint32_t rcg, uint32_t cfg) {
    constexpr uint32_t kCfgMask = 0x1fu | (7u << 8) | (3u << 12);
    wr32(cc, rcg, rd32(cc, rcg) | 2u); // CMD_ROOT_EN
    dsb();
    bool ok = false;
    for (unsigned i = 0; i < 500u; ++i) {
        if (!(rd32(cc, rcg) & (1u << 31))) { ok = true; break; }
        IODelay(2);
    }
    if (ok) {
        wr32(cc, rcg + 0x04u, (rd32(cc, rcg + 0x04u) & ~kCfgMask) | (cfg & kCfgMask));
        wr32(cc, rcg, rd32(cc, rcg) | 1u); // CMD_UPDATE
        dsb();
        ok = false;
        for (unsigned i = 0; i < 500u; ++i) {
            if (!(rd32(cc, rcg) & 1u)) { ok = true; break; }
            IODelay(2);
        }
    }
    wr32(cc, rcg, rd32(cc, rcg) & ~2u);
    dsb();
    return ok;
}

static unsigned oppIndexForKhz(uint32_t khz) {
    for (unsigned i = 0; i < kOppCount; ++i) {
        if (khz <= kOpps[i].mdpKhz + 1000u) return i;
    }
    return kOppCount - 1u;
}

#if defined(TB321FU_IPADOS27)
// Submit display BCM bandwidth vote on MDSS `disp_rsc` (`0x0af20000`, `qcom,tcs-offset = 0x1c00`,
// `disp_bcm_voter` WAKE/AMC TCS = 1) so `MASTER_MDP_DISP` (`mmss_noc` `MM0`/`MM1` & `mc_virt`
// `MC0`/`SH0`/`ACV`) scales on the dedicated Display RSC DRV0 as well as `apps_rsc` DRV2.
__attribute__((noinline))
static bool voteDispRscBcm(const uint32_t *addrs, const uint32_t *vals, unsigned count) {
    if (!addrs || !vals || !count || count > 4u) return false;
    MmioWin gcc = mapWin(kGccDispPhys, 0x1000u);
    MmioWin cc = mapWin(kDispCcPhys, 0x20000u);
    bool ok = false;
    if (gcc.va && cc.va && gccDispAhbLive(gcc.va) && mdssGdscLive(cc.va)) {
        const uint32_t nonGdsc = rd32(cc.va, tb_dpu_refresh::kDispCcRsccNonGdscAhbCbcrOff);
        if (nonGdsc != UINT32_MAX && !(nonGdsc & 1u)) {
            wr32(cc.va, tb_dpu_refresh::kDispCcRsccNonGdscAhbCbcrOff, nonGdsc | 1u);
        }
        const uint32_t vsCbcr = rd32(cc.va, tb_dpu_refresh::kDispCcRsccVsyncCbcrOff);
        if (vsCbcr != UINT32_MAX && !(vsCbcr & 1u)) {
            wr32(cc.va, tb_dpu_refresh::kDispCcRsccVsyncCbcrOff, vsCbcr | 1u);
        }
        const uint32_t ahbCbcr = rd32(cc.va, tb_dpu_refresh::kDispCcRsccAhbCbcrOff);
        if (ahbCbcr != UINT32_MAX && !(ahbCbcr & 1u)) {
            wr32(cc.va, tb_dpu_refresh::kDispCcRsccAhbCbcrOff, ahbCbcr | 1u);
        }
        dsb();
        bool rsccLive = false;
        for (unsigned u = 0; u < 100u; ++u) {
            if (cbcrLive(rd32(cc.va, tb_dpu_refresh::kDispCcRsccAhbCbcrOff))) {
                rsccLive = true;
                break;
            }
            IODelay(2);
        }
        if (rsccLive) {
            MmioWin rscW = mapWin(tb_dpu_refresh::kDispRscPhys, 0x4000u);
            if (rscW.va) {
                const uint32_t drvId = rd32(rscW.va, 0u);
                if (((drvId >> 16) & 0xffu) == 3u) {
                    const QcomRscLayout layout = qcom_rsc_layout(drvId);
                    const uint32_t tcsBase = tb_dpu_refresh::kDispRscTcsOff;
                    const unsigned tcsIdx = tb_dpu_refresh::kDispRscWakeAmcTcs;
                    const uint32_t bit = 1u << tcsIdx;
                    const uint32_t tcs0 = tcsBase;
                    const uint32_t own = tcsBase + tcsIdx * layout.tcs_stride;

                    PadPlatformGuard guard(PadPlatformResource::Rpmh);
                    if (guard) {
                        const uint32_t svTcs1En = rd32(rscW.va, own + layout.cmd_enable);
                        static uint32_t svMsg[4], svAddr[4], svData[4];
                        const uint32_t svWait = rd32(rscW.va, own + layout.wait_for_cmpl);
                        for (unsigned c = 0; c < 4u; ++c) {
                            const uint32_t co = own + c * layout.cmd_stride;
                            svMsg[c]  = rd32(rscW.va, co + layout.cmd_msgid);
                            svAddr[c] = rd32(rscW.va, co + layout.cmd_addr);
                            svData[c] = rd32(rscW.va, co + layout.cmd_data);
                            if (svTcs1En & (1u << c)) {
                                for (unsigned k = 0; k < count; ++k) {
                                    if (svAddr[c] == addrs[k]) svData[c] = vals[k];
                                }
                            }
                        }

                        if (rd32(rscW.va, own + layout.status) == 1u) {
                            static QcomRpmhWrite ops[32];
                            unsigned n = qcom_rpmh_active_request(&layout, tcsIdx, addrs, vals, count, ops, 32u);
                            if (n) {
                                for (unsigned i = 0; i < n; ++i) {
                                    wr32(rscW.va, tcsBase + ops[i].offset, ops[i].value);
                                }
                                dsb();
                                constexpr uint32_t kCmdDone = (1u << 16) | (1u << 8);
                                for (unsigned i = 0; i < 3000u; ++i) {
                                    bool allDone = (rd32(rscW.va, own + layout.status) == 1u);
                                    for (unsigned c = 0; c < count && allDone; ++c) {
                                        if ((rd32(rscW.va, own + 0x40u + c * layout.cmd_stride) & kCmdDone) != kCmdDone)
                                            allDone = false;
                                    }
                                    if (allDone) { ok = true; break; }
                                    IODelay(10);
                                }
                                wr32(rscW.va, own + layout.control, 1u << 16);
                                n = qcom_rpmh_finish(&layout, tcsIdx, ops, 32u);
                                for (unsigned i = 0; i < n; ++i) {
                                    wr32(rscW.va, tcsBase + ops[i].offset, ops[i].value);
                                }
                                wr32(rscW.va, own + layout.wait_for_cmpl, 0u);
                                wr32(rscW.va, tcsBase + layout.irq_clear, bit);
                                if (svTcs1En != 0u) {
                                    for (unsigned c = 0; c < 4u; ++c) {
                                        const uint32_t co = own + c * layout.cmd_stride;
                                        wr32(rscW.va, co + layout.cmd_msgid, svMsg[c]);
                                        wr32(rscW.va, co + layout.cmd_addr,  svAddr[c]);
                                        wr32(rscW.va, co + layout.cmd_data,  svData[c]);
                                    }
                                    wr32(rscW.va, own + layout.wait_for_cmpl, svWait);
                                    wr32(rscW.va, own + layout.cmd_enable, svTcs1En);
                                }
                                dsb();
                            }
                        }
                        (void)tcs0;
                    }
                }
            }
            unmapWin(rscW);
        }
    }
    unmapWin(cc);
    unmapWin(gcc);
    return ok;
}
#endif

static bool voteDpuRpmh(const Opd2404RpmhInfo &mmcx, const Opd2404RpmhInfo &mx,
                        const Opd2404RpmhInfo &mm0, const Opd2404RpmhInfo &mm1,
                        unsigned oppIdx, uint32_t mmKbps,
                        uint32_t *outMmcxIdx = nullptr, uint32_t *outMxIdx = nullptr) {
    const MdpOpp &o = kOpps[oppIdx];
    const uint32_t effMm = mmKbps ? mmKbps : o.mmKbps;
    const uint32_t mmcxIdx = opd2404_rpmh_arc_index(&mmcx, o.corner);
    const uint32_t mxIdx = opd2404_rpmh_arc_index(&mx, o.corner);
    Opd2404RpmhInfo cx{};
    uint32_t arcAddrs[3] = { mmcx.address, mx.address, 0u };
    uint32_t arcVals[3]  = { mmcxIdx, mxIdx, 0u };
    unsigned arcCount = 2u;
    if (opd2404_rpmh_lookup("cx.lvl", &cx) && cx.address != 0u) {
        arcAddrs[arcCount] = cx.address;
        arcVals[arcCount]  = opd2404_rpmh_arc_index(&cx, o.corner);
        ++arcCount;
    }
    if (!opd2404_rpmh_send(OPD2404_RPMH_CLIENT_DPU, arcAddrs, arcVals, arcCount)) {
        return false;
    }

    // SM8650 MNOC HF VCD-4 BCMs (`MM0`/`MM1`, unit=2.35 MB/s, width=64B, vcd=4) span 2x32B channels
    // (busWidth=32). Submit ALL VCD-4 BCMs in exact cmd-db table order (matching Nt01DdrLease VCD-1
    // ordering) with COMMIT asserted so VCD-4 (`MMSS_NOC` + `gcc_disp_hf_axi_clk`) commits cleanly,
    // and mirror the BCM vote onto MDSS `disp_rsc` (`disp_bcm_voter`) as well as `apps_rsc` DRV2.
#if defined(TB321FU_IPADOS27)
    const uint32_t mmChBusW = tb_dpu_refresh::kRpmhMnocChannelBusWidth;
#else
    const uint32_t mmChBusW = 32u;
#endif
    Opd2404RpmhInfo vcdBcms[4] = {};
    unsigned vcdCount = opd2404_rpmh_lookup_vcd_bcms(mm0.vcd, vcdBcms, 4u);
    if (vcdCount < 2u || vcdCount > 4u) {
        vcdBcms[0] = mm0;
        vcdBcms[1] = mm1;
        vcdCount = 2u;
    }
    uint32_t bcmAddrs[4] = {};
    uint32_t bcmVals[4]  = {};
    for (unsigned i = 0; i < vcdCount; ++i) {
        const Opd2404RpmhInfo &b = vcdBcms[i];
        bcmAddrs[i] = b.address;
        if (b.address == mm0.address || b.address == mm1.address) {
            const uint32_t chDiv = (b.width == 64u) ? 2u : 1u;
            const uint32_t ibCh = effMm / chDiv;
#if defined(TB321FU_IPADOS27)
            const uint32_t abCh = tb_dpu_refresh::mnocAbKbpsForChannel(effMm, ibCh);
#else
            const uint32_t abCh = ibCh / 2u;
#endif
            const uint32_t busW = (b.width == 64u) ? mmChBusW : uint32_t(b.width ? b.width : 64u);
            bcmVals[i] = opd2404_rpmh_encode_bcm(&b, abCh, ibCh, busW, true);
        } else {
            const bool isLast = (i + 1u == vcdCount);
            bcmVals[i] = (isLast ? (1u << 30) : 0u) | (1u << 29) | 1u;
        }
    }
    const bool ok = opd2404_rpmh_send(OPD2404_RPMH_CLIENT_DPU, bcmAddrs, bcmVals, vcdCount);
#if defined(TB321FU_IPADOS27)
    (void)voteDispRscBcm(bcmAddrs, bcmVals, vcdCount);
#endif
    if (ok) {
        if (outMmcxIdx) *outMmcxIdx = mmcxIdx;
        if (outMxIdx) *outMxIdx = mxIdx;
    }
    return ok;
}

#if defined(TB321FU_IPADOS27)
static uint64_t cntpctNow() {
    uint64_t v = 0;
    __asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(v) :: "memory");
    return v;
}

static uint64_t cntfrqNow() {
    uint64_t f = 0;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
    return f;
}

__attribute__((noinline))
static void captureBootSnapshot(volatile uint32_t *dsi[2], volatile uint32_t *intf[2],
                                volatile uint32_t *ctl, uint32_t verifiedMdpKhz,
                                tb_dpu_refresh::BootSnapshot &out) {
    out = {};
    out.ctlActive = rd32(ctl, 0x0f4u);
    out.mdpKhz = verifiedMdpKhz;
    for (unsigned i = 0; i < 2u; ++i) {
        auto &l = out.link[i];
        l.dsiTotal = rd32(dsi[i], 0x02cu);
        l.dsiDbMode = rd32(dsi[i], 0x1e8u);
        l.intfCfg = rd32(intf[i], 0x004u);
        l.hsync = rd32(intf[i], 0x008u);
        l.period = rd32(intf[i], 0x00cu);
        l.vpw = rd32(intf[i], 0x014u);
        l.vStart = rd32(intf[i], 0x01cu);
        l.vEnd = rd32(intf[i], 0x024u);
        l.activeVStart = rd32(intf[i], 0x02cu);
        l.activeVEnd = rd32(intf[i], 0x034u);
        l.displayHctl = rd32(intf[i], 0x03cu);
        l.activeHctl = rd32(intf[i], 0x040u);
        l.progFetch = rd32(intf[i], 0x170u);
        l.intfStatus = rd32(intf[i], 0x26cu);
    }
}

static void alignToFrameEdge(volatile uint32_t *intf0) {
    const uint32_t fc0 = rd32(intf0, 0x0acu);
    for (unsigned u = 0; u < 240u; ++u) {
        if (rd32(intf0, 0x0acu) != fc0) break;
        IODelay(50);
    }
}

struct SavedVigQos {
    tb_dpu_refresh::SsppLinearQos pipe[2];
    uint32_t ts[2];
    uint32_t tsPrefill[2];
    uint32_t sysCache[2];
    uint32_t uidle[2];
};

struct SavedVbifRt {
    bool valid;
    uint32_t rdLim0;
    uint32_t rdLim1;
    uint32_t outRdLim0;
    uint32_t maxBurst;
    uint32_t arbCtl;
    uint32_t aoooEn;
    uint32_t memType0;
    uint32_t memType1;
    uint32_t ashared;
    uint32_t ainnershared;
    uint32_t remapLo[tb_dpu_refresh::kVbifQosRemapHalfLevels];
    uint32_t remapHi[tb_dpu_refresh::kVbifQosRemapHalfLevels];
};

__attribute__((noinline))
static void applyVbifRtForVig(volatile uint32_t *vbif, SavedVbifRt *outSaved = nullptr) {
    if (!vbif) {
        if (outSaved) outSaved->valid = false;
        return;
    }
    const uint32_t lim0    = rd32(vbif, tb_dpu_refresh::kVbifInRdLimConf0Off);
    const uint32_t lim1    = rd32(vbif, tb_dpu_refresh::kVbifInRdLimConf1Off);
    const uint32_t outLim0 = rd32(vbif, tb_dpu_refresh::kVbifOutRdLimConf0Off);
    const uint32_t mBurst  = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAmaxburstOff);
    const uint32_t arbCtl  = rd32(vbif, tb_dpu_refresh::kVbifArbCtlOff);
    const uint32_t aoooEn  = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAoooEnOff);
    const uint32_t mt0     = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype0Off);
    const uint32_t mt1     = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype1Off);
    const uint32_t ashared = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAsharedOff);
    const uint32_t ainner  = rd32(vbif, tb_dpu_refresh::kVbifOutAxiAinnersharedOff);
    if (outSaved) {
        outSaved->valid        = true;
        outSaved->rdLim0       = lim0;
        outSaved->rdLim1       = lim1;
        outSaved->outRdLim0    = outLim0;
        outSaved->maxBurst     = mBurst;
        outSaved->arbCtl       = arbCtl;
        outSaved->aoooEn       = aoooEn;
        outSaved->memType0     = mt0;
        outSaved->memType1     = mt1;
        outSaved->ashared      = ashared;
        outSaved->ainnershared = ainner;
        for (unsigned lvl = 0u; lvl < tb_dpu_refresh::kVbifQosRemapHalfLevels; ++lvl) {
            outSaved->remapLo[lvl] = rd32(vbif, tb_dpu_refresh::vbifQosRemapOffset(lvl, 0u));
            outSaved->remapHi[lvl] = rd32(vbif, tb_dpu_refresh::vbifQosRemapOffset(lvl + 8u, 0u));
        }
    }
    wr32(vbif, tb_dpu_refresh::kVbifInRdLimConf0Off, tb_dpu_refresh::encodeVbifOtRdLimitLowByte(lim0));
    wr32(vbif, tb_dpu_refresh::kVbifInRdLimConf1Off, tb_dpu_refresh::encodeVbifOtRdLimitLowByte(lim1));
    wr32(vbif, tb_dpu_refresh::kVbifOutRdLimConf0Off, tb_dpu_refresh::encodeVbifOutOtRdLimit(outLim0));
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmaxburstOff, tb_dpu_refresh::kVbifOutAxiAmaxburst256B);
    wr32(vbif, tb_dpu_refresh::kVbifArbCtlOff, (arbCtl & ~0x30u) | tb_dpu_refresh::kVbifArbCtlRoundRobin);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAoooEnOff, aoooEn | tb_dpu_refresh::kVbifOutAxiAoooEnMask);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype0Off, tb_dpu_refresh::kVbifAxiAmemtypeCacheable);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype1Off, tb_dpu_refresh::kVbifAxiAmemtypeCacheable);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAsharedOff, tb_dpu_refresh::kVbifDisableShareable0);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAinnersharedOff, tb_dpu_refresh::kVbifDisableShareable1);
    for (unsigned lvl = 0u; lvl < tb_dpu_refresh::kVbifQosRemapHalfLevels; ++lvl) {
        const uint32_t loOff = tb_dpu_refresh::vbifQosRemapOffset(lvl, 0u);
        const uint32_t hiOff = tb_dpu_refresh::vbifQosRemapOffset(lvl + 8u, 0u);
        wr32(vbif, loOff, tb_dpu_refresh::encodeVbifVig01RtQosRemap(rd32(vbif, loOff), lvl));
        wr32(vbif, hiOff, tb_dpu_refresh::encodeVbifVig01RtQosRemap(rd32(vbif, hiOff), lvl));
    }
    dsb();
}

__attribute__((noinline))
static void restoreVbifRt(volatile uint32_t *vbif, const SavedVbifRt &saved) {
    if (!vbif || !saved.valid) return;
    wr32(vbif, tb_dpu_refresh::kVbifInRdLimConf0Off, saved.rdLim0);
    wr32(vbif, tb_dpu_refresh::kVbifInRdLimConf1Off, saved.rdLim1);
    wr32(vbif, tb_dpu_refresh::kVbifOutRdLimConf0Off, saved.outRdLim0);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmaxburstOff, saved.maxBurst);
    wr32(vbif, tb_dpu_refresh::kVbifArbCtlOff, saved.arbCtl);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAoooEnOff, saved.aoooEn);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype0Off, saved.memType0);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAmemtype1Off, saved.memType1);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAsharedOff, saved.ashared);
    wr32(vbif, tb_dpu_refresh::kVbifOutAxiAinnersharedOff, saved.ainnershared);
    for (unsigned lvl = 0u; lvl < tb_dpu_refresh::kVbifQosRemapHalfLevels; ++lvl) {
        wr32(vbif, tb_dpu_refresh::vbifQosRemapOffset(lvl, 0u), saved.remapLo[lvl]);
        wr32(vbif, tb_dpu_refresh::vbifQosRemapOffset(lvl + 8u, 0u), saved.remapHi[lvl]);
    }
    dsb();
}

__attribute__((noinline))
static void captureVigQos(volatile uint32_t *vig[2], SavedVigQos &out) {
    for (unsigned i = 0; i < 2u; ++i) {
        out.pipe[i].fetchCfg  = rd32(vig[i], 0x048u);
        out.pipe[i].dangerLut = rd32(vig[i], 0x060u);
        out.pipe[i].safeLut   = rd32(vig[i], 0x064u);
        out.pipe[i].qosCtrl   = rd32(vig[i], 0x06cu);
        out.pipe[i].creqLut0  = rd32(vig[i], 0x074u);
        out.pipe[i].creqLut1  = rd32(vig[i], 0x078u);
        out.pipe[i].cdpCntl   = rd32(vig[i], 0x134u);
        out.ts[i]             = rd32(vig[i], 0x130u);
        out.tsPrefill[i]      = rd32(vig[i], 0x150u);
        out.sysCache[i]       = rd32(vig[i], 0x1bcu);
        out.uidle[i]          = rd32(vig[i], 0x1f0u);
    }
}

__attribute__((noinline))
static void writeVigQos(volatile uint32_t *vig[2], const tb_dpu_refresh::SsppLinearQos &q) {
    for (unsigned i = 0; i < 2u; ++i) {
        wr32(vig[i], 0x048u, q.fetchCfg);
        wr32(vig[i], 0x060u, q.dangerLut);
        wr32(vig[i], 0x064u, q.safeLut);
        wr32(vig[i], 0x074u, q.creqLut0);
        wr32(vig[i], 0x078u, q.creqLut1);
        wr32(vig[i], 0x06cu, q.qosCtrl);
        wr32(vig[i], 0x130u, 0u);
        wr32(vig[i], 0x150u, 0u);
        wr32(vig[i], 0x134u, q.cdpCntl);
        wr32(vig[i], 0x1bcu, rd32(vig[i], 0x1bcu) & ~tb_dpu_refresh::kSsppSysCacheEnBit);
        wr32(vig[i], 0x1f0u, rd32(vig[i], 0x1f0u) | tb_dpu_refresh::kSsppUidleDisableBit);
    }
}

__attribute__((noinline))
static void restoreVigQos(volatile uint32_t *vig[2], const SavedVigQos &saved) {
    for (unsigned i = 0; i < 2u; ++i) {
        wr32(vig[i], 0x048u, saved.pipe[i].fetchCfg);
        wr32(vig[i], 0x060u, saved.pipe[i].dangerLut);
        wr32(vig[i], 0x064u, saved.pipe[i].safeLut);
        wr32(vig[i], 0x074u, saved.pipe[i].creqLut0);
        wr32(vig[i], 0x078u, saved.pipe[i].creqLut1);
        wr32(vig[i], 0x06cu, saved.pipe[i].qosCtrl);
        wr32(vig[i], 0x130u, saved.ts[i]);
        wr32(vig[i], 0x150u, saved.tsPrefill[i]);
        wr32(vig[i], 0x134u, saved.pipe[i].cdpCntl);
        wr32(vig[i], 0x1bcu, saved.sysCache[i]);
        wr32(vig[i], 0x1f0u, saved.uidle[i]);
    }
}

__attribute__((noinline))
static bool stageDmaScratchWords(unsigned hz, bool *outVerified = nullptr) {
    if (outVerified) *outVerified = false;
    uint32_t cb3Sctlr = 0xffffffffu;
    uint32_t cb3Fsr   = 0xffffffffu;
    MmioWin cb3 = mapWin(kSmmuCb3Phys, 0x1000u);
    if (cb3.va) {
        cb3Sctlr = rd32(cb3.va, 0x000u);
        cb3Fsr   = rd32(cb3.va, 0x058u);
        unmapWin(cb3);
    }
    uint64_t gopPhys  = native_legacy_gop_physical;
    uint64_t gopBytes = native_legacy_gop_bytes;
    static PE_Video bootVideo;
    bzero(&bootVideo, sizeof(bootVideo));
    if (gopPhys == 0ull && PE_current_console(&bootVideo) == 0 &&
        bootVideo.v_baseAddr != 0ull && bootVideo.v_rowBytes != 0u && bootVideo.v_height != 0u) {
        gopPhys  = bootVideo.v_baseAddr;
        gopBytes = uint64_t(bootVideo.v_rowBytes) * uint64_t(bootVideo.v_height);
    }
    if (!tb_dpu_refresh::canUseCmdDmaScratch(cb3Sctlr, cb3Fsr, gopPhys, gopBytes)) {
        return false;
    }
    static uint32_t dmaWords[tb_dpu_refresh::kDfpsDmaWordCount];
    if (!tb_dpu_refresh::buildNt36523FpsSwitchDmaWords(hz, dmaWords)) {
        return false;
    }
    // Display_Reserved (0xd5100000..0xd7c00000) is zero-initialized by XBL/UEFI via Write-Back
    // Cacheable mappings while APPS_SMMU CB3 reads stage-1 pages non-coherently (SH=0, MAIR=0x44).
    // Stage through a Copyback mapping, clean+invalidate 2 full 64B cache lines to PoC (msm_gem_sync
    // equivalent), then verify all 18 dwords directly from physical DRAM via kIOMapInhibitCache.
    MmioWin scratchWb = mapWinCopyback(tb_dpu_refresh::kDfpsCmdDmaScratchPhys, 0x1000u);
    if (!scratchWb.va) return false;
    for (unsigned w = 0; w < 32u; ++w) {
        wr32(scratchWb.va, w * 4u,
             (w < tb_dpu_refresh::kDfpsDmaWordCount) ? dmaWords[w] : 0u);
    }
    cleanInvalidatePoC(reinterpret_cast<uintptr_t>(scratchWb.va), 128u);
    unmapWin(scratchWb);

    MmioWin scratchNc = mapWin(tb_dpu_refresh::kDfpsCmdDmaScratchPhys, 0x1000u);
    if (!scratchNc.va) return false;
    dsb();
    const bool verified = tb_dpu_refresh::verifyDmaScratchWords(dmaWords, scratchNc.va);
    unmapWin(scratchNc);
    if (!verified) return false;
    if (outVerified) *outVerified = true;
    return true;
}

__attribute__((noinline))
static bool triggerDualDsiCmdDma(volatile uint32_t *dsi[2], volatile uint32_t *intf0) {
    for (unsigned attempt = 0; attempt < 240u; ++attempt) {
        const uint32_t preLine = rd32(intf0, 0x0b0u) & 0xffffu;
        if (!tb_dpu_refresh::isSafeCmdDmaTriggerLine(preLine)) {
            IODelay(40);
            continue;
        }
        uint64_t daif = 0ull;
        __asm__ volatile("mrs %0, daif\n\tmsr daifset, #0x2\n\tisb" : "=r"(daif) :: "memory");
        const uint32_t curLine = rd32(intf0, 0x0b0u) & 0xffffu;
        bool armed = false;
        if (tb_dpu_refresh::isSafeCmdDmaTriggerLine(curLine)) {
            // Arm both lockstep controllers atomically outside [2773, 2850] in independent SW-trigger mode.
            wr32(dsi[0], 0x090u, 1u);
            wr32(dsi[1], 0x090u, 1u);
            dsb();
            armed = true;
        }
        __asm__ volatile("msr daif, %0\n\tisb" :: "r"(daif) : "memory");
        if (armed) return true;
        IODelay(40);
    }
    uint64_t daif = 0ull;
    __asm__ volatile("mrs %0, daif\n\tmsr daifset, #0x2\n\tisb" : "=r"(daif) :: "memory");
    wr32(dsi[0], 0x090u, 1u);
    wr32(dsi[1], 0x090u, 1u);
    dsb();
    __asm__ volatile("msr daif, %0\n\tisb" :: "r"(daif) : "memory");
    return false;
}

__attribute__((noinline))
static bool waitDsiCmdWireIdle(volatile uint32_t *dsi[2]) {
    bool idle = false;
    for (unsigned u = 0; u < 240u; ++u) {
        if (tb_dpu_refresh::isDsiCmdEngineIdle(rd32(dsi[0], 0x008u), rd32(dsi[1], 0x008u))) {
            idle = true;
            break;
        }
        IODelay(25);
    }
    // Match/exceed msm_drm.ko ISR->worker cleanup margin (~78 us) so all 9 HS packets + EoT + LP11
    // BLLP turnaround finish on the 3-trio C-PHY wire before CMD_MODE_EN is cleared.
    IODelay(150);
    return idle && tb_dpu_refresh::isDsiCmdEngineIdle(rd32(dsi[0], 0x008u), rd32(dsi[1], 0x008u));
}

__attribute__((noinline))
static bool sendNt36523FpsSwitchCmd(volatile uint32_t *dsi[2], volatile uint32_t *intf0,
                                    unsigned hz, bool useCmdDma, bool scratchVerified,
                                    bool runFifoBursts) {
    static uint32_t origCtrl[2], origDmaCtrl[2], origTpg[2];
    for (unsigned i = 0; i < 2u; ++i) {
        origCtrl[i]    = rd32(dsi[i], 0x004u);
        origDmaCtrl[i] = rd32(dsi[i], 0x03cu);
        origTpg[i]     = rd32(dsi[i], 0x15cu);
        // Unconditionally normalize DSI command engine registers to stock `reg_165.txt`,
        // clearing UEFI StockDisplayDxe's +0x044 = 0x00013c2c (BIT(16) INSERT_DCS_COMMAND = 1).
        wr32(dsi[i], 0x040u, tb_dpu_refresh::kDsiCmdMdpCtrl);
        wr32(dsi[i], 0x044u, tb_dpu_refresh::kDsiCmdMdpDcsCtrl);
        wr32(dsi[i], 0x058u, tb_dpu_refresh::kDsiCmdInterleave);
        wr32(dsi[i], 0x1b8u, tb_dpu_refresh::kDsiCmdMdpCtrl2);
        const uint32_t prevAck = rd32(dsi[i], 0x108u);
        if (prevAck != 0u) wr32(dsi[i], 0x108u, prevAck); // clear stale DSI_ACK_ERR_STATUS
        wr32(dsi[i], 0x004u, origCtrl[i] | 0x4u);         // CMD_MODE_EN alongside VIDEO_MODE_EN
        wr32(dsi[i], 0x084u, tb_dpu_refresh::kDsiTrigCtrlSwIndependent);
        wr32(dsi[i], 0x104u, 0u);
        wr32(dsi[i], 0x100u, 0x10000000u |
                             (tb_dpu_refresh::kDfpsSwitchScheduleLine & 0xffffu));
    }
    dsb();

    uint32_t okMask = 0u, lastErr0 = 0u, lastErr1 = 0u;
    bool allOk = true;
    bool safeWin = true;
    bool wireIdle = true;

    if (runFifoBursts) {
        // UEFI StockDisplayDxe-proven MMIO TPG_DMA_FIFO_MODE (+0x15c |= 0x30006, +0x17c FIFO,
        // independent HS Embedded +0x03c = 0x10000000, zero AXI/SMMU/MDP-split-broadcast dependency)
        // delivering all 13 `power-on-command` packets in 3 even-dword <=40B VFP bursts.
        static tb_dpu_refresh::DfpsFifoBurst bursts[tb_dpu_refresh::kDfpsSwitchBurstCount];
        if (!tb_dpu_refresh::buildNt36523FpsSwitchBursts(hz, bursts)) {
            allOk = false;
        }
        for (unsigned b = 0; allOk && b < tb_dpu_refresh::kDfpsSwitchBurstCount; ++b) {
            const auto &burst = bursts[b];
            for (unsigned i = 0; i < 2u; ++i) {
                wr32(dsi[i], 0x110u, (rd32(dsi[i], 0x110u) & 0xeefffffeu) | 0x21u);
                wr32(dsi[i], 0x15cu, (origTpg[i] & ~0x30006u) | 0x00030006u); // TPG_DMA_FIFO_MODE
                for (unsigned k = 0; k < burst.wordCount; ++k) {
                    wr32(dsi[i], 0x17cu, burst.words[k]);
                }
                if (burst.wordCount & 1u) {
                    wr32(dsi[i], 0x17cu, 0u);
                }
                wr32(dsi[i], 0x03cu, tb_dpu_refresh::encodeIndependentHsEmbeddedDmaCtrl(origDmaCtrl[i]));
                wr32(dsi[i], 0x050u, rd32(dsi[i], 0x050u) | 0x00110000u);
                wr32(dsi[i], 0x04cu, burst.wordCount * 4u);
                if (((rd32(dsi[i], 0x000u) >> 16) & 0xffu) >= 7u) {
                    wr32(dsi[i], 0x1ccu, rd32(dsi[i], 0x1ccu) | 0x7u);
                }
            }
            dsb();
            safeWin = triggerDualDsiCmdDma(dsi, intf0) && safeWin;

            bool done0 = false, done1 = false;
            for (unsigned u = 0; u < 250u; ++u) {
                if (!done0 && (rd32(dsi[0], 0x110u) & 1u)) done0 = true;
                if (!done1 && (rd32(dsi[1], 0x110u) & 1u)) done1 = true;
                if (done0 && done1) break;
                IODelay(100);
            }
            wireIdle = waitDsiCmdWireIdle(dsi) && wireIdle;
            lastErr0 |= rd32(dsi[0], 0x108u);
            lastErr1 |= rd32(dsi[1], 0x108u);

            for (unsigned i = 0; i < 2u; ++i) {
                wr32(dsi[i], 0x110u, (rd32(dsi[i], 0x110u) & 0xeefffffeu) | 0x21u);
                wr32(dsi[i], 0x15cu, origTpg[i] & ~0x30006u);
                wr32(dsi[i], 0x1ecu, 1u); // TPG_FIFO_RESET
            }
            dsb();
            IODelay(5);
            for (unsigned i = 0; i < 2u; ++i) {
                wr32(dsi[i], 0x1ecu, 0u);
            }
            dsb();

            if (done0 && done1) {
                okMask |= (1u << b);
            } else {
                allOk = false;
            }
        }
    }

    if (allOk && useCmdDma) {
        // Single-burst 104-byte (0x68 = 13 packets) HS Embedded Command DMA transfer scheduled
        // at VFP line 2821 (0xb05) on both DSI_0 and DSI_1 in independent SW-trigger mode.
        for (unsigned i = 0; i < 2u; ++i) {
            wr32(dsi[i], 0x110u, (rd32(dsi[i], 0x110u) & 0xeefffffeu) | 0x21u);
            wr32(dsi[i], 0x15cu, origTpg[i] & ~0x30006u); // AXI DMA (not TPG FIFO)
            wr32(dsi[i], 0x03cu, tb_dpu_refresh::encodeIndependentHsEmbeddedDmaCtrl(origDmaCtrl[i]));
            wr32(dsi[i], 0x050u, rd32(dsi[i], 0x050u) | 0x00110000u);
            wr32(dsi[i], 0x048u, tb_dpu_refresh::kDfpsCmdDmaScratchPhys);
            wr32(dsi[i], 0x04cu, tb_dpu_refresh::kDfpsDmaWordCount * 4u); // 0x68 = 104 bytes
            if (((rd32(dsi[i], 0x000u) >> 16) & 0xffu) >= 7u) {
                wr32(dsi[i], 0x1ccu, rd32(dsi[i], 0x1ccu) | 0x7u);
            }
        }
        dsb();
        safeWin = triggerDualDsiCmdDma(dsi, intf0) && safeWin;

        bool done0 = false, done1 = false;
        for (unsigned u = 0; u < 250u; ++u) {
            if (!done0 && (rd32(dsi[0], 0x110u) & 1u)) done0 = true;
            if (!done1 && (rd32(dsi[1], 0x110u) & 1u)) done1 = true;
            if (done0 && done1) break;
            IODelay(100);
        }
        for (unsigned i = 0; i < 2u; ++i) {
            wr32(dsi[i], 0x110u, (rd32(dsi[i], 0x110u) & 0xeefffffeu) | 0x21u);
        }
        dsb();
        wireIdle = waitDsiCmdWireIdle(dsi) && wireIdle;
        lastErr0 |= rd32(dsi[0], 0x108u);
        lastErr1 |= rd32(dsi[1], 0x108u);
        if (done0 && done1) {
            okMask |= 0x100u | (scratchVerified ? 0x200u : 0u);
        } else {
            allOk = false;
        }
    }

    if (allOk) {
        okMask |= (safeWin ? 0x400u : 0u) | (wireIdle ? 0x800u : 0u);
    }

    // Reset trigger/schedule regs and clear CMD_MODE_EN AFTER wire serialization completes.
    for (unsigned i = 0; i < 2u; ++i) {
        wr32(dsi[i], 0x084u, (rd32(dsi[i], 0x084u) & 0xfffefff0u) | 0x4u);
        wr32(dsi[i], 0x104u, 0u);
        wr32(dsi[i], 0x100u, 0u);
        wr32(dsi[i], 0x15cu, origTpg[i] & ~0x30006u);
    }
    dsb();
    for (unsigned i = 0; i < 2u; ++i) {
        wr32(dsi[i], 0x004u, origCtrl[i] & ~0x4u);
    }
    dsb();

    (void)okMask;
    return allOk && wireIdle && (lastErr0 == 0u) && (lastErr1 == 0u);
}

__attribute__((noinline))
static void restoreBootSnapshot(volatile uint32_t *dsi[2], volatile uint32_t *intf[2],
                                volatile uint32_t *vig[2], volatile uint32_t *ctl,
                                const tb_dpu_refresh::BootSnapshot &b,
                                const SavedVigQos &savedVig) {
    alignToFrameEdge(intf[0]);
    restoreVigQos(vig, savedVig);
    for (unsigned i = 0; i < 2u; ++i) {
        const auto &l = b.link[i];
        wr32(dsi[i], 0x1e8u, 1u);
        dsb();
        wr32(dsi[i], 0x02cu, l.dsiTotal);
        wr32(dsi[i], 0x1e4u, 1u);
        wr32(intf[i], 0x008u, l.hsync);
        wr32(intf[i], 0x014u, l.vpw);
        wr32(intf[i], 0x01cu, l.vStart);
        wr32(intf[i], 0x024u, l.vEnd);
        wr32(intf[i], 0x02cu, l.activeVStart);
        wr32(intf[i], 0x034u, l.activeVEnd);
        wr32(intf[i], 0x040u, l.activeHctl);
        if ((l.intfCfg & tb_dpu_refresh::kIntfCfgProgFetchBit) != 0u && l.progFetch != 0u) {
            wr32(intf[i], 0x170u, l.progFetch);
        }
        wr32(intf[i], 0x00cu, l.period);
    }
    dsb();
    wr32(ctl, 0x110u, tb_dpu_refresh::kCtlIntfDualMask);
    dsb();
    wr32(ctl, 0x018u, tb_dpu_refresh::kCtlFlushIntfBit | 0x3u);
    dsb();
    for (unsigned ms = 0; ms < 40u && (rd32(ctl, 0x018u) & (tb_dpu_refresh::kCtlFlushIntfBit | 0x3u)); ++ms) {
        IOSleep(1);
    }
    IODelay(2000);
    for (unsigned i = 0; i < 2u; ++i) {
        wr32(dsi[i], 0x1e8u, b.link[i].dsiDbMode);
    }
    dsb();
}

__attribute__((noinline))
static bool confirmPanelRates(volatile uint32_t *intf[2], volatile uint32_t *ctl,
                              unsigned targetHz, uint32_t mhzOut[2]) {
    mhzOut[0] = mhzOut[1] = 0u;
    const uint64_t freq = cntfrqNow();
    if (!freq) return false;
    uint32_t last[2] = { rd32(intf[0], 0x0acu), rd32(intf[1], 0x0acu) };
    uint32_t urStart[2] = { 0u, 0u };
    uint32_t rawUrHits[2] = { 0u, 0u };
    uint32_t skipped[2] = { 0u, 0u };
    uint32_t frames[2] = { 0u, 0u };
    uint64_t firstT[2] = { 0ull, 0ull };
    uint64_t lastT[2] = { 0ull, 0ull };
    const uint64_t tStart = cntpctNow();
    const uint64_t timeoutTicks = (freq * 350ull) / 1000ull;

    while ((cntpctNow() - tStart) < timeoutTicks) {
        const bool flushed = !(rd32(ctl, 0x018u) & tb_dpu_refresh::kCtlFlushIntfBit);
        const uint64_t nowT = cntpctNow();
        for (unsigned i = 0; i < 2u; ++i) {
            const uint32_t fc = rd32(intf[i], 0x0acu);
            if (fc == last[i]) continue;
            const uint32_t delta = fc - last[i];
            last[i] = fc;
            if (!flushed) {
                skipped[i] = frames[i] = 0u;
                firstT[i] = lastT[i] = 0ull;
                continue;
            }
            if (skipped[i] < 2u) {
                ++skipped[i];
                continue;
            }
            if (!firstT[i]) {
                firstT[i] = nowT;
                wr32(intf[i], 0x1c8u, tb_dpu_refresh::kIntfUnderrunStatusMask);
                dsb();
                urStart[i] = rd32(intf[i], 0x268u);
            } else {
                frames[i] += delta;
                lastT[i] = nowT;
                if (rd32(intf[i], 0x1c4u) & tb_dpu_refresh::kIntfUnderrunStatusMask) {
                    ++rawUrHits[i];
                    wr32(intf[i], 0x1c8u, tb_dpu_refresh::kIntfUnderrunStatusMask);
                    dsb();
                }
            }
        }
        if (frames[0] >= 16u && frames[1] >= 16u) break;
        IODelay(100);
    }

    for (unsigned i = 0; i < 2u; ++i) {
        if (frames[i] < 8u || lastT[i] <= firstT[i]) return false;
        const uint64_t dt = lastT[i] - firstT[i];
        mhzOut[i] = static_cast<uint32_t>((uint64_t(frames[i]) * freq * 1000ull + dt / 2ull) / dt);
    }
    const uint32_t ctlFlush = rd32(ctl, 0x018u);
    const uint32_t urDelta0 = (rd32(intf[0], 0x268u) - urStart[0]) + rawUrHits[0];
    const uint32_t urDelta1 = (rd32(intf[1], 0x268u) - urStart[1]) + rawUrHits[1];
    return tb_dpu_refresh::confirmRates(mhzOut[0], mhzOut[1], targetHz, ctlFlush, urDelta0, urDelta1);
}

__attribute__((noinline))
static bool syncDualDsiCphyTimings(volatile uint32_t *phy[2],
                                   uint8_t savedOut[2][tb_dpu_refresh::kDsiPhyCphyTimingCount]) {
    if (!phy[0] || !phy[1]) return false;
    for (unsigned i = 0u; i < 2u; ++i) {
        for (unsigned k = 0u; k < tb_dpu_refresh::kDsiPhyCphyTimingCount; ++k) {
            const uint32_t off = tb_dpu_refresh::kDsiPhyCphyTimingBaseOff + k * 4u;
            savedOut[i][k] = uint8_t(rd32(phy[i], off) & 0xffu);
        }
    }
    for (unsigned i = 0u; i < 2u; ++i) {
        for (unsigned k = 0u; k < tb_dpu_refresh::kDsiPhyCphyTimingCount; ++k) {
            const uint32_t off = tb_dpu_refresh::kDsiPhyCphyTimingBaseOff + k * 4u;
            wr32(phy[i], off, tb_dpu_refresh::kNt36523CphyTimingRegs[k]);
        }
    }
    dsb();
    for (unsigned i = 0u; i < 2u; ++i) {
        uint8_t actual[tb_dpu_refresh::kDsiPhyCphyTimingCount] = {};
        for (unsigned k = 0u; k < tb_dpu_refresh::kDsiPhyCphyTimingCount; ++k) {
            const uint32_t off = tb_dpu_refresh::kDsiPhyCphyTimingBaseOff + k * 4u;
            actual[k] = uint8_t(rd32(phy[i], off) & 0xffu);
        }
        if (!tb_dpu_refresh::verifyDsiPhyCphyTimings(actual)) return false;
    }
    return true;
}

__attribute__((noinline))
static void restoreDualDsiCphyTimings(volatile uint32_t *phy[2],
                                      const uint8_t saved[2][tb_dpu_refresh::kDsiPhyCphyTimingCount]) {
    if (!phy[0] || !phy[1]) return;
    for (unsigned i = 0u; i < 2u; ++i) {
        for (unsigned k = 0u; k < tb_dpu_refresh::kDsiPhyCphyTimingCount; ++k) {
            const uint32_t off = tb_dpu_refresh::kDsiPhyCphyTimingBaseOff + k * 4u;
            wr32(phy[i], off, saved[i][k]);
        }
    }
    dsb();
}

__attribute__((noinline))
static bool applyPanelRefresh(unsigned targetHz, uint32_t verifiedMdpKhz, unsigned overrideOpp) {
    static MmioWin dsiW[2], phyW[2], intfW[2], vigW[2], ctlW;
    dsiW[0]  = mapWin(kDsi0Phys, 0x1000u);
    dsiW[1]  = mapWin(kDsi1Phys, 0x1000u);
    phyW[0]  = mapWin(tb_dpu_refresh::kDsiPhy0Phys, 0x1000u);
    phyW[1]  = mapWin(tb_dpu_refresh::kDsiPhy1Phys, 0x1000u);
    intfW[0] = mapWin(kMdpIntf1Phys, 0x1000u);
    intfW[1] = mapWin(kMdpIntf2Phys, 0x1000u);
    vigW[0]  = mapWin(kMdpVig0Phys, 0x1000u);
    vigW[1]  = mapWin(kMdpVig1Phys, 0x1000u);
    ctlW     = mapWin(kMdpCtl0Phys, 0x1000u);
    if (!dsiW[0].va || !dsiW[1].va || !phyW[0].va || !phyW[1].va ||
        !intfW[0].va || !intfW[1].va || !vigW[0].va || !vigW[1].va || !ctlW.va) {
        gRefreshErr = -101;
        unmapWin(dsiW[0]); unmapWin(dsiW[1]);
        unmapWin(phyW[0]); unmapWin(phyW[1]);
        unmapWin(intfW[0]); unmapWin(intfW[1]);
        unmapWin(vigW[0]); unmapWin(vigW[1]);
        unmapWin(ctlW);
        return false;
    }

    volatile uint32_t *dsi[2]  = { dsiW[0].va, dsiW[1].va };
    volatile uint32_t *phy[2]  = { phyW[0].va, phyW[1].va };
    volatile uint32_t *intf[2] = { intfW[0].va, intfW[1].va };
    volatile uint32_t *vig[2]  = { vigW[0].va, vigW[1].va };
    static tb_dpu_refresh::BootSnapshot boot;
    static tb_dpu_refresh::TargetRegs tgt;
    static SavedVigQos savedVig;
    captureBootSnapshot(dsi, intf, ctlW.va, verifiedMdpKhz, boot);
    captureVigQos(vig, savedVig);

    const int qrc = tb_dpu_refresh::computeTarget(boot, targetHz, tgt, true, overrideOpp);
    bool ok = false;
    uint32_t mhz[2] = { 0u, 0u };
    if (qrc != 0) {
        gRefreshErr = qrc;
        IOLog("TB321FU_DPU_HZ qualify_skip req=%u rc=%d\n", targetHz, qrc);
    } else {
        static MmioWin u61W, vbifW, topW, uidleW, ccW;
        static SavedVbifRt savedVbif;
        u61W    = mapWin(tb_dpu_refresh::kMdpUidle0Phys, 0x2000u);
        vbifW   = mapWin(tb_dpu_refresh::kVbifRtPhys, 0x1000u);
        topW    = mapWin(tb_dpu_refresh::kMdpTopPhys, 0x1000u);
        uidleW  = mapWin(tb_dpu_refresh::kSdeUidlePhys, 0x1000u);
        ccW     = mapWin(kDispCcPhys, 0x20000u);

        static uint32_t svU61Ver[2], svU61Thr[2], svByteDiv[2];
        static uint32_t svPpb0, svUidleCtl;
        static uint32_t svIntfEn[2], svIntfCfg2[2], svIntfDataHctl[2], svIntfActDataHctl[2];
        static uint32_t svDsiCtrl[2], svDsi0bc[2], svDsiClkout[2];
        static uint8_t svPhyTiming[2][tb_dpu_refresh::kDsiPhyCphyTimingCount];
        svPpb0       = topW.va ? rd32(topW.va, tb_dpu_refresh::kMdpTopPpb0Off) : 0u;
        svUidleCtl   = uidleW.va ? rd32(uidleW.va, 0x000u) : 0u;
        svByteDiv[0] = (ccW.va && mdssGdscLive(ccW.va))
                           ? rd32(ccW.va, tb_dpu_refresh::kDispCcByte0DivClkSrcOff)
                           : UINT32_MAX;
        svByteDiv[1] = (ccW.va && mdssGdscLive(ccW.va))
                           ? rd32(ccW.va, tb_dpu_refresh::kDispCcByte1DivClkSrcOff)
                           : UINT32_MAX;
        for (unsigned i = 0u; i < 2u; ++i) {
            svU61Ver[i]          = u61W.va ? rd32(u61W.va, i * 0x1000u + 0x004u) : 0u;
            svU61Thr[i]          = u61W.va ? rd32(u61W.va, i * 0x1000u + 0x008u) : 0u;
            svIntfEn[i]          = rd32(intf[i], 0x000u);
            svIntfCfg2[i]        = rd32(intf[i], 0x060u);
            svIntfDataHctl[i]    = rd32(intf[i], 0x064u);
            svIntfActDataHctl[i] = rd32(intf[i], 0x068u);
            svDsiCtrl[i]         = rd32(dsi[i],  0x004u);
            svDsi0bc[i]          = rd32(dsi[i],  0x0bcu);
            svDsiClkout[i]       = rd32(dsi[i],  0x120u);
        }

        // 1) Deliver the 104-byte (13-packet) power-on-command via independent dual-DSI Command DMA
        //    while htotal is still 624 (84.6 us VFP).
        bool scratchVerified = false;
        const bool useCmdDma = stageDmaScratchWords(targetHz, &scratchVerified);
        const bool cmdOk = sendNt36523FpsSwitchCmd(dsi, intf[0], targetHz, useCmdDma, scratchVerified, !useCmdDma);
        alignToFrameEdge(intf[0]);
        alignToFrameEdge(intf[0]);

        // 2) Cleanly stop INTF timing engine across VBlank (finishing the active 2560-line DSC frame
        //    with zero truncation), keep UEFI's matched 10-bpc LM/PP -> DSC (+0x100=0x12bc1202,
        //    +0xf04=0x0801) -> INTF (+0x060=0x1111, +0x064=0x00cf004a) pipeline intact, scale
        //    0x0ae61008 if active, sync DSI0_PHY & slave DSI1_PHY C-PHY timings (+0x0b4..+0x0e8) and
        //    DSI_CLKOUT_TIMING_CTRL (+0x120=0x008047c3), program VBIF_RT + SSPP_VIG QoS/CDP and
        //    165 Hz INTF/DSI timings, flush CTL_0 INTF_1|2, and re-enable TIMING_ENGINE_EN.
        const tb_dpu_refresh::SsppLinearQos qos = tb_dpu_refresh::linearQosForHz(tgt.hz);
        alignToFrameEdge(intf[0]);
        if (svIntfEn[1] & 1u) wr32(intf[1], 0x000u, 0u);
        wr32(intf[0], 0x000u, 0u);
        dsb();
        for (unsigned u = 0u; u < 240u; ++u) {
            if (((rd32(intf[0], 0x26cu) | rd32(intf[1], 0x26cu)) & 1u) == 0u) break;
            IODelay(50);
        }

        const uint32_t newFrameThr = tb_dpu_refresh::encodeMdpFrameTimerThreshold(tgt.htotal);
        if (u61W.va && newFrameThr != 0u) {
            for (unsigned i = 0u; i < 2u; ++i) {
                if (tb_dpu_refresh::shouldScaleMdpFrameTimer(svU61Ver[i], svU61Thr[i])) {
                    wr32(u61W.va, i * 0x1000u + 0x008u, newFrameThr);
                }
            }
        }
        if (topW.va) {
            wr32(topW.va, tb_dpu_refresh::kMdpTopPpb0Off, tb_dpu_refresh::kStockSm8650DualLmPpbFifoSize);
        }
        if (uidleW.va && svUidleCtl != UINT32_MAX && (svUidleCtl & 1u) != 0u) {
            wr32(uidleW.va, 0x000u, svUidleCtl & ~1u);
        }
        bool byteDivOk = false;
        if (ccW.va && mdssGdscLive(ccW.va) && svByteDiv[0] != UINT32_MAX && svByteDiv[1] != UINT32_MAX) {
            wr32(ccW.va, tb_dpu_refresh::kDispCcByte0DivClkSrcOff,
                 tb_dpu_refresh::encodeDispCcCphyByteDiv(svByteDiv[0]));
            wr32(ccW.va, tb_dpu_refresh::kDispCcByte1DivClkSrcOff,
                 tb_dpu_refresh::encodeDispCcCphyByteDiv(svByteDiv[1]));
            dsb();
            IODelay(5);
            byteDivOk = tb_dpu_refresh::verifyDispCcCphyByteDiv(
                            rd32(ccW.va, tb_dpu_refresh::kDispCcByte0DivClkSrcOff),
                            rd32(ccW.va, tb_dpu_refresh::kDispCcByte1DivClkSrcOff)) &&
                        cbcrLive(rd32(ccW.va, tb_dpu_refresh::kDispCcByte0IntfCbcrOff)) &&
                        cbcrLive(rd32(ccW.va, tb_dpu_refresh::kDispCcByte1IntfCbcrOff));
        }
        const bool phyOk = syncDualDsiCphyTimings(phy, svPhyTiming);
        applyVbifRtForVig(vbifW.va, &savedVbif);
        writeVigQos(vig, qos);
        const uint32_t stockProgFetch = tb_dpu_refresh::stockProgFetchForHtotal(tgt.htotal);
        for (unsigned i = 0; i < 2u; ++i) {
            const auto &l = tgt.link[i];
            const uint32_t ack = rd32(dsi[i], 0x108u);
            if (ack) wr32(dsi[i], 0x108u, ack);
            wr32(dsi[i], 0x0bcu, 0x0003fd08u);
            wr32(dsi[i], 0x120u, tb_dpu_refresh::kDsi165ClkoutTimingCtrl);
            wr32(dsi[i], 0x004u, svDsiCtrl[i] & ~0x4u);
            wr32(dsi[i], 0x1e8u, 1u);
            dsb();
            wr32(dsi[i], 0x02cu, l.dsiTotal);
            wr32(dsi[i], 0x1e4u, 1u);
            wr32(intf[i], 0x060u, tb_dpu_refresh::preserveIntfConfig2DscWideBus(svIntfCfg2[i]));
            wr32(intf[i], 0x064u, tb_dpu_refresh::kIntfDscWideBusDataHctl);
            wr32(intf[i], 0x068u, 0u);
            wr32(intf[i], 0x008u, l.hsync);
            wr32(intf[i], 0x014u, l.vpw);
            wr32(intf[i], 0x01cu, l.vStart);
            wr32(intf[i], 0x024u, l.vEnd);
            wr32(intf[i], 0x02cu, l.activeVStart);
            wr32(intf[i], 0x034u, l.activeVEnd);
            wr32(intf[i], 0x040u, l.activeHctl);
            wr32(intf[i], 0x170u, stockProgFetch);
            wr32(intf[i], 0x00cu, l.period);
            wr32(intf[i], 0x1c8u, tb_dpu_refresh::kIntfUnderrunStatusMask);
        }
        dsb();
        wr32(ctlW.va, 0x110u, tb_dpu_refresh::kCtlIntfDualMask);
        dsb();
        wr32(ctlW.va, 0x018u, tb_dpu_refresh::kCtlFlushIntfBit | 0x3u);
        dsb();
        wr32(intf[0], 0x000u, svIntfEn[0] | 1u);
        if (svIntfEn[1] & 1u) wr32(intf[1], 0x000u, svIntfEn[1]);
        dsb();
        for (unsigned u = 0; u < 300u &&
             (rd32(ctlW.va, 0x018u) & (tb_dpu_refresh::kCtlFlushIntfBit | 0x3u)) != 0u; ++u) {
            IODelay(100);
        }
        alignToFrameEdge(intf[0]);
        for (unsigned i = 0; i < 2u; ++i) {
            wr32(dsi[i], 0x1e8u, 0u);
        }
        dsb();

        if (cmdOk && phyOk && byteDivOk &&
            (rd32(ctlW.va, 0x018u) & (tb_dpu_refresh::kCtlFlushIntfBit | 0x3u)) == 0u &&
            confirmPanelRates(intf, ctlW.va, targetHz, mhz)) {
            gRefreshMhz[0] = mhz[0];
            gRefreshMhz[1] = mhz[1];
            gRefreshErr = 0;
            ok = true;
            IOLog("TB321FU_DPU_HZ ok hz=%u htotal=%u phy=1 bdiv=1 dma=%u mhz=%u/%u mdp=%u\n",
                  targetHz, tgt.htotal, useCmdDma ? 1u : 0u, mhz[0], mhz[1], verifiedMdpKhz);
        } else {
            gRefreshMhz[0] = mhz[0];
            gRefreshMhz[1] = mhz[1];
            gRefreshErr = !cmdOk ? -103 : (!phyOk ? -104 : (!byteDivOk ? -105 : -102));
            if (svIntfEn[1] & 1u) wr32(intf[1], 0x000u, 0u);
            wr32(intf[0], 0x000u, 0u);
            dsb();
            for (unsigned u = 0u; u < 240u; ++u) {
                if (((rd32(intf[0], 0x26cu) | rd32(intf[1], 0x26cu)) & 1u) == 0u) break;
                IODelay(50);
            }
            if (ccW.va && mdssGdscLive(ccW.va) && svByteDiv[0] != UINT32_MAX && svByteDiv[1] != UINT32_MAX) {
                wr32(ccW.va, tb_dpu_refresh::kDispCcByte0DivClkSrcOff, svByteDiv[0]);
                wr32(ccW.va, tb_dpu_refresh::kDispCcByte1DivClkSrcOff, svByteDiv[1]);
                dsb();
            }
            if (u61W.va) {
                for (unsigned i = 0u; i < 2u; ++i) {
                    if (tb_dpu_refresh::shouldScaleMdpFrameTimer(svU61Ver[i], svU61Thr[i])) {
                        wr32(u61W.va, i * 0x1000u + 0x008u, svU61Thr[i]);
                    }
                }
            }
            if (topW.va && svPpb0 != 0u && svPpb0 != UINT32_MAX) {
                wr32(topW.va, tb_dpu_refresh::kMdpTopPpb0Off, svPpb0);
            }
            if (uidleW.va && svUidleCtl != UINT32_MAX && (svUidleCtl & 1u) != 0u) {
                wr32(uidleW.va, 0x000u, svUidleCtl);
            }
            restoreVbifRt(vbifW.va, savedVbif);
            restoreDualDsiCphyTimings(phy, svPhyTiming);
            for (unsigned i = 0; i < 2u; ++i) {
                wr32(intf[i], 0x060u, svIntfCfg2[i]);
                wr32(intf[i], 0x064u, svIntfDataHctl[i]);
                wr32(intf[i], 0x068u, svIntfActDataHctl[i]);
                wr32(dsi[i],  0x0bcu, svDsi0bc[i]);
                wr32(dsi[i],  0x120u, svDsiClkout[i]);
                wr32(dsi[i],  0x004u, svDsiCtrl[i] & ~0x4u);
            }
            dsb();
            wr32(intf[0], 0x000u, svIntfEn[0] | 1u);
            if (svIntfEn[1] & 1u) wr32(intf[1], 0x000u, svIntfEn[1]);
            dsb();
            bool restoreVerified = false;
            const bool restoreDma = stageDmaScratchWords(120u, &restoreVerified);
            restoreBootSnapshot(dsi, intf, vig, ctlW.va, boot, savedVig);
            (void)sendNt36523FpsSwitchCmd(dsi, intf[0], 120u, restoreDma, restoreVerified, true);
            IOLog("TB321FU_DPU_HZ rollback_120 req=%u cmd=%u phy=%u bdiv=%u mhz=%u/%u\n",
                  targetHz, cmdOk ? 1u : 0u, phyOk ? 1u : 0u, byteDivOk ? 1u : 0u, mhz[0], mhz[1]);
        }

        unmapWin(ccW);
        unmapWin(uidleW);
        unmapWin(topW);
        unmapWin(vbifW);
        unmapWin(u61W);
    }

    unmapWin(dsiW[0]); unmapWin(dsiW[1]);
    unmapWin(phyW[0]); unmapWin(phyW[1]);
    unmapWin(intfW[0]); unmapWin(intfW[1]);
    unmapWin(vigW[0]); unmapWin(vigW[1]);
    unmapWin(ctlW);
    return ok;
}
#endif

} // namespace

extern "C" void tb321fu_dpu_power_init(void) {
    unsigned enableArg = 1u;
    PE_parse_boot_argn("dpu-power", &enableArg, sizeof(enableArg));
    if (enableArg == 0u) {
        gErr = 1;
        IOLog("TB321FU_DPU_PWR disabled by boot-arg\n");
        return;
    }

    MmioWin gcc = mapWin(kGccDispPhys, 0x1000u);
    MmioWin cc = mapWin(kDispCcPhys, 0x20000u);
    if (!gcc.va || !cc.va) {
        unmapWin(gcc); unmapWin(cc);
        gErr = -1;
        return;
    }

    if (!gccDispAhbLive(gcc.va) || !mdssGdscLive(cc.va) ||
        !cbcrLive(rd32(cc.va, kCcAhbCbcr)) || !cbcrLive(rd32(cc.va, kCcMdpCbcr))) {
        unmapWin(gcc); unmapWin(cc);
        gErr = -2;
        IOLog("TB321FU_DPU_PWR bus_not_live\n");
        return;
    }

    const uint32_t bootKhz = readHardwareOrShadowMdpKhz(gcc.va, cc.va);
    gBootKhz = bootKhz;
#if defined(TB321FU_IPADOS27)
    unsigned reqHz = 120u;
    unsigned overrideOpp = 0u;
    PE_parse_boot_argn("vsync", &reqHz, sizeof(reqHz));
    PE_parse_boot_argn("dpu-opp", &overrideOpp, sizeof(overrideOpp));
    const tb_dpu_refresh::ModeVote modeVote = tb_dpu_refresh::oppForMode(reqHz, true, overrideOpp);
    const unsigned targetOpp = modeVote.oppIdx;
    const uint32_t targetMmKbps = modeVote.mmKbps;
    const uint32_t targetDdrKbps = modeVote.ddrKbps;
#else
    const unsigned targetOpp = kTargetOpp;
    const uint32_t targetMmKbps = kOpps[kTargetOpp].mmKbps;
    const uint32_t targetDdrKbps = kOpps[kTargetOpp].ddrKbps;
#endif
    const unsigned curIdx = bootKhz ? oppIndexForKhz(bootKhz) : (kOppCount - 1u);
    const unsigned peakIdx = (curIdx > targetOpp) ? curIdx : targetOpp;
    const uint32_t peakMmKbps = (kOpps[peakIdx].mmKbps > targetMmKbps) ? kOpps[peakIdx].mmKbps : targetMmKbps;

    Opd2404RpmhInfo mmcx{}, mx{}, mm0{}, mm1{};
    if (!opd2404_rpmh_lookup("mmcx.lvl", &mmcx) ||
        !opd2404_rpmh_lookup("mx.lvl", &mx) ||
        !opd2404_rpmh_lookup("MM0", &mm0) ||
        !opd2404_rpmh_lookup("MM1", &mm1)) {
        unmapWin(gcc); unmapWin(cc);
        gErr = -3;
        IOLog("TB321FU_DPU_PWR rpmh_lookup_fail\n");
        return;
    }
    gMm0 = mm0;
    gMm1 = mm1;
#if defined(TB321FU_IPADOS27)
    gMmcx = mmcx;
    gMx = mx;
    gAwakeMmKbps = targetMmKbps;
    if (!gStandbyLock) gStandbyLock = IOLockAlloc();
#endif
    // Cache MC0/SH1/SH0/ACV descriptors for deferred post-GPU display DDR floor (never write DRV2 BCMs
    // before Adreno GPU completes Nt01RpmhController::enterBcmLease(), which checks UEFI's peak vote).
    (void)opd2404_rpmh_lookup("MC0", &gMc0);
    (void)opd2404_rpmh_lookup("SH1", &gSh1);
    (void)opd2404_rpmh_lookup("SH0", &gSh0);
    (void)opd2404_rpmh_lookup("ACV", &gAcv);

    // Step 1: Seed DPU RPMh vote at >= current clock requirement BEFORE touching PLLs.
    uint32_t mIdx = 0u, xIdx = 0u;
    if (!voteDpuRpmh(mmcx, mx, mm0, mm1, peakIdx, peakMmKbps, &mIdx, &xIdx)) {
        unmapWin(gcc); unmapWin(cc);
        gErr = -4;
        IOLog("TB321FU_DPU_PWR rpmh_seed_fail peak=%u\n", peakIdx);
        return;
    }

    // Step 2: Glitch-free transition MDP to kOpps[targetOpp] via PLL1 park (fixed 975 MHz / 325 MHz
    // safe ceiling on SM8650 DISPCC; never program PLL1 above 975 MHz!) -> PLL0 relock -> PLL1 off.
    const uint32_t targetKhz = kOpps[targetOpp].mdpKhz;
    const uint32_t sel = (rd32(cc.va, kCcMdpRcg + 0x4u) >> 8) & 0x7u;
    bool clkOk = (bootKhz >= targetKhz - 8000u && bootKhz <= targetKhz + 8000u && sel == 1u);
    if (!clkOk) {
        const uint32_t parkVco = kOpps[kTargetOpp].vcoKhz;   // 975 MHz (/3 = 325 MHz)
        const uint32_t targetVco = kOpps[targetOpp].vcoKhz;  // /3 -> targetKhz
        if (sel == 1u) {
            pllDisable(cc.va, kCcPll1);
            if (pllConfigure(cc.va, kCcPll1, parkVco) &&
                pllEnable(cc.va, kCcPll1) && rcgSet(cc.va, kCcMdpRcg, (4u << 8) | 5u)) {
                pllDisable(cc.va, kCcPll0);
                if (pllConfigure(cc.va, kCcPll0, targetVco) &&
                    pllEnable(cc.va, kCcPll0) && rcgSet(cc.va, kCcMdpRcg, (1u << 8) | 5u)) {
                    pllDisable(cc.va, kCcPll1);
                    clkOk = true;
                }
            }
        } else {
            pllDisable(cc.va, kCcPll0);
            if (pllConfigure(cc.va, kCcPll0, targetVco) &&
                pllEnable(cc.va, kCcPll0) && rcgSet(cc.va, kCcMdpRcg, (1u << 8) | 5u)) {
                if (sel == 4u) pllDisable(cc.va, kCcPll1);
                clkOk = true;
            }
        }
    }

    const uint32_t afterKhz = readHardwareOrShadowMdpKhz(gcc.va, cc.va);
    gCurKhz = afterKhz;
    unmapWin(gcc);
    unmapWin(cc);

    // NEVER drop voltage or shrink panel timings unless physical silicon MDP clock is strictly verified!
    if (!clkOk || afterKhz < targetKhz - 8000u || afterKhz > targetKhz + 8000u) {
        gCurOpp = peakIdx;
        gMmcxIdx = mIdx;
        gMxIdx = xIdx;
        gErr = -5;
        IOLog("TB321FU_DPU_PWR clk_verify_fail boot=%u after=%u target=%u sel=%u\n", bootKhz, afterKhz, targetKhz, sel);
        return;
    }

    // Step 3: Vote DPU RPMh target corner & MNOC bandwidth (FP16-sized on iPadOS 27).
    // MC0/SH0 display DDR floor is applied later by tb321fu_dpu_power_apply_ddr_floor() once GPU is published.
    if (!voteDpuRpmh(mmcx, mx, mm0, mm1, targetOpp, targetMmKbps, &mIdx, &xIdx)) {
        gCurOpp = peakIdx;
        gMmcxIdx = mIdx;
        gMxIdx = xIdx;
        gErr = -6;
        IOLog("TB321FU_DPU_PWR rpmh_target_fail opp=%u\n", targetOpp);
        return;
    }

    if (!gIntf1.va) gIntf1 = mapWin(kMdpIntf1Phys, 0x1000u);
    gCurOpp = targetOpp;
    gActiveDdrKbps = targetDdrKbps;
    gMmcxIdx = mIdx;
    gMxIdx = xIdx;
    gErr = 0;
#if !defined(TB321FU_IPADOS27)
    __atomic_store_n(&gReady, 1u, __ATOMIC_RELEASE);
#endif
    __atomic_store_n(&gHoldsMmcx, 1u, __ATOMIC_RELEASE);
#if defined(TB321FU_IPADOS27)
    // Always repair UEFI's VBIF_RT OT read limits (+0x0b0/+0x0b4 = 0x28) and RT QoS remap (4/5/6)
    // for real-time linear RGBA16F VIG_0/VIG_1 scanout, even at default 120 Hz.
    {
        MmioWin vbifInit = mapWin(tb_dpu_refresh::kVbifRtPhys, 0x1000u);
        if (vbifInit.va) {
            applyVbifRtForVig(vbifInit.va, nullptr);
            unmapWin(vbifInit);
        }
    }
    uint32_t activeHz = (reqHz > 0u && reqHz <= 120u) ? reqHz : 120u;
    if (tb_dpu_refresh::isDynamicTargetHz(reqHz)) {
        if (applyPanelRefresh(reqHz, afterKhz, overrideOpp)) {
            activeHz = reqHz;
        }
    }
    if (activeHz != reqHz) {
        const tb_dpu_refresh::ModeVote fbVote = tb_dpu_refresh::oppForMode(activeHz, true, overrideOpp);
        gActiveDdrKbps = fbVote.ddrKbps;
        gAwakeMmKbps = fbVote.mmKbps;
    }
    __atomic_store_n(&gActivePanelHz, activeHz, __ATOMIC_RELEASE);
    // Publish only the final mode and its matching fallback bandwidth. A
    // racing first request either observes ready or is observed here.
    __atomic_store_n(&gReady, 1u, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&gDdrFloorRequested, __ATOMIC_SEQ_CST))
        tb321fu_dpu_power_apply_ddr_floor();
    IOLog("TB321FU_DPU_PWR ok boot_khz=%u cur_khz=%u opp=%u mm_kbps=%u ddr_kbps=%u hz=%u/%u mmcx_idx=%u mx_idx=%u\n",
          bootKhz, afterKhz, targetOpp, targetMmKbps, targetDdrKbps, activeHz, reqHz, mIdx, xIdx);
#else
    IOLog("TB321FU_DPU_PWR ok boot_khz=%u cur_khz=%u opp=%u mmcx_idx=%u mx_idx=%u ddr_floor=%u\n",
          bootKhz, afterKhz, targetOpp, mIdx, xIdx, gDdrFloorOk);
#endif
}

// Both destinations must see the same mode. Call with the DPU standby lock
// held where available. Success refers to the primary RPMh submission only.
static bool voteDisplayDdrFloor(bool standby) {
    const uint32_t awake = gActiveDdrKbps ? gActiveDdrKbps : kOpps[kTargetOpp].ddrKbps;
#if defined(TB321FU_IPADOS27)
    const uint32_t ddrKbps = standby ? 5200000u : awake;
    const unsigned activeHz = __atomic_load_n(&gActivePanelHz, __ATOMIC_ACQUIRE);
    const unsigned effHz = activeHz ? activeHz : 120u;
    const uint32_t ddrAb = standby ? 2800000u :
        tb_dpu_refresh::ddrAbKbpsForFloor(effHz, true, ddrKbps);
    const uint32_t acvWord = standby ? (1u << 30) :
        tb_dpu_refresh::encodeDpuAcvPerfModeWord(effHz, true);
    const bool useSh1 = (effHz >= 144u) && (gSh1.address != 0u) && (gSh1.vcd == gSh0.vcd);
#else
    const uint32_t ddrKbps = awake;
    const uint32_t ddrAb = ddrKbps / 2u;
    const uint32_t acvWord = (1u << 30);
    const bool useSh1 = false;
#endif
    uint32_t dAddrs[4] = {};
    uint32_t dVals[4] = {};
    unsigned count = 0u;
    dAddrs[count] = gMc0.address;
    dVals[count] = opd2404_rpmh_encode_bcm(&gMc0, ddrAb, ddrKbps, 4u, true);
    ++count;
    if (useSh1) {
        dAddrs[count] = gSh1.address;
        dVals[count] = (1u << 29) | 1u; // VCD-1 SH1 keepalive (commit=false before SH0)
        ++count;
    }
    dAddrs[count] = gSh0.address;
    dVals[count] = opd2404_rpmh_encode_bcm(&gSh0, ddrAb, ddrKbps, 16u, true);
    ++count;
    if (gAcv.address != 0u) {
        dAddrs[count] = gAcv.address;
        dVals[count] = acvWord;
        ++count;
    }
    if (!opd2404_rpmh_send(OPD2404_RPMH_CLIENT_DPU, dAddrs, dVals, count)) return false;
#if defined(TB321FU_IPADOS27)
    (void)voteDispRscBcm(dAddrs, dVals, count);
#endif
    if (!standby && !__atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE)) {
        __atomic_store_n(&gDdrFloorOk, 1u, __ATOMIC_RELEASE);
        IOLog("TB321FU_DPU_PWR ddr_floor ok kbps=%u ab=%u sh1=%u acv=0x%x\n",
              ddrKbps, ddrAb, useSh1 ? 1u : 0u, (gAcv.address != 0u) ? acvWord : 0u);
    }
    return true;
}

extern "C" void tb321fu_dpu_power_apply_ddr_floor(void) {
#if defined(TB321FU_IPADOS27)
    if (__atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE) &&
        !__atomic_load_n(&gDdrWakeRetry, __ATOMIC_ACQUIRE)) return;
    // The governor may already have selected its final level before the mode
    // settles. Pair this store/load with the opposite pair at init completion.
    __atomic_store_n(&gDdrFloorRequested, 1u, __ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&gReady, __ATOMIC_SEQ_CST) || !gMc0.address || !gSh0.address) return;

    // Standby is disabled if the lock could not be allocated. Preserve the
    // awake path in that case. A deferred first vote is handled on wake.
    if (gStandbyLock) IOLockLock(gStandbyLock);
    const bool prior = __atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE) != 0u;
    if (!__atomic_load_n(&gInStandby, __ATOMIC_ACQUIRE) &&
        (!prior || __atomic_load_n(&gDdrWakeRetry, __ATOMIC_ACQUIRE))) {
        // After a successful first vote, allow one extra attempt per failed
        // wake. Do not poll the transport on every frame if it stays busy.
        // Before first success preserve the existing on-demand retries.
        if (voteDisplayDdrFloor(false) || prior)
            __atomic_store_n(&gDdrWakeRetry, 0u, __ATOMIC_RELEASE);
    }
    if (gStandbyLock) IOLockUnlock(gStandbyLock);
#else
    if (!__atomic_load_n(&gReady, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE) != 0u ||
        !gMc0.address || !gSh0.address) {
        return;
    }
    (void)voteDisplayDdrFloor(false);
#endif
}

extern "C" bool tb321fu_dpu_power_holds_mmcx(void) {
    return __atomic_load_n(&gHoldsMmcx, __ATOMIC_ACQUIRE) != 0u;
}

#if defined(TB321FU_IPADOS27)
extern "C" volatile uint32_t native_legacy_panel_off __attribute__((weak_import));
#endif

extern "C" void tb321fu_dpu_power_set_standby(bool standby) {
#if defined(TB321FU_IPADOS27)
    if (!__atomic_load_n(&gReady, __ATOMIC_ACQUIRE) || !gStandbyLock) return;
    unsigned allow = 1u;
    PE_parse_boot_argn("tb-dpu-standby", &allow, sizeof(allow));
    if (!allow) return;

    IOLockLock(gStandbyLock);
    const bool cur = (__atomic_load_n(&gInStandby, __ATOMIC_ACQUIRE) != 0u);
    if (standby == cur) {
        IOLockUnlock(gStandbyLock);
        return;
    }

    if (standby) {
        // NEVER drop DPU MNOC/DDR bandwidth while dual-pipe 165 Hz RGBA16F scanout (10.81 GB/s)
        // is still active (native_legacy_panel_off == 0). Only scale down once NativeLegacyDisplay
        // has blanked back to single-pipe 32-bit GOP black (2.704 GB/s avg, 4.815 GB/s active line),
        // keeping Ib (5.2 GB/s) & Ab (2.8 GB/s) & MM0/MM1 (12.0 GB/s) strictly above 165 Hz video-mode fetch.
        if (&native_legacy_panel_off && __atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE) == 0u) {
            IOLockUnlock(gStandbyLock);
            return;
        }
    }
    constexpr uint32_t kStandbyMmKbps  = 12000000u;
    // Synchronous wake restore before first RGBA16F surface scanout.
    const uint32_t mmKbps = standby ? kStandbyMmKbps :
        (gAwakeMmKbps ? gAwakeMmKbps : kOpps[gCurOpp].mmKbps);
    if (gMmcx.address && gMx.address && gMm0.address && gMm1.address) {
        (void)voteDpuRpmh(gMmcx, gMx, gMm0, gMm1, gCurOpp, mmKbps);
    }
    // A pending request alone cannot establish a floor during standby.
    // A failed first wake may already have updated the shared vote cache
    // before the transport reported busy. Reassert standby in that case.
    if (gMc0.address && gSh0.address &&
        (__atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE) ||
         __atomic_load_n(standby ? &gDdrWakeRetry : &gDdrFloorRequested, __ATOMIC_ACQUIRE))) {
        const bool sent = voteDisplayDdrFloor(standby);
        if (!standby) __atomic_store_n(&gDdrWakeRetry, sent ? 0u : 1u, __ATOMIC_RELEASE);
    }
    // Direction is for de-duplication. It never confirmed a hardware vote.
    __atomic_store_n(&gInStandby, standby ? 1u : 0u, __ATOMIC_RELEASE);
    if (standby) __atomic_add_fetch(&gStandbyCount, 1u, __ATOMIC_RELAXED);
    IOLockUnlock(gStandbyLock);
#else
    (void)standby;
#endif
}

#if defined(TB321FU_IPADOS27)
// Strong override of NativeLegacyDisplay's weak native_legacy_refresh_hz():
// Always reports the hardware-verified panel refresh rate (never claims 165 Hz on fallback).
extern "C" unsigned native_legacy_refresh_hz(void) {
    const uint32_t active = __atomic_load_n(&gActivePanelHz, __ATOMIC_ACQUIRE);
    if (active != 0u) return active;
    unsigned hz = 0u;
    PE_parse_boot_argn("vsync", &hz, sizeof(hz));
    return (hz > 120u) ? 120u : hz;
}

// Same INTF1 counter as the power report. Do not map or power the block to sample.
extern "C" bool tb321fu_ipados27_frame_counter(uint32_t *frames) {
    if (!__atomic_load_n(&gReady, __ATOMIC_ACQUIRE) ||
        !tb321fu_dpu_power_holds_mmcx() || !gIntf1.va) return false;
    *frames = rd32(gIntf1.va, 0x0acu);
    return true;
}
#endif

extern "C" unsigned tb321fu_dpu_power_report(char *dst, size_t cap) {
    if (!dst || cap < 32u) return 0u;
    const uint32_t fc = gIntf1.va ? rd32(gIntf1.va, 0x0acu) : 0u;
    const uint32_t intr = gIntf1.va ? rd32(gIntf1.va, 0x1c4u) : 0u;
    const uint32_t st = gIntf1.va ? rd32(gIntf1.va, 0x26cu) : 0u;
#if defined(TB321FU_IPADOS27)
    const int n = snprintf(dst, cap,
        "TB321FU dpu-power: ready=%u holds_mmcx=%u boot_khz=%u cur_khz=%u opp=%u hz=%u mhz=%u/%u hz_err=%d mmcx_idx=%u mx_idx=%u ddr_floor=%u stby=%u/%u fc=%u st=0x%x intr=0x%x err=%d\n",
        __atomic_load_n(&gReady, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gHoldsMmcx, __ATOMIC_ACQUIRE),
        gBootKhz, gCurKhz, gCurOpp,
        __atomic_load_n(&gActivePanelHz, __ATOMIC_ACQUIRE),
        gRefreshMhz[0], gRefreshMhz[1], gRefreshErr,
        gMmcxIdx, gMxIdx,
        __atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gInStandby, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gStandbyCount, __ATOMIC_RELAXED),
        fc, st, intr, gErr);
#else
    const int n = snprintf(dst, cap,
        "TB321FU dpu-power: ready=%u holds_mmcx=%u boot_khz=%u cur_khz=%u opp=%u mmcx_idx=%u mx_idx=%u ddr_floor=%u fc=%u st=0x%x intr=0x%x err=%d\n",
        __atomic_load_n(&gReady, __ATOMIC_ACQUIRE),
        __atomic_load_n(&gHoldsMmcx, __ATOMIC_ACQUIRE),
        gBootKhz, gCurKhz, gCurOpp, gMmcxIdx, gMxIdx,
        __atomic_load_n(&gDdrFloorOk, __ATOMIC_ACQUIRE), fc, st, intr, gErr);
#endif
    return (n > 0) ? (static_cast<size_t>(n) < cap ? static_cast<unsigned>(n) : static_cast<unsigned>(cap - 1u)) : 0u;
}
