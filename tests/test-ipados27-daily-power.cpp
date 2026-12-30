// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuDailyPower27.h"
#include "PadThermal.h"
#include <atomic>
#include <cassert>
#include <initializer_list>
#include <thread>

extern "C" {
volatile uint32_t tb321fu_thermal_stage;
volatile uint32_t tb321fu_thermal_samples;
volatile uint32_t tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];
}

static void assertEmpty() {
    uint32_t words[14];
    for (auto &w : words) w = 0xdeadbeefu;
    tb321fu_ipados27_power_stats(words + 1);
    assert(words[0] == 0xdeadbeefu && words[13] == 0xdeadbeefu);
    for (unsigned i = 1; i <= 12; ++i) assert(words[i] == 0);
}

static void thermal() {
    tb321fu_ipados27_power_stats(nullptr);
    assertEmpty();
    tb321fu_thermal_stage = 2;
    assertEmpty(); // no sample yet
    tb321fu_thermal_samples = 1;
    for (uint32_t stage : {0u, 1u, 0x10u, 0x11u, 0x12u, UINT32_MAX}) {
        tb321fu_thermal_stage = stage;
        assertEmpty();
    }
    tb321fu_thermal_stage = 2;
    for (auto &t : tb321fu_thermal_now) t = PAD_THERMAL_NONE;
    assertEmpty();
    tb321fu_thermal_now[PAD_TG_OTHER] = 120000;
    tb321fu_thermal_now[PAD_TG_GPU] = 150001;
    tb321fu_thermal_now[PAD_TG_CPU_D0] = -40001;
    assertEmpty();

    uint32_t out[12];
    tb321fu_thermal_now[PAD_TG_CPU_D2] = -40000;
    tb321fu_thermal_now[PAD_TG_GPU] = 0;
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 3 && int32_t(out[1]) == -40000 && out[2] == 0);
    tb321fu_thermal_sequence = 1;
    tb321fu_thermal_now[PAD_TG_CPU_D3] = 67000;
    assertEmpty(); // the GPU from the prior group must not leak into this round
    tb321fu_thermal_now[PAD_TG_GPU] = 150000;
    tb321fu_thermal_sequence = 2;
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 3 && out[1] == 67000 && out[2] == 150000);
    tb321fu_thermal_now[PAD_TG_CPUSS] = 71000;
    tb321fu_thermal_now[PAD_TG_GPU] = PAD_THERMAL_NONE;
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 1 && out[1] == 71000 && out[2] == 0);
}

static Tb321fuBatteryReading pack(int32_t ua, int32_t uv) {
    Tb321fuBatteryReading r = {};
    r.valid = (1u << (TbCurrent + 1)) - 1u;
    r.values[TbStatus] = 2;
    r.values[TbPresent] = 1;
    r.values[TbCapacity] = 4250;
    r.values[TbVoltage] = uv;
    r.values[TbTemperature] = -1234;
    r.values[TbCurrent] = ua;
    return r;
}

static void battery() {
    uint32_t out[12];
    auto r = pack(-1000999, 4100999);
    tb321fu_ipados27_power_battery(&r);
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 0x7d && int32_t(out[3]) == -12340 && out[4] == 4100);
    assert(int32_t(out[5]) == -1000 && int32_t(out[6]) == -4105);
    assert(out[7] == (43u | (2u << 9)));

    r = pack(0, 4200000);
    r.values[TbCapacity] = 0;
    r.values[TbTemperature] = 9000;
    r.values[TbOnline] = 1;
    r.values[TbStatus] = 1;
    tb321fu_ipados27_power_battery(&r);
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 0x7d && out[3] == 90000 && out[4] == 4200);
    assert(out[5] == 0 && out[6] == 0 && out[7] == 0x300);

    r.values[TbTemperature] = 9001;
    r.valid &= ~(1u << TbCurrent);
    tb321fu_ipados27_power_battery(&r);
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 0x49 && !out[3] && !out[5] && !out[6]);
    r.valid &= ~(1u << TbPresent);
    tb321fu_ipados27_power_battery(&r);
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 1 && !out[4] && !out[7]);

    r = pack(250000, 4000000);
    tb321fu_ipados27_power_battery(&r);
    const uint32_t mhz[] = {1200, 0, 3300, 3150}, busy[] = {0, 50, 100, 101};
    tb321fu_ipados27_power_cpu(mhz, busy);
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 0x2fd && out[5] == 250 && out[6] == 1000);
    assert(out[8] == (1200u << 16) && out[9] == 0);
    assert(out[10] == ((3300u << 16) | 100) && out[11] == 0);
    tb321fu_thermal_stage = 0;
    tb321fu_ipados27_power_battery(nullptr);
    const uint32_t zero[4] = {};
    tb321fu_ipados27_power_cpu(zero, zero);
    assertEmpty();
}

// Overlapping publication may drop one source. Accept complete records only.
static void concurrent() {
    const auto a = pack(500000, 4200000), b = pack(-1000000, 3700000);
    const uint32_t lo[] = {400, 400, 400, 400}, hi[] = {1300, 1300, 1300, 1300};
    const uint32_t idle[] = {0, 0, 0, 0}, full[] = {100, 100, 100, 100};
    std::atomic<bool> start{false};
    tb321fu_thermal_stage = 2;
    tb321fu_thermal_now[PAD_TG_CPUSS] = 70000;
    tb321fu_thermal_now[PAD_TG_GPU] = 71000;
    std::thread writer([&] {
        while (!start.load()) std::this_thread::yield();
        for (unsigned i = 0; i < 50000; ++i) {
            __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_ACQ_REL);
            __atomic_store_n(&tb321fu_thermal_now[PAD_TG_CPUSS], i & 1 ? 70000 : 73000, __ATOMIC_RELEASE);
            __atomic_store_n(&tb321fu_thermal_now[PAD_TG_GPU], i & 1 ? 71000 : 74000, __ATOMIC_RELEASE);
            __atomic_add_fetch(&tb321fu_thermal_sequence, 1u, __ATOMIC_RELEASE);
            tb321fu_ipados27_power_battery(i & 1 ? &a : &b);
            tb321fu_ipados27_power_cpu(i & 1 ? lo : hi, i & 1 ? idle : full);
        }
    });
    start.store(true);
    uint32_t out[12];
    for (unsigned i = 0; i < 50000; ++i) {
        tb321fu_ipados27_power_stats(out);
        if (out[0] & 3u) {
            assert((out[0] & 3u) == 3u && out[2] == out[1] + 1000u);
        } else {
            assert(!out[1] && !out[2]);
        }
        const auto mask = out[0] & 0x7c;
        assert(mask == 0 || mask == 0x7c);
        if (mask) {
            assert((out[4] == 4200 && out[5] == 500 && out[6] == 2100) ||
                   (out[4] == 3700 && int32_t(out[5]) == -1000 && int32_t(out[6]) == -3700));
        } else {
            for (unsigned j = 3; j <= 7; ++j) assert(!out[j]);
        }
        assert((out[0] & 0x780) == (out[8] ? 0x780 : 0));
        assert(!out[8] || out[8] == (400u << 16) || out[8] == ((1300u << 16) | 100));
        for (unsigned j = 9; j <= 11; ++j) assert(out[j] == out[8]);
    }
    writer.join();
    tb321fu_ipados27_power_stats(out);
    assert(out[0] == 0x7ff && out[6] == 2100 && out[11] == (400u << 16));
}

int main() {
    thermal();
    battery();
    concurrent();
}
