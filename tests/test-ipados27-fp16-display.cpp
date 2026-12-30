// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include the board code verbatim. Supply only the surrounding work loop,
// register storage and descriptor interfaces used by its FP16 entry points.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static unsigned mode = 2, half = 1, gateProbe = 1, repeatArg;
static volatile uint32_t native_legacy_panel_off;
static uint32_t native_legacy_direct[10], dma[2];
static volatile uint32_t native_legacy_scan_return[3];
static volatile uint64_t native_legacy_e1_stats[16];
static uint64_t now;
static uint64_t mach_absolute_time() { return now; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *out) { *out = t; }
static void PE_parse_boot_argn(const char *key, void *out, unsigned n) {
    assert(n == sizeof(unsigned));
    if(!strcmp(key, "tb-g2")){*static_cast<unsigned *>(out)=gateProbe;return;}
    if(!strcmp(key, "tb-rp")){*static_cast<unsigned *>(out)=repeatArg;return;}
    assert(!strcmp(key, "tb-fb") || !strcmp(key, "fb-half"));
    *static_cast<unsigned *>(out) = !strcmp(key, "tb-fb") ? mode : half;
}
extern "C" uint32_t native_ufs_dpu_live(unsigned i) { assert(i < 2); return dma[i]; }
#include "Tb321fuDisplayPerf27.h"

