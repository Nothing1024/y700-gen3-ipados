# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay governor wake races and real digitizer completion/timer code off-device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"


def run_cpp(program):
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    with tempfile.TemporaryDirectory() as work:
        exe = Path(work) / "interaction"
        subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                       input=program, text=True, check=True, env=env)
        subprocess.run([str(exe)], cwd=work, env=env, check=True, timeout=10)


def block(text, start, stop):
    a = text.index(start)
    return text[a:text.index(stop, a)]


CPU_STUBS = r"""
#include <cassert>
#include <cstdint>
#include <initializer_list>
#define TB321FU_IPADOS27 1
using event_t = volatile uint64_t *;
enum { THREAD_UNINT, THREAD_AWAKENED, THREAD_CONTINUE_NULL, NSEC_PER_USEC = 1000 };
static volatile uint64_t gInputBoostEnd;
static volatile uint32_t gInputBoosts;
static uint64_t now = 1000, gInputBoostDurAbs = 220, gFrameBoostDurAbs = 140;
static unsigned wakeups;
static bool waiting;
static uint64_t mach_absolute_time() { return now; }
static void thread_wakeup(event_t key) {
    assert(key == &gInputBoostEnd);
    ++wakeups;
    waiting = false;
}
static void (*afterLoad)();
static uint64_t sample(volatile uint64_t *addr, int order) {
    const uint64_t value = __atomic_load_n(addr, order);
    if (afterLoad) {
        auto preempt = afterLoad;
        afterLoad = nullptr;
        preempt();
    }
    return value;
}
#define __atomic_load_n sample
"""
CPU_WAIT = r"""
enum Phase { Before, Register, After, Block, Idle };
static Phase arrival;
static unsigned slept, waitMs;
static void assert_wait_timeout(event_t key, int flags, unsigned ms, unsigned scale) {
    assert(key == &gInputBoostEnd && flags == THREAD_UNINT && scale == 1000000);
    if (arrival == Register) tb321fu_cpufreq_input_boost();
    waiting = true;
    waitMs = ms;
    if (arrival == After) tb321fu_cpufreq_input_boost();
}
static int current_thread() { return 1; }
static void clear_wait(int, int) { waiting = false; }
static void thread_block(int) {
    if (arrival == Block) tb321fu_cpufreq_input_boost();
    if (waiting) slept += waitMs;
    waiting = false;
}
static void IOSleep(unsigned ms) { slept += ms; }
static void tick(bool fastPoll, bool idlePoll) {
    WAIT_CODE
}
int main() {
    for (bool idle : {false, true}) {
        for (Phase p : {Idle, Register, After, Block, Before}) {
            arrival = p;
            wakeups = slept = gInputBoostEnd = gInputBoosts = 0;
            if (p == Before) tb321fu_cpufreq_input_boost();
            tick(false, idle);
            assert(!waiting);
            if (p == Idle) {
                assert(!wakeups && slept == (idle ? 64u : 16u));
                continue;
            }
            assert(!slept && wakeups == 1 && gInputBoostEnd == now + 220);
            tick(true, false);
            assert(slept == 8); // active poll rate remains bounded
        }
    }
}
"""
CPU_RACE = r"""
int main() {
    // Preempt the compositor between its load and publish. A longer boost
    // from the touch thread must survive, with no duplicate wakeup.
    afterLoad = tb321fu_cpufreq_input_boost;
    tb321fu_cpufreq_frame_boost();
    assert(gInputBoostEnd == 1220 && wakeups == 1 && gInputBoosts == 1);
    now = 1080;
    tb321fu_cpufreq_frame_boost();
    assert(gInputBoostEnd == 1220 && wakeups == 1);
    now = 1081;
    tb321fu_cpufreq_frame_boost();
    assert(gInputBoostEnd == 1221 && wakeups == 1);
    now = 1221;
    tb321fu_cpufreq_input_boost();
    assert(gInputBoostEnd == 1441 && wakeups == 2 && gInputBoosts == 2);
}
"""

