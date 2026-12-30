// SPDX-License-Identifier: BSD-2-Clause-Patent
// Passive progress telemetry. No register reads, requests to the PMIC,
// new wakeups, frequency votes or changes to thermal and charging policy.
#include "Tb321fuDailyPower27.h"
#include "Tb321fuGovWindow27.h"
#include "PadThermal.h"

namespace {
// Each producer is serialized by its owner. Atomic words plus an even/odd
// sequence reject a partially published round. A progress reader never spins
// or blocks if it preempts the writer.
template<unsigned N>
struct CachedRound {
    uint32_t sequence;
    uint32_t words[N];

    void publish(const uint32_t (&src)[N]) {
        const uint32_t start = __atomic_load_n(&sequence, __ATOMIC_RELAXED);
        __atomic_store_n(&sequence, start + 1u, __ATOMIC_SEQ_CST);
        for (unsigned i = 0; i < N; ++i)
            __atomic_store_n(words + i, src[i], __ATOMIC_SEQ_CST);
        __atomic_store_n(&sequence, start + 2u, __ATOMIC_SEQ_CST);
    }

    bool read(uint32_t (&dst)[N]) const {
        const uint32_t before = __atomic_load_n(&sequence, __ATOMIC_SEQ_CST);
        if (before & 1u) return false;
        for (unsigned i = 0; i < N; ++i)
            dst[i] = __atomic_load_n(words + i, __ATOMIC_SEQ_CST);
        return __atomic_load_n(&sequence, __ATOMIC_SEQ_CST) == before;
    }
};

CachedRound<6> battery;
CachedRound<4> cpu;
// Keep the ordinary four-word cache untouched in the default configuration.
// The timed variant commits all four domains and the window in a single round.
// Write the inactive slot before flipping the index. A progress read that
// interrupts one publication can still take the last complete observation.
constexpr unsigned timedWords = 24;
CachedRound<timedWords> timedCpu[2];
uint32_t timedIndex;

static void readThermal(uint32_t *out) {
    const uint32_t before = __atomic_load_n(&tb321fu_thermal_sequence, __ATOMIC_ACQUIRE);
    if (before & 1u) return;
    if (__atomic_load_n(&tb321fu_thermal_stage, __ATOMIC_ACQUIRE) != 2u) return;
    const uint32_t n = __atomic_load_n(&tb321fu_thermal_samples, __ATOMIC_ACQUIRE);
    if (!n) return;
    int32_t peak = PAD_THERMAL_NONE;
    for (unsigned i = PAD_TG_CPU_D0; i <= PAD_TG_CPUSS; ++i) {
        const int32_t mc = __atomic_load_n(&tb321fu_thermal_now[i], __ATOMIC_ACQUIRE);
        if (mc >= -40000 && mc <= 150000 && mc > peak) peak = mc;
    }
    const int32_t gpu = __atomic_load_n(&tb321fu_thermal_now[PAD_TG_GPU], __ATOMIC_ACQUIRE);
    if (__atomic_load_n(&tb321fu_thermal_sequence, __ATOMIC_ACQUIRE) != before) return;
    if (peak != PAD_THERMAL_NONE) {
        out[0] |= 1u;
        out[1] = static_cast<uint32_t>(peak);
    }
    if (gpu >= -40000 && gpu <= 150000) {
        out[0] |= 2u;
        out[2] = static_cast<uint32_t>(gpu);
    }
}
} // namespace

extern "C" void tb321fu_ipados27_power_battery(const Tb321fuBatteryReading *r) {
    uint32_t sample[6] = {};
    const int percent = tb321fu_battery_percent(r);
    if (percent >= 0) {
        const int32_t uv = r->values[TbVoltage];
        sample[0] = (1u << 3) | (1u << 6);
        sample[2] = static_cast<uint32_t>(uv / 1000);
        sample[5] = static_cast<uint32_t>(percent) |
                    (static_cast<uint32_t>(r->values[TbOnline]) << 8) |
                    (static_cast<uint32_t>(r->values[TbStatus]) << 9);
        if ((r->valid & (1u << TbTemperature)) && r->values[TbTemperature] >= -4000 &&
            r->values[TbTemperature] <= 9000) {
            sample[0] |= 1u << 2;
            sample[1] = static_cast<uint32_t>(r->values[TbTemperature] * 10);
        }
        if (r->valid & (1u << TbCurrent)) {
            const int32_t ua = r->values[TbCurrent];
            sample[0] |= (1u << 4) | (1u << 5);
            sample[3] = static_cast<uint32_t>(ua / 1000);
            sample[4] = static_cast<uint32_t>(static_cast<int64_t>(ua) * uv / 1000000000LL);
        }
    }
    battery.publish(sample);
}

static void packCpu(uint32_t *sample, const volatile uint32_t *mhz, const volatile uint32_t *busy) {
    for (unsigned i = 0; i < 4; ++i) {
        const uint32_t freq = mhz[i], load = busy[i];
        if (freq && freq <= UINT16_MAX && load <= 100u) sample[i] = (freq << 16) | load;
    }
}