namespace {
using namespace tb_video;
constexpr unsigned frame = 32768000, flush = 0x15018;
static uint32_t regs[0x37000/4];
constexpr unsigned leftFrame=0x350ac, rightFrame=0x360ac;
static bool asleep, badVote, noCounter, failBaseline, stepAtFlush, staleCompanion;
static unsigned frameReads;
struct IOMemoryDescriptor;
static unsigned sleeps, completeAt, corruptAt, loseVoteAt;
static bool changeRoute;
static uint32_t &reg(unsigned off) { assert(off < sizeof regs && !(off & 3)); return regs[off/4]; }
} // namespace
extern "C" bool native_dpu_ubwc_companion_matches(uint64_t,const IOMemoryDescriptor *,bool) __attribute__((weak));
extern "C" bool native_dpu_ubwc_companion_matches(uint64_t,const IOMemoryDescriptor *,bool) {
    return !staleCompanion;
}
extern "C" bool tb321fu_display_is_asleep() {return asleep;}
extern "C" bool tb321fu_dpu_power_holds_mmcx() {return !badVote;}
extern "C" bool tb321fu_ipados27_frame_counter(uint32_t *frameOut) {
    assert(!asleep && !badVote);
    ++frameReads;
    if(noCounter || (failBaseline && reg(flush)))return false;
    if(stepAtFlush && reg(flush)) {
        ++reg(leftFrame); ++reg(rightFrame);
        stepAtFlush=false;
    }
    *frameOut=reg(leftFrame);
    return true;
}
void sheng_display_standby_wait_awake() __attribute__((weak));
void sheng_display_standby_wait_awake() { if (changeRoute) reg(0x150f4) = 0; }
namespace {
static void IOSleep(unsigned ms) {
    assert(ms == 1 && reg(flush));
    ++sleeps;
    if (completeAt && sleeps >= completeAt) reg(flush) = 0;
    if (corruptAt == sleeps) reg(0x6034) ^= 1;
    if (loseVoteAt == sleeps) badVote=true;
}
struct OriginalLegacySwapRequest {};
struct OSObject { unsigned w = 1600, h = 2560; };
static unsigned native_legacy_surface_width(OSObject *s) { return s->w; }
static unsigned native_legacy_surface_height(OSObject *s) { return s->h; }
static void native_legacy_swap_stage(unsigned stage) { assert(stage == 1); }
constexpr unsigned kIOMapAnywhere = 1, kIOMapReadOnly = 2, kIOMapCopybackCache = 4;
using addr64_t = uintptr_t;
struct IOMemoryMap {
    uintptr_t address = 0;
    uintptr_t physical = 0x0ae01000;
    uint64_t length = frame;
    unsigned releases = 0;
    uintptr_t getVirtualAddress() const { return address; }
    uintptr_t getPhysicalAddress() const { return physical; }
    uint64_t getLength() const { return length; }
};
struct IOMemoryDescriptor {
    unsigned reads = 0;
    unsigned readBytes(unsigned off,void *out,unsigned n) {
        assert(n==8 && off<=frame-8 && !(off&7));
        uint64_t px=0x3c00000000000000ull | (++reads & 0x7fff);
        memcpy(out,&px,8);return n;
    }
    uint64_t length = frame;
    IOMemoryMap *mapping = nullptr;
    uint64_t getLength() const { return length; }
    IOMemoryMap *map(unsigned flags) { assert(flags == 7); return mapping; }
};
static void OSSafeReleaseNULL(IOMemoryMap *&m) { if (m) ++m->releases; m = nullptr; }
static unsigned cleans;
static void flush_dcache64(addr64_t address, unsigned n, bool physical) {
    assert(address && n == frame && !physical);
    ++cleans;
}
static bool convertHalfRows(void *out, uint64_t length, uint32_t pitch, const void *src,
                            uint64_t n, uint32_t stride, uint32_t w, uint32_t h) {
    static const uint8_t table[65536] = {};
    return tb321fu::halfBlit(out, length, pitch, src, n, stride, w, h, table);
}
struct Display {
    static constexpr unsigned kCtlFlush = flush;
    static constexpr unsigned kDirectSlots = 4, kBootStride = 6400, kBootIova = 0xd5100000;
    struct Slot {
        OSObject *surface = nullptr;
        uint64_t anchorPhysical = 0;
        IOMemoryDescriptor *memory = nullptr, *compMemory = nullptr;
        uint32_t pages = 8000, iova = 0;
        struct { bool active = false; } ubwc;
    } directSlots[4];
    struct {
        bool busy = false;
        bool deferred = false;
        int pinned = -1;
        bool active() const { return busy; }
        bool hasDeferredRetire() const { return deferred; }
        bool isPinnedSlot(int id) const { return id == pinned; }
    } snapshotPin;
    struct {
        const void *last=nullptr, *handedBack=nullptr;
        bool wouldReturn=false;
        const void *lastShown() const { return last; }
        bool back(const void *p) const { return p && p==handedBack; }
        const void *peekRetired(uint64_t) const { return wouldReturn?last:nullptr; }
    } scanReturn;
    volatile uint32_t *mdp = regs;
    IOMemoryMap mapping;
    IOMemoryMap *mdpMap=&mapping;
    bool primary=true, gpuBypass=false, validated=true, wrongHead=false;
    int stagedSlot=-1;
    const OriginalLegacySwapRequest *gpuRequest=nullptr, *takenRequest=nullptr;
    const OriginalLegacySwapRequest *pendingSwapRequest() const {return wrongHead?nullptr:requests+pick;}
    bool isValidated(const OriginalLegacySwapRequest *) const {return validated;}
    uint64_t seqOf(const OriginalLegacySwapRequest *r) const {return r && r==takenRequest?taken:0;}
    bool directBoot = true, directOn = true, backendActive = false, logicalPM = true;
    bool latchTimer = true, fenceTimer = true, traceGpuComplete = true, gPanelBlanked = false;
    bool transferred = false, shadowValid = true, irq = false, timerArmed = false;
    int shownSlot = -1, pendingSlot = -1, pick = 0;
    uint32_t shownStride = kBootStride;
    uint64_t latchStart = 0;
    const OriginalLegacySwapRequest *latchRequest = nullptr, *stagedRequest = nullptr;
    unsigned taken = 0, picks = 0;
    bool loseDma = false;
    OriginalLegacySwapRequest requests[4];
    OSObject surfaces[4];
    IOMemoryDescriptor memory[4];
    Display() {
        memset(regs, 0, sizeof regs);
        memset(native_legacy_direct, 0, sizeof native_legacy_direct);
        memset(values, 0, sizeof values);
        memset(dailyFrames, 0, sizeof dailyFrames);
        memset(dailyRefusals, 0, sizeof dailyRefusals);
        captured=false;bootCsc=0;pipeCheck=0;
        mapping.address=reinterpret_cast<uintptr_t>(regs);
        mapping.length=sizeof regs;
        reg(0x3526c)=reg(0x3626c)=1;
        reg(leftFrame)=1900;reg(rightFrame)=2031;
        frameReads=repeatConfirmed=0;
        native_legacy_panel_off=0;
        staleCompanion=badVote=noCounter=failBaseline=asleep=stepAtFlush=false;
        dma[0] = 1; dma[1] = 0x400;
        blocked = timedOut = changeRoute = false;
        latchTotal = blockStart = sleeps = completeAt = corruptAt = cleans = loseVoteAt = 0;
        now = 1000000;
        mode = 2; half = 1; start();
        reg(0x150f4) = 6; reg(0x150fc) = 0x30000;
        for (unsigned i = 0; i < 2; ++i) {
            unsigned p = 0x4000 + i * 0x2000;
            reg(p) = reg(p + 12) = 0x0a000320;
            reg(p + 8) = reg(p + 16) = 800 * i;
            reg(p + 0x14) = kBootIova; reg(p + 0x24) = kBootStride;
            reg(p + 0x30) = 0x237ff; reg(p + 0x34) = 0x03020001; reg(p + 0x38) = 0x80000000;
        }
        for (unsigned i = 0; i < 4; ++i) {
            directSlots[i].surface = &surfaces[i];
            directSlots[i].memory = &memory[i];
            directSlots[i].iova = 0x10000000 + i * 0x2000000;
        }
    }
    int directSlot(OSObject *, IOMemoryDescriptor *) {
        ++picks;
        if (loseDma) dma[0] = 0;
        return pick;
    }
    void noteScanTaken(const OriginalLegacySwapRequest *r, IOMemoryDescriptor *m) {
        assert(r == requests + pick && m == memory + pick && reg(flush) == 3);
        takenRequest=r;
        ++taken;
    }
    void countFormat(unsigned n) { assert(n == 5); }
    void stat(unsigned n) { assert(n == 9); }
    void note(unsigned n, int id, const OriginalLegacySwapRequest *r) {
        assert(n == 4 && id == pick && r == requests + id);
    }
    void noteFlipDelay(const OriginalLegacySwapRequest *) {}
    void tbDpuSetVblankIrq(bool on) { irq = on; }
    void armLatchTimer(bool first) { assert(first && irq); timerArmed = true; }
#include "Tb321fuFp16Display.inc"
    bool present(unsigned id, uint64_t w = 1600, uint64_t h = 2560,
                 uint64_t stride = 12800, uint64_t n = frame) {
        assert(id < 4);
        pick = int(id);
        return tbPresentHalf(requests + id, surfaces + id, memory + id, w, h, stride, n);
    }
    // Simulate only the caller's bookkeeping after a confirmed latch.
    void finish(unsigned id, uint64_t ns) {
        assert(pendingSlot == int(id) && latchRequest == requests + id);
        reg(flush) = 0;
        assert(tbConfirmed(false, ns));
        assert(shownStride == 12800);
        scanReturn.last=memory+id;
        takenRequest=nullptr;
        shownSlot = pendingSlot; pendingSlot = -1;
        latchRequest = nullptr; transferred = irq = timerArmed = false;
    }
};
} // namespace