DDR_TABLE = r"""
#include <cassert>
#include <cstring>
#include "PadRpmhVote.h"
static bool gDdrEnable, acv, missing;
static unsigned lookups;
bool opd2404_rpmh_lookup(const char *name, Opd2404RpmhInfo *out) {
    ++lookups;
    out->unit = 1;
    if (!strcmp(name, "SH0")) { out->address = 2; out->vcd = 1; return !missing; }
    if (!strcmp(name, "MC0")) { out->address = 1; out->vcd = 0; return true; }
    assert(!strcmp(name, "ACV"));
    out->address = 3;
    out->vcd = 12;
    return acv;
}
uint32_t opd2404_rpmh_encode_bcm(const Opd2404RpmhInfo *info, uint64_t ab, uint64_t ib,
                                uint32_t width, bool commit) {
    assert(ab == ib && commit);
    assert(width == (info->address == 1 ? 4u : 16u));
    return static_cast<uint32_t>(ab + width);
}
TABLE
int main() {
    initCpuDdr();
    assert(!lookups && !gDdr.ready);
    gDdrEnable = missing = true;
    initCpuDdr();
    assert(!gDdr.ready);
    missing = false;
    for (unsigned n = 2; n <= 3; ++n) {
        gDdr = {};
        acv = n == 3;
        initCpuDdr();
        assert(gDdr.ready && gDdr.count == n);
        for (unsigned j = 0; j < n; ++j) assert(gDdr.addrs[j] == j + 1);
        for (unsigned i = 0; i < kDdrLevels; ++i) {
            assert(gDdr.words[i][0] == kCpuDdrKbps[i] + 4);
            assert(gDdr.words[i][1] == kCpuDdrKbps[i] + 16);
            assert(gDdr.words[i][2] == (!acv ? 0u : i < 6 ? 0x40000000u : 0x60000004u));
        }
    }
}
"""

HID_REPLAY = r"""
#include <cassert>
#include <cstring>
#include "Tb321fuIpados27Hid.h"
#define TB321FU_IPADOS27 1
#define TOUCH_FINGERS 10
#define OSSafeReleaseNULL(buf) ((void)(buf))
enum { kIOReturnSuccess, kIOReturnNoMemory, kIODirectionNone };
using IOReturn = int;
namespace edge { unsigned native_touch_hid_multi[3]; }
static unsigned native_touch_hid_reports;
static uint32_t native_touch_seq, native_touch_count;
static int native_touch_ids[10] = {5, 10}, native_touch_xs[10] = {400, 800},
           native_touch_ys[10] = {900, 1800};
static auto touchDelivery = tb321fu_hid27::Delivery{0,0,0,0,0,0,tb321fu_hid27::noRetry};
static void native_hid_input_observed(unsigned, int) {}
static bool tb321fu_ipados27_touch_blocked() { return false; }
struct IOBufferMemoryDescriptor {
    unsigned char bytes[62];
    unsigned getCapacity() { return sizeof(bytes); }
    unsigned writeBytes(unsigned off, const void *data, unsigned size) {
        memcpy(bytes + off, data, size);
        return size;
    }
    void setLength(unsigned size) { assert(size == sizeof(bytes)); }
    static IOBufferMemoryDescriptor *withBytes(const void *, unsigned, int) { return nullptr; }
};
struct Timer {
    unsigned ms = 1000;
    void setTimeoutMS(unsigned delay) { ms = delay; }
};
struct NativeHidInput {
    Timer clock, *timer = &clock;
    IOBufferMemoryDescriptor buffer = {}, *touchReportBuf = &buffer;
    bool touchOnly = true, buttonsOnly = false, fail = false;
    bool hasEventDriverCached() { return true; }
    int submitReport(IOBufferMemoryDescriptor *buf) {
        assert(buf == &buffer && buf->bytes[0] == 3);
        return fail ? kIOReturnNoMemory : kIOReturnSuccess;
    }
    void *getProvider() { return nullptr; }
    void discoverSensors(void *) {}
    void native_hid_live_checkpoint(NativeHidInput *) {}
    FIELDS
    SEND
    void timerFired() {
        auto *self = this;
        auto *source = timer;
        TICK
    }
    void frame(unsigned count, bool error = false) {
        fail = error;
        native_touch_count = count;
        native_touch_seq += 2;
        touchSend();
    }
};
int main() {
    NativeHidInput d;
    d.frame(2);
    d.frame(1, true); // partial lift failures wait for the next real frame
    assert(d.clock.ms == 1000 && d.prevIds[1] == 10);
    d.frame(1);
    assert(d.prevIds[1] == -1 && touchDelivery.releases == 1);
    d.frame(0, true);
    assert(d.clock.ms == 8 && d.prevIds[0] == 5);
    d.fail = false;
    d.timerFired();
    assert(d.clock.ms == 1000 && d.prevIds[0] == -1 && touchDelivery.releases == 2);
    assert(d.buffer.bytes[1] == 2 && d.buffer.bytes[2] == 5 && d.buffer.bytes[61] == 1);
    d.frame(1);
    d.frame(0, true);
    assert(d.clock.ms == 8);
    d.frame(1);  // a new contact supersedes the ticket
    const unsigned sent = native_touch_hid_reports;
    d.timerFired();
    assert(native_touch_hid_reports == sent && d.prevIds[0] == 5);
    d.frame(0, true);
    d.timerFired(); // retry also fails; no recurring fast timer
    assert(d.clock.ms == 1000 && native_touch_hid_reports == sent + 2);
    d.timerFired();
    assert(native_touch_hid_reports == sent + 2);
}
"""


