# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host-only IDL2 triads, opt-in, and the actual single-round power cache."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1] / 'package'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}


def fragment(text, start, stop):
    i = text.index(start)
    return text[i:text.index(stop, i)]


CHECK = r'''
#include "Tb321fuGovWatch27.h"
#include "Tb321fuDailyPower27.cpp"
#include <cassert>
#include <cstring>
#include <thread>
#include <atomic>
using namespace tb321fu_gov27;
static_assert(timedWords == 24);
extern "C" {
volatile uint32_t tb321fu_thermal_stage, tb321fu_thermal_samples, tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];
}
static volatile uint32_t gGovMeanMHz[4] = {1200,0,400,800};
static volatile uint32_t gGovMeanBusy[4] = {100,0,6,7};
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns = t; }
static const bool observeVotes = false;
static uint64_t governorVotes() { return 0; }
// PUBLISH
static const char *args;
static const char *PE_boot_args() { return args; }
// FLAGS
static bool active(const char *s) {
    args = s;
    // GATES
    return observePairs;
}
static uint64_t clockValues[2];
static unsigned reads;
static uint64_t mach_absolute_time() { assert(reads < 2); return clockValues[reads++]; }
static void poll(Watch &watch, const uint64_t (&lastIdle)[8], uint64_t &lastT,
                 uint64_t start, uint64_t finish, bool observeGovernor, bool observePairs) {
    clockValues[0] = start;
    clockValues[1] = finish;
    reads = 0;
    const bool skip = lastT == start;
    for (int i = 0; i < 1; ++i) {
        // CLOCK
        // OBSERVE
    }
    assert(reads == (skip || !observeGovernor ? 1u : 2u));
}

static constexpr uint64_t U = UINT64_MAX;
static void gates() {
    assert(active("tb-live=1 tb-g2=2 tb-go=1 tb-su=1 tb-tp=1 tb-gi=2"));
    assert(!active("tb-live=1 tb-g2=2 tb-go=1 tb-su=1 tb-tp=1 tb-gi=1"));
    assert(!active("tb-live=1 tb-g2=2 tb-go=1 tb-su=1 tb-tp=1 tb-gi=2 tb-gi=2"));
    assert(!active("tb-live=1 tb-g2=2 tb-go=1 tb-su=1 tb-tp tb-gi=2"));
    assert(!active("tb-live=1 tb-g2=2 tb-go=1 tb-su=1 tb-gi=2"));
    assert(!active("tb-live=1 tb-g2=2 tb-go=1 tb-tp=1 tb-gi=2"));
    assert(!active("tb-live=1 tb-g2=2 tb-su=1 tb-tp=1 tb-gi=2"));
    assert(!active("tb-live=1 tb-go=1 tb-su=1 tb-tp=1 tb-gi=2"));
    assert(!active("tb-g2=2 tb-go=1 tb-su=1 tb-tp=1 tb-gi=2"));
    for (unsigned mode = 0; mode < 7; ++mode) {
        Watch w = {};
        uint64_t x[8] = {100}, last = mode == 3 ? U-20 : 100;
        w.prime(x);
        const uint64_t start = mode == 3 ? 2 : 110;
        x[0] = 1;
        poll(w, x, last, start, mode == 4 ? 1 : start+1, mode != 5, mode != 1);
        if (mode == 2) poll(w, x, last, start, start, true, true);
        x[0] = 105;
        poll(w, x, last, start+10, start+11, mode != 5, mode != 6);
        assert(w.window().idle_pairs == (mode == 0 ? 0x00010001u : 0u));
        assert(w.window().ticks == (mode == 5 ? 0u : 2u));
    }
}

// The 24 MHz counterexamples fit the same #47 maxima. The two directions
// are synthetic alternatives. They are not individual observations.
static void replay() {
    for (bool high : {false,true}) {
        Watch w = {};
        uint64_t v[8] = {};
        v[5] = v[6] = 2000000;
        w.prime(v);
        v[5] = v[6] = high ? 2000000+72426*24 : 2000000-54576*24;
        w.observe(v, (high ? 9000 : 8853)*24, 3*24, true);
        v[5] = v[6] = 2000000+(72426-54576)*24;
        w.observe(v, (high ? 8853 : 9000)*24, 3*24, true);
        const auto &r = w.window();
        assert(r.regressed_mask == 0x60 && r.outside_mask == 0x60);
        assert(r.max_regressed_ticks == 54576*24 && r.max_excess_ticks == 63426*24);
        assert(r.max_outside_ticks == 63423*24);
        const uint32_t want = high ? 0x60006000 : 0x00600060;
        assert(r.idle_pairs == want);
        publishGovernorWindow(w,1000,5000000000ULL);
        assert(!w.window().idle_pairs);
        tb_gov_window read = {};
        uint32_t data[12];
        tb321fu_ipados27_power_stats_timed(data,&read);
        assert(read.idle_pairs == want && read.outside_mask == 0x60 && read.regressed_mask == 0x60);
        assert(data[0] == 0x680 && data[8] == (1200u << 16 | 100u) && data[9] == 0);
    }
}

static void isolation() {
    for (unsigned mode = 0; mode < 11; ++mode) {
        Watch w = {};
        uint64_t x[8] = {100,100};
        w.prime(x);
        x[0] = 0;
        w.observe(x,10,0,mode != 1);
        switch (mode) {
            case 2: w.reset(); break;
            case 3: w.prime(x); break;
            case 4: w.observe(x,0,0,true); break;
            case 5: x[0] = U; w.observe(x,10,0,true); break;
            case 6: w.observe(x,10,0,true); break;
            case 7: w.breakIdlePairs(); break;
            case 8: const_cast<Window&>(w.window()).ticks = UINT32_MAX; break;
            case 9: x[1] = 160; break;
            case 10: x[1] = U; break;
        }
        if (mode != 9) x[0] = 104;
        w.observe(x,10,0,true);
        assert(w.window().idle_pairs == (mode == 0 || mode == 10 ? 0x00010001u : 0u));
    }
    Watch w = {};
    uint64_t x[8] = {100,100,100,100,100,100,100,100};
    w.prime(x);
    w.reset(); // Previous baseline is valid for the first edge.
    for (auto &v : x) v = 0;
    w.observe(x,10,0,true);
    for (auto &v : x) v = 105;
    w.observe(x,10,0,true);
    assert(w.window().idle_pairs == 0x00ff00ff);
    for (auto &v : x) v = 1;
    w.observe(x,10,0,true);
    assert(w.window().idle_pairs == UINT32_MAX); // Overlapping triples.
    w.reset();
    for (auto &v : x) v = 108;
    w.observe(x,10,0,true);
    assert(!w.window().idle_pairs);
}

static void exhaustive() {
    // Independent wide arithmetic is confined to this host reference.
    using Wide = unsigned __int128;
    constexpr uint64_t values[] = {0,1,2,3,6,10,U-2,U-1,U};
    constexpr uint64_t gaps[] = {0,1,3,U-5,U-1,U};
    constexpr uint64_t spans[] = {0,1,4,U};
    for (auto a : values) for (auto b : values) for (auto c : values)
    for (auto d : gaps) for (auto e : gaps) for (auto s : spans) for (auto t : spans) {
        uint32_t want = 0;
        if (d && e && a != U && b != U && c != U) {
            if (b < a && c > Wide(b)+e+t) want = 0x80;
            if (b > Wide(a)+d+s && c < b) want = 0x8000;
            const Wide bound = Wide(d)+e+t;
            if (bound <= U && c >= a && c-a <= bound) want |= want << 16;
        }
        Watch w = {}, legacy = {};
        uint64_t v[8] = {};
        v[7] = a; w.prime(v); legacy.prime(v);
        v[7] = b; w.observe(v,d,s,true); legacy.observe(v,d,s);
        v[7] = c; w.observe(v,e,t,true); legacy.observe(v,e,t);
        Window copy = w.window();
        assert(copy.idle_pairs == want && !legacy.window().idle_pairs);
        copy.idle_pairs = 0;
        assert(!memcmp(&copy,&legacy.window(),sizeof(copy)));
    }
}

static void cache() {
    uint32_t data[12], raw[timedWords];
    tb_gov_window w = {};
    w.seq = 1;
    w.idle_pairs = 0x4422cc33u;
    w.unavailable_mask = 0x12; w.regressed_mask = 0x34;
    w.excess_mask = 0x56; w.outside_mask = 0x78;
    tb321fu_ipados27_power_cpu_timed(gGovMeanMHz,gGovMeanBusy,&w);
    assert(timedCpu[timedIndex].read(raw));
    assert(raw[15] == 0x3312 && raw[16] == 0xcc34 && raw[19] == 0x2256 && raw[22] == 0x4478);
    tb321fu_ipados27_power_stats_timed(data,&w);
    assert(w.idle_pairs == 0x4422cc33u && w.unavailable_mask == 0x12 && w.regressed_mask == 0x34);
    assert(w.excess_mask == 0x56 && w.outside_mask == 0x78);
    w.seq = 0;
    tb321fu_ipados27_power_cpu_timed(gGovMeanMHz,gGovMeanBusy,&w);
    tb321fu_ipados27_power_stats_timed(data,&w);
    assert(!w.idle_pairs && !w.seq);

    // Preserve each byte and its association with the same publication.
    std::atomic<bool> start{false};
    std::thread writer([&] {
        while (!start.load()) std::this_thread::yield();
        tb_gov_window row = {};
        for (unsigned n=1; n<=50000; ++n) {
            row.seq = n;
            row.idle_pairs = n * 0x9e3779b9u;
            row.outside_mask = n & 255;
            tb321fu_ipados27_power_cpu_timed(gGovMeanMHz,gGovMeanBusy,&row);
        }
    });
    start.store(true);
    for (unsigned n=0; n<50000; ++n) {
        tb321fu_ipados27_power_stats_timed(data,&w);
        assert(w.idle_pairs == w.seq * 0x9e3779b9u && w.outside_mask == (w.seq & 255));
    }
    writer.join();
    tb321fu_ipados27_power_stats_timed(data,&w);
    assert(w.seq == 50000 && w.idle_pairs == w.seq * 0x9e3779b9u);
}
int main() { gates(); replay(); isolation(); exhaustive(); cache(); }
'''


class IdlePairs(unittest.TestCase):
    def test_pairs(self):
        src = (PACKAGE / 'Tb321fuCpuFreq.cpp').read_text()
        code = CHECK
        for tag, start, stop in [
                ('PUBLISH', 'uint32_t governorUs(', '#endif'),
                ('FLAGS', 'bool trialFlag(', 'bool coolingTrialActive()'),
                ('GATES', 'const bool observeGovernor =', 'static tb321fu_gov27::Watch'),
                ('CLOCK', 'const uint64_t t = mach_absolute_time();\n        const uint64_t dt =', 'uint64_t ns ='),
                ('OBSERVE', 'if (observeGovernor) {', '#else')]:
            code = code.replace('// ' + tag, fragment(src, start, stop))
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / 'pairs'
            subprocess.run(['clang++', '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-Wsign-conversion', '-Wdeprecated-volatile', '-pthread',
                            '-DTB321FU_IPADOS27=1', '-I', PACKAGE, '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-x', 'c++', '-', '-o', exe],
                           input=code, text=True, env=ENV, check=True, timeout=60)
            subprocess.run([exe], env=ENV, check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