extern "C" void tb321fu_ipados27_power_cpu(const volatile uint32_t *mhz,
                                            const volatile uint32_t *busy) {
    uint32_t sample[4] = {};
    packCpu(sample, mhz, busy);
    cpu.publish(sample);
}

extern "C" void tb321fu_ipados27_power_cpu_timed(const volatile uint32_t *mhz,
                                                  const volatile uint32_t *busy,
                                                  const tb_gov_window *w) {
    uint32_t sample[timedWords] = {};
    packCpu(sample, mhz, busy);
    if (w && w->seq) {
        sample[4] = static_cast<uint32_t>(w->end_ticks);
        sample[5] = static_cast<uint32_t>(w->end_ticks >> 32);
        sample[6] = w->seq;
        sample[7] = w->window_us;
        sample[8] = w->ticks;
        sample[9] = w->max_span_us;
        sample[10] = w->excess_ticks;
        sample[11] = w->paired_ticks;
        sample[12] = w->max_lower_us;
        sample[13] = w->max_lower_permille;
        sample[14] = w->incomplete_ticks;
        // The four IDL1 CPU masks occupy bits 0..7 only. Reuse bits
        // 8..15 for the corresponding IDL2 bytes in this same publication.
        sample[15] = (w->unavailable_mask & 0xffu) | ((w->idle_pairs << 8) & 0xff00u);
        sample[16] = (w->regressed_mask & 0xffu) | (w->idle_pairs & 0xff00u);
        sample[17] = w->first_incomplete;
        sample[18] = w->max_regressed_us;
        sample[19] = (w->excess_mask & 0xffu) | ((w->idle_pairs >> 8) & 0xff00u);
        sample[20] = w->max_excess_us;
        sample[21] = w->outside_ticks;
        sample[22] = (w->outside_mask & 0xffu) | ((w->idle_pairs >> 16) & 0xff00u);
        sample[23] = w->max_outside_us;
        // The upper halfwords are private to this cache. Neither IDL format sees them.
        const uint64_t votes = w->ddr_votes;
        sample[15] |= static_cast<uint32_t>(votes << 16);
        sample[16] |= static_cast<uint32_t>(votes) & 0xffff0000u;
        sample[19] |= static_cast<uint32_t>(votes >> 16) & 0xffff0000u;
        sample[22] |= static_cast<uint32_t>(votes >> 32) & 0xffff0000u;
    }
    const uint32_t next = __atomic_load_n(&timedIndex, __ATOMIC_RELAXED) ^ 1u;
    timedCpu[next].publish(sample);
    __atomic_store_n(&timedIndex, next, __ATOMIC_RELEASE);
}

static void readBase(uint32_t *out) {
    for (unsigned i = 0; i < 12; ++i) out[i] = 0;
    readThermal(out);
    uint32_t pack[6];
    if (battery.read(pack)) {
        out[0] |= pack[0];
        for (unsigned i = 1; i < 6; ++i) out[2 + i] = pack[i];
    }
}

static void readDomains(uint32_t *out, const uint32_t *domains) {
    for (unsigned i = 0; i < 4; ++i) {
        if (domains[i]) out[0] |= 1u << (7 + i);
        out[8 + i] = domains[i];
    }
}

extern "C" void tb321fu_ipados27_power_stats(uint32_t out[12]) {
    if (!out) return;
    readBase(out);
    uint32_t domains[4];
    if (cpu.read(domains)) readDomains(out, domains);
}

extern "C" void tb321fu_ipados27_power_stats_timed(uint32_t out[12], tb_gov_window *w) {
    if (w) *w = {};
    if (!out) return;
    readBase(out);
    uint32_t sample[timedWords];
    const uint32_t index = __atomic_load_n(&timedIndex, __ATOMIC_ACQUIRE);
    if (!timedCpu[index].read(sample)) return;
    readDomains(out, sample);
    if (!w || !sample[6]) return;
    w->end_ticks = sample[4] | (static_cast<uint64_t>(sample[5]) << 32);
    w->seq = sample[6];
    w->window_us = sample[7];
    w->ticks = sample[8];
    w->max_span_us = sample[9];
    w->excess_ticks = sample[10];
    w->paired_ticks = sample[11];
    w->max_lower_us = sample[12];
    w->max_lower_permille = sample[13];
    w->incomplete_ticks = sample[14];
    w->unavailable_mask = sample[15] & 0xffu;
    w->regressed_mask = sample[16] & 0xffu;
    w->first_incomplete = sample[17];
    w->max_regressed_us = sample[18];
    w->excess_mask = sample[19] & 0xffu;
    w->max_excess_us = sample[20];
    w->outside_ticks = sample[21];
    w->outside_mask = sample[22] & 0xffu;
    w->max_outside_us = sample[23];
    w->ddr_votes = (sample[15] >> 16) | (sample[16] & 0xffff0000u) |
                   (static_cast<uint64_t>(sample[19] & 0xffff0000u) << 16) |
                   (static_cast<uint64_t>(sample[22] & 0xffff0000u) << 32);
    w->idle_pairs = ((sample[15] & 0xff00u) >> 8) | (sample[16] & 0xff00u) |
                    ((sample[19] & 0xff00u) << 8) | ((sample[22] & 0xff00u) << 16);
}