static void parameters() {
    Display d;
    for (mode = 0; mode < 4; ++mode)
        for (half = 0; half < 4; ++half) {
            start();
            assert(enabled() == ((mode == 2 || mode == 3) && (half == 1 || half == 2)));
            assert(fp16Gc() == (half == 2 ? 0u : 0x10u));
        }
    mode = 2; half = 1; start();
    assert(inspect(d.mdp) == 0xf3f3f);
    uint32_t sample[16];
    for (unsigned bits = 0; bits < 16; ++bits) {
        native_legacy_scan_return[0] = bits & 1;
        native_legacy_scan_return[1] = bits & 2;
        native_legacy_e1_stats[12] = bits & 4;
        native_legacy_e1_stats[13] = bits & 8;
        tb321fu_ipados27_video_stats(sample);
        assert(sample[Hw] == bits << 25);
    }
    assert(!d.present(0, 2560, 1600));
    assert(!d.present(0, 1600, 2560, 6400));
    assert(!d.present(0, 1600, 2560, 12800, frame + 4096));
    --d.memory[0].length;
    assert(!d.present(0));
    --d.surfaces[1].w; --d.surfaces[2].h;
    assert(!d.present(1) && !d.present(2));
    assert(get(Reason) == 2 && !d.picks && !reg(flush) && !blocked);
    {
        Display enc;
        mode = 3; half = 2; start();
        assert(enc.present(0));
        assert(reg(0x4200) == 0u && reg(0x6200) == 0u);
        enc.finish(0, 8000000);
        completeAt = 1;
        assert(enc.tbRestore() && reg(0x4200) == 0u && reg(0x6200) == 0u);
    }
    native_legacy_scan_return[0] = native_legacy_scan_return[1] = 0;
    native_legacy_e1_stats[12] = native_legacy_e1_stats[13] = 0;
}

static void refusal() {
    for (unsigned i = 0; i < 26; ++i) {
        Display d;
        uint32_t why = 1;
        switch (i) {
            case 0: d.directOn = false; break;
            case 1: d.backendActive = true; break;
            case 2: d.mdp = nullptr; break;
            case 3: d.latchTimer = false; break;
            case 4: d.fenceTimer = false; break;
            case 5: d.traceGpuComplete = false; break;
            case 6: d.latchRequest = d.requests + 1; break;
            case 7: d.stagedRequest = d.requests + 1; break;
            case 8: d.logicalPM = false; break;
            case 9: d.gPanelBlanked = true; break;
            case 10: d.snapshotPin.busy = true; break;
            case 11: dma[0] = 0; why = 4; break;
            case 12: dma[1] |= 2; why = 4; break;
            case 13: d.directBoot = false; why = 8; break;
            case 14: d.directBoot = false; d.shownSlot = 4; why = 8; break;
            case 15: reg(0x6070) = 1; why = 16; break;
            case 16: d.pick = -1; why = 32; break;
            case 17: d.snapshotPin.pinned = 0; why = 64; break;
            case 18: d.directSlots[0].iova = Display::kBootIova; why = 64; break;
            case 19: d.directSlots[0].pages--; why = 128; break;
            case 20: d.directSlots[0].ubwc.active = true; why = 128; break;
            case 21: d.directSlots[0].compMemory = d.memory + 1; why = 128; break;
            case 22: d.directSlots[0].iova += 4096; why = 128; break;
            case 23: d.loseDma = true; why = 128; break;
            case 24: changeRoute = true; why = 256; break;
            case 25: d.pick = 4; why = 32; break;
        }
        assert(!d.tbPresentHalf(d.requests, d.surfaces, d.memory, 1600, 2560, 12800, frame));
        assert(get(Reason) == why && blocked == (why == 4 || why == 8 || why == 128));
        assert(!get(Submit) && !d.taken && !d.irq && !d.timerArmed && !d.transferred);
        assert(!reg(flush) && reg(0x4014) == Display::kBootIova && reg(0x6014) == Display::kBootIova);
    }
}

