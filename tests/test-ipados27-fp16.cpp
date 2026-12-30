// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuFp16Scanout.h"
#include <assert.h>
#include <stdio.h>

namespace {
using tb_fp16::matches;
using tb_fp16::submit;
constexpr uint32_t gop = 0xd5100000, first = 0x10000000;
constexpr unsigned flush = 0x15018;
struct State {
    uint32_t addr;
    bool fp16;
};
constexpr State states[] = {
    {gop, false},
    {first, false}, {0x12000000, false}, {0x14000000, false}, {0x16000000, false},
    {first, true}, {0x12000000, true}, {0x14000000, true}, {0x16000000, true}
};
constexpr unsigned pipes[] = {0x4000, 0x6000};

// Use literal offsets and values independent of the production constants.
struct Fake {
    uint32_t reg[0x15100 / 4] = {};
    struct Event { unsigned offset; uint32_t value; } events[13] = {};
    unsigned count = 0, drop = 0, flushReads = 0;
    bool busyDuringCheck = false;
    uint32_t &at(unsigned off) {
        assert(!(off & 3) && off < sizeof reg);
        return reg[off / 4];
    }
    uint32_t get(unsigned off) {
        if (off == flush && busyDuringCheck && ++flushReads == 2)
            return 3;
        return at(off);
    }
    void record(unsigned off, uint32_t value) {
        assert(count < 13);
        events[count++] = {off, value};
    }
    void set(unsigned off, uint32_t value) {
        record(off, value);
        if (drop != off) at(off) = value;
    }
    void barrier() { record(~0u, 0); }
    void load(State s, uint32_t fp16Gc = 0x10) {
        at(0x150f4) = 6;
        at(0x150fc) = 0x30000;
        for (unsigned p : pipes) {
            at(p) = at(p + 12) = 0x0a000320;
            at(p + 8) = at(p + 16) = p == 0x4000 ? 0 : 800;
            at(p + 0x14) = s.addr;
            at(p + 0x24) = s.fp16 ? 12800 : 6400;
            at(p + 0x30) = s.fp16 ? 0x337ff : 0x237ff;
            at(p + 0x34) = s.fp16 ? 0x03010002 : 0x03020001;
            at(p + 0x38) = 0x80000000;
            at(p + 0x200) = s.fp16 ? fp16Gc : 0;
            at(p + 0x1a00) = 0xfffffffc;
        }
    }
    void latch(State s, bool formatChange = true, uint32_t fp16Gc = 0x10) {
        assert(count == (formatChange ? 13u : 5u));
        unsigned i = 0;
        auto expect = [&](unsigned off, uint32_t x) {
            assert(events[i].offset == off && events[i].value == x);
            ++i;
        };
        for (unsigned p : pipes) {
            if (formatChange) {
                expect(p + 0x24, s.fp16 ? 12800 : 6400);
                expect(p + 0x30, s.fp16 ? 0x337ff : 0x237ff);
                expect(p + 0x34, s.fp16 ? 0x03010002 : 0x03020001);
                expect(p + 0x200, s.fp16 ? fp16Gc : 0);
            }
            expect(p + 0x14, s.addr);
        }
        expect(~0u, 0);
        expect(flush, 3);
        expect(~0u, 0);
        assert(at(flush) == 3);
        count = 0;
        assert(!matches(*this, s.addr, s.fp16, 0, fp16Gc));
        assert(!submit(*this, s.addr, s.fp16, gop, false, 0, fp16Gc) && !count);
        at(flush) = 0;
    }
};

void bounds() {
    using tb_fp16::layout;
    using tb_fp16::slot;
    assert(layout(1600, 2560, 12800, 32768000));
    for (unsigned i = 0; i < 64; ++i) {
        uint64_t bit = 1ull << i;
        assert(!layout(1600 ^ bit, 2560, 12800, 32768000));
        assert(!layout(1600, 2560 ^ bit, 12800, 32768000));
        assert(!layout(1600, 2560, 12800 ^ bit, 32768000));
        assert(!layout(1600, 2560, 12800, 32768000 ^ bit));
    }
    assert(!layout(2560, 1600, 12800, 32768000));
    assert(!layout(1600, 2560, 12800, 33554432));
    for (uint64_t a = 0; a < (1ull << 32); a += 4096) {
        bool expected = a == first || a == 0x12000000 || a == 0x14000000 || a == 0x16000000;
        assert(slot(uint32_t(a)) == expected);
    }
    Fake io;
    io.load(states[0]);
    const uint32_t invalid[] = {0, gop - 1, gop + 1, first - 1, first + 1, 0x18000000, ~0u};
    for (auto a : invalid) {
        assert(!slot(a));
        assert(!submit(io, gop, false, a, true));
        assert(!submit(io, gop, false, a, false));
        io.load({a, true});
        assert(!matches(io, a, true) && !submit(io, a, true, gop, false));
        io.load(states[0]);
    }
    assert(!submit(io, gop, false, gop, true));
    io.load({gop, true});
    assert(!matches(io, gop, true) && !submit(io, gop, true, first, true));
    assert(!io.count);
}

void transitions() {
    const uint32_t gcs[] = {0x10u, 0u};
    for (uint32_t gc : gcs) {
        for (auto from : states) {
            Fake io;
            io.load(from, gc);
            for (auto to : states) {
                assert(!matches(io, from.addr, from.fp16, 0, 0x20u));
                assert(matches(io, from.addr, from.fp16, 0, gc));
                assert(submit(io, from.addr, from.fp16, to.addr, to.fp16, 0, gc));
                io.latch(to, to.fp16 != from.fp16, gc);
                assert(matches(io, to.addr, to.fp16, 0, gc));
                if (to.fp16) assert(!matches(io, to.addr, true, 0, gc ^ 0x10u));
                assert(submit(io, to.addr, to.fp16, from.addr, from.fp16, 0, gc));
                io.latch(from, to.fp16 != from.fp16, gc);
                assert(matches(io, from.addr, from.fp16, 0, gc));
            }
        }
    }
}

void refusal() {
    for (auto s : states) {
        Fake io;
        io.load(s);
        auto perturb = [&](unsigned off, unsigned bits) {
            for (unsigned b = 0; b < bits; ++b) {
                io.at(off) ^= 1u << b;
                assert(!matches(io, s.addr, s.fp16));
                assert(!submit(io, s.addr, s.fp16, first, true) && !io.count);
                io.at(off) ^= 1u << b;
            }
        };
        perturb(flush, 32);
        perturb(0x150f4, 32);
        perturb(0x150fc, 32);
        const unsigned fields[] = {0, 8, 12, 16, 0x14, 0x24, 0x30, 0x34, 0x38, 0x70, 0x200};
        for (unsigned p : pipes) {
            for (unsigned off : fields) perturb(p + off, 32);
            perturb(p + 0x1a00, 2);
        }
        io.busyDuringCheck = true;
        assert(!submit(io, s.addr, s.fp16, gop, false) && !io.count);
    }
}

void failedReadback() {
    const unsigned fields[] = {0x14, 0x24, 0x30, 0x34, 0x200};
    for (unsigned p : pipes) {
        for (unsigned off : fields) {
            Fake io;
            io.load(states[0]);
            io.drop = p + off;
            assert(submit(io, gop, false, first, true));
            io.latch({first, true});
            assert(!matches(io, first, true) && !matches(io, gop, false));
            assert(!submit(io, first, true, gop, false) && !io.count);
            // Only after an independent hardware read confirms both pipes
            // have caught up is the ordinary reverse transaction permitted.
            io.drop = 0;
            io.load({first, true});
            assert(submit(io, first, true, gop, false));
            io.latch(states[0]);
            assert(matches(io, gop, false));
        }
    }
}
} // namespace

int main() {
    bounds();
    transitions();
    refusal();
    failedReadback();
    puts("PASS FP16 layout, 81 paired transitions, write ordering, readback faults and recovery");
}
