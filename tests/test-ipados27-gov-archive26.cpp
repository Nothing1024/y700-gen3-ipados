// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only integration. No kernel clock, firmware, boot or device access.
#include "Tb321fuDailyPower27.h"
#include "Tb321fuGovWatch27.h"
#include "Tb321fuLoad27.h"
#include "PadThermal.h"
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <thread>

extern "C" {
volatile uint32_t tb321fu_thermal_stage;
volatile uint32_t tb321fu_thermal_samples;
volatile uint32_t tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];
}

static void absolutetime_to_nanoseconds(uint64_t ticks, uint64_t *ns) { *ns = ticks; }
static volatile uint32_t gGovMeanMHz[4] = {401, 402, 403, 404};
static volatile uint32_t gGovMeanBusy[4] = {4, 5, 6, 7};
static uint64_t governorVotes() { return 0; }
#include "publish.inc"

static void initial() {
    uint32_t data[12] = {};
    tb_gov_window w = {};
    w.seq = 42;
    tb321fu_ipados27_power_stats_timed(nullptr, &w);
    assert(!w.seq);
    tb321fu_ipados27_power_cpu(gGovMeanMHz, gGovMeanBusy);
    tb321fu_ipados27_power_stats_timed(data, &w);
    assert(!data[0] && !w.seq);
    assert(governorUs(0, true) == 0 && governorUs(999, true) == 1);
    assert(governorUs(999, false) == 0 && governorUs(1000, true) == 1);
    assert(governorUs(UINT64_MAX, true) == UINT32_MAX);
    tb321fu_gov27::Watch watch = {};
    uint64_t idle[8] = {};
    watch.prime(idle);
    idle[2] = 16800;
    watch.observe(idle, 10000, 6801);
    idle[2] += 3000;
    watch.observe(idle, 10000, 801);
    publishGovernorWindow(watch, 0xabcdef1234567890ULL, 5000123789ULL);
    assert(!watch.window().ticks);
    tb321fu_ipados27_power_stats_timed(data, &w);
    assert(w.end_ticks == 0xabcdef1234567890ULL && w.window_us == 5000123);
    assert(w.seq == 1 && w.ticks == 2 && w.max_span_us == 7);
    assert(w.excess_ticks == 1 && w.paired_ticks == 1 && !w.incomplete_ticks);
    assert(w.max_lower_us == 5 && w.max_lower_permille == 599);
    assert(w.excess_mask == 4 && w.max_excess_us == 7 && !w.first_incomplete);
    assert(!w.outside_ticks && !w.outside_mask && !w.max_outside_us);
    assert(data[0] == 0x780 && data[10] == (403u << 16 | 6u));
    watch.observe(idle, 10000, 1);
    publishGovernorWindow(watch, 0xabcdef1281234567ULL, 5000012345ULL);
    tb321fu_ipados27_power_stats_timed(data, &w);
    assert(w.seq == 2 && w.ticks == 1 && w.max_span_us == 1 && w.window_us == 5000012);
    assert(!w.excess_ticks && !w.paired_ticks && !w.max_lower_us && !w.max_lower_permille);
    assert(!w.excess_mask && !w.max_excess_us && !w.max_regressed_us);
    idle[4] = UINT64_MAX;
    idle[2] -= 2001;
    idle[6] = 12000;
    watch.observe(idle, 10000, 999);
    publishGovernorWindow(watch, 0xabcdef1285234567ULL, 5000000000ULL);
    tb321fu_ipados27_power_stats_timed(data, &w);
    assert(w.seq == 3 && w.ticks == 1 && w.incomplete_ticks == 1 && w.first_incomplete == 1);
    assert(w.unavailable_mask == 16 && w.regressed_mask == 4 && w.max_regressed_us == 3);
    assert(w.excess_mask == 64 && w.max_excess_us == 2);
    assert(w.outside_mask == 64 && w.outside_ticks == 1 && w.max_outside_us == 2);
}

static tb_gov_window sample(uint32_t n) {
    return {(uint64_t(n + 4) << 32) | (n ^ 0xbadbeefu), n, 5000000 + n, 500 + n % 51,
            n + 4, 40 + n % 20, 1 + n % 11, n, n % 1001, n % 3,
            n % 3 == 2 ? 8u : 0u, n % 3 ? 32u : 0u, n % 3 ? n % 400 + 1 : 0u,
            n % 3 ? n + 3 : 0u, 7u, n + 5, n % 20 + 1, 3u, n + 1, 0u, 0u};
}

static void publish(uint32_t n) {
    uint32_t mhz[4], busy[4];
    for (unsigned i = 0; i < 4; ++i) {
        mhz[i] = 300 + n % 2000 + i;
        busy[i] = (n + i) % 101;
    }
    const auto w = sample(n);
    tb321fu_ipados27_power_cpu_timed(mhz, busy, &w);
}