static void normal() {
    Display d;
    assert(d.tbRestore() && !d.tbConfirmed(false, 1));
    for (unsigned n = 0; n < 33; ++n) {
        unsigned i = n % 4;
        now += 10000000;
        assert(d.present(i));
        assert(d.irq && d.timerArmed && d.transferred && !d.shadowValid && !d.directBoot);
        assert(d.latchStart == now && d.taken == n+1 && get(Submit) == n+1);
        assert(!d.tbConfirmed(true, 5000000) && get(Confirm) == n);
        d.finish(i, 8000000);
        assert(get(Confirm) == n+1 && !blocked);
    }
    assert((get(Reason) >> 16) == 1000 && get(LatchAvg) == 8000 && get(LatchMax) == 8000);
    assert((tb321fu_ipados27_source_stats() & 7) == 7);
    assert(!d.present(0) && (get(Reason) & 64));
    completeAt = 2;
    assert(d.tbRestore() && sleeps == 2);
    assert(d.directBoot && d.shownSlot == -1 && d.shownStride == 6400);
    assert(reg(0x4014) == Display::kBootIova && reg(0x6014) == Display::kBootIova);
    assert((get(Hw) & 0xf00000) == 0xf00000 && native_legacy_direct[8] == 1);
    assert(d.tbRestore() && native_legacy_direct[8] == 1);
}

static void timeoutAndRecovery() {
    Display d;
    assert(d.present(0)); d.finish(0, 6000000);
    assert(d.present(1) && !d.present(2));
    assert(!d.tbConfirmed(true, 49999999) && !timedOut);
    assert(!d.tbConfirmed(true, 50000000) && timedOut && blocked);
    assert(!d.tbConfirmed(true, 80000000) && get(Timeout) == 1);
    assert(!d.present(2) && d.picks == 2 && get(Confirm) == 1);
    assert(!d.tbRestore() && sleeps == 24);
    assert(d.shownSlot == 0 && d.pendingSlot == 1 && d.latchRequest == d.requests + 1);
    assert(!d.directBoot && d.transferred && reg(flush) == 3);
    d.finish(1, 90000000);
    assert(blocked && get(Timeout) == 1 && get(Confirm) == 2);
    assert(!d.present(2) && d.picks == 2);
    completeAt = 25;
    assert(d.tbRestore() && d.directBoot && !d.present(3));
    assert(get(Reason) & 512);
}

static void cancelledFirstFrame() {
    Display d;
    assert(d.present(1) && d.shownSlot == -1);
    assert(!d.tbConfirmed(true, 50000000) && blocked);
    assert(!d.tbRestore() && sleeps == 24 && d.pendingSlot == 1);
    // The queue can cancel its request before the two pipes acknowledge a
    // switch. The first frame has no previously shown FP16 slot to fall back to.
    d.latchRequest = nullptr;
    d.transferred = false;
    assert(!d.present(2) && d.picks == 1);
    completeAt = 25;
    assert(d.tbRestore() && sleeps == 26 && d.directBoot && d.pendingSlot == -1);
    assert(!get(Confirm) && !d.present(3));
}

static void faults() {
    for (unsigned i = 0; i < 2; ++i) {
        Display d;
        assert(d.present(3));
        reg(flush) = 0;
        if (i) dma[1] |= 0x80000000;
        else reg(0x6014) = Display::kBootIova;
        assert(!d.tbConfirmed(false, 8000000) && !get(Confirm) && blocked);
        assert(get(Reason) == (i ? 1024u : 2048u) && d.pendingSlot == 3 && !d.present(2));
        if (!i) assert(!d.tbRestore() && d.pendingSlot == 3);
        dma[1] = 0x400; reg(0x6014) = d.directSlots[3].iova;
        completeAt = 1;
        assert(d.tbRestore() && d.directBoot && d.pendingSlot == -1);
    }
    Display d;
    assert(d.present(1)); d.finish(1, 10000000);
    assert(!d.tbRestore() && sleeps == 24 && reg(flush) == 3);
    assert(!d.directBoot && d.shownSlot == 1 && !native_legacy_direct[8]);
    completeAt = 25;
    assert(d.tbRestore() && d.directBoot && sleeps == 25);
    assert(d.present(2)); d.finish(2, 8000000);
    corruptAt = 26;
    assert(!d.tbRestore() && !d.directBoot && d.shownSlot == 2);
    reg(0x6034) = 0x03020001;
    dma[1]=0x80000000;
    assert(!d.tbRestore() && !d.directBoot && d.shownSlot == 2);
    dma[1]=0x400;
    assert(d.tbRestore() && d.directBoot);
}

