# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the board USB handoff policy against fake DWC3 registers only."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
SOURCE = r"""
#include "Tb321fuUsbHalt27.h"
#include <cassert>
using tb_usb27::Halt;

struct Io {
    static constexpr unsigned never = 10000;
    unsigned polls = 0, sleeps = 0, writes = 0, reads = 0;
    unsigned idAt = 0, resetUntil = 0, haltAt = 0, clocksUntil = never;
    uint32_t id = 0x33313130u, ctl = 0x10f00000u, status = Halt::halted;
    bool ignoreStop = false, runOnSecondRead = false;
    bool clocked() const { return polls < clocksUntil; }
    void pause(bool slow) {
        assert(slow == (polls >= Halt::fast));
        polls++;
        sleeps += slow;
    }
    uint32_t get(unsigned off) {
        assert(clocked());
        ++reads;
        if (off == 0x120) return polls < idAt ? 0xffffffffu : id;
        assert(polls >= idAt);
        if (off == 0x704) return ctl | (polls < resetUntil ? Halt::reset : 0u);
        assert(off == 0x70c);
        if (runOnSecondRead) ctl |= Halt::run;
        return polls < haltAt ? 0u : status;
    }
    void stop(uint32_t next) {
        assert(clocked() && polls >= idAt && polls >= resetUntil);
        assert((ctl & Halt::run) && !(ctl & Halt::reset));
        assert(next == (ctl & ~Halt::run));
        assert(++writes == 1);
        if (!ignoreStop) ctl = next;
    }
};

int main() {
    constexpr unsigned last = Halt::fast + Halt::slow;
    // All legal transitions at both sides of the fast/slow boundary and the
    // last poll. The stop write can only clear RUN, never alter adjacent bits.
    for (unsigned t = 0; t <= last + 1; ++t) {
        Io io; Halt h;
        io.ctl |= Halt::run;
        io.haltAt = t;
        assert(h.wait(io) == (t <= last ? Halt::Ready : Halt::NotHalted));
        assert(io.writes == 1 && io.ctl == 0x10f00000u);
        assert((h.flags & (Halt::SawRun | Halt::Requested)) == (Halt::SawRun | Halt::Requested));
        assert(bool(h.flags & Halt::Extended) == (t > Halt::fast));
        assert(io.sleeps <= Halt::slow && io.polls <= last);
        assert(h.recheck(io) == (t <= last));
        assert(bool(h.flags & Halt::Rechecked) == (t <= last));
    }
    {
        Io io; Halt h;
        assert(!h.recheck(io) && !io.reads);
        assert(h.wait(io) == Halt::Ready && h.recheck(io));
        assert(!io.writes && !io.polls && h.flags == (Halt::Stopped | Halt::Rechecked));
    }
    {
        Io io; Halt h;
        io.idAt = 511; io.resetUntil = 521; io.ctl |= Halt::run;
        assert(h.wait(io) == Halt::Ready && h.recheck(io));
        assert(io.writes == 1 && io.sleeps == 22 && h.flags == 127);
    }
    {
        Io io; Halt h;
        io.id = 0x55550000; io.ctl |= Halt::run;
        assert(h.wait(io) == Halt::InvalidId && !io.writes && io.polls == last);
        assert((h.flags & Halt::BadId) && !(h.flags & Halt::Stopped));
        assert(!h.recheck(io));
    }
    {
        Io io; Halt h;
        io.clocksUntil = 12; io.haltAt = 15;
        assert(h.wait(io) == Halt::ClockLost && io.polls == 12 && !io.writes);
    }
    {
        Io io; Halt h;
        io.ctl |= Halt::run; io.ignoreStop = true;
        assert(h.wait(io) == Halt::Busy && io.writes == 1 && !h.recheck(io));
    }
    {
        Io io; Halt h;
        io.ctl |= Halt::run | Halt::reset;
        assert(h.wait(io) == Halt::Busy && !io.writes && !h.recheck(io));
    }
    {
        Io io; Halt h;
        io.status = ~0u;
        assert(h.wait(io) == Halt::NotHalted && !io.writes && !h.recheck(io));
    }
    // Losing any prerequisite while preparing the table denies the write.
    for (int i = 0; i < 7; ++i) {
        Io io; Halt h;
        assert(h.wait(io) == Halt::Ready);
        switch (i) {
            case 0: io.clocksUntil = 0; break;
            case 1: io.id = 0x33320000; break;
            case 2: io.ctl |= Halt::run; break;
            case 3: io.ctl |= Halt::reset; break;
            case 4: io.status = 0; break;
            case 5: io.status = ~0u; break;
            case 6: io.runOnSecondRead = true; break;
        }
        assert(!h.recheck(io) && !io.writes && !(h.flags & Halt::Rechecked));
    }
}
"""


class UsbHaltTests(unittest.TestCase):
    def test_usb_handoff(self):
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "halt"
            subprocess.run(
                [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 "-O2", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                 "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                check=True, env=env, cwd=tmp, input=SOURCE, text=True,
            )
            subprocess.run([str(exe)], check=True, env=env, cwd=tmp)


if __name__ == "__main__":
    unittest.main()