HID_DESCRIPTORS = r"""
#include <cassert>
#include <cstring>
#include <vector>
using IOReturn = int;
enum { kIOReturnSuccess, kIOReturnNoMemory, kIOReturnBadArgument, kIOReturnIOError, kIODirectionNone };
static bool keyboard;
static bool buttonsKeyboardCollection() { return keyboard; }
struct IOBufferMemoryDescriptor {
    std::vector<unsigned char> data;
    static IOBufferMemoryDescriptor *withCapacity(size_t n, int) {
        auto *b = new IOBufferMemoryDescriptor;
        b->data.resize(n);
        return b;
    }
    size_t writeBytes(size_t offset, const void *bytes, size_t n) {
        assert(offset + n <= data.size());
        memcpy(data.data() + offset, bytes, n);
        return n;
    }
    static IOBufferMemoryDescriptor *withBytes(const void *bytes, size_t n, int direction) {
        auto *b = withCapacity(n, direction);
        b->writeBytes(0, bytes, n);
        return b;
    }
    void release() { delete this; }
};
using IOMemoryDescriptor = IOBufferMemoryDescriptor;
ARRAYS
struct Device {
    int sensorIndex = -1;
    bool touchOnly, buttonsOnly, touchEnabled;
    int sensorDescriptor(IOMemoryDescriptor **) const { __builtin_trap(); }
    METHOD
};
int main() {
    for (unsigned flags = 0; flags < 16; ++flags) {
        Device d = {-1, bool(flags & 1), bool(flags & 2), bool(flags & 4)};
        keyboard = flags & 8;
        IOMemoryDescriptor *out = nullptr;
        assert(d.newReportDescriptor(&out) == kIOReturnSuccess && out);
        std::vector<unsigned char> expected;
        auto append = [&](const auto &a) { expected.insert(expected.end(), a, a + sizeof(a)); };
        if (!d.touchOnly) {
            if (d.buttonsOnly && !keyboard) append(consumerDescriptor);
            else append(descriptor);
        }
        if (d.touchOnly || (!d.buttonsOnly && d.touchEnabled)) append(touchDescriptor);
        assert(out->data == expected);
        out->release();
    }
}
"""


class InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpu = (PACKAGE / "Tb321fuCpuFreq.cpp").read_text()
        start = cls.cpu.index("\n}", cls.cpu.index('extern "C" void tb321fu_cpufreq_start(')) + 2
        cls.boosts = cls.cpu[start:cls.cpu.index('extern "C" unsigned tb321fu_cpufreq_report(')]

    def test_governor_wake(self):
        wait = block(self.cpu, "const unsigned sleepMs =", "if ((++thermTick")
        run_cpp(CPU_STUBS + self.boosts + CPU_WAIT.replace("WAIT_CODE", wait))

    def test_frame_does_not_shorten_input(self):
        run_cpp(CPU_STUBS + self.boosts + CPU_RACE)

    def test_ddr_vote_order(self):
        table = block(self.cpu, "constexpr unsigned kDdrLevels", "void setCpuDdrLevel(")
        run_cpp(DDR_TABLE.replace("TABLE", table))

    def test_failed_final_lift(self):
        hid = (PACKAGE / "NativeHidInput.cpp").read_text()
        fields = block(hid, "uint32_t lastSeq=", "// One finger set")
        send = block(hid, "void touchSend(uint32_t", "    public:")
        send = send.split("#else", 1)[0] + send.split("#endif", 1)[1]
        # Only one CPU in this replay. The arm64 seqlock barriers are unnecessary.
        send = send.replace('__asm__ volatile("dmb ish":::"memory");', "")
        tick = block(hid, "if(self->buttonsOnly){", "if(!self->down && !hasEventDriver")
        run_cpp(HID_REPLAY.replace("FIELDS", fields).replace("SEND", send).replace("TICK", tick))

    def test_report_layouts(self):
        hid = (PACKAGE / "NativeHidInput.cpp").read_text()
        arrays = block(hid, "static const unsigned char descriptor[]", "static bool buttonsKeyboardCollection(")
        arrays += block(hid, "#define FINGER_DESC", "#define TOUCH_FINGERS")
        arrays = arrays.replace('__attribute__((section("__DATA_CONST,__const")))', "")
        method = block(hid, "IOReturn newReportDescriptor(IOMemoryDescriptor **out)", "#if defined(XNU_TARGET_OS_OSX)")
        run_cpp(HID_DESCRIPTORS.replace("ARRAYS", arrays).replace("METHOD", method.replace(" override", "")))


if __name__ == "__main__":
    unittest.main()