static void snapshot() {
    Display d;
    IOMemoryMap map;
    IOMemoryDescriptor &memory = d.memory[0];
    alignas(8) static uint8_t src[frame];
    alignas(8) static uint8_t dst[frame/2];
    auto copy = [&](uint32_t stride, uint64_t n) {
        Display::tbHalfSnapshot(&memory, 1600, 2560, stride, dst, n, 6400);
    };
    copy(12800, sizeof dst);
    memory.mapping = &map;
    copy(6400, sizeof dst);
    assert(!map.releases && !cleans);
    copy(12800, sizeof dst);
    map.address = reinterpret_cast<uintptr_t>(src);
    --map.length; copy(12800, sizeof dst);
    assert(map.releases == 2 && !cleans);
    ++map.length; copy(12800, sizeof dst - 1);
    assert(map.releases == 3 && cleans == 1 && !(get(Hw) & (1u << 24)));
    copy(12800, sizeof dst);
    assert(map.releases == 4 && cleans == 2 && (get(Hw) & (1u << 24)));
    assert(dst[3] == 255 && dst[sizeof dst - 1] == 255);
}

static void cscControls() {
    for (unsigned code=0;code<=3;++code) {
        Display d;
        reg(0x5a00)=reg(0x7a00)=code;
        assert(d.present(0));
        assert(pipeCheck==code*5 && reg(0x5a00)==0 && reg(0x7a00)==0);
        d.finish(0,8000000);
        assert(d.present(1));
        d.finish(1,8000000);
        completeAt=1;
        assert(d.tbRestore() && reg(0x5a00)==code && reg(0x7a00)==code);
        reg(0x5a00)=code^1;
        assert(!d.present(2) && !reg(flush));
    }
    for(unsigned code=0;code<5;++code) {
        Display d;
        reg(0x5a00)=code;
        reg(0x7a00)=code<4?code^1:code;
        assert(!d.present(1) && !d.picks && !reg(flush) && !captured);
    }
}

static void dailyDisplay() {
    uint32_t out[14];
    // Earlier probe 1 tests exercised latches and every refusal without
    // contributing to the daily probe. Probe 0 must remain passive too.
    const unsigned inactive[] = {1, 0};
    for (unsigned p : inactive) {
        gateProbe = p;
        Display d;
        for (unsigned i = 0; i < 2; ++i) {
            assert(d.present(i));
            now += 9000000;
            d.finish(i, 8000000);
            assert(!d.present(i));
        }
        memset(out, 0xff, sizeof out);
        tb321fu_ipados27_daily_display(out);
        for (uint32_t value : out) assert(value == 0);
    }

    gateProbe = 2;
    Display d;
    mode = 3;
    start();
    sourceFlags = 0;
    now = 0;
    assert(d.present(0));
    assert(!d.tbConfirmed(true, 5000000));
    tb321fu_ipados27_daily_display(out);
    for (uint32_t value : out) assert(value == 0);
    d.finish(0, 8000000);
    tb321fu_ipados27_daily_display(out);
    for (uint32_t value : out) assert(value == 0);

    // Probe the exact boundaries and one nanosecond above each. Even a
    // zero-duration interval counts once. Totals must match at every step.
    const uint32_t bounds[] = {9, 12, 17, 25, 34, 50, 100};
    uint32_t expected[8] = {};
    auto step = [&](unsigned bucket, uint64_t elapsed) {
        const unsigned id = get(Confirm) % 4;
        assert(d.present(id));
        now += elapsed;
        d.finish(id, 8000000);
        ++expected[bucket];
        tb321fu_ipados27_daily_display(out);
        uint32_t sum = 0;
        for (unsigned k = 0; k < 8; ++k) {
            assert(out[k] == expected[k]);
            sum += out[k];
        }
        assert(sum + 1 == get(Confirm) && out[8] == now / 1000000);
    };
    step(0, 0);
    for (unsigned i = 0; i < 7; ++i) {
        step(i, bounds[i] * 1000000ull);
        step(i + 1, bounds[i] * 1000000ull + 1);
    }
    step(7, 123456789);
    step(0, 1000000);
    assert(out[9] == 123456);
    for (const auto &memory : d.memory) assert(!memory.reads);
    assert(!tb321fu_ipados27_source_stats());

    const unsigned shown = unsigned(d.shownSlot), other = (shown + 1) % 4;
    d.snapshotPin.pinned = int(shown);
    assert(!d.present(shown)); // Same slot takes precedence over alias and pin.
    d.snapshotPin.pinned = int(other);
    const uint32_t saved = d.directSlots[other].iova;
    d.directSlots[other].iova = d.directSlots[shown].iova;
    assert(!d.present(other)); // Distinct slot with aliased address.
    d.directSlots[other].iova = saved;
    assert(!d.present(other)); // Only the pin prevents this submission.
    assert(get(Reason) == 64 && !reg(flush));
    d.snapshotPin.pinned = -1;
    assert(!d.present(other, 1));
    dma[0] = 0;
    assert(!d.present(other) && blocked);
    assert(!d.present(other)); // Already blocked, with no new reason bit.
    tb321fu_ipados27_daily_display(out);
    assert(out[10] == 1 && out[11] == 1 && out[12] == 1 && out[13] == 3);
    assert(get(Reason) == (64 | 2 | 4) && get(Submit) == get(Confirm));
    assert(!d.irq && !d.timerArmed && !reg(flush) && d.shownSlot == int(shown));
}

