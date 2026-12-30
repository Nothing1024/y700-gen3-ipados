# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drive the actual Novatek sleep, IRQ and point-read entry code with virtual XNU waits."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
STUBS = r"""
#include <cstdio>
#include <cstdlib>
#define CHECK(condition) do { if (!(condition)) { fprintf(stderr, "line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)
#include <cstdint>
#include <cstring>
#include <functional>
#include <initializer_list>
using event_t = volatile uint32_t *;
using wait_result_t = int;
enum { THREAD_UNINT, THREAD_AWAKENED, THREAD_CONTINUE_NULL, THREAD_TIMED_OUT,
       TB_TOUCH_INTID = 42, NSEC_PER_USEC = 1000 };
struct Session { struct { unsigned va; } tlmmIrq; unsigned orient, chip, frame; };
struct State { uint32_t mask; };
enum Phase { Cancel, BeforeRegister, Registered, Block, BeforeTimer, Timer, Transfer, Fallback };
static std::function<void(Phase)> inject;
static volatile uint32_t native_touch_irq_stats[4];
static unsigned waits, timers, clears, reads, frames, lifts, cancels, masks, unmasks, pin, ms, polls;
static bool waiting, touchDown, timedOut;
static int readResult;
static void thread_wakeup(event_t);
static int mask(unsigned, bool asleep) {
    if (asleep) ++masks; else ++unmasks;
    return 0;
}
static auto armcpu_spi_mask = mask;
"""
WAITS = r"""
static void thread_wakeup(event_t key) {
    CHECK(key == &gIrqEvents);
    waiting = false;
}
[[maybe_unused]] static void assert_wait(event_t key, int flags) {
    CHECK(!waiting && key == &gIrqEvents && flags == THREAD_UNINT);
    inject(BeforeRegister);
    ++waits;
    ms = 0;
    waiting = true;
    inject(Registered);
}
static void assert_wait_timeout(event_t key, int flags, unsigned period, unsigned scale) {
    CHECK(!waiting && key == &gIrqEvents && flags == THREAD_UNINT);
    CHECK(scale == 1000000);
    inject(BeforeTimer);
    ++timers;
    ms = period;
    waiting = true;
    inject(Timer);
}
static int current_thread() { return 1; }
static void clear_wait(int self, int reason) {
    CHECK(self == 1 && reason == THREAD_AWAKENED);
    ++clears;
    waiting = false;
}
static int thread_block(int) {
    inject(Block);
    if (!waiting) return THREAD_AWAKENED;
    CHECK(ms && !gTouchAsleep);  // Would deadlock or poll in sleep.
    waiting = false;
    return THREAD_TIMED_OUT;
}
static void publishContacts(State state, unsigned, void *, void *, void *) {
    CHECK(!state.mask);
    ++lifts;
}
static void tb321fu_touch_screen_cancel() {
    ++cancels;
    inject(Cancel);
}
static unsigned rd32(unsigned, unsigned offset) {
    CHECK(!gTouchAsleep && offset == 4);
    return pin;
}
static int tb_nvt_read_point_frame(unsigned *, unsigned) {
    CHECK(!gTouchAsleep && !waiting);
    ++reads;
    inject(Transfer);
    return readResult;
}
static void IOSleep(unsigned n) {
    ++polls;
    CHECK(!gTouchAsleep && (n == 10 || n == 5));
    inject(Fallback);
}
struct Done {};
static void run(bool initialDrain = false, bool pollOnly = false) {
    Session device = {};
    Session *s = &device;
    State ptState = {touchDown ? 1u : 0u};
    const bool irqArmed = !pollOnly;
    uint32_t seen = gIrqEvents;
"""
END = r"""
                    CHECK(false && "entered recovery after sleep");
                }
                ++frames;
                timedOut = fromTimeout;
                throw Done{};
            }
"""
CASES = r"""
}
static void reset(bool asleep, bool down = false) {
    waits = timers = clears = reads = frames = lifts = cancels = masks = unmasks = pin = ms = polls = 0;
    waiting = timedOut = false;
    touchDown = down;
    readResult = 0;
    native_touch_irq_stats[0] = 1;
    gIrqEvents = UINT32_MAX;  // the first delivered IRQ wraps the counter
    gIrqBurst = 0;
    gTouchAsleep = asleep;
}
static void drive(bool drain = false, bool pollOnly = false) {
    try { run(drain, pollOnly); } catch (Done &) {}
    CHECK(!waiting);
}
int main() {
    // The unmask may cause an IRQ before the waiter can run. The pin is
    // already low, so the event counter is the only evidence of the edge.
    for (Phase at : {Cancel, BeforeRegister, Registered, Block}) {
        reset(true, true);
        inject = [at](Phase p) {
            if (p == at) {
                tb321fu_touch_set_sleep(false);
                touchIrq(nullptr);
            }
            CHECK(p != Timer);
        };
        drive();
        CHECK(unmasks == 1 && cancels == 1 && lifts == 1 && reads == 1 && frames == 1 && !timers);
        CHECK(waits == (at == Cancel ? 0u : 1u));
        CHECK(clears == unsigned(at == BeforeRegister || at == Registered));
    }

    // A stray IRQ during sleep must not cause a transfer. Wake with no
    // contact, then send the first real edge after timed wait registration.
    reset(true);
    inject = [](Phase p) {
        if (p == Block && waits == 1) touchIrq(nullptr);
        else if (p == Block) tb321fu_touch_set_sleep(false);
        if (p == Timer) { CHECK(ms == 250 && reads == 0); touchIrq(nullptr); }
    };
    drive(true);
    CHECK(waits == 2 && cancels == 1 && !lifts && timers == 1 && reads == 1 && clears == 1);

    // A held-high GPIO is drained even without a fresh IRQ. A second sleep
    // before the worker runs consumes neither polling time nor SPI traffic.
    reset(true);
    inject = [](Phase p) {
        CHECK(p != Timer);
        if (p == Block) {
            tb321fu_touch_set_sleep(false);
            if (waits == 1) tb321fu_touch_set_sleep(true);
            else pin = 1;
        }
    };
    drive();
    CHECK(waits == 2 && reads == 1 && frames == 1 && unmasks == 2 && masks == 1);

    // The display can sleep just before or after the awake waiter registers.
    for (Phase at : {BeforeTimer, Timer, Block}) {
        reset(false, true);
        inject = [at](Phase p) {
            if (p == at && !waits) tb321fu_touch_set_sleep(true);
            if (p == Registered) { CHECK(!reads && !frames && !polls); throw Done{}; }
        };
        try { run(); } catch (Done &) {}
        CHECK(ms == 0 && waiting && waits == 1 && timers == 1 && masks == 1 && lifts == 1);
    }
    // An in-flight transfer may finish after sleep. Drop both data and error
    // without starting a second transfer or publishing stale points.
    for (int rc : {-5, 0}) {
        reset(false, true);
        readResult = rc;
        inject = [](Phase p) {
            if (p == Transfer) tb321fu_touch_set_sleep(true);
            if (p == Registered) throw Done{};
        };
        try { run(false, true); } catch (Done &) {}
        CHECK(reads == 1 && !frames && !polls && lifts == 1 && waiting);
    }
    reset(false);
    inject = [](Phase p) {
        if (p == BeforeTimer && timers == 2) throw Done{};
    };
    drive();
    CHECK(!reads && !waits && ms == 250);
    reset(false, true);
    inject = [](Phase) {};
    drive();
    CHECK(reads == 1 && frames == 1 && timers == 1 && ms == 16 && timedOut);
    // Once the storm threshold is exceeded, sleep and wake must never
    // unmask this IRQ. Resume on the polling path.
    reset(false);
    for (unsigned i = 0; i < 4097; ++i) touchIrq(nullptr);
    CHECK(native_touch_irq_stats[0] == 9 && masks == 1);
    tb321fu_touch_set_sleep(true);
    inject = [](Phase p) { if (p == Block) tb321fu_touch_set_sleep(false); };
    drive();
    CHECK(!unmasks && masks == 1 && waits == 1 && !timers && reads == 1 && frames == 1);
}
"""


class TouchWaitTest(unittest.TestCase):
    def test_sleep_irq_and_resume(self):
        src = (PACKAGE / "Tb321fuTouchProbe.cpp").read_text()

        def piece(start, stop):
            a = src.index(start)
            return src[a:src.index(stop, a)]

        events = piece("volatile uint32_t gIrqEvents", "void publishContacts(")
        active = piece("const auto irqActive =", "tb321fu_ramoops_flush();")
        loop = piece("for (;;) {\n            if (__atomic_load_n(&gTouchAsleep", "(void)tb_nvt_set_page(")
        poll = piece("                fromTimeout = false;\n            }", "    } while (0);").split("}", 1)[1]
        program = STUBS + events + WAITS + active + loop + END + poll + CASES
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "touch-wait"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", str(exe)], input=program, text=True, check=True, env=env)
            subprocess.run([str(exe)], cwd=work, env=env, timeout=10, check=True)


if __name__ == "__main__":
    unittest.main()