static uint32_t readback() {
    uint32_t data[14];
    memset(data, 0xac, sizeof(data));
    tb_gov_window w = {};
    tb321fu_ipados27_power_stats_timed(data + 1, &w);
    assert(data[0] == 0xacacacac && data[13] == 0xacacacac);
    if (!w.seq) {
        for (int i = 1; i < 13; ++i) assert(!data[i]);
        return 0;
    }
    assert(data[1] == 0x780);
    const auto e = sample(w.seq);
    assert(w.end_ticks == e.end_ticks && w.window_us == e.window_us && w.ticks == e.ticks);
    assert(w.max_span_us == e.max_span_us && w.incomplete_ticks == e.incomplete_ticks);
    assert(w.paired_ticks == e.paired_ticks && w.excess_ticks == e.excess_ticks);
    assert(w.max_lower_us == e.max_lower_us && w.max_lower_permille == e.max_lower_permille);
    assert(w.unavailable_mask == e.unavailable_mask && w.regressed_mask == e.regressed_mask);
    assert(w.first_incomplete == e.first_incomplete && w.max_regressed_us == e.max_regressed_us);
    assert(w.excess_mask == e.excess_mask && w.max_excess_us == e.max_excess_us);
    assert(w.outside_ticks == e.outside_ticks && w.outside_mask == e.outside_mask &&
           w.max_outside_us == e.max_outside_us);
    for (unsigned i = 0; i < 4; ++i) {
        assert((data[i + 9] >> 16) == 300 + w.seq % 2000 + i);
        assert((data[i + 9] & 0xffffu) == (w.seq + i) % 101);
    }
    return w.seq;
}

static void concurrent() {
    constexpr unsigned count = 100000;
    std::atomic<bool> started{false};
    publish(1);
    std::thread writer([&] {
        while (!started.load()) std::this_thread::yield();
        for (uint32_t n = 2; n <= count; ++n) publish(n);
    });
    assert(readback() == 1);
    started.store(true);
    for (unsigned i = 0; i < count; ++i) readback();
    writer.join();
    assert(readback() == count);
    uint32_t data[12] = {};
    tb321fu_ipados27_power_stats(data);
    for (unsigned i = 0; i < 4; ++i)
        assert(data[i + 8] == (gGovMeanMHz[i] << 16 | gGovMeanBusy[i]));
}

static void archive(unsigned mode) {
    tb_load_history h = {};
    uint32_t sum[64] = {}, guard[TB_LOAD_ARCHIVE_WORDS + 2];
    auto out = guard + 1;
    h.startup_enabled = mode >= 1;
    h.governor_enabled = mode >= 2;
    h.peaks_enabled = mode >= 3;
    h.idle_enabled = mode == 4;
    const unsigned length = mode == 4 ? 9144 : mode == 3 ? 7992 : mode == 2 ? 6912 : (mode ? 5760 : 3456);
    for (unsigned i = 0; i < 18; ++i) {
        sum[2] = (i + 1) * 5;
        sum[3] = 17000 + 5000 * i;
        sum[63] = 0xb0010000 + i;
        auto cpu = tb_load_begin(&h, sum, 1);
        assert(cpu);
        tb_load_kernel_task(cpu, 1850 * i);
        if (mode) tb_startup_begin(&h, cpu);
        auto w = sample(i);
        const uint64_t age = i == 1 ? (uint64_t(UINT32_MAX) + 1) : 20 * i;
        if (mode >= 2) tb_governor_record(&h, cpu, i == 2 ? nullptr : &w, age);
        if (mode >= 3) {
            tb_peak_sample peaks = {};
            peaks.samples = i == 9 ? 0 : 10 + i;
            for (int g = 0; g < 7; ++g) peaks.mc[g] = (g - 1) * 15000 + int(i) * 100;
            peaks.mc[7] = INT32_MIN;
            tb_peaks_record(&h, cpu, i == 0 ? nullptr : &peaks);
        }
        memset(guard, 0x45, sizeof(guard));
        assert(tb_load_archive(&h, out) == (i ? length : 0));
        if (i) {
            for (unsigned p = i * 48; p < 864; ++p) assert(!out[p]);
            if (mode) for (unsigned p = 864 + i * 32; p < 1440; ++p) assert(!out[p]);
            if (mode >= 2) for (unsigned p = 1440 + i * 16; p < 1728; ++p) assert(!out[p]);
            if (mode == 4) for (unsigned p = 1998 + i * 16; p < 2286; ++p) assert(!out[p]);
            if (mode >= 3) for (unsigned p = 1728 + i * 15; p < 1998; ++p) assert(!out[p]);
        } else assert(*out == 0x45454545u);
        tb_load_commit(&h, cpu);
        assert(tb_load_archive(&h, out) == length);
        assert(guard[0] == 0x45454545u && out[length / 4] == 0x45454545u);
        assert(!tb_load_begin(&h, sum, 1));
    }
    assert(fwrite(out, 1, length, stdout) == length);
}

int main() {
    initial();
    concurrent();
    for (unsigned mode = 0; mode < 5; ++mode) archive(mode);
}