static void repeatOptIn() {
    for(unsigned capture=0;capture<=2;++capture)
        for(unsigned fb=1;fb<=3;++fb)
            for(unsigned option=0;option<=2;++option) {
                Display d;
                gateProbe=capture; mode=fb; repeatArg=option; start();
                const bool allowed=capture!=1 && fb==3 && option==1;
                assert(repeatEnabled()==allowed);
                if(allowed)continue;
                assert(d.present(0));
                d.finish(0,8000000);
                assert(!d.present(0) && get(Reason)==64 && !frameReads && !reg(flush));
            }
}

static void firstFrame(Display &d) {
    gateProbe=2;mode=3;half=1;repeatArg=1;start();
    assert(repeatEnabled() && d.present(0));
    d.finish(0,8000000);
    assert(!frameReads && !get(Reason) && get(Confirm)==1);
}

static void repeatRefusal() {
    for(unsigned i=0;i<33;++i) {
        Display d;
        firstFrame(d);
        unsigned why=64;
        switch(i) {
            case  0: d.directSlots[0].surface=d.surfaces+1;break;
            case  1: d.directSlots[0].memory=d.memory+1;break;
            case  2: d.scanReturn.last=d.memory+1;break;
            case  3: d.scanReturn.handedBack=d.memory;break;
            case  4: d.snapshotPin.pinned=0;break;
            case  5: d.snapshotPin.deferred=true;break;
            case  6: d.pendingSlot=1;break;
            case  7: d.stagedSlot=1;break;
            case  8: d.transferred=true;break;
            case  9: d.gpuBypass=true;break;
            case 10: d.gpuRequest=d.requests+1;break;
            case 11: d.shownStride=6400;break;
            case 12: d.takenRequest=d.requests;break;
            case 13: d.wrongHead=true;break;
            case 14: d.validated=false;break;
            case 15: d.directSlots[0].pages=7999;why=128;break;
            case 16: d.directSlots[0].ubwc.active=true;why=128;break;
            case 17: d.directSlots[0].compMemory=d.memory+1;why=128;break;
            case 18: staleCompanion=true;break;
            case 19: d.primary=false;break;
            case 20: native_legacy_panel_off=1;break;
            case 21: asleep=true;break;
            case 22: d.mdpMap=nullptr;break;
            case 23: d.mapping.physical++;break;
            case 24: d.mapping.address++;break;
            case 25: d.mapping.length=0x3626f;break;
            case 26: d.traceGpuComplete=false;why=1;break;
            case 27: d.gPanelBlanked=true;why=1;break;
            case 28: d.snapshotPin.busy=true;why=1;break;
            case 29: badVote=true;break;
            case 30: reg(0x3526c)=~0u;break;
            case 31: reg(0x3626c)=0;break;
            case 32: noCounter=true;break;
        }
        assert(!d.present(0) && !d.tbRepeat.issued && !reg(flush) && !sleeps);
        assert(get(Reason)==why && get(Confirm)==1 && get(Submit)==1 && !repeatConfirmed);
        assert((i>=30)==bool(frameReads) && d.taken==1 && !d.latchRequest);
        assert(dailyRefusals[SameSlot]==unsigned(why==64));
        if(i==19 || (i>=21 && i<=25) || i==29) {
            assert(!d.tbRestore() && !sleeps && !reg(flush));
            assert(!d.directBoot && d.shownSlot==0 && reg(0x4014)==d.directSlots[0].iova);
            assert(reg(0x6014)==reg(0x4014));
        } else if(i==20 || i==27) {
            completeAt=1;
            assert(d.tbRestore() && sleeps==1 && d.directBoot && d.shownSlot==-1);
            assert(reg(0x4014)==Display::kBootIova && reg(0x6014)==Display::kBootIova);
        }
    }
}

static void repeatProgress() {
    Display d;
    firstFrame(d);
    stepAtFlush=true;
    assert(d.present(0) && d.tbRepeat.issued && d.tbRepeat.valid && frameReads==2);
    assert(reg(flush)==3 && d.taken==2 && d.irq && d.timerArmed && !stepAtFlush);
    assert(d.tbRepeat.frame[0]==1901 && d.tbRepeat.frame[1]==2032);
    assert(!d.tbConfirmed(true,1000000) && frameReads==2);
    reg(flush)=0;
    assert(!d.tbConfirmed(false,2000000));  // A stale IRQ with both old addresses.
    ++reg(leftFrame);
    assert(!d.tbConfirmed(false,8000000));  // Right link stalled.
    ++reg(rightFrame);
    d.snapshotPin.busy=true;
    assert(!d.tbConfirmed(false,8500000));
    d.snapshotPin.busy=false;d.scanReturn.wouldReturn=true;
    assert(!d.tbConfirmed(false,9000000));
    d.scanReturn.wouldReturn=false;
    d.wrongHead=true;
    assert(!d.tbConfirmed(false,9300000));
    d.wrongHead=false;
    assert(!sleeps && !repeatConfirmed && get(Confirm)==1 && d.shownSlot==d.pendingSlot);
    d.finish(0,9400000);
    assert(get(Confirm)==2 && repeatConfirmed==1 && !get(Reason) && !d.tbRepeat.issued);
    uint32_t stats[16];
    tb321fu_ipados27_video_stats(stats);
    assert(stats[Reason]==0x8000 && !dailyRefusals[SameSlot]);

    // Both counters can cross zero. Skew of one sampled edge is allowed.
    reg(leftFrame)=~0u;reg(rightFrame)=~0u-1;
    assert(d.present(0));
    reg(leftFrame)=reg(rightFrame)=0;
    d.finish(0,12000000);
    assert(repeatConfirmed==2 && d.scanReturn.last==d.memory);
    reg(leftFrame)=0xffff;reg(rightFrame)=0xfffe;
    assert(d.present(0));
    reg(leftFrame)=0;reg(rightFrame)=0xffff;
    d.finish(0,8000000);
    assert(repeatConfirmed==3);
    const unsigned reads=frameReads;
    assert(d.present(1));
    d.finish(1,8000000);
    assert(frameReads==reads && d.shownSlot==1 && !sleeps && !d.memory[0].reads);
}

static void repeatFaults() {
    for(unsigned i=0;i<11;++i) {
        Display d;
        firstFrame(d);
        failBaseline=i==0;
        assert(d.present(0) && d.tbRepeat.issued && d.latchRequest);
        failBaseline=false;
        reg(flush)=0;
        ++reg(leftFrame);++reg(rightFrame);
        switch(i) {
            case 0: assert(!d.tbRepeat.valid && blocked && get(Reason)==2048);break;
            case 1: --reg(leftFrame);break;
            case 2: reg(rightFrame)-=2;break;
            case 3: reg(rightFrame)+=100;reg(leftFrame)+=100;break;
            case 4: reg(leftFrame)+=2;break;
            case 5: reg(0x6014)=Display::kBootIova;break;
            case 6: dma[1]|=2;break;
            case 7: asleep=true;break;
            case 8: badVote=true;break;
            case 9: ++d.taken;break;
            case 10: d.scanReturn.handedBack=d.memory;break;
        }
        assert(!d.tbConfirmed(false,8000000) && !repeatConfirmed && !sleeps);
        assert(!d.tbConfirmed(false,50000000) && timedOut && blocked && get(Timeout)==1);
        assert(get(Confirm)==1 && d.tbRepeat.issued && d.pendingSlot==0 && d.latchRequest);
        assert(!d.present(1));
        if(i==5 || i==0)assert(get(Reason)&2048);
        if(i==6)assert(get(Reason)&1024);
    }
    Display d;
    firstFrame(d);
    assert(d.present(0));
    reg(flush)=0;
    ++reg(leftFrame);
    assert(!d.tbConfirmed(false,50000000) && blocked && get(Timeout)==1);
    // A genuinely late edge can release the held request, but direct
    // submissions stay disabled and the timeout remains visible.
    ++reg(rightFrame);
    d.finish(0,51000000);
    uint32_t stats[16];tb321fu_ipados27_video_stats(stats);
    assert(stats[Reason]==(0x8000|512) && get(Reason)==512 && !d.present(1));
}

static void repeatRecovery() {
    // A failed post-flush read must not wedge the queue or allow a stale edge.
    for(unsigned i=0;i<8;++i) {
        Display d;
        firstFrame(d);
        failBaseline=true;
        assert(d.present(0) && !d.tbRepeat.valid && blocked);
        failBaseline=false;
        assert(!d.tbConfirmed(true,1000000));
        reg(flush)=0;
        ++reg(leftFrame);++reg(rightFrame);
        switch(i) {
            case 0: d.wrongHead=true;break;
            case 1: d.snapshotPin.busy=true;break;
            case 2: dma[1]|=2;break;
            case 3: ++reg(0x6014);break;
            case 4: d.scanReturn.handedBack=d.memory;break;
            case 5: badVote=true;break;
            case 6: noCounter=true;break;
            case 7: ++d.taken;break;
        }
        assert(!d.tbConfirmed(false,8000000) && !d.tbRepeat.valid && !repeatConfirmed);
        d.wrongHead=d.snapshotPin.busy=badVote=noCounter=false;
        d.scanReturn.handedBack=nullptr;
        dma[1]=0x400;reg(0x6014)=reg(0x4014);d.taken=2;
        assert(!d.tbConfirmed(false,9000000) && d.tbRepeat.valid && !repeatConfirmed);
        assert(!d.tbConfirmed(false,10000000));
        ++reg(leftFrame);
        assert(!d.tbConfirmed(false,16000000));
        ++reg(rightFrame);
        d.finish(0,17000000);
        assert(blocked && repeatConfirmed==1 && get(Reason)&2048 && !d.present(1));
        completeAt=1;
        assert(d.tbRestore() && d.directBoot && d.shownSlot==-1);
    }
    {
        Display d;
        firstFrame(d);
        assert(d.present(0));
        reg(flush)=0;
        ++reg(leftFrame);++reg(rightFrame);
        assert(!d.tbConfirmed(false,132000000000ull) && timedOut && blocked);
        assert(!d.tbConfirmed(false,132001000000ull) && !repeatConfirmed);
        ++reg(leftFrame);++reg(rightFrame);
        d.finish(0,132009000000ull);
        assert(repeatConfirmed==1 && get(Timeout)==1);
    }
    for(unsigned i=0;i<=1;++i) {
        Display d;
        firstFrame(d);
        if(i) assert(d.present(0));
        loseVoteAt=completeAt=1;
        assert(!d.tbRestore() && sleeps==1 && !d.directBoot && d.shownSlot==0);
        assert(!reg(flush) && reg(0x4014)==(i?d.directSlots[0].iova:Display::kBootIova));
        badVote=false;
        assert(d.tbRestore() && d.directBoot);
    }
}

static void repeatCancellation() {
    Display d;
    firstFrame(d);
    assert(d.present(0));
    blocked=true;reason(8192);
    // Model cancelSwapsAfterTimeout's failed directToBoot. The family
    // drops the request, while the unknown mapping must remain pinned.
    assert(!d.tbRestore() && sleeps==24 && d.pendingSlot==0 && d.tbRepeat.issued);
    d.latchRequest=d.takenRequest=nullptr;
    d.transferred=false;
    reg(flush)=0;
    ++reg(leftFrame);++reg(rightFrame);
    assert(!d.tbConfirmed(false,9000000) && !repeatConfirmed && get(Confirm)==1);
    assert(!d.present(1) && d.pendingSlot==0 && d.shownSlot==0);
    badVote=true;
    assert(!d.tbRestore() && d.tbRepeat.issued && sleeps==24);
    badVote=false;
    noCounter=true; // Valid power and DMA allow a verified GOP return.
    completeAt=25;
    assert(d.tbRestore() && d.directBoot && !d.tbRepeat.issued && d.pendingSlot==-1);
    assert(!d.tbConfirmed(false,9000000) && !repeatConfirmed && get(Reason)==8192);
}

static void repeatQueuedBlank() {
    // validateSwapRequest sets gPanelBlanked and native_legacy_panel_off as
    // soon as a blank swap enters the queue, while the preceding same-slot
    // repeat can still be awaiting its VBlank confirmation.
    Display d;
    firstFrame(d);
    assert(d.present(0) && d.tbRepeat.issued && d.latchRequest);
    d.gPanelBlanked=true;
    native_legacy_panel_off=1;
    ++reg(leftFrame);++reg(rightFrame);
    d.finish(0,6800000);
    assert(get(Confirm)==2 && repeatConfirmed==1 && !timedOut && !blocked && !get(Reason));
    assert(!d.present(0) && !d.present(1) && get(Reason)==1);
    completeAt=1;
    assert(d.tbRestore() && sleeps==1 && d.directBoot && d.shownSlot==-1);
    assert(reg(0x4014)==Display::kBootIova && reg(0x6014)==Display::kBootIova);

    // Subsequent visible swap clears logical blanking and resumes repeat scanout.
    d.gPanelBlanked=false;
    native_legacy_panel_off=0;
    assert(d.present(0) && !d.tbRepeat.issued);
    d.finish(0,7000000);
    assert(d.present(0) && d.tbRepeat.issued && d.tbRepeat.valid);
    ++reg(leftFrame);++reg(rightFrame);
    d.finish(0,7000000);
    assert(get(Confirm)==4 && repeatConfirmed==2 && !timedOut && !blocked && !get(Timeout));
}

int main() {
    (void)&tb_video::cpu;
    parameters();
    refusal();
    normal();
    timeoutAndRecovery();
    cancelledFirstFrame();
    faults();
    snapshot();
    cscControls();
    dailyDisplay();
    repeatOptIn();
    repeatRefusal();
    repeatProgress();
    repeatFaults();
    repeatRecovery();
    repeatCancellation();
    repeatQueuedBlank();
    puts("PASS FP16 gates, daily counters and opt-in same-slot flush, paired edges, wrap, faults, queued blank and cancellation");
}
